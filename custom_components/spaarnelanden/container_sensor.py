"""Sensoren van gevolgde containers: vulgraad, laatst geleegd en planning."""

from __future__ import annotations

from datetime import date
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DATA_CONTAINER_COORDINATOR, DOMAIN
from .container_entity import ContainerEntity, MissingContainerIssue, followed_containers
from .containers import KIND_TITLES, PLANNING_OPTIONS
from .coordinator import SpaarnelandenConfigEntry


def async_add_container_sensors(
    hass: HomeAssistant,
    entry: SpaarnelandenConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Voeg per gevolgde container de sensoren toe, gekoppeld aan zijn sub-item."""
    coordinator = hass.data.get(DOMAIN, {}).get(DATA_CONTAINER_COORDINATOR)
    if coordinator is None:
        return
    bag_id = entry.runtime_data.bag_id
    for subentry_id, number, kind in followed_containers(entry, coordinator):
        sensors: list[SensorEntity] = [
            LastEmptiedSensor(coordinator, bag_id, number, kind, "last_emptied"),
            PlanningSensor(coordinator, bag_id, number, kind, "planning"),
        ]
        if kind == "rest":
            sensors.append(FillLevelSensor(coordinator, bag_id, number, kind, "fill_level"))
        async_add_entities(sensors, config_subentry_id=subentry_id)


class FillLevelSensor(ContainerEntity, SensorEntity):
    """Vulgraad van een restafvalcontainer."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:delete-variant"

    @property
    def native_value(self) -> int | None:
        """Vulgraad in procent."""
        return self.container.fill_level if self.container else None


class LastEmptiedSensor(ContainerEntity, SensorEntity):
    """Laatst geleegd; beheert ook de melding 'container bestaat niet meer'."""

    _attr_device_class = SensorDeviceClass.DATE

    def __init__(self, *args: Any) -> None:
        """Initialiseer en koppel de reparatiemelding."""
        super().__init__(*args)
        self._issue = MissingContainerIssue(self)

    async def async_added_to_hass(self) -> None:
        """Controleer bij het toevoegen meteen of de container nog bestaat."""
        await super().async_added_to_hass()
        self._issue.update()

    async def async_will_remove_from_hass(self) -> None:
        """Ruim de melding op als de container niet meer gevolgd wordt."""
        if not self._still_followed():
            self._issue.remove()
        await super().async_will_remove_from_hass()

    def _still_followed(self) -> bool:
        registry_entry = self.registry_entry
        if registry_entry is None or registry_entry.config_subentry_id is None:
            return False
        entry = self.hass.config_entries.async_get_entry(registry_entry.config_entry_id)
        return entry is not None and registry_entry.config_subentry_id in entry.subentries

    def _handle_coordinator_update(self) -> None:
        self._issue.update()
        super()._handle_coordinator_update()

    @property
    def native_value(self) -> date | None:
        """Datum van de laatste lediging."""
        return self.container.last_emptied if self.container else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Nummer, soort en locatie (zodat de container op de kaart kan)."""
        container = self.container
        if container is None:
            return {"containernummer": self.number}
        return {
            "containernummer": container.number,
            "soort": KIND_TITLES[container.kind],
            "latitude": container.latitude,
            "longitude": container.longitude,
        }


class PlanningSensor(ContainerEntity, SensorEntity):
    """Planning van vandaag: geleegd, wordt geleegd, niet bereikbaar of niet ingepland."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = PLANNING_OPTIONS

    @property
    def native_value(self) -> str | None:
        """Planningsstatus."""
        return self.container.planning if self.container else None
