"""Fix E: the two circuit boxes on the real build, with mutants that must fail."""

from __future__ import annotations

import collections
from collections.abc import Callable
import contextlib
import dataclasses
import os
from pathlib import Path
import re
from typing import Any
from unittest import mock
import xml.etree.ElementTree as ET

import pytest

from tools import build, check, circuitbox, subfile
from tools.fixes import circuit_boxes
from tools.fixes.pipe_valves import _contained_ids, solid_structures
from tools.xmltext import XmlEditError, find_one, iter_item_blocks

Rect = tuple[int, int, int, int]

# The build without the circuit-box fix (Fixes A-D only) has this checkval.
PRE_BOX_CHECKVAL = "58163684"

BATTERIES = ("battery@-301,109", "battery@-301,45", "battery@-301,-19")
EXPECTED_BOXES: dict[str, dict[str, object]] = {
    "Battery charge rate": {
        "rect": (-216, 44, 32, 32),
        "hull": (-656, 136, 496, 240),
        "parts": {("memorycomponent", (-224, y, 15, 12)) for y in (71, 87, 103)}
        | {("subtractcomponent", (-207, y, 15, 12)) for y in (71, 87, 103)},
        "pins": {
            **{f"signal_in{n}": {f"{b}.charge_%"} for n, b in enumerate(BATTERIES, 1)},
            **{f"signal_out{n}": {f"{b}.set_rate"} for n, b in enumerate(BATTERIES, 1)},
        },
    },
    "Ballast control": {
        "rect": (-216, 88, 32, 32),
        "hull": (-656, 136, 496, 240),
        "parts": {
            ("memorycomponent", (-495, -345, 15, 12)),
            ("memorycomponent", (-479, -345, 15, 12)),
            ("memorycomponent", (-400, -360, 15, 12)),
            ("multiplycomponent", (-479, -361, 15, 12)),
            ("multiplycomponent", (-400, -377, 15, 12)),
            ("addercomponent", (-495, -361, 15, 12)),
            ("subtractcomponent", (-432, -345, 15, 12)),
            ("subtractcomponent", (-432, -377, 15, 12)),
            ("floorcomponent", (-400, -344, 15, 14)),
        },
        "pins": {
            "signal_in1": {"navterminal@625,167.velocity_y_out"},
            "signal_in2": {"waterdetector@-352,-312.water_%"},
            "signal_out1": {"pump@-567,-232.set_speed"},
            "signal_out2": {
                "ductblock@-16,-336.set_state",
                "ductblock@-328,-336.set_state",
                "ductblock@-640,-336.set_state",
            },
        },
    },
}


@pytest.fixture(scope="module")
def pre_xml(base_xml: str, game_dir: Path) -> str:
    """Return the build without the circuit-box fix (Fix E) or Fix F after it."""
    return build.build_xml(base_xml, skip=("circuit_boxes", "wire_channels"))


@pytest.fixture(scope="module")
def box_xml(base_xml: str, game_dir: Path) -> str:
    """Return the build up to Fix E, before Fix F reroutes wire paths."""
    return build.build_xml(base_xml, skip=("wire_channels",))


def _rect(raw: str | None) -> Rect:
    x, y, w, h = (int(float(v)) for v in (raw or "").split(","))
    return (x, y, w, h)


def _overlaps(a: Rect, b: Rect, margin: int) -> bool:
    return not (
        a[0] + a[2] + margin <= b[0]
        or b[0] + b[2] + margin <= a[0]
        or a[1] + margin <= b[1] - b[3]
        or b[1] + margin <= a[1] - a[3]
    )


def _items(root: ET.Element) -> dict[int, ET.Element]:
    return {int(e.get("ID") or "0"): e for e in root if e.tag == "Item"}


def reach_from(
    root: ET.Element, solids: list[Rect], box: Rect
) -> tuple[tuple[float, float], float, int] | None:
    """Return `(stand point, distance, waypoint ID)` for the nearest stand point.

    A standing human's collider centre is 112.5 px above the floor and its top
    155 px (`HumanDefaultRagdoll.xml`, `Ragdoll.cs:1574`); the point must be
    within 100 px of the box centre, see it without a solid structure in the
    way, and have a non-ladder Path waypoint in its hull within 300 px.
    """
    hulls = [_rect(h.get("rect")) for h in root.findall("Hull")]
    paths = [
        (int(w.get("ID") or "0"), int(w.get("x") or "0"), int(w.get("y") or "0"))
        for w in root.findall("WayPoint")
        if w.get("spawn") == "Path" and not w.get("ladders")
    ]
    cx, cy = box[0] + box[2] / 2, box[1] - box[3] / 2
    found: tuple[tuple[float, float], float, int] | None = None
    for hull in hulls:
        if hull == circuit_boxes.BALLAST_HULL:
            continue
        bottom = hull[1] - hull[3]
        for x in range(int(cx) - 100, int(cx) + 101):
            if not hull[0] <= x <= hull[0] + hull[2]:
                continue
            floor = max(
                [bottom]
                + [
                    s[1]
                    for s in solids
                    if s[0] <= x <= s[0] + s[2] and s[1] - s[3] <= bottom <= s[1]
                ]
            )
            sy = floor + 112.5
            dist = ((x - cx) ** 2 + (sy - cy) ** 2) ** 0.5
            if not bottom <= sy <= hull[1] or dist > 100:
                continue
            if any(_overlaps((x - 15, floor + 155, 30, 155), s, 0) for s in solids):
                continue
            steps = int(dist) + 1
            line = [
                (x + (cx - x) * n / steps, sy + (cy - sy) * n / steps)
                for n in range(steps + 1)
            ]
            if any(
                s[0] <= px <= s[0] + s[2] and s[1] - s[3] <= py <= s[1]
                for s in solids
                for px, py in line
            ):
                continue
            near = [
                wp
                for wp in paths
                if hull[0] <= wp[1] <= hull[0] + hull[2]
                and bottom <= wp[2] <= hull[1]
                and ((wp[1] - x) ** 2 + (wp[2] - sy) ** 2) ** 0.5 <= 300
            ]
            if near and (found is None or dist < found[1]):
                nearest = min(near, key=lambda wp: (wp[1] - x) ** 2 + (wp[2] - sy) ** 2)
                found = ((float(x), sy), dist, nearest[0])
    return found


def verify_fix_e(xml_text: str, pre_xml: str) -> None:
    """Assert the two boxes are built, placed and wired with no behaviour change."""
    pre_root = ET.fromstring(pre_xml.lstrip("\ufeff"))
    root = ET.fromstring(xml_text.lstrip("\ufeff"))
    pre_items, items = _items(pre_root), _items(root)

    # Flattened through the boxes, every connection of the pre-box build is kept.
    pre_flat = circuitbox.flatten_graph(pre_root)
    flat = circuitbox.flatten_graph(root)
    assert flat.directed_edges == pre_flat.directed_edges, "flattened graph drifted"
    assert flat.power_edges == pre_flat.power_edges

    # Every pre-box entity keeps its ID; only the two boxes are new.
    pre_ids = {e.get("ID") or "" for e in pre_root if e.get("ID")}
    ids = {e.get("ID") or "" for e in root if e.get("ID")}
    assert pre_ids <= ids
    assert {items[int(i)].get("identifier") for i in ids - pre_ids} == {"circuitbox"}

    boxes = {box.name: box for box in flat.boxes}
    assert set(boxes) == set(EXPECTED_BOXES)
    hulls = {_rect(h.get("rect")) for h in root.findall("Hull")}
    contained = {
        int(ref)
        for elem in items.values()
        for child in elem
        for ref in re.split("[,;]", child.get("contained") or "")
        if ref
    }
    solids = [rect for _, _, rect in solid_structures(xml_text)]
    wire_ends: dict[str, list[tuple[int, str]]] = collections.defaultdict(list)
    for iid, elem in items.items():
        for pin in elem.iter():
            if pin.tag in ("input", "output"):
                for link in pin.findall("link"):
                    wire_ends[link.get("w") or ""].append(
                        (iid, f"{circuitbox.item_key(elem)}.{pin.get('name')}")
                    )
    for name, want in EXPECTED_BOXES.items():
        box = boxes[name]
        box_elem = items[box.box_id]
        rect, hull = want["rect"], want["hull"]
        assert isinstance(rect, tuple) and isinstance(hull, tuple)

        # Placement: dry crew hull, in reach, 4 px clear of items, not in a wall.
        assert _rect(box.rect) == rect
        assert hull in hulls and hull != circuit_boxes.BALLAST_HULL
        assert hull[0] <= rect[0] and rect[0] + rect[2] <= hull[0] + hull[2]
        assert rect[1] <= hull[1] and rect[1] - rect[3] >= hull[1] - hull[3]
        assert reach_from(root, solids, rect) is not None, f"{name} out of reach"
        for iid, other in items.items():
            if iid == box.box_id or iid in contained or circuitbox.is_wire_item(other):
                continue
            assert not _overlaps(rect, _rect(other.get("rect")), 4), (
                f"{name} within 4 px of {circuitbox.item_key(other)}"
            )
        assert not any(_overlaps(rect, solid, 0) for solid in solids), name

        # Attached (a detached box cannot be opened), unlocked and labelled.
        holdable = box_elem.find("Holdable")
        assert holdable is not None and holdable.get("Attached") == "True", (
            f"{name} is not attached"
        )
        panel, cb = box_elem.find("ConnectionPanel"), box_elem.find("CircuitBox")
        assert panel is not None and cb is not None
        assert panel.get("Locked") == "False" and cb.get("Locked") == "False"
        labels = cb.findall("Label")
        assert [lbl.get("header") for lbl in labels] == [name]

        # Every component loads before any wire.
        tags = [t.lower() for t in box.child_tags if t.lower() in ("component", "wire")]
        assert tags == sorted(tags), f"{name}: a <Wire> precedes a <Component>"

        # Parts: matched by identifier + rect, all contained, none loose.
        parts = {
            (items[c].get("identifier"), _rect(items[c].get("rect")))
            for c in box.contained_comp_ids
        }
        assert parts == want["parts"]
        assert {c.item_id for c in box.components} == set(box.contained_comp_ids)
        for cid in box.contained_comp_ids:
            for pin in items[cid].iter("link"):
                assert int(pin.get("w") or "0") in box.contained_wire_ids, (
                    f"{name}: part #{cid} keeps a loose wire"
                )
            # Every saved property except Holdable/ConnectionPanel is unchanged.
            assert items[cid].attrib == pre_items[cid].attrib
            keep = [
                (c.tag, c.attrib)
                for c in pre_items[cid]
                if c.tag not in ("Holdable", "ConnectionPanel")
            ]
            assert [
                (c.tag, c.attrib)
                for c in items[cid]
                if c.tag not in ("Holdable", "ConnectionPanel")
            ] == keep

        # Pin map: outside pins per box pin, at most 8 per side and 5 wires each.
        pins: dict[str, set[str]] = collections.defaultdict(set)
        for pin in panel:
            links = pin.findall("link")
            assert len(links) <= 5
            for link in links:
                for end in wire_ends[link.get("w") or ""]:
                    if end[0] != box.box_id:
                        pins[pin.get("name") or ""].add(end[1])
        assert dict(pins) == want["pins"]
        assert sum(p.startswith("signal_in") for p in pins) <= 8
        assert sum(p.startswith("signal_out") for p in pins) <= 8

    failures, stats = check.check_xml(xml_text)
    assert failures == []
    assert stats["circuit_boxes"] == 2


def test_pre_box_build_is_the_build_without_fix_e(pre_xml: str) -> None:
    """Skipping Fix E gives the pre-box build, the graph every test compares with."""
    assert ET.fromstring(pre_xml).get("checkval") == PRE_BOX_CHECKVAL


def test_fix_e(built_xml: str, pre_xml: str) -> None:
    """The built sub carries both boxes with an unchanged flattened graph."""
    verify_fix_e(built_xml, pre_xml)


def test_fix_e_ballast_group_is_nine_parts(pre_xml: str) -> None:
    """Walking the wires from the ballast group's outside pins reaches nine parts."""
    spec = circuit_boxes.BOX_SPECS[1]
    blocks = iter_item_blocks(pre_xml)
    by_id = {b.item_id: b for b in blocks}
    entry = {
        (find_one(blocks, identifier=idf, rect=rect).item_id, pin)
        for (idf, rect, pin), _ in (*spec.input_labels, *spec.output_labels)
    }
    group = circuit_boxes._walk_group(entry, circuit_boxes._wire_ends(blocks), by_id)
    assert len(group) == 9
    assert collections.Counter(by_id[i].identifier for i in group) == {
        "memorycomponent": 3,
        "multiplycomponent": 2,
        "addercomponent": 1,
        "subtractcomponent": 2,
        "floorcomponent": 1,
    }


def _nodes(elem: ET.Element) -> list[str]:
    wire = elem.find("Wire")
    assert wire is not None
    raw = (wire.get("nodes") or "").split(";")
    return [f"{raw[n]};{raw[n + 1]}" for n in range(0, len(raw) - 1, 2)]


def test_fix_e_wire_ends_and_indexes(box_xml: str, pre_xml: str) -> None:
    """Outside wires keep the part's `i` and route; backing wires are From 0, To 1.

    A link's `i` is the wire end the pin holds (`Connection.cs:431-437`), and
    node 0 sits at connection 0 (`Wire.cs:722-752`).
    """
    pre_items = _items(ET.fromstring(pre_xml))
    items = _items(ET.fromstring(box_xml))
    boxes = circuitbox.parse_circuit_boxes(ET.fromstring(box_xml))
    moved = {cid for box in boxes for cid in box.contained_comp_ids}
    part_i = {
        link.get("w"): link.get("i")
        for cid in moved
        for link in pre_items[cid].iter("link")
    }
    outside = 0
    for box in boxes:
        x, y, w, h = _rect(box.rect)
        centre = f"{x + w / 2:g};{y - h / 2:g}"
        for link in items[box.box_id].iter("link"):
            wid, idx = link.get("w") or "", link.get("i")
            assert idx == part_i[wid], f"wire {wid} box end index"
            before, after = _nodes(pre_items[int(wid)]), _nodes(items[int(wid)])
            end = 0 if idx == "0" else -1
            assert after[end] == centre, f"wire {wid} does not end at the box"
            after[end] = before[end]
            assert after == before, f"wire {wid} route changed"
            outside += 1
        for bw in box.wires:
            if bw.item_id is None:
                continue
            ends = {
                (cid, link.get("i"))
                for cid in box.contained_comp_ids
                for link in items[cid].iter("link")
                if link.get("w") == str(bw.item_id)
            }
            comps = box.component_by_cb_id()
            assert ends == {
                (comps[bw.from_target].item_id, "0"),
                (comps[bw.to_target].item_id, "1"),
            }
            wire_elem = items[bw.item_id].find("Wire")
            assert wire_elem is not None and wire_elem.get("nodes") is None
    assert outside == 3 + 3 + 1 + 2 + 1 + 3


# --- Mutants: each must fail `verify_fix_e` ---


def _box_span(xml_text: str, name: str) -> tuple[int, int]:
    for block in iter_item_blocks(xml_text):
        if block.identifier == "circuitbox" and f'header="{name}"' in block.text:
            return block.start, block.end
    raise AssertionError(name)


def _edit_box(xml_text: str, name: str, edit: object) -> str:
    start, end = _box_span(xml_text, name)
    assert callable(edit)
    new = edit(xml_text[start:end])
    assert new != xml_text[start:end]
    return xml_text[:start] + new + xml_text[end:]


_WIRE_RE = re.compile(
    r"\r\n      <Wire id=\"\d+\" backingitemid=\"(\d*),?\d*\".*?</Wire>", re.S
)


def test_mutant_e_drop_internal_wire(built_xml: str, pre_xml: str) -> None:
    """Dropping one backed `<Wire>` inside a box fails verification and the checker."""

    def _drop(text: str) -> str:
        match = next(m for m in _WIRE_RE.finditer(text) if m.group(1))
        return text[: match.start()] + text[match.end() :]

    mutant = _edit_box(built_xml, "Battery charge rate", _drop)
    with pytest.raises(AssertionError, match="flattened graph drifted"):
        verify_fix_e(mutant, pre_xml)
    failures, _ = check.check_xml(mutant)
    assert any("has no <Wire> entry" in f for f in failures)


def test_mutant_e_swap_box_pins(built_xml: str, pre_xml: str) -> None:
    """Swapping two input pins inside a box crosses two batteries and fails."""

    def _swap(text: str) -> str:
        text = text.replace('<From name="signal_in1" target="" />', "@@1@@")
        text = text.replace(
            '<From name="signal_in2" target="" />',
            '<From name="signal_in1" target="" />',
        )
        return text.replace("@@1@@", '<From name="signal_in2" target="" />')

    mutant = _edit_box(built_xml, "Battery charge rate", _swap)
    with pytest.raises(AssertionError, match="flattened graph drifted"):
        verify_fix_e(mutant, pre_xml)


def test_mutant_e_wire_before_component(built_xml: str, pre_xml: str) -> None:
    """A `<Wire>` before a `<Component>` fails verification and the checker."""

    def _reorder(text: str) -> str:
        wire = next(_WIRE_RE.finditer(text))
        first_comp = text.index("\r\n      <Component ")
        moved = text[: wire.start()] + text[wire.end() :]
        return moved[:first_comp] + wire.group(0) + moved[first_comp:]

    mutant = _edit_box(built_xml, "Ballast control", _reorder)
    with pytest.raises(AssertionError, match="precedes a <Component>"):
        verify_fix_e(mutant, pre_xml)
    failures, _ = check.check_xml(mutant)
    assert any("<Wire> appears before <Component>" in f for f in failures)


def test_mutant_e_part_left_loose_fails_verify(built_xml: str, pre_xml: str) -> None:
    """Built without one part, the box has eight parts and the graph drifts."""
    spec = circuit_boxes.BOX_SPECS[1]
    short = dataclasses.replace(spec, parts=spec.parts[:-1])
    with mock.patch.object(
        circuit_boxes, "BOX_SPECS", (circuit_boxes.BOX_SPECS[0], short)
    ):
        with pytest.raises(XmlEditError, match="reach 9 parts"):
            circuit_boxes.fix(pre_xml)

    # The same part pulled out of the built box's container and component list.
    part = find_one(
        iter_item_blocks(built_xml),
        identifier="multiplycomponent",
        rect=(-400, -377, 15, 12),
    )

    def _unbox(text: str) -> str:
        text = re.sub(
            rf"contained=\"([^\"]*?)\b{part.item_id}\b", r'contained="\1', text
        )
        return re.sub(r'\r\n      <Component id="8" [^>]*/>', "", text)

    mutant = _edit_box(built_xml, "Ballast control", _unbox)
    with pytest.raises(AssertionError, match="flattened graph drifted"):
        verify_fix_e(mutant, pre_xml)


@pytest.mark.parametrize(
    ("index", "rect", "hull", "message"),
    [
        (1, (-416, -200, 32, 32), circuit_boxes.BALLAST_HULL, "not a dry crew hull"),
        (1, (-616, 192, 32, 32), (-656, 248, 80, 112), "out of reach"),
        (0, (-290, 44, 32, 32), None, "clearance against battery"),
        (
            1,
            (-640, 192, 32, 32),
            (-656, 248, 80, 112),
            "overlaps solid structure ff_y_wall",
        ),
        (0, (-216, 200, 32, 32), None, "not inside its hull"),
    ],
)
def test_mutant_e_bad_placement_rejected(
    pre_xml: str, index: int, rect: Rect, hull: Rect | None, message: str
) -> None:
    """The fix refuses a box in the ballast, out of reach, near an item or in a wall."""
    specs = list(circuit_boxes.BOX_SPECS)
    specs[index] = dataclasses.replace(
        specs[index], rect=rect, hull=hull or specs[index].hull
    )
    with mock.patch.object(circuit_boxes, "BOX_SPECS", tuple(specs)):
        with pytest.raises(XmlEditError, match=message):
            circuit_boxes.fix(pre_xml)


def test_mutant_e_box_in_crawlspace_out_of_reach(built_xml: str, pre_xml: str) -> None:
    """The first build's Ballast control spot, -616,192, fails the reach rule."""
    block = find_one(
        iter_item_blocks(built_xml), identifier="circuitbox", rect=(-216, 88, 32, 32)
    )
    mutant = (
        built_xml[: block.start]
        + block.text.replace('rect="-216,88,32,32"', 'rect="-616,192,32,32"', 1)
        + built_xml[block.end :]
    )
    crawlspace = {"rect": (-616, 192, 32, 32), "hull": (-656, 248, 80, 112)}
    with mock.patch.dict(EXPECTED_BOXES["Ballast control"], crawlspace):
        with pytest.raises(AssertionError, match="Ballast control out of reach"):
            verify_fix_e(mutant, pre_xml)


def _box_attr_mutant(xml_text: str, tag: str, old: str, new: str) -> str:
    return _edit_box(
        xml_text,
        "Battery charge rate",
        lambda text: re.sub(rf"(<{tag}\b[^>]*?) {old}", rf"\1 {new}", text, count=1),
    )


def test_mutant_e_unattached_box(built_xml: str, pre_xml: str) -> None:
    """A box saved with `Holdable Attached="False"` fails the checker and verify."""
    mutant = _box_attr_mutant(
        built_xml, "Holdable", 'Attached="True"', 'Attached="False"'
    )
    failures, _ = check.check_xml(mutant)
    assert any("not attached" in f for f in failures), failures
    with pytest.raises(AssertionError, match="is not attached"):
        verify_fix_e(mutant, pre_xml)


@pytest.mark.usefixtures("game_dir")
@pytest.mark.parametrize("tag", ["CircuitBox", "ConnectionPanel"])
def test_mutant_e_locked_box(built_xml: str, tag: str) -> None:
    """A box whose circuit or connection panel is locked fails the checker."""
    mutant = _box_attr_mutant(built_xml, tag, 'Locked="False"', 'Locked="True"')
    failures, _ = check.check_xml(mutant)
    assert any(f"<{tag}> is locked" in f for f in failures), failures


@pytest.mark.usefixtures("game_dir")
def test_mutant_e_flipped_backing_wire_indexes(built_xml: str) -> None:
    """A backing wire with From at end 1 and To at end 0 fails the checker."""
    blocks = iter_item_blocks(built_xml)
    memory = find_one(blocks, identifier="memorycomponent", rect=(-224, 103, 15, 12))
    subtract = find_one(
        blocks, identifier="subtractcomponent", rect=(-207, 103, 15, 12)
    )
    edits = [
        (memory, '<link w="733" i="0" />', '<link w="733" i="1" />'),
        (subtract, '<link w="733" i="1" />', '<link w="733" i="0" />'),
    ]
    mutant = built_xml
    for block, old, new in sorted(edits, key=lambda e: -e[0].start):
        assert block.text.count(old) == 1
        mutant = (
            mutant[: block.start] + block.text.replace(old, new) + mutant[block.end :]
        )
    failures, _ = check.check_xml(mutant)
    assert any("backing wire #733 has i=1" in f for f in failures), failures


def test_human_ragdoll_values_match_game() -> None:
    """The stand-point constants come from the installed human ragdoll."""
    game_dir = os.environ.get("BAROTRAUMA_DIR", "").strip()
    if not game_dir:
        pytest.skip("BAROTRAUMA_DIR is not set")
    path = (
        Path(game_dir)
        / "Content"
        / "Characters"
        / "Human"
        / "Ragdolls"
        / "HumanDefaultRagdoll.xml"
    )
    root = ET.fromstring(path.read_bytes().decode("utf-8-sig"))
    collider = root.find("collider")
    assert collider is not None
    actual = {
        "LimbScale": float(root.get("LimbScale") or "0"),
        "JointScale": float(root.get("JointScale") or "0"),
        "ColliderHeightFromFloor": float(root.get("ColliderHeightFromFloor") or "0"),
        "Radius": float(collider.get("Radius") or "0"),
        "Height": float(collider.get("Height") or "0"),
    }
    assert actual == circuit_boxes.HUMAN_RAGDOLL
    assert circuit_boxes.STAND_CENTRE_ABOVE_FLOOR == 112.5
    assert circuit_boxes.BODY_HEIGHT == 155


def test_checker_accepts_game_saved_box(prefabs: dict[str, dict[str, object]]) -> None:
    """The box rules pass on the game's own Humpback circuit box."""
    game_dir = os.environ.get("BAROTRAUMA_DIR", "").strip()
    if not game_dir:
        pytest.skip("BAROTRAUMA_DIR is not set")
    path = Path(game_dir) / "Content" / "Submarines" / "Humpback.sub"
    failures, stats = check.check_xml(subfile.read_sub(path), prefabs=prefabs)
    assert stats["circuit_boxes"] == 1
    assert [f for f in failures if "circuitbox" in f] == []


@pytest.mark.usefixtures("game_dir")
def test_stand_points_of_both_boxes(built_xml: str) -> None:
    """Both boxes are reached from the reactor room floor, near waypoint 454."""
    root = ET.fromstring(built_xml)
    solids = [rect for _, _, rect in solid_structures(built_xml)]
    for spec, dist in zip(circuit_boxes.BOX_SPECS, (19.5, 63.5), strict=True):
        found = reach_from(root, solids, spec.rect)
        assert found is not None
        assert found[1] == pytest.approx(dist)
        assert found[2] == 454
        stand = circuit_boxes.find_stand_point(
            spec.rect,
            [_rect(h.get("rect")) for h in root.findall("Hull")],
            solids,
            circuit_boxes.path_waypoints(built_xml),
        )
        assert stand is not None and stand.distance == pytest.approx(dist)


_SYNTH_HULL: Rect = (0, 400, 400, 400)


def _synth_sub(solids: str = "", waypoint: str = 'spawn="Path"') -> str:
    """A one-hull sub (floor y 0) with a waypoint at 200,100 and optional walls."""
    return (
        '<Submarine name="Test">'
        '<Hull ID="1" rect="0,400,400,400" />'
        f'<WayPoint ID="2" x="200" y="100" {waypoint} />'
        f"{solids}</Submarine>"
    )


@pytest.mark.parametrize(
    ("rise", "solid", "waypoint", "reachable"),
    [
        (99, None, 'spawn="Path"', True),
        (101, None, 'spawn="Path"', False),  # beyond 100 px of reach
        (10, (100, 140, 200, 10), 'spawn="Path"', False),  # ceiling at 130-140
        (60, (100, 165, 200, 7), 'spawn="Path"', False),  # line of sight blocked
        (60, None, 'spawn="Path" ladders="9"', False),  # ladder waypoint only
        (60, None, 'spawn="Human"', False),  # no Path waypoint
    ],
)
def test_reach_rule_on_synthetic_room(
    rise: int, solid: Rect | None, waypoint: str, reachable: bool
) -> None:
    """Fix and test agree on reach distance, headroom, sight line and waypoints.

    The box centre sits `rise` px straight above the stand point at x 200.
    """
    centre_y = 112.5 + rise
    box: Rect = (184, int(centre_y + 16), 32, 32)
    solids = [solid] if solid is not None else []
    text = _synth_sub(waypoint=waypoint)
    root = ET.fromstring(text)
    found = reach_from(root, solids, box)
    # `path_waypoints` reads top-level lines, indented two spaces.
    lines = text.replace("<", "\n  <")
    stand = circuit_boxes.find_stand_point(
        box, [_SYNTH_HULL], solids, circuit_boxes.path_waypoints(lines)
    )
    assert (found is not None) is reachable
    assert (stand is not None) is reachable


# --- Guards of the circuit-box fix, each on the real pre-box build ---

_BATTERY_1 = ("battery", (-301, 109, 59, 79))
_MEMORY_1 = ("memorycomponent", (-224, 103, 15, 12))
_SUBTRACT_1 = ("subtractcomponent", (-207, 103, 15, 12))
Setup = Callable[[str], tuple[dict[str, object], str]]


def _specs(index: int, **changes: Any) -> tuple[circuit_boxes.BoxSpec, ...]:
    """Return `BOX_SPECS` with one spec's fields replaced."""
    specs = list(circuit_boxes.BOX_SPECS)
    specs[index] = dataclasses.replace(specs[index], **changes)
    return tuple(specs)


def _edit_part(text: str, part: tuple[str, Rect], old: str, new: str) -> str:
    """Replace `old`, which must occur once in the item `part`, with `new`."""
    block = find_one(iter_item_blocks(text), identifier=part[0], rect=part[1])
    assert block.text.count(old) == 1, (part, old)
    return text[: block.start] + block.text.replace(old, new) + text[block.end :]


def _drop_battery_charge_link(text: str) -> tuple[dict[str, object], str]:
    """Remove the battery's end of its `charge_%` wire to the first subtract part."""
    blocks = iter_item_blocks(text)
    battery = find_one(blocks, identifier=_BATTERY_1[0], rect=_BATTERY_1[1])
    subtract = find_one(blocks, identifier=_SUBTRACT_1[0], rect=_SUBTRACT_1[1])
    (wid,) = [
        w
        for w, ends in circuit_boxes._wire_ends(blocks).items()
        if {(e.item_id, e.pin) for e in ends}
        == {(battery.item_id, "charge_%"), (subtract.item_id, "signal_in2")}
    ]
    link = re.search(rf'\r\n\s*<link w="{wid}" i="\d" />', battery.text)
    assert link is not None
    new = battery.text[: link.start()] + battery.text[link.end() :]
    return {}, text[: battery.start] + new + text[battery.end :]


def _contained_part(text: str) -> tuple[dict[str, object], str]:
    """Add an item that sits in a container to the first box's parts."""
    blocks = iter_item_blocks(text)
    keys = collections.Counter((b.identifier, b.rect) for b in blocks)
    contained = _contained_ids(blocks)
    item = next(
        b
        for b in blocks
        if b.item_id in contained and keys[(b.identifier, b.rect)] == 1
    )
    parts = (*circuit_boxes.BOX_SPECS[0].parts, (item.identifier, item.rect))
    return {"BOX_SPECS": _specs(0, parts=parts)}, text


_GUARDS: list[tuple[Setup, str]] = [
    (
        lambda text: ({"BOX_SPECS": _specs(0, hull=(-656, 136, 496, 241))}, text),
        r"no Hull with rect \(-656, 136, 496, 241\)",
    ),
    (
        lambda text: ({"COMP_CONTAINER_SLOTS": 5}, text),
        "Container overflow: 6 slots > 5",
    ),
    (
        lambda text: ({"GRID_DX": 0}, text),
        "Box 'Battery charge rate' has stacked components",
    ),
    (_contained_part, r"Battery charge rate part #\d+ is already contained"),
    (
        _drop_battery_charge_link,
        r"Battery charge rate: wire #\d+ does not have two ends",
    ),
    (
        lambda text: (
            {},
            _edit_part(text, _SUBTRACT_1, 'name="signal_in2"', 'name="power_in"'),
        ),
        r"Battery charge rate: wire #\d+ carries power",
    ),
    (
        lambda text: (
            {},
            _edit_part(
                text,
                _MEMORY_1,
                '<output name="signal_out">\r\n        <link w="733" i="1" />'
                "\r\n      </output>",
                '<input name="signal_out">\r\n        <link w="733" i="1" />'
                "\r\n      </input>",
            ),
        ),
        "Battery charge rate: wire #733 is not output to input",
    ),
    (
        lambda text: (
            {
                "BOX_SPECS": _specs(
                    1, output_labels=circuit_boxes.BOX_SPECS[1].output_labels[:-1]
                )
            },
            text,
        ),
        r"Ballast control: wire #\d+ leads to unlisted ductblock.set_state",
    ),
    (
        lambda text: ({"MAX_BOX_PINS": 2}, text),
        "Battery charge rate needs 3 inputs and 3 outputs > 2",
    ),
    (
        lambda text: ({"MAX_OUTSIDE_WIRES_PER_PIN": 2}, text),
        "Ballast control pin signal_out2 needs 3 wires > 2",
    ),
    (
        lambda text: (
            {"BOX_SPECS": (circuit_boxes.BOX_SPECS[0], circuit_boxes.BOX_SPECS[0])},
            text,
        ),
        "Battery charge rate shares parts with another box",
    ),
    (
        lambda text: (
            {"BOX_SPECS": _specs(1, rect=circuit_boxes.BOX_SPECS[0].rect)},
            text,
        ),
        "Box 'Ballast control' at .* violates 4 px clearance against "
        r"circuitbox 'Battery charge rate'@\(-216, 44, 32, 32\)",
    ),
]


@pytest.mark.parametrize(("setup", "message"), _GUARDS)
def test_circuit_box_guard_raises(pre_xml: str, setup: Setup, message: str) -> None:
    """Each guard of the fix refuses its broken spec or wiring with its message."""
    patches, text = setup(pre_xml)
    with contextlib.ExitStack() as stack:
        for name, value in patches.items():
            stack.enter_context(mock.patch.object(circuit_boxes, name, value))
        with pytest.raises(XmlEditError, match=message):
            circuit_boxes.fix(text)


# --- Stand point edge cases, on synthetic rooms ---


def _rooms_sub(hulls: list[Rect], waypoints: list[tuple[int, int]]) -> str:
    """A sub with the given hulls and walking waypoints."""
    return (
        '<Submarine name="Test">'
        + "".join(
            f'<Hull ID="{n}" rect="{",".join(str(v) for v in hull)}" />'
            for n, hull in enumerate(hulls, start=1)
        )
        + "".join(
            f'<WayPoint ID="{100 + n}" x="{x}" y="{y}" spawn="Path" />'
            for n, (x, y) in enumerate(waypoints)
        )
        + "</Submarine>"
    )


_ROOM: Rect = (0, 400, 400, 400)
_WIDE_ROOM: Rect = (0, 400, 600, 400)
_NEXT_ROOM: Rect = (400, 400, 400, 400)
# Centre 200,212: stand points at y 112.5 reach it from x 191..209 only.
_HIGH_BOX: Rect = (184, 228, 32, 32)
_MID_BOX: Rect = (184, 188, 32, 32)
# Centre -400,-187, 172.5 px above the ballast floor at -360.
_BALLAST_BOX: Rect = (-416, -171, 32, 32)
_BALLAST_LIKE: Rect = (-768, -104, 929, 256)
_FLOOR_SOLID: Rect = (100, 40, 200, 80)
# Centre 200,252: only in reach from the solid's top at y 40.
_RAISED_BOX: Rect = (184, 268, 32, 32)


@pytest.mark.parametrize(
    ("box", "hulls", "solids", "waypoints", "stand_y"),
    [
        (_HIGH_BOX, [_WIDE_ROOM], [], [(508, 112)], 112.5),  # 299 px: in range
        (_HIGH_BOX, [_WIDE_ROOM], [], [(510, 112)], None),  # 301 px: too far
        (_MID_BOX, [_ROOM, _NEXT_ROOM], [], [(380, 100)], 112.5),  # same hull
        (_MID_BOX, [_ROOM, _NEXT_ROOM], [], [(420, 100)], None),  # other hull only
        (_MID_BOX, [_ROOM, (0, 800, 400, 400)], [], [(200, 410)], None),  # deck above
        (
            (184, 80, 32, 32),
            [(0, 100, 400, 100)],
            [],
            [(200, 50)],
            None,
        ),  # hull too low
        (_BALLAST_BOX, [_BALLAST_LIKE], [], [(-400, -300)], -247.5),
        (_BALLAST_BOX, [circuit_boxes.BALLAST_HULL], [], [(-400, -300)], None),
        (_RAISED_BOX, [_ROOM], [], [(200, 100)], None),  # floor at the hull bottom
        (_RAISED_BOX, [_ROOM], [_FLOOR_SOLID], [(200, 100)], 152.5),  # raised floor
    ],
)
def test_stand_point_edge_cases(
    box: Rect,
    hulls: list[Rect],
    solids: list[Rect],
    waypoints: list[tuple[int, int]],
    stand_y: float | None,
) -> None:
    """Waypoint range, the waypoint's hull, the ballast skip and a raised floor."""
    stand = circuit_boxes.find_stand_point(
        box,
        hulls,
        solids,
        [(100 + n, x, y) for n, (x, y) in enumerate(waypoints)],
    )
    found = reach_from(ET.fromstring(_rooms_sub(hulls, waypoints)), solids, box)
    if stand_y is None:
        assert stand is None
        assert found is None
    else:
        assert stand is not None and stand.point[1] == stand_y
        assert found is not None and found[0][1] == stand_y
