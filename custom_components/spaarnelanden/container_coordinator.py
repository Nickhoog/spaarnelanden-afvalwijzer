"""Eén gedeelde coordinator voor de containerkaart, voor alle adressen samen."""

from __future__ import annotations

import asyncio
import logging

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import SpaarnelandenError
from .const import CONTAINER_UPDATE_INTERVAL, DATA_CONTAINER_COORDINATOR, DOMAIN
from .containers import Container, fetch_containers

_LOGGER = logging.getLogger(__name__)


class ContainerCoordinator(DataUpdateCoordinator[dict[str, Container]]):
    """Haalt de containerkaart (±4 MB) maximaal één keer per uur op."""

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
        self.initial_refresh: asyncio.Task[None] | None = None

    async def _async_update_data(self) -> dict[str, Container]:
        try:
            return await fetch_containers(async_get_clientsession(self.hass))
        except SpaarnelandenError as err:
            raise UpdateFailed(f"Ophalen containerkaart mislukt: {err}") from err


async def async_get_container_coordinator(
    hass: HomeAssistant, entry_id: str
) -> ContainerCoordinator:
    """Geef de gedeelde coordinator (maak hem zo nodig aan) en wacht op de eerste ophaling."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    coordinator: ContainerCoordinator | None = domain_data.get(DATA_CONTAINER_COORDINATOR)
    if coordinator is None:
        coordinator = ContainerCoordinator(hass)
        coordinator.initial_refresh = hass.async_create_task(coordinator.async_refresh())
        domain_data[DATA_CONTAINER_COORDINATOR] = coordinator
    coordinator.users.add(entry_id)
    if coordinator.initial_refresh is not None:
        await asyncio.shield(coordinator.initial_refresh)
    return coordinator


def async_release_container_coordinator(hass: HomeAssistant, entry_id: str) -> None:
    """Meld een adres af; de laatste ruimt de coordinator op."""
    domain_data = hass.data.get(DOMAIN, {})
    coordinator: ContainerCoordinator | None = domain_data.get(DATA_CONTAINER_COORDINATOR)
    if coordinator is None:
        return
    coordinator.users.discard(entry_id)
    if not coordinator.users:
        domain_data.pop(DATA_CONTAINER_COORDINATOR)
