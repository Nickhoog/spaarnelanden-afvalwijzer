"""Spaarnelanden afvalkalender voor Home Assistant."""

from __future__ import annotations

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import SpaarnelandenClient
from .const import PLATFORMS, SUBENTRY_CONTAINER
from .container_coordinator import (
    async_get_container_coordinator,
    async_release_container_coordinator,
)
from .coordinator import SpaarnelandenConfigEntry, SpaarnelandenCoordinator


async def async_setup_entry(hass: HomeAssistant, entry: SpaarnelandenConfigEntry) -> bool:
    """Zet een adres op."""
    client = SpaarnelandenClient(async_get_clientsession(hass))
    coordinator = SpaarnelandenCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    if entry.get_subentries_of_type(SUBENTRY_CONTAINER):
        containers = await async_get_container_coordinator(hass, entry.entry_id)
        # Houdt het uurlijkse verversen actief zolang dit adres containers volgt.
        entry.async_on_unload(containers.async_add_listener(_noop))
        entry.async_on_unload(
            lambda: async_release_container_coordinator(hass, entry.entry_id)
        )

    # Subentry toegevoegd of verwijderd: opnieuw laden zodat entities kloppen.
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SpaarnelandenConfigEntry) -> bool:
    """Verwijder een adres."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


@callback
def _noop() -> None:
    """Lege listener."""


async def _async_reload(hass: HomeAssistant, entry: SpaarnelandenConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
