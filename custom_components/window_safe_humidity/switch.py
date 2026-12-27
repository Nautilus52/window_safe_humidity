"""Switches."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity

from .entity import HumidityEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    c = entry.runtime_data
    async_add_entities(
        [
            Flag(c, "enabled", "Humidity control", "mdi:water-percent"),
            Flag(c, "curtains_open", "Curtains open at night", "mdi:curtains"),
            Flag(c, "film", "Window film installed", "mdi:window-closed-variant"),
        ]
    )
    for p in c.portables.values():
        async_add_entities([TankEmpty(c, "empty", "Tank empty", p)], config_subentry_id=p.id)


class Flag(HumidityEntity, SwitchEntity):
    def __init__(self, controller, key: str, name: str, icon: str) -> None:
        super().__init__(controller, key, name)
        self.key, self._attr_icon = key, icon

    @property
    def is_on(self) -> bool:
        return self.controller.saved[self.key]

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.controller.set_flag(self.key, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.controller.set_flag(self.key, False)


class TankEmpty(HumidityEntity, SwitchEntity):
    """Set when it runs dry. Turn off after refilling."""

    _attr_icon = "mdi:water-off"

    @property
    def is_on(self) -> bool:
        return self.portable.saved["empty"]

    async def _set(self, on: bool) -> None:
        self.portable.saved["empty"] = on
        await self.controller.async_update()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)
