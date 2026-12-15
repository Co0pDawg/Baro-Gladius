"""Fix E: pack two groups of loose logic parts into two unlocked circuit boxes.

Adapted from The Plague Rat's circuit box fix. Parts and outside devices are
matched by identifier and rect, never by ID. Nothing is deleted and no outside
device is re-wired: every existing wire keeps its ID. A wire between two moved
parts becomes the box's backing wire (`nodes` dropped, as the game saves a
contained wire); a wire from an outside device keeps its route and only its
part end moves to a box pin, with the same connection index `i`.

Box XML follows a game-saved box (`Content/Submarines/Humpback.sub`, item 296)
and the game source: components load before wires (`CircuitBox.cs:170-193`),
`backingitemid` is a `slot,index` pair in the box's own container
(`CircuitBoxWire.cs:56-79`, `CircuitBoxComponent.cs:48-56`), a backing wire is
connected From at index 0 and To at index 1 (`CircuitBoxWire.cs:128-129`), and a
`<link i="...">` names the wire end a pin holds (`Connection.cs:204-211, 431-437`).
"""

from __future__ import annotations

import collections
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
import re
from xml.sax.saxutils import escape as xml_escape

from tools.circuitbox import POWER_PINS, is_wire_item
from tools.fixes.pipe_valves import (
    _contained_ids,
    _parse_rect,
    _rect_inside,
    _rects_overlap,
    solid_structures,
)
from tools.xmltext import (
    IdAllocator,
    ItemBlock,
    XmlEditError,
    apply_replacements,
    build_wire_index,
    detect_newline,
    find_one,
    format_nodes,
    insert_items_before_closing,
    iter_item_blocks,
)

Rect = tuple[int, int, int, int]
PinKey = tuple[str, Rect, str]

BOX_WIDTH = 32
BOX_HEIGHT = 32
BOX_CLEARANCE_PX = 4
BALLAST_HULL: Rect = (-768, -104, 928, 256)

# Standing human, from `Content/Characters/Human/Ragdolls/HumanDefaultRagdoll.xml`:
# LimbScale and JointScale 0.5, ColliderHeightFromFloor 140, main collider
# Radius 30 and Height 110. Collider sizes scale by LimbScale
# (`PhysicsBody.cs:438-442`) and the floor gap by JointScale (`Ragdoll.cs:136`);
# a standing collider's centre sits Height/2 + Radius + ColliderHeightFromFloor
# above the floor (`Ragdoll.cs:1574, 1970`): 27.5 + 15 + 70 = 112.5 px.
HUMAN_RAGDOLL = {
    "LimbScale": 0.5,
    "JointScale": 0.5,
    "ColliderHeightFromFloor": 140.0,
    "Radius": 30.0,
    "Height": 110.0,
}
STAND_CENTRE_ABOVE_FLOOR = (
    HUMAN_RAGDOLL["Height"] * HUMAN_RAGDOLL["LimbScale"] / 2
    + HUMAN_RAGDOLL["Radius"] * HUMAN_RAGDOLL["LimbScale"]
    + HUMAN_RAGDOLL["ColliderHeightFromFloor"] * HUMAN_RAGDOLL["JointScale"]
)
# The body checked for headroom runs from the floor to the standing collider's
# top: 112.5 + 27.5 + 15 = 155 px. The collider is what collides with walls; a
# 225 px body (twice the centre height) would not fit the Gladius's own upper
# deck, where its Human spawn points stand (y 264 on the floor at y 152).
BODY_HEIGHT = (
    STAND_CENTRE_ABOVE_FLOOR
    + HUMAN_RAGDOLL["Height"] * HUMAN_RAGDOLL["LimbScale"] / 2
    + HUMAN_RAGDOLL["Radius"] * HUMAN_RAGDOLL["LimbScale"]
)
BODY_HALF_WIDTH = HUMAN_RAGDOLL["Radius"] * HUMAN_RAGDOLL["LimbScale"]
# `ItemPrefab.DefaultInteractDistance` is 120 (`ItemPrefab.cs:630`), checked in
# `Character.CanInteractWith` (`Character.cs:3163-3312`); keep a 20 px margin.
MAX_REACH_PX = 100.0
MAX_WAYPOINT_DISTANCE_PX = 300.0
COMP_CONTAINER_SLOTS = 64
WIRE_CONTAINER_SLOTS = 10
WIRE_CONTAINER_STACK = 32
MAX_BOX_PINS = 8
MAX_OUTSIDE_WIRES_PER_PIN = 5

GRID_DX = 360
GRID_DY = 320
IO_MARGIN_X = 480
LABEL_OFFSET_Y = 380

# Connection panel pin order of the game's `circuitbox` prefab
# (`Content/Items/Electricity/signalitems.xml`), as Humpback saves it.
_CIRCUITBOX_PANEL_PINS: tuple[tuple[str, str], ...] = (
    *(("input", f"signal_in{n}") for n in range(1, 9)),
    *(("output", f"signal_out{n}") for n in range(1, 9)),
    ("input", "signal_in0"),
    ("input", "signal_in9"),
    ("output", "signal_out0"),
    ("output", "signal_out9"),
)


@dataclass(frozen=True)
class BoxSpec:
    """Content-based specification of one circuit box to create.

    `input_labels` names every outside output pin that feeds a part, and
    `output_labels` every outside input pin a part drives; box pins are
    numbered in the order of these tables.
    """

    name: str
    summary: str
    rect: Rect
    hull: Rect
    parts: tuple[tuple[str, Rect], ...]
    input_labels: tuple[tuple[PinKey, str], ...]
    output_labels: tuple[tuple[PinKey, str], ...]


_BATTERY_RECTS: tuple[Rect, ...] = (
    (-301, 109, 59, 79),
    (-301, 45, 59, 79),
    (-301, -19, 59, 79),
)
_DUCT_RECTS: tuple[Rect, ...] = (
    (-16, -336, 32, 32),
    (-328, -336, 32, 32),
    (-640, -336, 32, 32),
)

BOX_SPECS: tuple[BoxSpec, ...] = (
    BoxSpec(
        name="Battery charge rate",
        summary="Sets each main battery's recharge rate to 100 minus its charge %.",
        rect=(-216, 44, BOX_WIDTH, BOX_HEIGHT),
        hull=(-656, 136, 496, 240),
        parts=(
            ("memorycomponent", (-224, 103, 15, 12)),
            ("subtractcomponent", (-207, 103, 15, 12)),
            ("memorycomponent", (-224, 87, 15, 12)),
            ("subtractcomponent", (-207, 87, 15, 12)),
            ("memorycomponent", (-224, 71, 15, 12)),
            ("subtractcomponent", (-207, 71, 15, 12)),
        ),
        input_labels=tuple(
            (("battery", rect, "charge_%"), f"Battery {n} charge %")
            for n, rect in enumerate(_BATTERY_RECTS, start=1)
        ),
        output_labels=tuple(
            (("battery", rect, "set_rate"), f"Battery {n} rate")
            for n, rect in enumerate(_BATTERY_RECTS, start=1)
        ),
    ),
    BoxSpec(
        name="Ballast control",
        summary="Drives the ballast pump and the ballast duct blocks from vertical "
        "speed and the ballast water level.",
        rect=(-216, 88, BOX_WIDTH, BOX_HEIGHT),
        hull=(-656, 136, 496, 240),
        parts=(
            ("memorycomponent", (-495, -345, 15, 12)),
            ("memorycomponent", (-479, -345, 15, 12)),
            ("multiplycomponent", (-479, -361, 15, 12)),
            ("addercomponent", (-495, -361, 15, 12)),
            ("subtractcomponent", (-432, -345, 15, 12)),
            ("subtractcomponent", (-432, -377, 15, 12)),
            ("floorcomponent", (-400, -344, 15, 14)),
            ("memorycomponent", (-400, -360, 15, 12)),
            ("multiplycomponent", (-400, -377, 15, 12)),
        ),
        input_labels=(
            (("navterminal", (625, 167, 192, 152), "velocity_y_out"), "Velocity Y"),
            (("waterdetector", (-352, -312, 24, 16), "water_%"), "Ballast water %"),
        ),
        output_labels=(
            (("pump", (-567, -232, 200, 96), "set_speed"), "Ballast pump speed"),
            *(
                (("ductblock", rect, "set_state"), "Duct blocks")
                for rect in _DUCT_RECTS
            ),
        ),
    ),
)


@dataclass(frozen=True)
class _WireEnd:
    """One end of a wire: the item, its pin name and kind, and the end index `i`."""

    item_id: int
    pin: str
    kind: str
    index: int


@dataclass(frozen=True)
class _OutsideWire:
    """A kept wire between an outside device pin and a moved part pin."""

    wire_id: int
    part_end: _WireEnd
    outside_end: _WireEnd
    prefab: str


@dataclass
class _BoxPlan:
    """Resolved construction plan for one circuit box."""

    spec: BoxSpec
    box_id: int
    parts: list[ItemBlock]
    cb_id: dict[int, int]
    # (pin, label, [outside wires]) in pin order.
    inputs: list[tuple[str, str, list[_OutsideWire]]] = field(default_factory=list)
    # (pin, label, (src part id, src pin, inside prefab), [outside wires]).
    outputs: list[tuple[str, str, tuple[int, str, str], list[_OutsideWire]]] = field(
        default_factory=list
    )
    # (wire id, prefab, from part id, from pin, to part id, to pin).
    internal: list[tuple[int, str, int, str, int, str]] = field(default_factory=list)

    @property
    def center(self) -> tuple[float, float]:
        """Return the box's centre in sub coordinates."""
        x, y, w, h = self.spec.rect
        return (x + w / 2.0, y - h / 2.0)

    def pin_wires(self) -> list[tuple[str, list[_OutsideWire]]]:
        """Return `(box pin, outside wires)` for every used input and output pin."""
        return [(pin, wires) for pin, _, wires in self.inputs] + [
            (pin, wires) for pin, _, _, wires in self.outputs
        ]


def _wire_ends(
    blocks: Sequence[ItemBlock],
) -> dict[int, list[_WireEnd]]:
    """Map each wire ID to its `_WireEnd`s, reading `i` from every `<link>`.

    Raises:
        XmlEditError: If a link lacks the `i` attribute.
    """
    ends: dict[int, list[_WireEnd]] = collections.defaultdict(list)
    for block in blocks:
        panel = block.elem.find("ConnectionPanel")
        if panel is None:
            continue
        for pin in panel:
            if pin.tag not in ("input", "output"):
                continue
            for link in pin.findall("link"):
                raw_w = link.get("w")
                raw_i = link.get("i")
                if raw_w is None or raw_i is None:
                    raise XmlEditError(
                        f"{block.identifier}#{block.item_id}.{pin.get('name')} has a "
                        "link without w or i"
                    )
                ends[int(raw_w)].append(
                    _WireEnd(block.item_id, pin.get("name") or "", pin.tag, int(raw_i))
                )
    return ends


def _walk_group(
    entry_ids: set[tuple[int, str]],
    ends_by_wire: Mapping[int, list[_WireEnd]],
    by_id: Mapping[int, ItemBlock],
) -> set[int]:
    """Collect the logic parts reached from outside pins through part-to-part wires.

    Starts from the items wired to the `entry_ids` pins, then follows every wire
    between two `*component` items.

    Args:
        entry_ids: Outside `(item_id, pin)` pins that border the group.
        ends_by_wire: Wire ends keyed by wire ID.
        by_id: Item blocks keyed by ID.

    Returns:
        IDs of the parts in the group.
    """
    peers: dict[int, set[int]] = collections.defaultdict(set)
    start: set[int] = set()
    for ends in ends_by_wire.values():
        if len(ends) != 2:
            continue
        a, b = ends
        for this, other in ((a, b), (b, a)):
            if (this.item_id, this.pin) in entry_ids:
                start.add(other.item_id)
            elif by_id[this.item_id].identifier.endswith("component") and by_id[
                other.item_id
            ].identifier.endswith("component"):
                peers[this.item_id].add(other.item_id)
    group: set[int] = set()
    queue = collections.deque(sorted(start))
    while queue:
        cur = queue.popleft()
        if cur in group:
            continue
        group.add(cur)
        queue.extend(sorted(peers[cur] - group))
    return group


@dataclass(frozen=True)
class StandPoint:
    """Where a standing crew member reaches a box from."""

    point: tuple[float, float]
    distance: float
    hull: Rect
    waypoint: tuple[int, int, int]


def path_waypoints(text: str) -> list[tuple[int, int, int]]:
    """List the main sub's walking waypoints as `(id, x, y)`.

    Keeps top-level `<WayPoint spawn="Path">` elements that are not on a ladder.

    Args:
        text: Submarine XML text.

    Returns:
        Waypoints in document order.
    """
    points: list[tuple[int, int, int]] = []
    for match in re.finditer(r"^  <WayPoint\b[^>]*>", text, re.M):
        attrs = dict(re.findall(r'\s([\w.]+)="([^"]*)"', match.group(0)))
        if attrs.get("spawn") != "Path" or attrs.get("ladders"):
            continue
        points.append((int(attrs["ID"]), int(attrs["x"]), int(attrs["y"])))
    return points


def _floor_y(hull: Rect, x: float, solids: Sequence[Rect]) -> float:
    """Return the walkable floor height at `x` in `hull`.

    The floor is the top of a solid structure that the hull's bottom edge runs
    through at `x`, or the hull's bottom edge when there is none.
    """
    bottom = hull[1] - hull[3]
    tops = [
        s[1]
        for s in solids
        if s[0] <= x <= s[0] + s[2] and s[1] - s[3] <= bottom <= s[1]
    ]
    return float(max([bottom, *tops]))


def _segment_hits_rect(
    a: tuple[float, float], b: tuple[float, float], rect: Rect
) -> bool:
    """Return True if segment `a`-`b` touches Barotrauma rect `(x, top, w, h)`."""
    x0, x1 = rect[0], rect[0] + rect[2]
    y0, y1 = rect[1] - rect[3], rect[1]
    lo, hi = 0.0, 1.0
    for start, delta, low, high in (
        (a[0], b[0] - a[0], x0, x1),
        (a[1], b[1] - a[1], y0, y1),
    ):
        if delta == 0:
            if not low <= start <= high:
                return False
            continue
        t0, t1 = (low - start) / delta, (high - start) / delta
        lo, hi = max(lo, min(t0, t1)), min(hi, max(t0, t1))
        if lo > hi:
            return False
    return True


def find_stand_point(
    box_rect: Rect,
    hulls: Sequence[Rect],
    solids: Sequence[Rect],
    waypoints: Sequence[tuple[int, int, int]],
) -> StandPoint | None:
    """Find the nearest point a standing crew member can open a box from.

    A stand point `(x, floor + 112.5)` qualifies when: it lies in a hull other
    than the ballast; a body `BODY_HEIGHT` tall and `2 * BODY_HALF_WIDTH` wide
    on that floor overlaps no solid structure; it is at most `MAX_REACH_PX`
    from the box centre; the line to the box centre crosses no solid
    structure (the game's visibility check, `Character.cs:3308-3312`); and a
    walking waypoint in the same hull is within `MAX_WAYPOINT_DISTANCE_PX`.
    Sloped or rotated structures count with their full rect.

    Args:
        box_rect: The box's rect.
        hulls: Every hull rect of the sub.
        solids: Rects of the solid structures.
        waypoints: Walking waypoints from `path_waypoints`.

    Returns:
        The nearest qualifying stand point, or `None`.
    """
    centre = (box_rect[0] + box_rect[2] / 2.0, box_rect[1] - box_rect[3] / 2.0)
    best: StandPoint | None = None
    for hull in hulls:
        if hull == BALLAST_HULL:
            continue
        x_lo = max(hull[0], int(centre[0] - MAX_REACH_PX))
        x_hi = min(hull[0] + hull[2], int(centre[0] + MAX_REACH_PX))
        for x in range(x_lo, x_hi + 1):
            floor = _floor_y(hull, x, solids)
            point = (float(x), floor + STAND_CENTRE_ABOVE_FLOOR)
            if not hull[1] - hull[3] <= point[1] <= hull[1]:
                continue
            dist = ((point[0] - centre[0]) ** 2 + (point[1] - centre[1]) ** 2) ** 0.5
            if dist > MAX_REACH_PX or (best is not None and dist >= best.distance):
                continue
            body = (
                round(x - BODY_HALF_WIDTH),
                round(floor + BODY_HEIGHT),
                round(2 * BODY_HALF_WIDTH),
                round(BODY_HEIGHT),
            )
            if any(_rects_overlap(body, s) for s in solids):
                continue
            if any(_segment_hits_rect(point, centre, s) for s in solids):
                continue
            near = [
                wp
                for wp in waypoints
                if hull[0] <= wp[1] <= hull[0] + hull[2]
                and hull[1] - hull[3] <= wp[2] <= hull[1]
                and ((wp[1] - x) ** 2 + (wp[2] - point[1]) ** 2) ** 0.5
                <= MAX_WAYPOINT_DISTANCE_PX
            ]
            if not near:
                continue
            nearest = min(
                near, key=lambda wp: (wp[1] - x) ** 2 + (wp[2] - point[1]) ** 2
            )
            best = StandPoint(point, dist, hull, nearest)
    return best


def _check_placement(
    spec: BoxSpec,
    hull_rects: Sequence[Rect],
    obstacles: Sequence[tuple[str, Rect]],
    solids: Sequence[tuple[int, str, Rect]],
    waypoints: Sequence[tuple[int, int, int]],
) -> None:
    """Raise unless the box sits in a dry hull, in reach, clear of items and walls.

    Raises:
        XmlEditError: On any broken placement rule.
    """
    rect = spec.rect
    label = f"Box {spec.name!r} at {rect}"
    if spec.hull == BALLAST_HULL:
        raise XmlEditError(f"{label}: the ballast hull is not a dry crew hull")
    if spec.hull not in hull_rects:
        raise XmlEditError(f"{label}: no Hull with rect {spec.hull}")
    if not _rect_inside(rect, spec.hull):
        raise XmlEditError(f"{label} is not inside its hull {spec.hull}")
    for name, other in obstacles:
        if _rects_overlap(rect, other, margin=BOX_CLEARANCE_PX):
            raise XmlEditError(
                f"{label} violates {BOX_CLEARANCE_PX} px clearance against {name}@{other}"
            )
    for solid_id, solid_identifier, solid_rect in solids:
        if _rects_overlap(rect, solid_rect):
            raise XmlEditError(
                f"{label} overlaps solid structure "
                f"{solid_identifier}#{solid_id}@{solid_rect}"
            )
    solid_rects = [s[2] for s in solids]
    if find_stand_point(rect, hull_rects, solid_rects, waypoints) is None:
        raise XmlEditError(
            f"{label} is out of reach: no stand point for a standing crew member"
        )


def _strip_holdable_attached(block_text: str) -> str:
    """Remove `Attached="..."` from a moved part's `<Holdable>`, as Humpback saves it."""
    holdable_re = re.compile(r"<Holdable\b(?:[^>\"']|\"[^\"]*\"|'[^']*')*>")
    matches = list(holdable_re.finditer(block_text))
    if len(matches) != 1:
        raise XmlEditError(f"Expected 1 <Holdable> tag, found {len(matches)}")
    match = matches[0]
    new_tag = re.sub(r'\sAttached="[^"]*"', "", match.group(0), count=1)
    return block_text[: match.start()] + new_tag + block_text[match.end() :]


def _rewrite_panel_links(
    block_text: str,
    pin_links: Mapping[str, Sequence[tuple[int, int]]],
    newline: str,
) -> str:
    """Replace every `<link>` in a `<ConnectionPanel>` with `pin_links`.

    Args:
        block_text: `<Item>` XML text.
        pin_links: `{pin_name: [(wire_id, end_index)]}`; other pins end up empty.
        newline: Line ending sequence.

    Returns:
        Updated `<Item>` XML text, links sorted by wire ID as the game saves them
        (`Connection.cs:450-456`).

    Raises:
        XmlEditError: If the panel is missing or ambiguous.
    """
    cp_re = re.compile(r"(<ConnectionPanel\b[^>]*>)(.*?)(</ConnectionPanel>)", re.S)
    cp_matches = list(cp_re.finditer(block_text))
    if len(cp_matches) != 1:
        raise XmlEditError(f"Expected 1 <ConnectionPanel>, found {len(cp_matches)}")
    cp_match = cp_matches[0]
    pin_re = re.compile(
        r'^(?P<indent>[ \t]*)<(?P<tag>input|output)\s+name="(?P<name>[^"]+)"'
        r"(?:\s*/>|>(?P<body>.*?)</(?P=tag)>)",
        re.M | re.S,
    )

    def _replace_pin(match: re.Match[str]) -> str:
        indent, tag, name = (
            match.group("indent"),
            match.group("tag"),
            match.group("name"),
        )
        entries = sorted(pin_links.get(name, ()))
        if not entries:
            return f'{indent}<{tag} name="{name}" />'
        lines = [f'{indent}  <link w="{wid}" i="{idx}" />' for wid, idx in entries]
        body = newline.join(lines)
        return f'{indent}<{tag} name="{name}">{newline}{body}{newline}{indent}</{tag}>'

    new_body = pin_re.sub(_replace_pin, cp_match.group(2))
    return block_text[: cp_match.start(2)] + new_body + block_text[cp_match.end(2) :]


def _strip_wire_nodes(block_text: str) -> str:
    """Drop the world-space `nodes` attribute from a wire that moves into a box."""
    wire_re = re.compile(r"<Wire\b(?:[^>\"']|\"[^\"]*\"|'[^']*')*>")
    matches = list(wire_re.finditer(block_text))
    if len(matches) != 1:
        raise XmlEditError(f"Expected 1 <Wire> tag, found {len(matches)}")
    match = matches[0]
    new_tag = re.sub(r'\snodes="[^"]*"', "", match.group(0))
    return block_text[: match.start()] + new_tag + block_text[match.end() :]


def _move_wire_end(block_text: str, end_index: int, point: tuple[float, float]) -> str:
    """Move node 0 (`end_index` 0) or the last node (1) of a wire to `point`.

    `nodes[0]` is the end at the wire's connection 0 (`Wire.cs:722-752`).

    Raises:
        XmlEditError: If the wire has fewer than two nodes.
    """
    match = re.search(r'<Wire\b[^>]*\snodes="([^"]*)"', block_text)
    if match is None:
        raise XmlEditError("Outside wire has no nodes")
    values = [float(tok) for tok in match.group(1).split(";") if tok]
    if len(values) < 4 or len(values) % 2:
        raise XmlEditError(f"Outside wire has malformed nodes {match.group(1)!r}")
    points = [(values[n], values[n + 1]) for n in range(0, len(values), 2)]
    points[0 if end_index == 0 else -1] = (round(point[0], 1), round(point[1], 1))
    start, end = match.span(1)
    return block_text[:start] + format_nodes(points) + block_text[end:]


def _grid_layout(
    part_ids: Sequence[int],
    internal: Sequence[tuple[int, str, int, str, int, str]],
) -> tuple[dict[int, tuple[int, int]], int, int, int]:
    """Lay parts out left to right in signal order on a grid inside the box.

    Returns:
        `(positions, min_x, max_x, max_y)` with one unique point per part.
    """
    preds: dict[int, set[int]] = {pid: set() for pid in part_ids}
    succs: dict[int, set[int]] = {pid: set() for pid in part_ids}
    for _, _, src, _, dst, _ in internal:
        if src != dst:
            preds[dst].add(src)
            succs[src].add(dst)
    order = {pid: idx for idx, pid in enumerate(part_ids)}
    remaining = set(part_ids)
    column: dict[int, int] = {}
    while remaining:
        ready = sorted(
            (pid for pid in remaining if not preds[pid] & remaining),
            key=lambda pid: order[pid],
        )
        if not ready:
            ready = [
                min(
                    remaining, key=lambda pid: (len(preds[pid] & remaining), order[pid])
                )
            ]
        for pid in ready:
            placed = [column[p] for p in preds[pid] if p in column]
            column[pid] = max(placed) + 1 if placed else 0
            remaining.remove(pid)
    # Pull constant sources (memory parts) next to their consumers.
    for pid in part_ids:
        if not preds[pid] and succs[pid]:
            nearest = min(column[s] for s in succs[pid])
            if nearest > 1:
                column[pid] = nearest - 1
    columns: dict[int, list[int]] = collections.defaultdict(list)
    for pid in part_ids:
        columns[column[pid]].append(pid)
    keys = sorted(columns)
    x_offset = -((len(keys) - 1) * GRID_DX) // 2
    positions: dict[int, tuple[int, int]] = {}
    max_y = 0
    for c_idx, key in enumerate(keys):
        nodes = columns[key]
        y_top = ((len(nodes) - 1) * GRID_DY) // 2
        max_y = max(max_y, y_top)
        for r_idx, pid in enumerate(nodes):
            positions[pid] = (x_offset + c_idx * GRID_DX, y_top - r_idx * GRID_DY)
    return positions, x_offset, x_offset + (len(keys) - 1) * GRID_DX, max_y


def _contained_attr(slots: Sequence[Sequence[int]], total: int) -> str:
    """Format an `<ItemContainer contained="...">` value (`,` slots, `;` stacks)."""
    if len(slots) > total:
        raise XmlEditError(f"Container overflow: {len(slots)} slots > {total}")
    return ",".join(
        ";".join(str(iid) for iid in slots[n]) if n < len(slots) else ""
        for n in range(total)
    )


def _render_box(
    plan: _BoxPlan,
    wire_slots: Sequence[Sequence[int]],
    cb_wires: Sequence[tuple[str, str, str, str, str, str]],
    newline: str,
) -> str:
    """Render one `<Item identifier="circuitbox">` block in game-saved form.

    Args:
        plan: The box plan.
        wire_slots: Backing wire IDs per wire-container slot.
        cb_wires: `(backingitemid, prefab, from_name, from_target, to_name,
            to_target)` per `<Wire>`, in order.
        newline: Line ending sequence.

    Returns:
        The `<Item>` block text.
    """
    bx, by, bw, bh = plan.spec.rect
    part_ids = [b.item_id for b in plan.parts]
    positions, min_x, max_x, max_y = _grid_layout(part_ids, plan.internal)
    if len(set(positions.values())) != len(positions):
        raise XmlEditError(f"Box {plan.spec.name!r} has stacked components")
    panel_links: dict[str, list[tuple[int, int]]] = collections.defaultdict(list)
    for pin, wires in plan.pin_wires():
        panel_links[pin].extend((w.wire_id, w.part_end.index) for w in wires)

    lines = [
        f'  <Item name="" identifier="circuitbox" ID="{plan.box_id}" '
        f'markedfordeconstruction="false" rect="{bx},{by},{bw},{bh}" '
        'NonInteractable="False" NonPlayerTeamInteractable="False" AllowSwapping="True" '
        'Rotation="0" ImpactTolerance="0" ImpactDamage="0" ImpactDamageProbability="1" '
        'Scale="0.5" SpriteColor="255,255,255,255" InventoryIconColor="255,255,255,255" '
        'ContainerColor="255,255,255,255" OffsetOnSelectedMultiplier="1" '
        'HasBeenInstantiatedOnce="True" InvulnerableToDamage="False" Tags="smallitem" '
        'DisplaySideBySideWhenLinked="False" DisallowedUpgrades="" SpriteDepth="0.84" '
        'HiddenInGame="False" conditionpercentage="100">',
        '    <Holdable Attached="True" DisallowAttachingOverTags="" '
        'DisallowAttachingOverSize="0,0" EquipRotationDegrees="90" '
        'EquipRotationDuration="0.15" SpriteDepthWhenDropped="0.55" '
        'MsgWhenDropped="ItemMsgPickupSelect" CanBeUnheld="True" PickingTime="5" '
        'CanBePicked="True" LockGuiFramePosition="False" GuiFrameOffset="0,0" '
        'AllowInGameEditing="True" Msg="ItemMsgDetachWrench">',
        '      <requireditem items="deattachtool,wrench" type="Equipped" '
        'characterinventoryslottype="None" optional="false" ignoreineditor="false" '
        'excludebroken="true" requireempty="false" excludefullcondition="false" '
        'targetslot="-1" allowvariants="true" rotation="0" setactive="false" '
        'excludedidentifiers="multitool" />',
        "    </Holdable>",
        '    <ConnectionPanel Locked="False" PickingTime="0" CanBePicked="False" '
        'LockGuiFramePosition="False" GuiFrameOffset="0,0" AllowInGameEditing="True" '
        'Msg="ItemMsgRewireScrewdriver">',
        '      <requireditem items="screwdriver" type="Equipped" '
        'characterinventoryslottype="None" optional="false" ignoreineditor="false" '
        'excludebroken="true" requireempty="false" excludefullcondition="false" '
        'targetslot="-1" allowvariants="true" rotation="0" setactive="false" />',
    ]
    for tag, pin_name in _CIRCUITBOX_PANEL_PINS:
        links = sorted(panel_links.get(pin_name, ()))
        if not links:
            lines.append(f'      <{tag} name="{pin_name}" />')
            continue
        lines.append(f'      <{tag} name="{pin_name}">')
        lines.extend(f'        <link w="{wid}" i="{idx}" />' for wid, idx in links)
        lines.append(f"      </{tag}>")
    lines.append("    </ConnectionPanel>")
    comp_slots = [[pid] for pid in part_ids]
    for slots, total in (
        (comp_slots, COMP_CONTAINER_SLOTS),
        (wire_slots, WIRE_CONTAINER_SLOTS),
    ):
        lines.append(
            '    <ItemContainer QuickUseMovesItemsInside="False" ContainableRestrictions="" '
            'AutoFill="True" PickingTime="0" CanBePicked="False" '
            'LockGuiFramePosition="False" GuiFrameOffset="0,0" AllowInGameEditing="True" '
            f'Msg="" contained="{_contained_attr(slots, total)}" ExtraStackSize="0" />'
        )
    lines.append(
        '    <CircuitBox Locked="False" PickingTime="0" CanBePicked="False" '
        'LockGuiFramePosition="False" GuiFrameOffset="0,0" AllowInGameEditing="True" '
        'Msg="ItemMsgInteractSelect">'
    )
    lines.append(
        '      <requireditem items="idcard" type="Picked" '
        'characterinventoryslottype="None" optional="false" ignoreineditor="true" '
        'excludebroken="true" requireempty="false" excludefullcondition="false" '
        'targetslot="-1" allowvariants="true" rotation="0" setactive="false" '
        'msg="itemmsgunauthorizedaccess" />'
    )
    for node, x_pos, pins in (
        ("InputNode", min_x - IO_MARGIN_X, [(p, lbl) for p, lbl, _ in plan.inputs]),
        (
            "OutputNode",
            max_x + IO_MARGIN_X,
            [(p, lbl) for p, lbl, _, _ in plan.outputs],
        ),
    ):
        lines.append(f'      <{node} pos="{x_pos},0">')
        lines.extend(
            f'        <ConnectionLabelOverride name="{pin}" value="{xml_escape(lbl)}" />'
            for pin, lbl in pins
        )
        lines.append(f"      </{node}>")
    # Every <Component> before every <Wire> (CircuitBox.cs:170-193).
    for slot_idx, pid in enumerate(part_ids):
        cx, cy = positions[pid]
        lines.append(
            f'      <Component id="{plan.cb_id[pid]}" position="{cx},{cy}" '
            f'backingitemid="{slot_idx},0" usedresource="fpgacircuit" />'
        )
    for wire_idx, (backing, prefab, f_name, f_tgt, t_name, t_tgt) in enumerate(
        cb_wires
    ):
        lines.append(
            f'      <Wire id="{wire_idx}" backingitemid="{backing}" prefab="{prefab}">'
        )
        lines.append(f'        <From name="{f_name}" target="{f_tgt}" />')
        lines.append(f'        <To name="{t_name}" target="{t_tgt}" />')
        lines.append("      </Wire>")
    lines.append(
        f'      <Label id="0" color="#7ED3E0" position="0,{max_y + LABEL_OFFSET_Y}" '
        f'size="1600,220" header="{xml_escape(plan.spec.name)}" '
        f'body="{xml_escape(plan.spec.summary)}" />'
    )
    lines.append("    </CircuitBox>")
    lines.append("    <itemstats />")
    lines.append("  </Item>")
    return newline.join(lines)


def _label_rank(
    table: Sequence[tuple[PinKey, str]], block: ItemBlock, pin: str
) -> tuple[int, str]:
    """Return `(rank, label)` of an outside pin in a label table.

    Raises:
        XmlEditError: If the pin is not in the table.
    """
    key = (block.identifier, block.rect, pin)
    for rank, (match_key, label) in enumerate(table):
        if match_key == key:
            return rank, label
    raise XmlEditError(
        f"Outside pin {block.identifier}@{block.rect}.{pin} is not in the box's labels"
    )


def _plan_box(
    spec: BoxSpec,
    box_id: int,
    blocks: Sequence[ItemBlock],
    by_id: Mapping[int, ItemBlock],
    contained: set[int],
    wires_by_id: Mapping[int, ItemBlock],
    ends_by_wire: Mapping[int, list[_WireEnd]],
) -> _BoxPlan:
    """Resolve one box's parts, its pins and its internal wires.

    Raises:
        XmlEditError: If a part is missing, contained, or wired to anything
            other than its group and the labelled outside pins, or a pin limit
            is exceeded.
    """
    parts = [
        find_one(
            blocks, identifier=idf, rect=rect, label=f"{spec.name} part {idf}@{rect}"
        )
        for idf, rect in spec.parts
    ]
    part_ids = {b.item_id for b in parts}
    for part in parts:
        if part.item_id in contained:
            raise XmlEditError(f"{spec.name} part #{part.item_id} is already contained")

    entry: set[tuple[int, str]] = set()
    for (idf, rect, pin), _ in (*spec.input_labels, *spec.output_labels):
        device = find_one(blocks, identifier=idf, rect=rect, label=f"{spec.name} {idf}")
        entry.add((device.item_id, pin))
    group = _walk_group(entry, ends_by_wire, by_id)
    if group != part_ids:
        found = sorted(f"{by_id[i].identifier}@{by_id[i].rect}" for i in group)
        raise XmlEditError(
            f"{spec.name}: wires from its outside pins reach {len(group)} parts "
            f"{found}, not the {len(part_ids)} listed"
        )

    plan = _BoxPlan(
        spec=spec,
        box_id=box_id,
        parts=parts,
        cb_id={b.item_id: n for n, b in enumerate(parts)},
    )
    in_groups: dict[tuple[int, str], list[_OutsideWire]] = collections.defaultdict(list)
    out_groups: dict[tuple[int, str], list[_OutsideWire]] = collections.defaultdict(
        list
    )
    for wid in sorted(ends_by_wire):
        ends = ends_by_wire[wid]
        touching = [e for e in ends if e.item_id in part_ids]
        if not touching:
            continue
        if len(ends) != 2 or wid not in wires_by_id:
            raise XmlEditError(f"{spec.name}: wire #{wid} does not have two ends")
        if any(e.pin in POWER_PINS for e in ends):
            raise XmlEditError(f"{spec.name}: wire #{wid} carries power")
        prefab = wires_by_id[wid].identifier
        if len(touching) == 2:
            src, dst = sorted(ends, key=lambda e: e.kind != "output")
            if (src.kind, dst.kind) != ("output", "input"):
                raise XmlEditError(f"{spec.name}: wire #{wid} is not output to input")
            plan.internal.append(
                (wid, prefab, src.item_id, src.pin, dst.item_id, dst.pin)
            )
            continue
        part_end = touching[0]
        outside_end = ends[1] if ends[0] is part_end else ends[0]
        if (outside_end.item_id, outside_end.pin) not in entry:
            raise XmlEditError(
                f"{spec.name}: wire #{wid} leads to unlisted "
                f"{by_id[outside_end.item_id].identifier}.{outside_end.pin}"
            )
        wire = _OutsideWire(wid, part_end, outside_end, prefab)
        if part_end.kind == "input":
            in_groups[(outside_end.item_id, outside_end.pin)].append(wire)
        else:
            out_groups[(part_end.item_id, part_end.pin)].append(wire)

    ranked_in = sorted(
        in_groups.items(),
        key=lambda kv: _label_rank(spec.input_labels, by_id[kv[0][0]], kv[0][1])[0],
    )
    for n, ((src_id, src_pin), wires) in enumerate(ranked_in, start=1):
        _, label = _label_rank(spec.input_labels, by_id[src_id], src_pin)
        plan.inputs.append((f"signal_in{n}", label, wires))

    def _out_rank(wires: Sequence[_OutsideWire]) -> tuple[int, str]:
        return min(
            _label_rank(
                spec.output_labels, by_id[w.outside_end.item_id], w.outside_end.pin
            )
            for w in wires
        )

    ranked_out = sorted(out_groups.items(), key=lambda kv: _out_rank(kv[1]))
    for n, ((src_id, src_pin), wires) in enumerate(ranked_out, start=1):
        plan.outputs.append(
            (
                f"signal_out{n}",
                _out_rank(wires)[1],
                (src_id, src_pin, wires[0].prefab),
                wires,
            )
        )

    if len(plan.inputs) > MAX_BOX_PINS or len(plan.outputs) > MAX_BOX_PINS:
        raise XmlEditError(
            f"{spec.name} needs {len(plan.inputs)} inputs and {len(plan.outputs)} "
            f"outputs > {MAX_BOX_PINS}"
        )
    for pin, wires in plan.pin_wires():
        if len(wires) > MAX_OUTSIDE_WIRES_PER_PIN:
            raise XmlEditError(
                f"{spec.name} pin {pin} needs {len(wires)} wires "
                f"> {MAX_OUTSIDE_WIRES_PER_PIN}"
            )
    return plan


def fix(text: str) -> str:
    """Apply Fix E: move the two part groups into two unlocked circuit boxes.

    Args:
        text: Submarine XML text after Fixes A-D.

    Returns:
        Updated XML text with two new `circuitbox` items and an unchanged
        flattened connection graph.

    Raises:
        XmlEditError: If a circuit box already exists, a part is missing or
            already contained, the wiring differs from the spec, a pin or
            container limit is exceeded, or a box placement rule is broken.
    """
    nl = detect_newline(text)
    blocks = iter_item_blocks(text)
    by_id = {b.item_id: b for b in blocks}
    for block in blocks:
        if block.identifier == "circuitbox":
            raise XmlEditError(f"Fix E already applied: circuit box at {block.xy}")
    contained = _contained_ids(blocks)
    wires_by_id, _ = build_wire_index(blocks)
    ends_by_wire = _wire_ends(blocks)

    alloc = IdAllocator(text)
    plans: list[_BoxPlan] = []
    moved: set[int] = set()
    for spec in BOX_SPECS:
        plan = _plan_box(
            spec, alloc.next_id(), blocks, by_id, contained, wires_by_id, ends_by_wire
        )
        ids = {b.item_id for b in plan.parts}
        if ids & moved:
            raise XmlEditError(f"{spec.name} shares parts with another box")
        moved |= ids
        plans.append(plan)

    hull_rects = [
        _parse_rect(raw)
        for raw in re.findall(r'^  <Hull\b[^>]*?\srect="([^"]*)"', text, re.M)
    ]
    waypoints = path_waypoints(text)
    solids = solid_structures(text)
    obstacles = [
        (f"{b.identifier}#{b.item_id}", b.rect)
        for b in blocks
        if b.item_id not in contained
        and b.item_id not in moved
        and not is_wire_item(b.elem)
    ]
    for n, plan in enumerate(plans):
        others = [(f"circuitbox {p.spec.name!r}", p.spec.rect) for p in plans[:n]]
        _check_placement(
            plan.spec, hull_rects, [*obstacles, *others], solids, waypoints
        )

    replacements: list[tuple[int, int, str]] = []
    new_blocks: list[str] = []
    part_links: dict[int, dict[str, list[tuple[int, int]]]] = collections.defaultdict(
        lambda: collections.defaultdict(list)
    )
    for plan in plans:
        wire_slots: list[list[int]] = []
        slot_prefabs: list[str] = []
        cb_wires: list[tuple[str, str, str, str, str, str]] = []
        for pin, _, wires in plan.inputs:
            for w in wires:
                cb_wires.append(
                    (
                        "",
                        w.prefab,
                        pin,
                        "",
                        w.part_end.pin,
                        str(plan.cb_id[w.part_end.item_id]),
                    )
                )
        for wid, prefab, src, src_pin, dst, dst_pin in plan.internal:
            # A container slot stacks one identifier only (`Inventory.cs:60`).
            slot = next(
                (
                    n
                    for n, p in enumerate(slot_prefabs)
                    if p == prefab and len(wire_slots[n]) < WIRE_CONTAINER_STACK
                ),
                None,
            )
            if slot is None:
                slot = len(wire_slots)
                wire_slots.append([])
                slot_prefabs.append(prefab)
            wire_slots[slot].append(wid)
            part_links[src][src_pin].append((wid, 0))
            part_links[dst][dst_pin].append((wid, 1))
            cb_wires.append(
                (
                    f"{slot},{len(wire_slots[slot]) - 1}",
                    prefab,
                    src_pin,
                    str(plan.cb_id[src]),
                    dst_pin,
                    str(plan.cb_id[dst]),
                )
            )
            wblk = wires_by_id[wid]
            replacements.append((wblk.start, wblk.end, _strip_wire_nodes(wblk.text)))
        for pin, _, (src, src_pin, prefab), _ in plan.outputs:
            cb_wires.append(("", prefab, src_pin, str(plan.cb_id[src]), pin, ""))
        for _, wires in plan.pin_wires():
            for w in wires:
                wblk = wires_by_id[w.wire_id]
                replacements.append(
                    (
                        wblk.start,
                        wblk.end,
                        _move_wire_end(wblk.text, w.part_end.index, plan.center),
                    )
                )
        new_blocks.append(_render_box(plan, wire_slots, cb_wires, nl))

    for item_id in sorted(moved):
        blk = by_id[item_id]
        updated = _strip_holdable_attached(blk.text)
        updated = _rewrite_panel_links(updated, part_links.get(item_id, {}), nl)
        replacements.append((blk.start, blk.end, updated))

    patched = apply_replacements(text, replacements)
    return insert_items_before_closing(patched, new_blocks)
