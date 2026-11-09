"""Eén gedeelde coordinator voor de containerkaart, voor alle adressen samen."""

from __future__ import annotations

from datetime import datetime
import logging

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import SpaarnelandenError
from .const import CONTAINER_UPDATE_INTERVAL, DATA_CONTAINER_COORDINATOR, DOMAIN
from .containers import Container, fetch_container_page, parse_container_page

_LOGGER = logging.getLogger(__name__)

DATA_CONTAINER_CACHE = "container_cache"


async def async_fetch_containers(hass: HomeAssistant) -> dict[str, Container]:
    """Download de kaart en parse de ±4 MB buiten de event loop; onthoud het resultaat."""
    html = await fetch_container_page(async_get_clientsession(hass))
    containers = await hass.async_add_executor_job(parse_container_page, html)
    hass.data.setdefault(DOMAIN, {})[DATA_CONTAINER_CACHE] = (dt_util.utcnow(), containers)
    return containers


def _fresh_cache(hass: HomeAssistant) -> dict[str, Container] | None:
    cache: tuple[datetime, dict[str, Container]] | None = hass.data.get(DOMAIN, {}).get(
        DATA_CONTAINER_CACHE
    )
    if cache and dt_util.utcnow() - cache[0] < CONTAINER_UPDATE_INTERVAL:
        return cache[1]
    return None


async def async_get_container_map(hass: HomeAssistant) -> dict[str, Container]:
    """Containers voor de config flow: hergebruik recente data, download alleen als nodig."""
    coordinator = hass.data.get(DOMAIN, {}).get(DATA_CONTAINER_COORDINATOR)
    if coordinator is not None and coordinator.data:
        return coordinator.data
    return _fresh_cache(hass) or await async_fetch_containers(hass)


class ContainerCoordinator(DataUpdateCoordinator[dict[str, Container]]):
    """Haalt de containerkaart maximaal één keer per uur op."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialiseer zonder config entry: hij wordt gedeeld."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=None,
            name=f"{DOMAIN}_containers",
            update_interval=CONTAINER_UPDATE_INTERVAL,
        )
        self.users: set[str] = set()

    async def _async_update_data(self) -> dict[str, Container]:
        try:
            return await async_fetch_containers(self.hass)
        except SpaarnelandenError as err:
            raise UpdateFailed(f"Ophalen containerkaart mislukt: {err}") from err


def async_get_container_coordinator(hass: HomeAssistant, entry_id: str) -> ContainerCoordinator:
    """Geef de gedeelde coordinator; een nieuwe start met recente data of haalt op de achtergrond op.

    Er wordt niet op de download gewacht, zodat een trage kaart de afvalkalender niet ophoudt.
    """
    domain_data = hass.data.setdefault(DOMAIN, {})
    coordinator: ContainerCoordinator | None = domain_data.get(DATA_CONTAINER_COORDINATOR)
    if coordinator is None:
        coordinator = ContainerCoordinator(hass)
        domain_data[DATA_CONTAINER_COORDINATOR] = coordinator
        if (cached := _fresh_cache(hass)) is not None:
            coordinator.async_set_updated_data(cached)
        else:
            hass.async_create_background_task(
                coordinator.async_refresh(), f"{DOMAIN}_container_first_refresh"
            )
    coordinator.users.add(entry_id)
    return coordinator


def async_release_container_coordinator(hass: HomeAssistant, entry_id: str) -> None:
    """Meld een adres af; de laatste ruimt de coordinator op (recente data blijft bewaard)."""
    domain_data = hass.data.get(DOMAIN, {})
    coordinator: ContainerCoordinator | None = domain_data.get(DATA_CONTAINER_COORDINATOR)
    if coordinator is None:
        return
    coordinator.users.discard(entry_id)
    if not coordinator.users:
        domain_data.pop(DATA_CONTAINER_COORDINATOR)
