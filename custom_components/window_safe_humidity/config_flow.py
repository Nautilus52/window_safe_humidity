"""Setup dialogs: shared options, and one zone per thermostat."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_CONTROL_DP,
    CONF_CONTROL_TEMP,
    CONF_CONTROL_WINDOW,
    CONF_DEHUMIDIFIER,
    CONF_DP,
    CONF_ENABLE,
    CONF_HUMIDIFIER,
    CONF_K,
    CONF_K_FILM,
    CONF_K_OPEN,
    CONF_K_OPEN_FILM,
    CONF_NAME,
    CONF_NOTIFY,
    CONF_OUTAGE,
    CONF_OUTDOOR,
    CONF_POWER,
    CONF_ROOM,
    CONF_START,
    CONF_STOP,
    CONF_SWITCH,
    CONF_TEMP,
    CONF_WINDOW,
    DOMAIN,
    NAME,
    SUBENTRY_PORTABLE,
    SUBENTRY_ROOM,
)


def _entity(*domains: str, multiple: bool = False, device_class: str | None = None):
    config: dict[str, Any] = {"domain": list(domains), "multiple": multiple}
    if device_class:
        config["device_class"] = device_class
    return selector.EntitySelector(selector.EntitySelectorConfig(**config))


def _number(low: float, high: float, step: float, unit: str):
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=low, max=high, step=step, unit_of_measurement=unit, mode=selector.NumberSelectorMode.BOX
        )
    )


_K = _number(0, 1, 0.05, "")
SHARED = vol.Schema(
    {
        vol.Required(CONF_HUMIDIFIER): _entity("humidifier"),
        vol.Optional(CONF_DEHUMIDIFIER): _entity("humidifier"),
        vol.Required(CONF_CONTROL_TEMP): _entity("sensor", device_class="temperature"),
        vol.Required(CONF_CONTROL_DP): _entity("sensor"),
        vol.Optional(CONF_CONTROL_WINDOW): _entity("binary_sensor"),
        vol.Required(CONF_OUTDOOR): _entity("sensor", device_class="temperature"),
        vol.Optional(CONF_OUTAGE): _entity("binary_sensor", "input_boolean"),
    }
)
ROOM = vol.Schema(
    {
        vol.Required(CONF_NAME): selector.TextSelector(),
        vol.Required(CONF_TEMP): _entity("sensor", device_class="temperature"),
        vol.Required(CONF_DP): _entity("sensor"),
        vol.Optional(CONF_WINDOW): _entity("binary_sensor"),
        vol.Required(CONF_K, default=0.45): _K,
        vol.Optional(CONF_K_OPEN): _K,
        vol.Optional(CONF_K_FILM): _K,
        vol.Optional(CONF_K_OPEN_FILM): _K,
    }
)


def _portable(rooms: dict[str, str]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_NAME): selector.TextSelector(),
            vol.Required(CONF_ROOM): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[selector.SelectOptionDict(value=k, label=v) for k, v in rooms.items()]
                )
            ),
            vol.Required(CONF_SWITCH): _entity("switch"),
            vol.Optional(CONF_POWER): _entity("sensor", device_class="power"),
            vol.Optional(CONF_ENABLE): _entity("input_boolean", "binary_sensor"),
            vol.Required(CONF_START, default="18:45:00"): selector.TimeSelector(),
            vol.Required(CONF_STOP, default="07:00:00"): selector.TimeSelector(),
            vol.Optional(CONF_NOTIFY): _entity("script"),
        }
    )


class HumidityConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if user_input is not None:
            return self.async_create_entry(title=NAME, data={}, options=user_input)
        return self.async_show_form(step_id="user", data_schema=SHARED)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return HumidityOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY_ROOM: RoomFlow, SUBENTRY_PORTABLE: PortableFlow}


class HumidityOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(SHARED, self.config_entry.options),
        )


class RoomFlow(ConfigSubentryFlow):
    """Add or change a room."""

    def _schema(self) -> vol.Schema:
        return ROOM

    def _errors(self, user_input: dict[str, Any], own_id: str | None = None) -> dict[str, str]:
        for other in self._get_entry().subentries.values():
            if other.subentry_id != own_id and other.title == user_input[CONF_NAME]:
                return {CONF_NAME: "name_used"}
        return {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = self._errors(user_input)
            if not errors:
                return self.async_create_entry(title=user_input[CONF_NAME], data=user_input)
        return self.async_show_form(
            step_id="user", errors=errors,
            data_schema=self.add_suggested_values_to_schema(self._schema(), user_input),
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        subentry = self._get_reconfigure_subentry()
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = self._errors(user_input, subentry.subentry_id)
            if not errors:
                return self.async_update_and_abort(
                    self._get_entry(), subentry, title=user_input[CONF_NAME], data=user_input
                )
        return self.async_show_form(
            step_id="reconfigure", errors=errors,
            data_schema=self.add_suggested_values_to_schema(self._schema(), user_input or subentry.data),
        )


class PortableFlow(RoomFlow):
    """Add or change a plug-in humidifier."""

    def _rooms(self) -> dict[str, str]:
        return {
            s.subentry_id: s.title
            for s in self._get_entry().subentries.values()
            if s.subentry_type == SUBENTRY_ROOM
        }

    def _schema(self) -> vol.Schema:
        return _portable(self._rooms())

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        if not self._rooms():
            return self.async_abort(reason="no_rooms")
        return await super().async_step_user(user_input)
