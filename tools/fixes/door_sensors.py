"""Fix C: the door motion detectors ignore dead bodies.

With `IgnoreDead="False"` a corpse in a doorway holds the door open
(`MotionSensor.cs:70-71, 346`).
"""

from __future__ import annotations

from tools.xmltext import (
    apply_replacements,
    find_items,
    find_one,
    iter_item_blocks,
    set_attr_in_tag,
)

DOOR_SENSOR_RECTS = (
    (948, 24, 24, 24),
    (1317, 24, 22, 21),
    (-11, 328, 22, 21),
    (564, 120, 24, 24),
    (-172, 120, 24, 24),
    (-668, 120, 24, 24),
    (-940, 120, 24, 24),
)


def fix(text: str) -> str:
    """Apply Fix C (`IgnoreDead="True"` on all seven main-hull motion detectors).

    Args:
        text: Submarine XML text.

    Returns:
        Updated submarine XML text.

    Raises:
        XmlEditError: If the main hull does not hold exactly these seven detectors,
            or one is already modified.
    """
    blocks = iter_item_blocks(text)
    find_items(
        blocks,
        identifier="motiondetector",
        expected=len(DOOR_SENSOR_RECTS),
        label="main-hull motion detectors",
    )
    replacements: list[tuple[int, int, str]] = []
    for rect in DOOR_SENSOR_RECTS:
        sensor = find_one(
            blocks,
            identifier="motiondetector",
            rect=rect,
            label=f"motiondetector@{rect}",
        )
        updated = set_attr_in_tag(
            sensor.text, "MotionSensor", "IgnoreDead", "True", expected_old="False"
        )
        replacements.append((sensor.start, sensor.end, updated))
    return apply_replacements(text, replacements)
