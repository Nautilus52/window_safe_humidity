"""Keeps the humidity as high as comfort asks and the windows allow."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import UnitOfTemperature
from homeassistant.core import CALLBACK_TYPE, Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import TemperatureConverter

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
    DEHUM_RANGE,
    DOMAIN,
    FALLBACK_RH,
    HUM_RANGE,
    MIN_GAP,
    OUTAGE_UNKNOWN_S,
    OUTDOOR_MAX_AGE_S,
    PORTABLE_BAND,
    PORTABLE_BLIND_S,
    PORTABLE_EMPTY_S,
    PORTABLE_ON_W,
    PORTABLE_SETTLE_S,
    PORTABLE_TARGET,
    RAISE_BAND,
    REASSERT_S,
    ROOM_MAX_AGE_S,
    SETTINGS,
    SMOOTH_S,
    SUBENTRY_PORTABLE,
    SUBENTRY_ROOM,
    TICK_S,
    WINDOW_DELAY_S,
)
from .logic import Plan, Room, dehumidify_setpoint, humidify_setpoint, in_window, make_plan, smooth

_LOGGER = logging.getLogger(__name__)
BAD = (None, "", "unknown", "unavailable")


class Portable:
    """A plug-in humidifier in one room, run between two times."""

    def __init__(self, controller: Controller, subentry: ConfigSubentry) -> None:
        self.controller = controller
        self.id = subentry.subentry_id
        self.name = subentry.title
        d = subentry.data
        self.room_id: str = d[CONF_ROOM]
        self.switch: str = d[CONF_SWITCH]
        self.power: str | None = d.get(CONF_POWER)
        self.enable: str | None = d.get(CONF_ENABLE)
        self.start: str = d[CONF_START]
        self.stop: str = d[CONF_STOP]
        self.notify: str | None = d.get(CONF_NOTIFY)
        self.saved: dict[str, Any] = controller.saved.setdefault("portables", {}).setdefault(
            self.id, {"target": PORTABLE_TARGET[3], "empty": False, "active": False}
        )
        self.last_running: float | None = None
        self._blind_since: float | None = None
        self._idle_since: float | None = None

    def is_on(self) -> bool:
        return self.controller.is_state(self.switch, "on")

    def watts(self) -> float | None:
        return self.controller.number(self.power) if self.power else None

    def note_running(self, now: float) -> None:
        if self.is_on() and (self.power is None or (self.watts() or 0) > PORTABLE_ON_W):
            self.last_running = now
            self.saved["empty"] = False                    # refilled and running again

    def affects_room(self, now: float) -> bool:
        return self.last_running is not None and now - self.last_running < PORTABLE_SETTLE_S

    async def _turn(self, on: bool) -> None:
        if self.is_on() != on:
            await self.controller.call(
                "switch", "turn_on" if on else "turn_off", {"entity_id": self.switch}
            )

    async def run(self, now: float, dew_point: float | None, limit: float | None) -> None:
        saved = self.saved
        active = (
            not self.controller.on_hold(now)
            and in_window(dt_util.now().strftime("%H:%M"), self.start, self.stop)
            and (self.enable is None or self.controller.is_state(self.enable, "on"))
        )
        if active != saved["active"]:
            saved["active"] = active
            self._blind_since = self._idle_since = None
            if active:
                saved["empty"] = False                     # fresh try at each start
            else:
                await self._turn(False)
        if not active:
            return                                         # otherwise yours to use by hand
        if self._check_empty(now):
            await self._turn(False)
            await self._tell()
            return
        if dew_point is None:
            if self._blind_since is None:
                self._blind_since = now
            elif now - self._blind_since >= PORTABLE_BLIND_S:
                await self._turn(False)                    # don't humidify blind
            return
        self._blind_since = None
        off_above = saved["target"] if limit is None else min(saved["target"], limit)
        if dew_point > off_above:
            await self._turn(False)
        elif dew_point < off_above - PORTABLE_BAND and not saved["empty"]:
            await self._turn(True)

    def _check_empty(self, now: float) -> bool:
        """On but drawing nothing for two minutes: out of water."""
        watts = self.watts()
        if not self.is_on() or watts is None or watts > PORTABLE_ON_W:
            self._idle_since = None
            return False
        if self._idle_since is None:
            self._idle_since = now
        if now - self._idle_since < PORTABLE_EMPTY_S:
            return False
        self._idle_since = None
        self.saved["empty"] = True
        return True

    async def _tell(self) -> None:
        title, message = f"{self.name} is empty", "It was switched off. Refill it and switch it on."
        persistent_notification.async_create(
            self.controller.hass, message, title=title, notification_id=f"{DOMAIN}_{self.id}"
        )
        if self.notify:
            await self.controller.call(
                "script", "turn_on",
                {"entity_id": self.notify, "variables": {"title": title, "message": message}},
            )


class Controller:
    """Whole-house plan, plus any portable humidifiers."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass, self.entry = hass, entry
        self.cfg: dict[str, Any] = {**entry.data, **entry.options}
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self.saved: dict[str, Any] = {
            "enabled": False, "curtains_open": False, "film": False,
            "settings": {k: v[3] for k, v in SETTINGS.items()},
            "outdoor": None, "outdoor_at": None, "turned_off": False,
        }
        self.rooms: dict[str, ConfigSubentry] = {}
        self.portables: dict[str, Portable] = {}
        self.plan = Plan(status="Starting")
        self.status = "Starting"
        self.humidify: int | None = None
        self.dehumidify: int | None = None
        self._windows: dict[str, bool] = {}
        self._last_write: dict[str, float] = {}
        self._outage_unknown_since: float | None = None
        self._blind_since: float | None = None
        self._lock = asyncio.Lock()
        self._unsubs: list[CALLBACK_TYPE] = []
        self._listeners: list[Callable[[], None]] = []

    # ------------------------------------------------------------------- setup
    async def async_load(self) -> None:
        stored = await self._store.async_load() or {}
        settings = {**self.saved["settings"], **stored.pop("settings", {})}
        self.saved.update(stored, settings=settings)
        for sub in self.entry.subentries.values():
            if sub.subentry_type == SUBENTRY_ROOM:
                self.rooms[sub.subentry_id] = sub
            elif sub.subentry_type == SUBENTRY_PORTABLE:
                self.portables[sub.subentry_id] = Portable(self, sub)

    @callback
    def async_start(self) -> None:
        @callback
        def _started(_hass: HomeAssistant) -> None:
            self._unsubs.append(
                async_track_time_interval(self.hass, self._on_tick, timedelta(seconds=TICK_S))
            )
            watched = [e for e in [self.cfg.get(CONF_OUTAGE)] if e]
            watched += [p.enable for p in self.portables.values() if p.enable]
            if watched:
                self._unsubs.append(async_track_state_change_event(self.hass, watched, self._on_change))
            self._on_tick(None)

        self._unsubs.append(async_at_started(self.hass, _started))

    async def async_stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        await self._store.async_save(self.saved)

    @callback
    def _on_tick(self, _now: datetime | None) -> None:
        self.hass.async_create_task(self.async_update())

    @callback
    def _on_change(self, _event: Event[EventStateChangedData]) -> None:
        self.hass.async_create_task(self.async_update())

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    # ---------------------------------------------------------------- readings
    @staticmethod
    def now() -> float:
        return dt_util.utcnow().timestamp()

    def is_state(self, entity_id: str | None, state: str) -> bool:
        st = self.hass.states.get(entity_id) if entity_id else None
        return st is not None and st.state == state

    def number(self, entity_id: str | None, max_age: float | None = None) -> float | None:
        """Current value; temperatures in °F. None if missing or older than max_age."""
        st = self.hass.states.get(entity_id) if entity_id else None
        if st is None or st.state in BAD:
            return None
        if max_age is not None and self.now() - st.last_reported.timestamp() > max_age:
            return None
        try:
            value = float(st.state)
        except ValueError:
            return None
        if st.attributes.get("unit_of_measurement") == UnitOfTemperature.CELSIUS:
            value = TemperatureConverter.convert(value, UnitOfTemperature.CELSIUS, UnitOfTemperature.FAHRENHEIT)
        return value

    def window_open(self, entity_id: str | None) -> bool:
        """A change counts only after two minutes; the first reading counts at once."""
        if not entity_id:
            return False
        st = self.hass.states.get(entity_id)
        known = self._windows.get(entity_id)
        if st is None or st.state not in ("on", "off"):
            return bool(known)
        is_open = st.state == "on"
        if known is None or self.now() - st.last_changed.timestamp() >= WINDOW_DELAY_S:
            self._windows[entity_id] = known = is_open
        return known

    def on_hold(self, now: float) -> bool:
        """During an outage, and while we can't tell yet after a restart."""
        entity = self.cfg.get(CONF_OUTAGE)
        if not entity:
            return False
        st = self.hass.states.get(entity)
        if st is None or st.state in BAD:
            if self._outage_unknown_since is None:
                self._outage_unknown_since = now
            return now - self._outage_unknown_since < OUTAGE_UNKNOWN_S
        self._outage_unknown_since = None
        return st.state == "on"

    def _outdoor(self, now: float) -> float | None:
        """Smoothed over about 3 hours, but a cold snap counts at once."""
        s = self.saved
        live = self.number(self.cfg[CONF_OUTDOOR], OUTDOOR_MAX_AGE_S)
        last = s["outdoor_at"]
        if live is not None:
            s["outdoor"] = smooth(s["outdoor"], live, now - last if last else 0, SMOOTH_S)
            s["outdoor_at"] = now
            return min(live, s["outdoor"])
        return s["outdoor"] if last and now - last < OUTDOOR_MAX_AGE_S else None

    def _k(self, data: dict[str, Any]) -> float:
        sun = self.hass.states.get("sun.sun")
        opened = self.saved["curtains_open"] and sun is not None and sun.state == "below_horizon"
        plain = data.get(CONF_K_OPEN) if opened else None
        k = plain if plain is not None else data[CONF_K]
        if self.saved["film"]:
            film = data.get(CONF_K_OPEN_FILM if opened else CONF_K_FILM)
            k = film if film is not None else k
        return float(k)

    # ---------------------------------------------------------------- planning
    def _make_plan(self, now: float) -> tuple[Plan, dict[str, float]]:
        busy = {p.room_id for p in self.portables.values() if p.affects_room(now)}
        rooms, dew_points = [], {}
        for room_id, sub in self.rooms.items():
            temp = self.number(sub.data[CONF_TEMP], ROOM_MAX_AGE_S)
            dew_point = self.number(sub.data[CONF_DP], ROOM_MAX_AGE_S)
            if temp is None or dew_point is None:
                continue
            dew_points[room_id] = dew_point
            included = room_id not in busy and not self.window_open(sub.data.get(CONF_WINDOW))
            rooms.append(Room(sub.title, temp, dew_point, self._k(dict(sub.data)), included))
        outdoor = self._outdoor(now)
        temp = self.number(self.cfg[CONF_CONTROL_TEMP], ROOM_MAX_AGE_S)
        dew_point = self.number(self.cfg[CONF_CONTROL_DP], ROOM_MAX_AGE_S)
        if outdoor is None:
            return Plan(status="No outdoor temperature"), dew_points
        if temp is None or dew_point is None:
            return Plan(status="No thermostat readings"), dew_points
        s = self.saved["settings"]
        return (
            make_plan(rooms, temp, dew_point, outdoor, s["humidify_dew_point"],
                      s["dehumidify_dew_point"], s["margin"]),
            dew_points,
        )

    async def async_update(self) -> None:
        async with self._lock:
            now = self.now()
            for portable in self.portables.values():
                portable.note_running(now)
            self.plan, dew_points = self._make_plan(now)
            await self._whole_house(now)
            for p in self.portables.values():
                room = self.rooms.get(p.room_id)
                limit = self.plan.limits.get(room.title) if room else None
                await p.run(now, dew_points.get(p.room_id), limit)
        self._store.async_delay_save(lambda: self.saved, 10)
        for listener in list(self._listeners):
            listener()

    def _attr(self, entity_id: str | None, key: str) -> float | None:
        st = self.hass.states.get(entity_id) if entity_id else None
        value = st.attributes.get(key) if st else None
        return value if isinstance(value, (int, float)) else None

    def _range(self, entity_id: str | None, low: int, high: int) -> tuple[int, int]:
        low = max(low, int(self._attr(entity_id, "min_humidity") or low))
        return low, max(low, min(high, int(self._attr(entity_id, "max_humidity") or high)))

    async def _whole_house(self, now: float) -> None:
        humidifier: str = self.cfg[CONF_HUMIDIFIER]
        dehumidifier: str | None = self.cfg.get(CONF_DEHUMIDIFIER)
        plan = self.plan
        low, high = self._range(humidifier, *HUM_RANGE)
        turn_off: str | None = None

        if plan.dehumidify is not None:
            self.dehumidify = dehumidify_setpoint(
                plan.dehumidify, self.dehumidify, *self._range(dehumidifier, *DEHUM_RANGE)
            )
        if plan.humidify is not None:
            self._blind_since = None
            self.humidify = humidify_setpoint(plan.humidify, self.humidify, low, high, RAISE_BAND)
            if dehumidifier and self.dehumidify is not None:
                self.humidify = max(low, min(self.humidify, self.dehumidify - MIN_GAP))
            self.status = f"Limited by {plan.limited_by}"
            # Too cold for even the lowest setting; back on with a little to spare
            if plan.humidify < low + (1 if self.saved["turned_off"] else 0):
                turn_off = "Off: too cold for the windows"
        else:
            # Readings are missing. Keep the last setting for a while, then play safe.
            if self._blind_since is None:
                self._blind_since = now
            self.status = plan.status
            if now - self._blind_since >= OUTDOOR_MAX_AGE_S or self.humidify is None:
                current = self._attr(humidifier, "humidity")
                self.humidify = int(min(max(FALLBACK_RH, low), current or FALLBACK_RH))
        # With a window open near the thermostat, its reading says nothing about the house
        if self.window_open(self.cfg.get(CONF_CONTROL_WINDOW)):
            turn_off = "Off: window open"

        if not self.saved["enabled"]:
            self.status = "Control is off"
            return
        if self.on_hold(now):
            self.status = "Paused: power outage"
            return
        if turn_off:
            self.status = turn_off
            if self.is_state(humidifier, "on"):
                self.saved["turned_off"] = True
                await self.call("humidifier", "turn_off", {"entity_id": humidifier})
        else:
            if self.saved["turned_off"]:
                self.saved["turned_off"] = False
                if self.is_state(humidifier, "off"):
                    await self.call("humidifier", "turn_on", {"entity_id": humidifier})
            elif self.is_state(humidifier, "off"):
                self.status = "Humidifier was switched off by someone else"
            await self._set(humidifier, self.humidify, now)
        if dehumidifier and plan.dehumidify is not None:
            await self._set(dehumidifier, self.dehumidify, now)

    async def _set(self, entity_id: str, target: int | None, now: float) -> None:
        current = self._attr(entity_id, "humidity")
        if target is None or current is None or current == target:
            return
        # Down goes at once; anything else at most every 5 minutes
        if target > current and now - self._last_write.get(entity_id, 0) < REASSERT_S:
            return
        self._last_write[entity_id] = now
        await self.call("humidifier", "set_humidity", {"entity_id": entity_id, "humidity": target})

    async def call(self, domain: str, service: str, data: dict[str, Any]) -> None:
        try:
            await self.hass.services.async_call(domain, service, data, blocking=True)
        except Exception as err:  # noqa: BLE001 - tried again on the next pass
            _LOGGER.warning("%s.%s %s failed: %s", domain, service, data, err)

    # ----------------------------------------------------------- user controls
    async def set_flag(self, key: str, on: bool) -> None:
        self.saved[key] = on
        await self.async_update()

    async def set_setting(self, key: str, value: float) -> None:
        self.saved["settings"][key] = value
        await self.async_update()
