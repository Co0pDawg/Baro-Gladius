"""Each fix (A-D) on the real base sub, with a mutation test that breaks it."""

from __future__ import annotations

import os
from pathlib import Path
import re
from unittest import mock
import xml.etree.ElementTree as ET

import pytest

from tools import build, check, subfile, subnet
from tools.fixes import door_sensors, gun_power, mod_requirement, pipe_valves
from tools.xmltext import (
    ItemBlock,
    XmlEditError,
    apply_replacements,
    find_items,
    find_one,
    iter_item_blocks,
    set_attr_in_tag,
)

EXOSUIT_FILELIST = (
    Path(os.environ.get("LOCALAPPDATA", ""))
    / "Daedalic Entertainment GmbH"
    / "Barotrauma"
    / "WorkshopMods"
    / "Installed"
    / "3854510115"
    / "filelist.xml"
)


def _component_attr(block: ItemBlock, component: str, attr: str) -> str | None:
    """Return `attr` of the item's first `<component>` child element."""
    elem = block.elem.find(component)
    assert elem is not None, f"{block.identifier}@{block.rect} has no <{component}>"
    return elem.get(attr)


def _replace_block(xml_text: str, block: ItemBlock, new_text: str) -> str:
    """Return `xml_text` with one item block's text replaced."""
    return apply_replacements(xml_text, [(block.start, block.end, new_text)])


# --- Fix A: required content packages ---


def verify_fix_a(xml_text: str, prefabs: dict[str, dict[str, object]]) -> None:
    """Assert the sub requires Vanilla and the exosuit package, and `check` accepts it."""
    root = ET.fromstring(xml_text.lstrip("﻿"))
    names = [n.strip() for n in (root.get("requiredcontentpackages") or "").split(",")]
    assert names == ["Vanilla", "Exosuit Platform - H&H Updated"], (
        f"required packages {names}"
    )
    locker = find_one(
        iter_item_blocks(xml_text),
        identifier="EXOdivingsuitlocker",
        rect=(-1424, 8, 127, 190),
    )
    assert locker.item_id == 1421
    failures, _ = check.check_xml(xml_text, prefabs=prefabs)
    assert failures == []


def test_fix_a(built_xml: str, prefabs: dict[str, dict[str, object]]) -> None:
    """The built sub names Vanilla and the exosuit locker's package."""
    verify_fix_a(built_xml, prefabs)


def test_fix_a_package_name_matches_workshop_filelist() -> None:
    """The required name is the installed Workshop package's own `name`."""
    if not EXOSUIT_FILELIST.is_file():
        pytest.skip(f"Workshop item 3854510115 not installed at {EXOSUIT_FILELIST}")
    root = ET.fromstring(EXOSUIT_FILELIST.read_bytes().decode("utf-8-sig"))
    assert root.get("name") == mod_requirement.EXOSUIT_PACKAGE
    assert root.get("steamworkshopid") == "3854510115"


def test_mutant_a_without_fix_fails_check(
    base_xml: str, prefabs: dict[str, dict[str, object]]
) -> None:
    """A build without Fix A, or with only "Vanilla" required, fails `check.py`."""
    skipped = build.build_xml(base_xml, skip=("mod_requirement",))
    only_vanilla = set_attr_in_tag(
        build.build_xml(base_xml), "Submarine", "requiredcontentpackages", "Vanilla"
    )
    for mutant in (skipped, only_vanilla):
        failures, _ = check.check_xml(mutant, prefabs=prefabs)
        assert any("mod item #1421 EXOdivingsuitlocker needs" in f for f in failures)
        with pytest.raises(AssertionError, match="required packages"):
            verify_fix_a(mutant, prefabs)


# --- Fix B: gun power ---


def verify_fix_b(xml_text: str) -> None:
    """Assert supercapacitor recharge 1000, gun relay 3100 and battery output 2300."""
    blocks = iter_item_blocks(xml_text)
    caps = find_items(blocks, identifier="supercapacitor", expected=3)
    assert {cap.rect for cap in caps} == set(gun_power.SUPERCAPACITOR_RECTS)
    for cap in caps:
        assert _component_attr(cap, "PowerContainer", "RechargeSpeed") == "1000", (
            f"supercapacitor@{cap.rect} RechargeSpeed"
        )
        assert _component_attr(cap, "PowerContainer", "MaxRechargeSpeed") == "1000"
    relay = find_one(blocks, identifier="relaycomponent", rect=gun_power.GUN_RELAY_RECT)
    assert _component_attr(relay, "RelayComponent", "MaxPower") == "3100", (
        f"relaycomponent@{relay.rect} MaxPower"
    )
    batteries = find_items(blocks, identifier="battery", expected=3)
    assert {b.rect for b in batteries} == set(gun_power.BATTERY_RECTS)
    for battery in batteries:
        assert _component_attr(battery, "PowerContainer", "MaxOutPut") == "2300", (
            f"battery@{battery.rect} MaxOutPut"
        )
        assert _component_attr(battery, "PowerContainer", "MaxRechargeSpeed") == "1300"
    reactor = find_one(blocks, identifier="reactor1")
    assert _component_attr(reactor, "Reactor", "MaxPowerOutput") == "4000"


def test_fix_b_base_values_and_relay_topology(base_xml: str) -> None:
    """In base: recharge 0, relay 1000, output 1300; the relay feeds 3 caps + 2 shuttle batteries."""
    blocks = iter_item_blocks(base_xml)
    for rect in gun_power.SUPERCAPACITOR_RECTS:
        cap = find_one(blocks, identifier="supercapacitor", rect=rect)
        assert _component_attr(cap, "PowerContainer", "RechargeSpeed") == "0"
    relay = find_one(blocks, identifier="relaycomponent", rect=gun_power.GUN_RELAY_RECT)
    assert _component_attr(relay, "RelayComponent", "MaxPower") == "1000"
    for rect in gun_power.BATTERY_RECTS:
        battery = find_one(blocks, identifier="battery", rect=rect)
        assert _component_attr(battery, "PowerContainer", "MaxOutPut") == "1300"

    wire_ids = {
        link.get("w")
        for pin in relay.elem.iter("output")
        if pin.get("name") == "power_out"
        for link in pin.findall("link")
    }
    fed = sorted(
        (block.identifier, block.rect)
        for block in blocks
        for pin in block.elem.iter("input")
        if pin.get("name") == "power_in"
        and any(link.get("w") in wire_ids for link in pin.findall("link"))
    )
    assert fed == sorted(
        [("supercapacitor", rect) for rect in gun_power.SUPERCAPACITOR_RECTS]
        + [
            ("shuttlebattery", (-556, 216, 59, 62)),
            ("shuttlebattery", (-500, 216, 59, 62)),
        ]
    )


def test_fix_b(built_xml: str) -> None:
    """The built sub carries the Fix B values."""
    verify_fix_b(built_xml)


def test_fix_b_leaves_drone_supercapacitor(base_xml: str, built_xml: str) -> None:
    """The drone's own supercapacitor at 304,71 keeps its base settings."""
    settings = []
    for xml_text in (base_xml, built_xml):
        drone = ET.fromstring(xml_text).find("LinkedSubmarine")
        assert drone is not None
        caps = [e for e in drone if e.get("identifier") == "supercapacitor"]
        assert [c.get("rect") for c in caps] == ["304,71,77,80"]
        container = caps[0].find("PowerContainer")
        assert container is not None
        settings.append(dict(container.attrib))
    assert settings[0] == settings[1]
    assert settings[1]["RechargeSpeed"] == "500"


@pytest.mark.parametrize(
    ("identifier", "rect", "component", "attr", "old"),
    [
        ("supercapacitor", (672, -12, 77, 80), "PowerContainer", "RechargeSpeed", "0"),
        ("relaycomponent", (-351, 375, 15, 13), "RelayComponent", "MaxPower", "1000"),
        ("battery", (-301, -19, 59, 79), "PowerContainer", "MaxOutPut", "1300"),
    ],
)
def test_mutant_b_revert_one_value(
    built_xml: str,
    identifier: str,
    rect: tuple[int, int, int, int],
    component: str,
    attr: str,
    old: str,
) -> None:
    """Reverting any one Fix B value fails `verify_fix_b`."""
    block = find_one(iter_item_blocks(built_xml), identifier=identifier, rect=rect)
    mutant = _replace_block(
        built_xml, block, set_attr_in_tag(block.text, component, attr, old)
    )
    with pytest.raises(AssertionError, match=f"{identifier}@.* {attr}"):
        verify_fix_b(mutant)


# --- Fix C: door sensors ---


def verify_fix_c(xml_text: str) -> None:
    """Assert all seven main-hull motion detectors ignore dead bodies."""
    detectors = find_items(
        iter_item_blocks(xml_text), identifier="motiondetector", expected=7
    )
    assert {d.rect for d in detectors} == set(door_sensors.DOOR_SENSOR_RECTS)
    for detector in detectors:
        assert _component_attr(detector, "MotionSensor", "IgnoreDead") == "True", (
            f"motiondetector@{detector.rect} IgnoreDead"
        )


def test_fix_c_base_has_seven_unset(base_xml: str) -> None:
    """Base has exactly the seven detectors, all with `IgnoreDead="False"`."""
    detectors = find_items(
        iter_item_blocks(base_xml), identifier="motiondetector", expected=7
    )
    assert {d.rect for d in detectors} == set(door_sensors.DOOR_SENSOR_RECTS)
    assert {_component_attr(d, "MotionSensor", "IgnoreDead") for d in detectors} == {
        "False"
    }


def test_fix_c(built_xml: str) -> None:
    """The built sub's seven detectors all ignore the dead."""
    verify_fix_c(built_xml)


def test_mutant_c_revert_one_detector(built_xml: str) -> None:
    """Reverting one detector to `IgnoreDead="False"` fails `verify_fix_c`."""
    block = find_one(
        iter_item_blocks(built_xml),
        identifier="motiondetector",
        rect=(-940, 120, 24, 24),
    )
    mutant = _replace_block(
        built_xml,
        block,
        set_attr_in_tag(block.text, "MotionSensor", "IgnoreDead", "False"),
    )
    with pytest.raises(
        AssertionError, match=r"motiondetector@\(-940, 120, 24, 24\) IgnoreDead"
    ):
        verify_fix_c(mutant)


# --- Fix D: ballast pipe valve ---

VALVE_RECT = (-415, -160, 64, 32)
VALVE_HULL = (-768, -104, 928, 256)
WALL_RECT = (-768, -200, 64, 32)  # inside the hull, clear of items, on ff_y_wall 1279


def _rect_overlaps(
    a: tuple[int, int, int, int], b: tuple[int, int, int, int], margin: int
) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return not (
        ax + aw + margin <= bx
        or bx + bw + margin <= ax
        or ay + margin <= by - bh
        or by + margin <= ay - ah
    )


def _solid_structure_rects(root: ET.Element) -> list[tuple[int, int, int, int]]:
    """Rects of top-level structures with a body, not a platform, collision on."""
    structure_prefabs = subnet.structure_prefabs()
    rects = []
    for elem in root.findall("Structure"):
        prefab = structure_prefabs[(elem.get("identifier") or "").lower()]
        if not prefab["body"] or prefab["platform"]:
            continue
        if (elem.get("DisableCollision") or "False").lower() == "true":
            continue
        x, y, w, h = (int(float(v)) for v in (elem.get("rect") or "").split(","))
        rects.append((x, y, w, h))
    return rects


def verify_fix_d(
    xml_text: str,
    prefabs: dict[str, dict[str, object]],
    valve_rect: tuple[int, int, int, int] = VALVE_RECT,
) -> None:
    """Assert one valve, placed, linked and saved as vanilla does, and no weak point.

    `valve_rect` is where the valve is expected; the placement rules apply to it.
    """
    blocks = iter_item_blocks(xml_text)
    pump = find_one(blocks, identifier="pump", rect=(-567, -232, 200, 96))
    valve = find_one(blocks, identifier="valve")
    assert not [b for b in blocks if b.identifier.startswith("pipeweakpoint")]
    assert valve.rect == valve_rect
    assert valve.elem.get("linked") == str(pump.item_id)
    assert pump.elem.get("linked") == str(valve.item_id), "pump does not link the valve"
    for decorative in ((1142, -105, 200, 96), (1152, -105, 200, 96)):
        unwired = find_one(blocks, identifier="pump", rect=decorative)
        assert unwired.elem.get("linked") is None

    # Saved open; the pump saved enabled.
    controller = valve.elem.find("Controller")
    assert controller is not None
    assert controller.get("State") == "True"
    pump_comp = pump.elem.find("Pump")
    assert pump_comp is not None
    assert pump_comp.get("Disabled") is None

    # Inside its hull, 4 px clear of every non-wire, non-contained item, and
    # clear of every solid structure.
    root = ET.fromstring(xml_text.lstrip("\ufeff"))
    hulls = {
        tuple(int(v) for v in (h.get("rect") or "").split(","))
        for h in root.findall("Hull")
    }
    assert VALVE_HULL in hulls
    x, y, w, h = valve.rect
    hx, hy, hw, hh = VALVE_HULL
    assert hx <= x and x + w <= hx + hw and y <= hy and y - h >= hy - hh
    contained = {
        int(ref)
        for b in blocks
        for child in b.elem
        for ref in re.split("[,;]", child.get("contained") or "")
        if ref
    }
    for other in blocks:
        if other is valve or other.item_id in contained:
            continue
        if other.elem.find("Wire") is not None:
            continue
        assert not _rect_overlaps(valve.rect, other.rect, 4), (
            f"valve within 4 px of {other.identifier}@{other.rect}"
        )
    for solid in _solid_structure_rects(root):
        assert not _rect_overlaps(valve.rect, solid, 0), f"valve inside wall {solid}"

    failures, _ = check.check_xml(xml_text, prefabs=prefabs)
    assert failures == []


def test_fix_d(built_xml: str, prefabs: dict[str, dict[str, object]]) -> None:
    """The built sub carries the ballast valve, clear of items and walls."""
    verify_fix_d(built_xml, prefabs)


def test_fix_d_template_matches_game_assembly() -> None:
    """The cloned valve XML is the game's `WeakPipeHorizontal.xml` text."""
    game_dir = os.environ.get("BAROTRAUMA_DIR", "").strip()
    if not game_dir:
        pytest.skip("BAROTRAUMA_DIR is not set")
    path = (
        Path(game_dir) / "Content" / "Items" / "Assemblies" / "WeakPipeHorizontal.xml"
    )
    text = path.read_bytes().decode("utf-8-sig").replace("\r\n", "\n")
    assert pipe_valves._VALVE_TEMPLATE_LF in text


@pytest.mark.usefixtures("game_dir")
def test_solid_structures_include_glass_shell_not_platforms(base_xml: str) -> None:
    """`solid_structures` keeps bodied walls and drops platforms and bodiless walls."""
    solids = {sid: ident for sid, ident, _ in pipe_valves.solid_structures(base_xml)}
    assert solids[910] == "sshellaglassf"
    assert solids[1279] == "ff_y_wall"
    assert 908 not in solids  # largeplatform: body, but a platform
    assert 636 not in solids  # FF_Wall_BP: no body


def test_mutant_d_drop_pump_back_link(
    built_xml: str, prefabs: dict[str, dict[str, object]]
) -> None:
    """Dropping the pump's link to the valve fails `check.py` and `verify_fix_d`."""
    pump = find_one(
        iter_item_blocks(built_xml), identifier="pump", rect=(-567, -232, 200, 96)
    )
    mutant = _replace_block(
        built_xml, pump, set_attr_in_tag(pump.text, "Item", "linked", "")
    )
    failures, _ = check.check_xml(mutant, prefabs=prefabs)
    assert any("does not link back" in f for f in failures), failures
    with pytest.raises(AssertionError, match="pump does not link the valve"):
        verify_fix_d(mutant, prefabs)


def test_mutant_d_valve_in_wall_fails_verify(
    built_xml: str, prefabs: dict[str, dict[str, object]]
) -> None:
    """Moving the built valve into the wall at -768,-200 fails `verify_fix_d`."""
    valve = find_one(iter_item_blocks(built_xml), identifier="valve")
    rect = ",".join(str(v) for v in WALL_RECT)
    mutant = _replace_block(
        built_xml, valve, set_attr_in_tag(valve.text, "Item", "rect", rect)
    )
    verify_fix_d(built_xml, prefabs, VALVE_RECT)  # the current spot passes
    with pytest.raises(AssertionError, match="valve inside wall"):
        verify_fix_d(mutant, prefabs, WALL_RECT)


@pytest.mark.parametrize(
    ("valve_rect", "message"),
    [
        ("-500,-240,64,32", "clearance"),  # onto the ballast pump
        ("-415,-80,64,32", "not inside its hull"),  # above the ballast ceiling
        ("-768,-200,64,32", "overlaps solid structure ff_y_wall#1279"),  # in a wall
    ],
)
@pytest.mark.usefixtures("game_dir")
def test_mutant_d_bad_placement_rejected(
    base_xml: str, valve_rect: str, message: str
) -> None:
    """The fix refuses a spot near an item, outside its hull, or inside a wall."""
    label, pump, _, hull = pipe_valves.BALLAST_VALVE_SPECS[0]
    spec = ((label, pump, valve_rect, hull),)
    with mock.patch.object(pipe_valves, "BALLAST_VALVE_SPECS", spec):
        with pytest.raises(XmlEditError, match=message):
            pipe_valves.fix(base_xml)


def test_built_file_round_trips() -> None:
    """Reading and rewriting the built `.sub` gives the same XML."""
    assert subfile.round_trip_check(build.OUTPUT_SUB_PATH)


_STRUCTURE_SUB = (
    '<Submarine name="Test">\n'
    '  <Structure identifier="no_such_wall" ID="1" rect="0,0,16,16" />\n'
    "</Submarine>"
)
# The real function: the test below patches `pipe_valves.solid_structures` for `fix`.
_SOLID_STRUCTURES = pipe_valves.solid_structures


@pytest.mark.parametrize(
    ("call", "message"),
    [
        (lambda _: pipe_valves._parse_rect("1,2,3"), "Malformed rect string '1,2,3'"),
        (
            lambda _: pipe_valves._append_item_linked('<Structure ID="1" />', 5),
            "Opening <Item> tag not found",
        ),
        (
            lambda _: pipe_valves._append_item_linked(
                '<Item ID="1" rect="0,0,1,1" linked="4,5" />', 5
            ),
            "Item already links entity 5",
        ),
        (
            lambda _: pipe_valves._append_item_linked('<Item ID="1" />', 5),
            "Expected 1 rect attribute on <Item> when inserting linked, found 0",
        ),
        (
            lambda _: _SOLID_STRUCTURES(_STRUCTURE_SUB),
            "No structure prefab for 'no_such_wall'",
        ),
        (
            pipe_valves.fix,
            r"ballast valve: no Hull with rect \(-768, -104, 928, 255\)",
        ),
    ],
)
def test_pipe_valve_guards_raise(base_xml: str, call: object, message: str) -> None:
    """Each raise in `pipe_valves` fires on its bad input with its message."""
    label, pump, valve_rect, _ = pipe_valves.BALLAST_VALVE_SPECS[0]
    spec = ((label, pump, valve_rect, (-768, -104, 928, 255)),)
    assert callable(call)
    with (
        mock.patch.object(pipe_valves, "BALLAST_VALVE_SPECS", spec),
        mock.patch.object(pipe_valves, "solid_structures", return_value=[]),
        mock.patch.object(subnet, "structure_prefabs", return_value={}),
    ):
        with pytest.raises(XmlEditError, match=message):
            call(base_xml)


def test_structure_prefabs_need_the_game_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`structure_prefabs` fails when `BAROTRAUMA_DIR` is unset or not a folder."""
    monkeypatch.delenv("BAROTRAUMA_DIR", raising=False)
    with pytest.raises(RuntimeError, match=r"BAROTRAUMA_DIR is not set .*\(''\)"):
        subnet.structure_prefabs()
    monkeypatch.setenv("BAROTRAUMA_DIR", str(tmp_path / "missing"))
    with pytest.raises(RuntimeError, match="BAROTRAUMA_DIR is not set .*missing"):
        subnet.structure_prefabs()
