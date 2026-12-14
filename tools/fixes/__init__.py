"""Scripted text-level fixes for the Gladius, applied in order by `tools/build.py`."""

from __future__ import annotations

from tools.fixes import door_sensors, gun_power, mod_requirement, pipe_valves

ALL_FIXES = (
    ("mod_requirement", mod_requirement.fix),
    ("gun_power", gun_power.fix),
    ("door_sensors", door_sensors.fix),
    ("pipe_valves", pipe_valves.fix),
)

__all__ = [
    "ALL_FIXES",
    "door_sensors",
    "gun_power",
    "mod_requirement",
    "pipe_valves",
]
