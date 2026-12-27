"""End-to-end tests in a test Home Assistant instance."""

from datetime import timedelta

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from homeassistant.config_entries import SOURCE_USER, ConfigSubentryData
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM

from custom_components.window_safe_humidity.const import DOMAIN
from custom_components.window_safe_humidity.logic import (
    dew_point_limit, humidify_setpoint, in_window, make_plan, rh_for, Room, smooth,
)

HUM, DEH, OUT, OUTAGE = "humidifier.h", "humidifier.d", "sensor.outdoor", "binary_sensor.outage"
WIN1, WIN2, PLUG, WATTS, ALLOW = "binary_sensor.w1", "binary_sensor.w2", "switch.plug", "sensor.watts", "input_boolean.on"
P = "window_safe_humidity"
ENABLE, STATUS, SET = f"switch.{P}_humidity_control", f"sensor.{P}_status", f"sensor.{P}_humidifier_setpoint"
SHARED = {"humidifier_entity": HUM, "dehumidifier_entity": DEH, "control_temperature": "sensor.t1",
          "control_dew_point": "sensor.d1", "control_window": WIN1, "outdoor_temperature": OUT, "outage_entity": OUTAGE}
R1 = {"name": "One", "temperature": "sensor.t1", "dew_point": "sensor.d1", "window": WIN1, "k_drawn": 0.6, "k_open": 0.45}
R2 = {"name": "Two", "temperature": "sensor.t2", "dew_point": "sensor.d2", "window": WIN2, "k_drawn": 0.2}


class Env:
    def __init__(self, hass, freezer):
        self.hass, self.freezer, self.log = hass, freezer, []

    async def set(self, e, v, **a):
        old = self.hass.states.get(e)
        self.hass.states.async_set(e, str(v), {**(old.attributes if old else {}), **a})
        await self.hass.async_block_till_done()

    async def wait(self, minutes, quiet=()):
        for _ in range(minutes):
            self.freezer.tick(timedelta(minutes=1))
            for e in ("sensor.t1", "sensor.d1", "sensor.t2", "sensor.d2", OUT):
                if e not in quiet:                            # sensors keep reporting
                    st = self.hass.states.get(e)
                    self.hass.states.async_set(e, st.state, st.attributes)
            async_fire_time_changed(self.hass)
            await self.hass.async_block_till_done()

    async def call(self, domain, service, e, **d):
        await self.hass.services.async_call(domain, service, {"entity_id": e, **d}, blocking=True)
        await self.hass.async_block_till_done()

    def v(self, e):
        return self.hass.states.get(e).state

    def rh(self, e=HUM):
        return self.hass.states.get(e).attributes["humidity"]

    def install(self):
        switches = self.hass.data["entity_components"]["switch"]

        async def handle(call):
            e = call.data["entity_id"]
            e = e if isinstance(e, str) else e[0]
            if call.domain == "switch" and (ent := switches.get_entity(e)):
                await getattr(ent, f"async_{call.service}")()
                return
            self.log.append((call.service, e))
            st = self.hass.states.get(e)
            if call.service == "set_humidity":
                self.hass.states.async_set(e, st.state, {**st.attributes, "humidity": call.data["humidity"]})
            else:
                self.hass.states.async_set(e, call.service[5:], st.attributes)
        for d, s in (("humidifier", "turn_on"), ("humidifier", "turn_off"), ("humidifier", "set_humidity"), ("switch", "turn_on"), ("switch", "turn_off")):
            self.hass.services.async_register(d, s, handle)


async def start(hass, freezer, *, portable=False, outdoor=30, when="2026-12-07 17:00:00+00:00"):
    hass.config.units = US_CUSTOMARY_SYSTEM
    await hass.config.async_set_time_zone("America/New_York")
    freezer.move_to(when)
    e = Env(hass, freezer)
    for s, v in (("sensor.t1", 70), ("sensor.d1", 38), ("sensor.t2", 70), ("sensor.d2", 40), (OUT, outdoor)):
        await e.set(s, v, unit_of_measurement="°F")
    await e.set(HUM, "on", humidity=30, min_humidity=15, max_humidity=50)
    await e.set(DEH, "off", humidity=60)
    for s in (WIN1, WIN2, OUTAGE, PLUG):
        await e.set(s, "off")
    await e.set(WATTS, 0)
    await e.set(ALLOW, "on")
    await e.set("sun.sun", "above_horizon")
    subs = [ConfigSubentryData(subentry_type="room", title=r["name"], unique_id=None, data=r, subentry_id=r["name"]) for r in (R1, R2)]
    if portable:
        subs.append(ConfigSubentryData(subentry_type="portable", title="Plug in", unique_id=None, subentry_id="p", data={
            "name": "Plug in", "room": "Two", "switch_entity": PLUG, "power_sensor": WATTS, "enable_entity": ALLOW,
            "start_time": "18:45:00", "stop_time": "07:00:00"}))
    e.entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, options=SHARED, subentries_data=subs)
    e.entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(e.entry.entry_id)
    await hass.async_block_till_done()
    e.install()
    return e


async def on(e):
    await e.call("switch", "turn_on", ENABLE)


async def test_starts_off_but_shows_the_plan(hass, freezer):
    e = await start(hass, freezer)
    await e.wait(10)
    assert e.log == [] and e.v(STATUS) == "Control is off" and int(e.v(SET)) >= 15
    await on(e)
    await e.wait(6)
    assert e.rh() == int(e.v(SET)) and e.rh(DEH) >= e.rh() + 10


async def test_cold_snap_lowers_at_once_then_switches_off(hass, freezer):
    e = await start(hass, freezer, outdoor=40)
    await on(e)
    await e.wait(6)
    before = e.rh()
    await e.set(OUT, 25)
    await e.wait(1)
    assert e.rh() < before and e.v(HUM) == "on"
    await e.set(OUT, -10)
    await e.wait(1)
    assert e.v(HUM) == "off" and "too cold" in e.v(STATUS)
    await e.set(OUT, 45)
    await e.wait(600)
    assert e.v(HUM) == "on"


async def test_window_near_thermostat_switches_off_without_a_fight(hass, freezer):
    e = await start(hass, freezer)
    await on(e)
    await e.wait(6)
    await e.set(WIN1, "on")
    await e.wait(1)
    assert e.v(HUM) == "on"
    await e.wait(40)
    assert e.v(HUM) == "off" and [x for x in e.log if x[0].startswith("turn")] == [("turn_off", HUM)]
    await e.set(WIN1, "off")
    await e.wait(4)
    assert e.v(HUM) == "on"


async def test_restart_does_not_touch_the_humidifier(hass, freezer):
    e = await start(hass, freezer)
    await on(e)
    await e.wait(10)
    e.log.clear()
    assert await hass.config_entries.async_reload(e.entry.entry_id)
    for w in (WIN1, WIN2):
        await e.set(w, "unavailable")
        await e.set(w, "off")
    await e.wait(5)
    assert e.log == []


async def test_other_window_only_leaves_that_room_out(hass, freezer):
    e = await start(hass, freezer)
    await on(e)
    await e.set(WIN2, "on")
    await e.wait(4)
    rooms = {r["room"]: r["included"] for r in hass.states.get(SET).attributes["rooms"]}
    assert rooms == {"One": True, "Two": False} and e.v(HUM) == "on"


async def test_switched_off_by_hand_stays_off(hass, freezer):
    e = await start(hass, freezer)
    await on(e)
    await e.set(HUM, "off")
    await e.wait(90)
    assert e.v(HUM) == "off" and ("turn_on", HUM) not in e.log


async def test_outage_changes_nothing(hass, freezer):
    e = await start(hass, freezer)
    await on(e)
    await e.wait(6)
    normal = e.rh()
    await e.set(OUTAGE, "on")
    await e.set(HUM, "on", humidity=15)
    e.log.clear()
    await e.wait(60)
    assert e.log == [] and "outage" in e.v(STATUS)
    await e.set(OUTAGE, "off")
    await e.wait(6)
    assert e.rh() == normal


async def test_lost_outdoor_sensor_plays_safe(hass, freezer):
    e = await start(hass, freezer, outdoor=50)
    await on(e)
    await e.wait(6)
    before = e.rh()
    assert before > 20
    await e.wait(170, quiet=(OUT,))
    assert e.rh() == before
    await e.wait(400, quiet=(OUT,))
    assert e.rh() == 20 and e.v(STATUS) == "No outdoor temperature"


async def test_portable_cycle(hass, freezer):
    e = await start(hass, freezer, portable=True, when="2026-12-07 23:30:00+00:00")   # 18:30
    await e.wait(5)
    assert e.v(PLUG) == "off"
    await e.wait(12)
    assert e.v(PLUG) == "on"
    await e.set(WATTS, 30)
    await e.wait(2)
    rooms = {r["room"]: r["included"] for r in hass.states.get(SET).attributes["rooms"]}
    assert rooms["Two"] is False                             # its own humidifier skews the average
    await e.set("sensor.d2", 58)
    await e.wait(1)
    assert e.v(PLUG) == "off"
    await e.set("sensor.d2", 40)
    await e.wait(1)
    assert e.v(PLUG) == "on"
    await e.set("sensor.d2", "unavailable")
    await e.wait(20)
    assert e.v(PLUG) == "off"
    await e.set("sensor.d2", 40)
    await e.wait(1)
    assert e.v(PLUG) == "on"
    await e.set(ALLOW, "off")
    assert e.v(PLUG) == "off"
    await e.set(PLUG, "on")
    await e.wait(30)
    assert e.v(PLUG) == "on"                                 # yours to use by hand


async def test_portable_empty_tank_and_outage(hass, freezer):
    e = await start(hass, freezer, portable=True, when="2026-12-08 00:30:00+00:00")
    await e.wait(6)
    assert e.v(PLUG) == "off" and e.v("switch.plug_in_tank_empty") == "on"
    await e.wait(30)
    assert e.v(PLUG) == "off"
    await e.call("switch", "turn_off", "switch.plug_in_tank_empty")
    assert e.v(PLUG) == "on"
    await e.set(WATTS, 30)
    await e.set(OUTAGE, "on")
    assert e.v(PLUG) == "off"


async def test_reload_keeps_settings(hass, freezer):
    e = await start(hass, freezer)
    await on(e)
    hass.data["entity_components"]["number"]
    await e.call("number", "set_value", f"number.{P}_humidify_target_dew_point", value=44)
    assert await hass.config_entries.async_reload(e.entry.entry_id)
    await hass.async_block_till_done()
    assert e.v(ENABLE) == "on" and float(e.v(f"number.{P}_humidify_target_dew_point")) == 44


async def test_flows(hass, freezer):
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], SHARED)
    assert r["type"] is FlowResultType.CREATE_ENTRY
    entry, flow = r["result"], hass.config_entries.subentries
    r = await flow.async_init((entry.entry_id, "portable"), context={"source": SOURCE_USER})
    assert r["type"] is FlowResultType.ABORT
    r = await flow.async_init((entry.entry_id, "room"), context={"source": SOURCE_USER})
    r = await flow.async_configure(r["flow_id"], R1)
    assert r["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    room = next(iter(entry.subentries))
    r = await flow.async_init((entry.entry_id, "portable"), context={"source": SOURCE_USER})
    r = await flow.async_configure(r["flow_id"], {"name": "P", "room": room, "switch_entity": PLUG, "start_time": "18:00:00", "stop_time": "07:00:00"})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert len(entry.runtime_data.portables) == 1


def test_maths():
    assert rh_for(50, 70) == pytest.approx(49, abs=0.7)
    assert dew_point_limit(50, 3) == pytest.approx(47)
    assert dew_point_limit(17, 3) < 14                       # frost forms before dew would
    assert humidify_setpoint(35.9, 35, 15, 50, 1.3) == 35 and humidify_setpoint(36.4, 35, 15, 50, 1.3) == 36
    assert humidify_setpoint(34.9, 35, 15, 50, 1.3) == 34
    assert in_window("23:00", "18:45", "07:00") and not in_window("12:00", "18:45", "07:00")
    assert smooth(None, 30, 0, 100) == 30 and smooth(0, 10, 1e9, 100) == pytest.approx(10)
    assert make_plan([Room("a", 70, 40, 0.5, False)], 70, 40, 30, 50, 55, 3).humidify is None
