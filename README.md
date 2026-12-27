# Window Safe Humidity

A Home Assistant integration that keeps a house as humid as you like **without fogging the windows**.

For every room it estimates how cold the inside of the glass gets, works out the highest dew point that glass can take, and sets the whole-house humidifier to the lower of that and your comfort target. It can also run a plug-in humidifier in one room at night.

## Install

1. HACS → ⋮ → **Custom repositories** → add this repository as an **Integration**, download it and restart. Needs Home Assistant 2025.7 or newer.
2. **Settings → Devices & services → Add integration → Window Safe Humidity**. Pick the humidifier, thermostat, dew point and outdoor sensors.
3. On the integration's page, **Add room** for each room, and **Add portable humidifier** if you have one.
4. **Humidity control starts off.** Compare the *Humidifier setpoint* sensor with what you expect, then switch it on.

If automations already control the same humidifier, turn them off first.

## Setup

**Shared settings:** the humidifier, the temperature and dew point at the thermostat that controls it, and the outdoor temperature. The dehumidifier, windows near the thermostat and outage sensor are optional.

| Room setting | Meaning |
|---|---|
| Temperature, dew point | The room's sensors |
| Window sensor | Optional. The room is left out while it is open |
| k | How cold the glass gets, from 0 (room temperature) to 1 (outdoor temperature). Separate values for open curtains and window film are optional |

No dew point sensor? Make one from temperature and humidity with a template sensor or an integration such as Thermal Comfort.

## Entities

| Entity | What it does |
|---|---|
| Humidity control (switch) | Lets the integration change the humidifier. Starts off |
| Curtains open at night, Window film installed (switches) | Pick which k values are used |
| Humidify target, Dehumidify target (numbers) | Comfort targets, as dew points |
| Window condensation margin (number) | Safety margin below each window's limit (default 3 °F) |
| Humidifier setpoint, Dehumidifier setpoint (sensors) | The current plan. Attribute `rooms` shows every room's glass temperature, limit and headroom |
| Window condensation headroom (sensor) | Room to spare at the worst window. Below 0 means fogging is likely |
| Outdoor temperature smoothed (sensor) | The 3-hour average |
| Status (sensor) | What it is doing and why |
| Target dew point (number), Tank empty (switch) | One of each per portable humidifier |

## How it works

- **Glass temperature** = room − k × (room − outdoor). k is about 0.2 for triple pane, 0.45 for old double pane and 0.6 behind drawn curtains. If a window fogs while its headroom is above 0, raise its k by 0.05.
- **Outdoor temperature** is smoothed over about 3 hours, but a cold snap counts at once.
- **The setpoint** is rounded down so it never passes a window's limit. It drops immediately and rises only when there is some room to spare.
- **Too cold** for even the lowest setting, or **a window open near the thermostat**: the humidifier is switched off, and back on afterwards. It is only ever switched on again if this integration switched it off.
- **Other rooms with an open window**, or with a portable humidifier running, are left out.
- **Lost readings:** the last setting is kept for 3 hours, then lowered to 20%. Sensors silent for 6 hours are ignored.
- **Outage sensor** (optional): while it is on, nothing is changed and portable humidifiers are off. [Solar Battery Manager](https://github.com/Nautilus52/solar-battery-storm-prep) provides one.
- **Portable humidifiers** run between two times, turn off if their dew point sensor goes quiet for 15 minutes, and tell you when the tank is empty.

## Troubleshooting

- **The humidifier stays off.** If someone else switched it off, it is left off. Switch it back on by hand.
- **A window fogs.** Raise that room's k by 0.05, or raise the margin.
- **Humidity is lower than the target.** The setpoint sensor's `limited_by` attribute names the window holding it back.

## Tests

```bash
pip install pytest-homeassistant-custom-component
python -m pytest
```
