"""Scripted text-level fixes for the Gladius, applied in order by `tools/build.py`."""

from __future__ import annotations

from tools.fixes import (
    circuit_boxes,
    door_sensors,
    gun_power,
    mod_requirement,
    pipe_valves,
    wire_channels,
)

ALL_FIXES = (
    ("mod_requirement", mod_requirement.fix),
    ("gun_power", gun_power.fix),
    ("door_sensors", door_sensors.fix),
    ("pipe_valves", pipe_valves.fix),
    ("circuit_boxes", circuit_boxes.fix),
    ("wire_channels", wire_channels.fix),
)

__all__ = [
    "ALL_FIXES",
    "circuit_boxes",
    "door_sensors",
    "gun_power",
    "mod_requirement",
    "pipe_valves",
    "wire_channels",
]
