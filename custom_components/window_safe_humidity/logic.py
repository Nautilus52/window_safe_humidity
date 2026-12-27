"""Dew point and window glass maths (temperatures in °F, no Home Assistant imports)."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any

# Magnus coefficients over water and over ice
B, C = 17.625, 243.04
BI, CI = 22.587, 273.86


def to_c(f: float) -> float:
    return (f - 32) * 5 / 9


def rh_for(dew_point_f: float, temp_f: float) -> float:
    """Relative humidity (%) of air at temp_f with this dew point."""
    td, t = to_c(dew_point_f), to_c(temp_f)
    return 100 * math.exp(B * td / (C + td) - B * t / (C + t))


def glass_temp(indoor_f: float, outdoor_f: float, k: float) -> float:
    return indoor_f - k * (indoor_f - outdoor_f)


def dew_point_limit(glass_f: float, margin_f: float) -> float:
    """Highest dew point that leaves the glass clear, by frost point below freezing."""
    ts = to_c(glass_f - margin_f)
    if ts < 0:
        g = BI * ts / (CI + ts)
        ts = C * g / (B - g)
    return ts * 9 / 5 + 32


@dataclass
class Room:
    name: str
    temp: float
    dew_point: float
    k: float
    included: bool = True


@dataclass
class Plan:
    status: str = "OK"
    humidify: float | None = None            # % RH at the control thermostat, not rounded
    dehumidify: float | None = None
    limited_by: str | None = None
    average: float | None = None
    headroom: float | None = None
    headroom_room: str | None = None
    rooms: list[dict[str, Any]] = field(default_factory=list)
    limits: dict[str, float] = field(default_factory=dict)


def make_plan(
    rooms: list[Room], control_temp: float, control_dp: float, outdoor: float,
    humidify_dp: float, dehumidify_dp: float, margin: float,
) -> Plan:
    """Highest humidity that suits the average room and fogs no window."""
    plan = Plan()
    lowest, lowest_room = math.inf, None
    dew_points = []
    for r in rooms:
        glass = glass_temp(r.temp, outdoor, r.k)
        limit = dew_point_limit(glass, margin)
        room_headroom = limit - r.dew_point
        plan.limits[r.name] = limit
        plan.rooms.append(
            {
                "room": r.name, "included": r.included, "k": r.k,
                "dew_point": round(r.dew_point, 1), "glass_temp": round(glass, 1),
                "dew_point_limit": round(limit, 1), "headroom": round(room_headroom, 1),
            }
        )
        if not r.included:
            continue
        dew_points.append(r.dew_point)
        allowed = limit - (r.dew_point - control_dp)
        if allowed < lowest:
            lowest, lowest_room = allowed, r.name
        if plan.headroom is None or room_headroom < plan.headroom:
            plan.headroom, plan.headroom_room = room_headroom, r.name
    if not dew_points:
        plan.status = "No room readings"
        return plan
    plan.average = sum(dew_points) / len(dew_points)
    offset = plan.average - control_dp
    comfort = humidify_dp - offset
    plan.humidify = rh_for(min(comfort, lowest), control_temp)
    plan.dehumidify = rh_for(dehumidify_dp - offset, control_temp)
    plan.limited_by = "comfort target" if comfort <= lowest else f"{lowest_room} window"
    return plan


def humidify_setpoint(raw: float, current: float | None, low: int, high: int, band: float) -> int:
    """Round down (never past the window limit); go up only with some room to spare."""
    target = math.floor(raw)
    if current is not None and target > current and raw < current + band:
        target = int(current)
    return max(low, min(high, target))


def dehumidify_setpoint(raw: float, current: float | None, low: int, high: int) -> int:
    if current is not None and abs(raw - current) < 0.75 and low <= current <= high:
        return int(current)
    return max(low, min(high, round(raw)))


def smooth(previous: float | None, live: float, elapsed: float, window: float) -> float:
    """Moving average that allows for the actual time between updates."""
    if previous is None:
        return live
    return previous + (1 - math.exp(-elapsed / window)) * (live - previous)


def in_window(now: str, start: str, stop: str) -> bool:
    """HH:MM(:SS) times; start later than stop means overnight."""
    now, start, stop = now[:5], start[:5], stop[:5]
    if start == stop:
        return True
    return start <= now < stop if start < stop else now >= start or now < stop
