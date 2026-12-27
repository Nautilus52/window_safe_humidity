"""Window Safe Humidity: as humid as comfort asks and the windows allow."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .controller import Controller

PLATFORMS = [Platform.NUMBER, Platform.SENSOR, Platform.SWITCH]

type HumidityConfigEntry = ConfigEntry[Controller]


async def async_setup_entry(hass: HomeAssistant, entry: HumidityConfigEntry) -> bool:
    controller = Controller(hass, entry)
    await controller.async_load()
    entry.runtime_data = controller
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    controller.async_start()
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HumidityConfigEntry) -> bool:
    await entry.runtime_data.async_stop()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_reload(hass: HomeAssistant, entry: HumidityConfigEntry) -> None:
    """Options, a room or a portable humidifier were changed."""
    await hass.config_entries.async_reload(entry.entry_id)
