"""Settings."""

from __future__ import annotations

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.const import UnitOfTemperature

from .const import PORTABLE_TARGET, SETTINGS
from .entity import HumidityEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    c = entry.runtime_data
    async_add_entities(Setting(c, key, spec) for key, spec in SETTINGS.items())
    for p in c.portables.values():
        async_add_entities([PortableTarget(c, "target", PORTABLE_TARGET, p)], config_subentry_id=p.id)


class Setting(HumidityEntity, NumberEntity):
    _attr_mode = NumberMode.BOX
    _attr_native_step = 0.5
    _attr_native_unit_of_measurement = UnitOfTemperature.FAHRENHEIT

    def __init__(self, controller, key: str, spec: tuple, portable=None) -> None:
        name, low, high, _default, is_temperature = spec
        super().__init__(controller, key, name, portable)
        self.key = key
        self._attr_native_min_value, self._attr_native_max_value = low, high
        if is_temperature:                    # the margin is a difference: never converted
            self._attr_device_class = NumberDeviceClass.TEMPERATURE

    @property
    def native_value(self) -> float:
        return self.controller.saved["settings"][self.key]

    async def async_set_native_value(self, value: float) -> None:
        await self.controller.set_setting(self.key, value)


class PortableTarget(Setting):
    @property
    def native_value(self) -> float:
        return self.portable.saved["target"]

    async def async_set_native_value(self, value: float) -> None:
        self.portable.saved["target"] = value
        await self.controller.async_update()
