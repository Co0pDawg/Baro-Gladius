"""Fix B: let the gun supercapacitors recharge and raise the power limits feeding them.

All ship power runs reactor -> the three main batteries -> the grid, so the
batteries' combined `MaxOutPut` (3 x 1300 kW) was the whole sub's ceiling with
a 2400 kW engine. The supercapacitors shipped with `RechargeSpeed="0"`, and the
relay feeding them and two shuttle batteries passed at most 1000 kW: a relay's
`MaxPower` caps what it outputs (`RelayComponent.cs:161-178, 198-218`); it
breaks only on overvoltage, and only with a `Repairable` (`RelayComponent.cs:143`).
"""

from __future__ import annotations

from tools.xmltext import (
    apply_replacements,
    find_items,
    find_one,
    iter_item_blocks,
    set_attr_in_tag,
)

SUPERCAPACITOR_RECTS = (
    (592, -12, 77, 80),
    (672, -12, 77, 80),
    (752, -12, 77, 80),
)
GUN_RELAY_RECT = (-351, 375, 15, 13)
BATTERY_RECTS = (
    (-301, 45, 59, 79),
    (-301, 109, 59, 79),
    (-301, -19, 59, 79),
)

SUPERCAPACITOR_RECHARGE = ("0", "1000")
GUN_RELAY_MAX_POWER = ("1000", "3100")
BATTERY_MAX_OUTPUT = ("1300", "2300")


def fix(text: str) -> str:
    """Apply Fix B (supercapacitor recharge, gun relay limit, battery output).

    Args:
        text: Submarine XML text.

    Returns:
        Updated submarine XML text.

    Raises:
        XmlEditError: If an expected item is missing, ambiguous, or already modified.
    """
    blocks = iter_item_blocks(text)
    find_items(
        blocks,
        identifier="supercapacitor",
        expected=len(SUPERCAPACITOR_RECTS),
        label="main-hull supercapacitors",
    )
    find_items(
        blocks,
        identifier="battery",
        expected=len(BATTERY_RECTS),
        label="main batteries",
    )

    replacements: list[tuple[int, int, str]] = []
    for rect in SUPERCAPACITOR_RECTS:
        cap = find_one(
            blocks,
            identifier="supercapacitor",
            rect=rect,
            label=f"supercapacitor@{rect}",
        )
        old, new = SUPERCAPACITOR_RECHARGE
        updated = set_attr_in_tag(
            cap.text, "PowerContainer", "RechargeSpeed", new, expected_old=old
        )
        replacements.append((cap.start, cap.end, updated))

    relay = find_one(
        blocks, identifier="relaycomponent", rect=GUN_RELAY_RECT, label="gun relay"
    )
    old, new = GUN_RELAY_MAX_POWER
    updated = set_attr_in_tag(
        relay.text, "RelayComponent", "MaxPower", new, expected_old=old
    )
    replacements.append((relay.start, relay.end, updated))

    for rect in BATTERY_RECTS:
        battery = find_one(
            blocks, identifier="battery", rect=rect, label=f"battery@{rect}"
        )
        old, new = BATTERY_MAX_OUTPUT
        updated = set_attr_in_tag(
            battery.text, "PowerContainer", "MaxOutPut", new, expected_old=old
        )
        replacements.append((battery.start, battery.end, updated))

    return apply_replacements(text, replacements)
