# Window Safe Humidity

A Home Assistant integration that keeps a house as humid as you like **without fogging the windows**.

For every room it estimates how cold the inside of the glass gets, works out the highest dew point that glass can take, and sets the whole-house humidifier to the lower of that and your comfort target. It can also run a plug-in humidifier in one room at night.

## Install

1. HACS → ⋮ → **Custom repositories** → add this repository as an **Integration**, download it and restart. Needs Home Assistant 2025.7 or newer.
2. **Settings → Devices & services → Add integration → Window Safe Humidity**. Pick the humidifier, thermostat, dew point and outdoor sensors.
3. On the integration's page, **Add room** for each room, and **Add portable humidifier** if you have one.
4. **Humidity control starts off.** Compare the *Humidifier setpoint* sensor with what you expect, then switch it on.

If automations already control the same humidifier, turn them off first.

## How it works

- **Glass temperature** = room − k × (room − outdoor). k is about 0.2 for triple pane, 0.45 for old double pane and 0.6 behind drawn curtains. If a window fogs while its headroom is above 0, raise its k by 0.05.
- **Outdoor temperature** is smoothed over about 3 hours, but a cold snap counts at once.
- **The setpoint** is rounded down so it never passes a window's limit. It drops immediately and rises only when there is some room to spare.
- **Too cold** for even the lowest setting, or **a window open near the thermostat**: the humidifier is switched off, and back on afterwards. It is only ever switched on again if this integration switched it off.
- **Other rooms with an open window**, or with a portable humidifier running, are left out.
- **Lost readings:** the last setting is kept for 3 hours, then lowered to 20%. Sensors silent for 6 hours are ignored.
- **Outage sensor** (optional): while it is on, nothing is changed and portable humidifiers are off. [Solar Battery Manager](https://github.com/Nautilus52/solar-battery-storm-prep) provides one.
- **Portable humidifiers** run between two times, turn off if their dew point sensor goes quiet for 15 minutes, and tell you when the tank is empty.

## Tests

```bash
pip install pytest-homeassistant-custom-component
python -m pytest
```
