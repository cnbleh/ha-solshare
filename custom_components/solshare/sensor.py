"""Sensor platform for Allume SolShare.

These sensors are for dashboards and automations. The Energy dashboard uses
the external statistics written in __init__.py instead (solshare:<property>_*).
"""

from __future__ import annotations

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfEnergy, UnitOfMass
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, METRICS

_UNITS = {"kWh": UnitOfEnergy.KILO_WATT_HOUR, "kg": UnitOfMass.KILOGRAMS}

# Metrics that keep their pre-v2 "last hour" unique ids (and history).
_LAST_HOUR_KEYS = ["solar_delivered", "solar_consumed", "solar_exported", "energy_demand", "grid_import"]
_THIS_HOUR_KEYS = ["solar_delivered", "energy_demand"]


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    entities: list[SensorEntity] = []
    for key in METRICS:
        entities.append(SolShareValueSensor(coordinator, entry, key, "today"))
    for key in _LAST_HOUR_KEYS:
        entities.append(SolShareValueSensor(coordinator, entry, key, "last_hour"))
    for key in _THIS_HOUR_KEYS:
        entities.append(SolShareValueSensor(coordinator, entry, key, "this_hour"))
    entities.append(SolSharePercentSensor(coordinator, entry, "self_sufficiency_today",
                                          "Self-sufficiency today", "solar_consumed", "energy_demand",
                                          "mdi:home-lightning-bolt-outline"))
    entities.append(SolSharePercentSensor(coordinator, entry, "solar_self_consumption_today",
                                          "Solar self-consumption today", "solar_consumed", "solar_delivered",
                                          "mdi:solar-power-variant"))
    async_add_entities(entities)


class _Base(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.unique_id)},
            "name": "Allume SolShare",
            "manufacturer": "Allume Energy",
            "model": "SolShare",
            "configuration_url": "https://solcentre.allumeenergy.com",
        }


class SolShareValueSensor(_Base):
    """Today / last completed hour / current hour-so-far value for one metric."""

    _LABEL = {"today": "today", "last_hour": "(Last Hour)", "this_hour": "(This Hour)"}

    def __init__(self, coordinator, entry: ConfigEntry, key: str, period: str) -> None:
        super().__init__(coordinator, entry)
        _, name, unit, unit_class = METRICS[key]
        self._key = key
        self._period = period
        self._attr_unique_id = f"{entry.unique_id}_{key}_{period}"
        self._attr_name = f"{name} {self._LABEL[period]}"
        self._attr_native_unit_of_measurement = _UNITS[unit]
        self._attr_suggested_display_precision = 2
        if period == "last_hour":
            # Same unique ids / state class as v1 so existing history is kept.
            self._attr_state_class = SensorStateClass.MEASUREMENT
        elif unit_class == "energy":
            self._attr_device_class = SensorDeviceClass.ENERGY
        self._attr_icon = "mdi:transmission-tower-import" if key == "grid_import" else (
            "mdi:molecule-co2" if key == "emissions_avoided" else
            "mdi:home-lightning-bolt" if key == "energy_demand" else "mdi:solar-power")

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        return (data.get(self._period) or {}).get(self._key)

    @property
    def extra_state_attributes(self):
        if self._period == "last_hour" and self.coordinator.data:
            start = self.coordinator.data.get("last_hour_start")
            return {"hour_start": start.isoformat() if start else None}
        return None


class SolSharePercentSensor(_Base):
    """A ratio of two 'today' values, as a percentage."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_suggested_display_precision = 0

    def __init__(self, coordinator, entry, suffix, name, numerator, denominator, icon) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.unique_id}_{suffix}"
        self._attr_name = name
        self._attr_icon = icon
        self._num, self._den = numerator, denominator

    @property
    def native_value(self):
        today = (self.coordinator.data or {}).get("today") or {}
        den = today.get(self._den)
        if not den:
            return None
        return round(100 * (today.get(self._num) or 0) / den, 1)
