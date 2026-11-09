"""Binaire sensoren: container buiten gebruik."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DATA_CONTAINER_COORDINATOR, DOMAIN
from .container_entity import ContainerEntity, followed_containers
from .coordinator import SpaarnelandenConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SpaarnelandenConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Per gevolgde container een 'buiten gebruik'-sensor."""
    coordinator = hass.data.get(DOMAIN, {}).get(DATA_CONTAINER_COORDINATOR)
    if coordinator is None:
        return
    bag_id = entry.runtime_data.bag_id
    for subentry_id, number, kind in followed_containers(entry, coordinator):
        async_add_entities(
            [OutOfUseSensor(coordinator, bag_id, number, kind, "out_of_use")],
            config_subentry_id=subentry_id,
        )


class OutOfUseSensor(ContainerEntity, BinarySensorEntity):
    """Container tijdelijk buiten gebruik."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    @property
    def is_on(self) -> bool | None:
        """Aan als de container buiten gebruik is."""
        return self.container.out_of_use if self.container else None
