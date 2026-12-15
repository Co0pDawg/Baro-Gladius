"""Fix F: the 19 long diagonal wires follow the wire channels in right angles."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
import random
import re
import xml.etree.ElementTree as ET

import pytest

from tools import build, check
from tools.fixes import ALL_FIXES, wire_channels
from tools.xmltext import (
    XmlEditError,
    apply_replacements,
    build_wire_index,
    iter_item_blocks,
    set_wire_nodes,
)

Point = tuple[float, float]

# HEAD's build before Fix F (Fixes A-E) has this checkval.
PRE_F_CHECKVAL = "1422841194"
BOX_WIRE_IDS = {549, 862, 867, 868, 869, 1291, 1418}  # left diagonal by Fix E
LIGHT_WIRE_IDS = {769, 773}  # emergency lights
DOOR_WIRE_IDS = {380, 381, 412, 413, 1344, 1345, 1360, 1361, 1376, 1377}
EXPECTED_IDS = BOX_WIRE_IDS | LIGHT_WIRE_IDS | DOOR_WIRE_IDS
LONG_WIRE_IDS = BOX_WIRE_IDS | LIGHT_WIRE_IDS
MIN_CHANNEL_SHARE = 0.6
# No vertical channel runs within 160 px of the duct block at (0,-344) between
# y=-344 and -136, and the row at y=-344 stops at x=-216, so its cheapest path
# rises 208 px off channel; with the 40 px stub every box wire has from the
# -160 column to the box at -200, 368 of its 616 px lie on a channel (59.7%).
LOW_SHARE_WIRES = {868: 0.597}


@pytest.fixture(scope="module")
def pre_xml(base_xml: str, game_dir: Path) -> str:
    """Return the build without Fix F."""
    return build.build_xml(base_xml, skip=("wire_channels",))


def _raw_nodes(xml_text: str) -> dict[int, list[str]]:
    """Map each main-sub wire ID to its raw `nodes` tokens."""
    out: dict[int, list[str]] = {}
    for block in wire_channels.main_sub_blocks(xml_text):
        wire = block.elem.find("Wire")
        if wire is not None and wire.get("nodes"):
            out[block.item_id] = (wire.get("nodes") or "").split(";")
    return out


def _points(tokens: Sequence[str]) -> list[Point]:
    values = [float(tok) for tok in tokens]
    return list(zip(values[::2], values[1::2], strict=True))


def _blank(xml_text: str, ids: set[int]) -> str:
    """Blank the root `checkval` and the `nodes` values of the wires in `ids`."""
    spans = []
    for block in iter_item_blocks(xml_text):
        if block.item_id in ids:
            match = re.search(r'<Wire\b[^>]*\snodes="([^"]*)"', block.text)
            assert match is not None
            spans.append((block.start + match.start(1), block.start + match.end(1), ""))
    assert len(spans) == len(ids)
    blanked = apply_replacements(xml_text, spans)
    return re.sub(r'checkval="\d*"', 'checkval=""', blanked, count=1)


def _channels(pre_xml: str) -> tuple[set[tuple[float, float, float]], ...]:
    """Return the horizontal and vertical 80 px+ segments of the other wires."""
    horizontal, vertical = set(), set()
    for wid, tokens in _raw_nodes(pre_xml).items():
        if wid in EXPECTED_IDS:
            continue
        pts = _points(tokens)
        for (x0, y0), (x1, y1) in zip(pts, pts[1:], strict=False):
            if y0 == y1 and abs(x1 - x0) >= 80:
                horizontal.add((y0, min(x0, x1), max(x0, x1)))
            if x0 == x1 and abs(y1 - y0) >= 80:
                vertical.add((x0, min(y0, y1), max(y0, y1)))
    return horizontal, vertical


def channel_share(path: Sequence[Point], pre_xml: str) -> float:
    """Return the share of the path's length that lies on a channel."""
    horizontal, vertical = _channels(pre_xml)
    total = on = 0.0
    for p, q in zip(path, path[1:], strict=False):
        if p[1] == q[1]:
            lo, hi = sorted((p[0], q[0]))
            spans = [(max(lo, a), min(hi, b)) for y, a, b in horizontal if y == p[1]]
        else:
            lo, hi = sorted((p[1], q[1]))
            spans = [(max(lo, a), min(hi, b)) for x, a, b in vertical if x == p[0]]
        covered, reach = 0.0, lo
        for a, b in sorted(s for s in spans if s[1] > s[0]):
            covered += max(0.0, b - max(a, reach))
            reach = max(reach, b)
        total += hi - lo
        on += covered
    return on / total


def _corner_end_index(xml_text: str, wid: int) -> int:
    """Return the node index (0 or -1) of the wire end on the `orcomponent`."""
    blocks = wire_channels.main_sub_blocks(xml_text)
    _, ends = build_wire_index(blocks)
    found = []
    for item, pin_name, _ in ends[wid]:
        if item.identifier == "orcomponent":
            for pin in item.elem.iter():
                if pin.get("name") == pin_name:
                    found += [
                        link.get("i")
                        for link in pin.iter("link")
                        if link.get("w") == str(wid)
                    ]
    assert found in (["0"], ["1"]), wid
    return 0 if found == ["0"] else -1


def verify_fix_f(xml_text: str, pre_xml: str) -> None:
    """Assert the 19 wires are rerouted in right angles and nothing else changed."""
    before, after = _raw_nodes(pre_xml), _raw_nodes(xml_text)
    changed = {wid for wid in before if before[wid] != after.get(wid)}
    assert changed == EXPECTED_IDS, (
        f"changed wires differ: {sorted(changed ^ EXPECTED_IDS)}"
    )
    assert _blank(xml_text, EXPECTED_IDS) == _blank(pre_xml, EXPECTED_IDS)
    for wid in sorted(EXPECTED_IDS):
        old, new = before[wid], after[wid]
        assert new[:2] == old[:2] and new[-2:] == old[-2:], f"#{wid} end moved"
        pts = _points(new)
        assert len(pts) >= 2
        for p, q in zip(pts, pts[1:], strict=False):
            assert p != q, f"#{wid} zero-length segment at {p}"
            assert p[0] == q[0] or p[1] == q[1], f"#{wid} diagonal {p} -> {q}"
        for p, m, q in zip(pts, pts[1:], pts[2:], strict=False):
            assert not (p[0] == m[0] == q[0] or p[1] == m[1] == q[1]), (
                f"#{wid} middle point {m} is not a corner"
            )
        if wid in DOOR_WIRE_IDS:
            own = pts[_corner_end_index(xml_text, wid)]
            other = pts[-1] if own == pts[0] else pts[0]
            assert pts == [pts[0], (own[0], other[1]), pts[-1]], f"#{wid}"
        else:
            share = channel_share(pts, pre_xml)
            floor = LOW_SHARE_WIRES.get(wid, MIN_CHANNEL_SHARE)
            assert share >= floor, f"#{wid} only {share:.1%} on a channel"
    failures, _ = check.check_xml(xml_text)
    assert failures == []


def _set_nodes(xml_text: str, wid: int, nodes: Sequence[Point]) -> str:
    for block in iter_item_blocks(xml_text):
        if block.item_id == wid:
            return apply_replacements(
                xml_text, [(block.start, block.end, set_wire_nodes(block.text, nodes))]
            )
    raise AssertionError(f"no wire #{wid}")


def test_pre_f_build_is_heads_build(pre_xml: str) -> None:
    """Skipping Fix F gives the Fix A-E build every comparison here uses."""
    assert ET.fromstring(pre_xml).get("checkval") == PRE_F_CHECKVAL


def test_fix_f_runs_last() -> None:
    """Fix F runs after the circuit boxes, which leave seven of its wires diagonal."""
    assert [name for name, _ in ALL_FIXES][-2:] == ["circuit_boxes", "wire_channels"]


def test_selection_is_the_19_wires(base_xml: str, pre_xml: str) -> None:
    """Geometry selects exactly the 19 wires: 12 from the base, 7 from Fix E."""
    selected = wire_channels.select_wires(wire_channels.main_sub_blocks(pre_xml))
    assert len(selected) == wire_channels.EXPECTED_WIRES == 19
    assert {block.item_id for block in selected} == EXPECTED_IDS
    in_base = wire_channels.select_wires(wire_channels.main_sub_blocks(base_xml))
    assert {block.item_id for block in in_base} == LIGHT_WIRE_IDS | DOOR_WIRE_IDS


def test_main_sub_blocks_stop_before_the_drone(built_xml: str) -> None:
    """The fix never reads an item of the `<LinkedSubmarine>`."""
    limit = built_xml.index("\n  <LinkedSubmarine")
    blocks = wire_channels.main_sub_blocks(built_xml)
    assert blocks and all(block.end <= limit for block in blocks)
    assert len(blocks) == 667


def test_fix_f(built_xml: str, pre_xml: str) -> None:
    """The built sub and a fresh run of the fix both pass `verify_fix_f`."""
    verify_fix_f(built_xml, pre_xml)
    verify_fix_f(wire_channels.fix(pre_xml), pre_xml)


def test_fix_f_door_wires_have_one_corner(built_xml: str) -> None:
    """Each door wire goes down from its `orcomponent`, then across, sharing the drop."""
    nodes = _raw_nodes(built_xml)
    for wid in DOOR_WIRE_IDS:
        assert len(nodes[wid]) == 6, wid
    assert ";".join(nodes[380]) == "952;33.5;952;-177;993;-177"
    assert ";".join(nodes[381]) == "952;33.5;952;-177;928;-177"


def test_fix_f_channel_shares(built_xml: str, pre_xml: str) -> None:
    """Every long wire has 60% of its length on a channel, except duct block 868."""
    nodes = _raw_nodes(built_xml)
    shares = {wid: channel_share(_points(nodes[wid]), pre_xml) for wid in LONG_WIRE_IDS}
    assert {wid for wid, s in shares.items() if s < MIN_CHANNEL_SHARE} == {868}
    assert shares[868] == pytest.approx(368 / 616)


def test_fix_f_is_deterministic(pre_xml: str) -> None:
    """The same input gives the same output, whatever order the channels come in."""
    first = wire_channels.fix(pre_xml)
    assert wire_channels.fix(pre_xml) == first
    blocks = wire_channels.main_sub_blocks(pre_xml)
    horizontal, vertical = wire_channels.channels(blocks, EXPECTED_IDS)
    rng = random.Random(7)
    for wid in sorted(LONG_WIRE_IDS):
        pts = _points(_raw_nodes(pre_xml)[wid])
        expected = wire_channels.route(horizontal, vertical, pts[0], pts[-1])
        for _ in range(3):
            h, v = list(horizontal), list(vertical)
            rng.shuffle(h)
            rng.shuffle(v)
            assert wire_channels.route(h, v, pts[0], pts[-1]) == expected, wid


def test_fix_f_count_guard_raises(pre_xml: str) -> None:
    """One wire fewer or more than 19 raises, and so does a second run."""
    straight = _set_nodes(pre_xml, 380, [(952, 33.5), (952, -177), (993, -177)])
    with pytest.raises(XmlEditError, match=r"expected '19', found 18"):
        wire_channels.fix(straight)
    blocks = wire_channels.main_sub_blocks(pre_xml)
    _, ends = build_wire_index(blocks)
    other = next(
        b
        for b in blocks
        if b.item_id not in EXPECTED_IDS
        and len(ends.get(b.item_id, [])) == 2
        and wire_channels.wire_points(b)
    )
    pts = wire_channels.wire_points(other) or []
    bent = _set_nodes(
        pre_xml, other.item_id, [pts[0], (pts[0][0] + 200, pts[0][1] + 200), pts[-1]]
    )
    with pytest.raises(XmlEditError, match=r"expected '19', found 20"):
        wire_channels.fix(bent)
    with pytest.raises(XmlEditError, match="already applied"):
        wire_channels.fix(wire_channels.fix(pre_xml))


def test_fix_f_short_wire_needs_an_orcomponent_end(pre_xml: str) -> None:
    """A short wire with no `orcomponent` end raises instead of guessing a corner."""
    mutant = pre_xml.replace(
        'identifier="orcomponent" ID="52"', 'identifier="andcomponent" ID="52"', 1
    )
    assert mutant != pre_xml
    with pytest.raises(
        XmlEditError, match=r"#380: expected one orcomponent end, found 0"
    ):
        wire_channels.fix(mutant)


@pytest.mark.parametrize(
    ("path", "message"),
    [
        ([(0.0, 0.0), (10.0, 10.0)], "Diagonal segment"),
        ([(0.0, 0.0), (0.0, 0.0), (0.0, 10.0)], "Zero-length segment"),
        ([(0.0, 0.0), (0.0, 5.0), (0.0, 10.0)], "is not a corner"),
        ([(0.0, 0.0), (0.0, 10.0), (0.0, 5.0)], "is not a corner"),
        ([(0.0, 0.0)], "fewer than two points"),
    ],
)
def test_check_path_rejects_bad_paths(path: list[Point], message: str) -> None:
    """Diagonals, zero-length steps, straight-through points and doubling back fail."""
    with pytest.raises(XmlEditError, match=message):
        wire_channels.check_path(path)


def test_simplify_drops_straight_and_backtracking_points() -> None:
    """`simplify` keeps only corners, even after a step back along the same line."""
    path = [(0.0, 0.0), (0.0, 5.0), (0.0, 10.0), (0.0, 7.0), (4.0, 7.0), (4.0, 7.0)]
    assert wire_channels.simplify(path) == [(0.0, 0.0), (0.0, 7.0), (4.0, 7.0)]
    wire_channels.check_path(wire_channels.simplify(path))


# --- Mutants: each must fail `verify_fix_f` ---


def test_mutant_f_without_fix_fails_verify(pre_xml: str) -> None:
    """The build without Fix F fails `verify_fix_f`."""
    with pytest.raises(AssertionError):
        verify_fix_f(pre_xml, pre_xml)


def test_mutant_f_one_wire_reverted(built_xml: str, pre_xml: str) -> None:
    """Putting one wire's old diagonal path back fails `verify_fix_f`."""
    mutant = _set_nodes(built_xml, 769, _points(_raw_nodes(pre_xml)[769]))
    with pytest.raises(AssertionError, match=r"changed wires differ: \[769\]"):
        verify_fix_f(mutant, pre_xml)


def test_mutant_f_corner_moved_off_axis(built_xml: str, pre_xml: str) -> None:
    """Nudging one corner of a rerouted wire makes a diagonal and fails."""
    pts = _points(_raw_nodes(built_xml)[549])
    pts[2] = (pts[2][0] + 20, pts[2][1] + 20)
    with pytest.raises(AssertionError, match="diagonal"):
        verify_fix_f(_set_nodes(built_xml, 549, pts), pre_xml)


def test_mutant_f_end_moved(built_xml: str, pre_xml: str) -> None:
    """Moving a rerouted wire's end node fails `verify_fix_f`."""
    pts = _points(_raw_nodes(built_xml)[1418])
    pts[-1] = (pts[-1][0], pts[-1][1] - 8)
    with pytest.raises(AssertionError, match="end moved"):
        verify_fix_f(_set_nodes(built_xml, 1418, pts), pre_xml)


def test_mutant_f_other_wire_changed(built_xml: str, pre_xml: str) -> None:
    """Changing any wire outside the 19 fails `verify_fix_f`."""
    other = min(wid for wid in _raw_nodes(pre_xml) if wid not in EXPECTED_IDS)
    pts = _points(_raw_nodes(built_xml)[other])
    pts[0] = (pts[0][0] + 1, pts[0][1])
    with pytest.raises(AssertionError):
        verify_fix_f(_set_nodes(built_xml, other, pts), pre_xml)
