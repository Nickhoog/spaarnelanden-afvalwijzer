"""Basis voor de entities van een gevolgde container."""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_NUMBER, DOMAIN, SUBENTRY_CONTAINER
from .container_coordinator import ContainerCoordinator
from .containers import KIND_TITLES, Container
from .coordinator import SpaarnelandenConfigEntry

_TITLE_TO_KIND = {title: kind for kind, title in KIND_TITLES.items()}


def container_kind(coordinator: ContainerCoordinator, number: str, title: str) -> str:
    """Soort uit de kaart, of (als die nog niet geladen is) uit de titel van het sub-item."""
    if coordinator.data and number in coordinator.data:
        return coordinator.data[number].kind
    return _TITLE_TO_KIND.get(title.rsplit(" ", 1)[0], "overig")


def followed_containers(
    entry: SpaarnelandenConfigEntry, coordinator: ContainerCoordinator
) -> list[tuple[str, str, str]]:
    """(subentry_id, nummer, soort) van alle gevolgde containers van dit adres."""
    return [
        (
            subentry.subentry_id,
            subentry.data[CONF_NUMBER],
            container_kind(coordinator, subentry.data[CONF_NUMBER], subentry.title),
        )
        for subentry in entry.get_subentries_of_type(SUBENTRY_CONTAINER)
    ]


class ContainerEntity(CoordinatorEntity[ContainerCoordinator]):
    """Entity van één container; één apparaat per container per adres."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: ContainerCoordinator, bag_id: str, number: str, kind: str, key: str
    ) -> None:
        """Initialiseer voor container `number` onder adres `bag_id`."""
        super().__init__(coordinator)
        self.number = number
        self._attr_translation_key = key
        self._attr_unique_id = f"{bag_id}_container_{number}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{bag_id}_container_{number}")},
            name=f"Container {number} ({KIND_TITLES[kind]})",
            manufacturer=None,
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def container(self) -> Container | None:
        """De actuele gegevens, of None als de container (nog) onbekend is."""
        return (self.coordinator.data or {}).get(self.number)

    @property
    def available(self) -> bool:
        """Beschikbaar zolang de container in de laatst geladen kaart staat."""
        return self.container is not None


class MissingContainerIssue:
    """Reparatiemelding 'container bestaat niet meer' voor één container."""

    def __init__(self, entity: ContainerEntity) -> None:
        """Koppel aan de entity die de melding beheert."""
        self._entity = entity
        self._issue_id = f"container_missing_{entity.number}"

    @callback
    def update(self) -> None:
        """Maak of verwijder de melding op basis van de laatste geslaagde ophaling."""
        coordinator = self._entity.coordinator
        if not coordinator.last_update_success or coordinator.data is None:
            return
        if self._entity.number in coordinator.data:
            ir.async_delete_issue(coordinator.hass, DOMAIN, self._issue_id)
        else:
            ir.async_create_issue(
                coordinator.hass,
                DOMAIN,
                self._issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="container_missing",
                translation_placeholders={"number": self._entity.number},
            )

    @callback
    def remove(self) -> None:
        """Weg met de melding (container wordt niet meer gevolgd)."""
        ir.async_delete_issue(self._entity.coordinator.hass, DOMAIN, self._issue_id)
