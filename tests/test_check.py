"""`check.py` rules: the embedded drone, mod items, and valve links."""

from __future__ import annotations

import re

from tools import check

_DRONE_ITEM_RE = re.compile(
    r'(<LinkedSubmarine\b.*?\n    <Item [^>]*?\bID=")(\d+)(")', re.S
)


def test_check_runs_on_embedded_drone(
    built_xml: str, prefabs: dict[str, dict[str, object]]
) -> None:
    """A defect inside the drone fails with a `LinkedSubmarine` prefix."""
    match = _DRONE_ITEM_RE.search(built_xml)
    assert match is not None
    mutant = built_xml[: match.start(2)] + "2" + built_xml[match.end(2) :]
    failures, _ = check.check_xml(mutant, prefabs=prefabs)
    prefix = "LinkedSubmarine 'Sentry Drone type 3-1': "
    assert prefix + "duplicate ID 2" in failures
    assert all(f.startswith(prefix) for f in failures)


def test_drone_ids_are_a_separate_id_space(
    built_xml: str, prefabs: dict[str, dict[str, object]]
) -> None:
    """The drone reuses IDs 1..179 of the main sub without a duplicate-ID failure."""
    failures, stats = check.check_xml(built_xml, prefabs=prefabs)
    assert failures == []
    assert stats["linked_entities"] == 179


def _mod_sub(required: str) -> str:
    return (
        f'<Submarine name="Test" requiredcontentpackages="{required}">'
        '<Item identifier="redwire" ID="1" rect="0,0,16,16"><Wire /></Item>'
        '<Item identifier="EXOdivingsuitlocker" ID="2" rect="16,0,16,16">'
        '<ConnectionPanel><input name="power_in"><link w="1" /></input></ConnectionPanel>'
        "</Item>"
        '<Item identifier="relaycomponent" ID="3" rect="32,0,16,16">'
        '<ConnectionPanel><output name="power_out"><link w="1" /></output></ConnectionPanel>'
        "</Item>"
        "</Submarine>"
    )


def test_mod_item_accepted_only_with_its_package(
    prefabs: dict[str, dict[str, object]],
) -> None:
    """The exosuit locker passes only when its package is required (trimmed, any case)."""
    for required in (
        "Vanilla, Exosuit Platform - H&amp;H Updated",
        "Vanilla,exosuit platform - h&amp;h updated ",
    ):
        failures, stats = check.check_xml(_mod_sub(required), prefabs=prefabs)
        assert failures == [], required
        assert stats["mod_items"] == 1
    for required in ("", "Vanilla", "Vanilla, Exosuit Platform"):
        failures, _ = check.check_xml(_mod_sub(required), prefabs=prefabs)
        assert failures == [
            "mod item #2 EXOdivingsuitlocker needs content package "
            "'Exosuit Platform - H&H Updated' in requiredcontentpackages"
        ], required


def test_unknown_wired_item_still_fails(prefabs: dict[str, dict[str, object]]) -> None:
    """A wired item with an unknown identifier that no mod names still fails."""
    xml = _mod_sub("Vanilla, Exosuit Platform - H&amp;H Updated").replace(
        "EXOdivingsuitlocker", "nonexistent_device"
    )
    failures, _ = check.check_xml(xml, prefabs=prefabs)
    assert failures == ["unknown prefab for wired item #2 nonexistent_device"]


def test_valve_pump_link_rules(prefabs: dict[str, dict[str, object]]) -> None:
    """A valve must link a pump, and the valve<->pump link must exist on both ends."""
    valid = (
        '<Submarine name="Test">'
        '<Item identifier="pump" ID="1" rect="0,0,200,96" linked="2"><Pump /></Item>'
        '<Item identifier="valve" ID="2" rect="0,100,64,32" linked="1" />'
        "</Submarine>"
    )
    assert check.check_xml(valid, prefabs=prefabs)[0] == []

    no_pump = valid.replace('rect="0,100,64,32" linked="1"', 'rect="0,100,64,32"')
    failures, _ = check.check_xml(no_pump, prefabs=prefabs)
    assert any("does not link to any pump" in f for f in failures)
    assert any("pump #1 links to valve #2" in f for f in failures)

    no_pump_back = valid.replace('rect="0,0,200,96" linked="2"', 'rect="0,0,200,96"')
    failures, _ = check.check_xml(no_pump_back, prefabs=prefabs)
    assert any("pump #1 does not link back" in f for f in failures)
