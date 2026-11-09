"""Config flow voor Spaarnelanden: postcode + huisnummer, eventueel adreskeuze."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
)

from .api import Address, SpaarnelandenClient, SpaarnelandenError, normalize_postcode
from .const import (
    CONF_BAG_ID,
    CONF_HOUSE_NUMBER,
    CONF_LABEL,
    CONF_NUMBER,
    CONF_POSTCODE,
    DOMAIN,
    SUBENTRY_CONTAINER,
)
from .container_coordinator import async_get_container_map
from .containers import Container, containers_nearby

NEARBY_RADIUS_M = 300

USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_POSTCODE): str,
        vol.Required(CONF_HOUSE_NUMBER): vol.All(vol.Coerce(int), vol.Range(min=1)),
    }
)


class SpaarnelandenConfigFlow(ConfigFlow, domain=DOMAIN):
    """Voeg een adres toe."""

    VERSION = 1

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Containers kunnen als sub-item onder een adres worden toegevoegd."""
        return {SUBENTRY_CONTAINER: ContainerSubentryFlow}

    def __init__(self) -> None:
        """Initialiseer de flow."""
        self._addresses: dict[str, Address] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Vraag postcode en huisnummer."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                postcode = normalize_postcode(user_input[CONF_POSTCODE])
            except ValueError:
                errors[CONF_POSTCODE] = "invalid_postcode"
            else:
                client = SpaarnelandenClient(async_get_clientsession(self.hass))
                try:
                    addresses = await client.lookup_addresses(
                        postcode, user_input[CONF_HOUSE_NUMBER]
                    )
                except SpaarnelandenError:
                    errors["base"] = "cannot_connect"
                else:
                    if not addresses:
                        errors["base"] = "address_not_found"
                    elif len(addresses) == 1:
                        return await self._async_create(addresses[0])
                    else:
                        self._addresses = {a.bag_id: a for a in addresses}
                        return await self.async_step_select_address()

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_select_address(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Laat kiezen bij meerdere adressen op hetzelfde huisnummer."""
        if user_input is not None:
            return await self._async_create(self._addresses[user_input[CONF_BAG_ID]])

        options = [
            SelectOptionDict(value=a.bag_id, label=a.label)
            for a in sorted(self._addresses.values(), key=lambda a: a.label)
        ]
        return self.async_show_form(
            step_id="select_address",
            data_schema=vol.Schema(
                {vol.Required(CONF_BAG_ID): SelectSelector(SelectSelectorConfig(options=options))}
            ),
        )

    async def _async_create(self, address: Address) -> ConfigFlowResult:
        await self.async_set_unique_id(address.bag_id)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=address.label,
            data={
                CONF_BAG_ID: address.bag_id,
                CONF_POSTCODE: address.postcode,
                CONF_HOUSE_NUMBER: address.house_number,
                CONF_LABEL: address.label,
            },
        )


class ContainerSubentryFlow(ConfigSubentryFlow):
    """Voeg een ondergrondse container toe aan een adres."""

    def __init__(self) -> None:
        """De containerkaart maar één keer per flow ophalen."""
        self._containers: dict[str, Container] | None = None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Kies hoe je de container wilt vinden."""
        return self.async_show_menu(step_id="user", menu_options=["nearby", "number"])

    async def async_step_nearby(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Kies uit containers binnen 300 m van het adres."""
        try:
            containers = await self._async_containers()
        except SpaarnelandenError:
            return self.async_abort(reason="cannot_connect")

        if user_input is not None:
            return self._async_create(containers[user_input[CONF_NUMBER]])

        entry = self._get_entry()
        try:
            addresses = await SpaarnelandenClient(
                async_get_clientsession(self.hass)
            ).lookup_addresses(entry.data[CONF_POSTCODE], entry.data[CONF_HOUSE_NUMBER])
        except SpaarnelandenError:
            return self.async_abort(reason="cannot_connect")
        address = next(
            (a for a in addresses if a.bag_id == entry.data[CONF_BAG_ID]), None
        )
        if address is None or address.latitude is None or address.longitude is None:
            return self.async_abort(reason="no_coordinates")

        followed = self._followed()
        options = [
            SelectOptionDict(value=c.number, label=_label(c, distance))
            for c, distance in containers_nearby(
                containers, address.latitude, address.longitude, NEARBY_RADIUS_M
            )
            if c.number not in followed
        ]
        if not options:
            return self.async_abort(reason="no_containers_nearby")
        return self.async_show_form(
            step_id="nearby",
            data_schema=vol.Schema(
                {vol.Required(CONF_NUMBER): SelectSelector(SelectSelectorConfig(options=options))}
            ),
        )

    async def async_step_number(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Vul het nummer in dat op de container staat."""
        errors: dict[str, str] = {}
        if user_input is not None:
            number = user_input[CONF_NUMBER].strip()
            if number in self._followed():
                return self.async_abort(reason="already_configured")
            try:
                containers = await self._async_containers()
            except SpaarnelandenError:
                errors["base"] = "cannot_connect"
            else:
                if number in containers:
                    return self._async_create(containers[number])
                errors[CONF_NUMBER] = "container_not_found"
        return self.async_show_form(
            step_id="number",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Required(CONF_NUMBER): TextSelector()}), user_input
            ),
            errors=errors,
        )

    async def _async_containers(self) -> dict[str, Container]:
        if self._containers is None:
            self._containers = await async_get_container_map(self.hass)
        return self._containers

    def _followed(self) -> set[str]:
        return {
            s.data[CONF_NUMBER]
            for s in self._get_entry().get_subentries_of_type(SUBENTRY_CONTAINER)
        }

    def _async_create(self, container: Container) -> SubentryFlowResult:
        if container.number in self._followed():
            return self.async_abort(reason="already_configured")
        return self.async_create_entry(
            title=container.title,
            data={CONF_NUMBER: container.number},
            unique_id=container.number,
        )


def _label(container: Container, distance: float) -> str:
    label = f"{container.title} – {round(distance)} m"
    if container.last_emptied:
        label += f" (laatst geleegd {container.last_emptied:%d-%m})"
    return label
