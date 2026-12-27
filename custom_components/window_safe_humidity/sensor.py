"""The plan, as sensors. They work with control switched off, so you can check them first."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import PERCENTAGE, UnitOfTemperature

from .controller import Controller
from .entity import HumidityEntity

F = UnitOfTemperature.FAHRENHEIT


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    c = entry.runtime_data
    async_add_entities(
        [
            Value(c, "status", "Status", None, lambda c: c.status),
            Value(c, "humidify", "Humidifier setpoint", PERCENTAGE,
                  lambda c: c.humidify if c.plan.humidify is not None else None,
                  lambda c: {"limited_by": c.plan.limited_by, "average_dew_point": _r(c.plan.average),
                             "rooms": c.plan.rooms}),
            Value(c, "dehumidify", "Dehumidifier setpoint", PERCENTAGE,
                  lambda c: c.dehumidify if c.plan.dehumidify is not None else None),
            Value(c, "headroom", "Window condensation headroom", F, lambda c: _r(c.plan.headroom),
                  lambda c: {"room": c.plan.headroom_room}),
            Value(c, "outdoor", "Outdoor temperature smoothed", F, lambda c: _r(c.saved["outdoor"]),
                  device_class=SensorDeviceClass.TEMPERATURE),
        ]
    )


def _r(value: float | None) -> float | None:
    return None if value is None else round(value, 1)


class Value(HumidityEntity, SensorEntity):
    def __init__(
        self, controller: Controller, key: str, name: str, unit: str | None,
        value: Callable[[Controller], Any], attributes: Callable[[Controller], dict] | None = None,
        device_class: SensorDeviceClass | None = None,
    ) -> None:
        super().__init__(controller, key, name)
        self._value, self._attributes = value, attributes
        self._attr_device_class = device_class
        if unit:
            self._attr_native_unit_of_measurement = unit
            self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> Any:
        return self._value(self.controller)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        return self._attributes(self.controller) if self._attributes else None
