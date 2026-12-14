"""Fix D: add a pipe valve that closes off the ballast pump.

The valve and the ballast pump link each other, as vanilla links a valve to a pump
on its own: Orca's valve 681 has `linked="247"` and pump 247 has `linked="681"`
(`Content/Submarines/Orca.sub`, gunzipped, line 3584). The item XML is the valve
from the game's `Content/Items/Assemblies/WeakPipeHorizontal.xml`.
"""

from __future__ import annotations

import re

from tools import subnet
from tools.circuitbox import is_wire_item
from tools.xmltext import (
    IdAllocator,
    ItemBlock,
    XmlEditError,
    apply_replacements,
    clone_item_block,
    detect_newline,
    find_one,
    insert_items_before_closing,
    iter_item_blocks,
    set_attr_in_tag,
)

VALVE_CLEARANCE_PX = 4

# (label, pump_rect, valve_rect, valve_hull_rect). The valve sits in the ballast
# hull, centred under the ballast hatch at -447,-88,128,49.
BALLAST_VALVE_SPECS: tuple[
    tuple[str, tuple[int, int, int, int], str, tuple[int, int, int, int]], ...
] = (
    (
        "ballast",
        (-567, -232, 200, 96),
        "-415,-160,64,32",
        (-768, -104, 928, 256),
    ),
)

# Exact `<Item>` XML template cloned from vanilla
# `Content/Items/Assemblies/WeakPipeHorizontal.xml`.
_VALVE_TEMPLATE_LF = """\
  <Item name="" identifier="valve" ID="15" markedfordeconstruction="false" rect="-88,25,64,32" linked="12" NonInteractable="False" NonPlayerTeamInteractable="False" AllowSwapping="True" Rotation="0" ImpactTolerance="0" ImpactDamage="0" ImpactDamageProbability="1" Scale="0.5" SpriteColor="255,255,255,255" InventoryIconColor="255,255,255,255" ContainerColor="255,255,255,255" HasBeenInstantiatedOnce="True" InvulnerableToDamage="False" Tags="valve,light" DisplaySideBySideWhenLinked="False" DisallowedUpgrades="" SpriteDepth="0.81" HiddenInGame="False" conditionpercentage="100">
    <LightComponent Range="10" CastShadows="False" DrawBehindSubs="False" IsOn="True" Flicker="0" FlickerSpeed="1" PulseFrequency="0.5" PulseAmount="0.2" BlinkFrequency="0" LightColor="0,255,0,200" IsActive="True" MinVoltage="0" PowerConsumption="0" Voltage="1" VulnerableToEMP="True" PickingTime="0" CanBePicked="False" LockGuiFramePosition="False" GuiFrameOffset="0,0" AllowInGameEditing="False" Msg="" />
    <LightComponent Range="10" CastShadows="False" DrawBehindSubs="False" IsOn="False" Flicker="0" FlickerSpeed="1" PulseFrequency="0" PulseAmount="0" BlinkFrequency="1" LightColor="255,0,0,200" MinVoltage="0" PowerConsumption="0" Voltage="1" VulnerableToEMP="True" PickingTime="0" CanBePicked="False" LockGuiFramePosition="False" GuiFrameOffset="0,0" AllowInGameEditing="False" Msg="" />
    <Controller IsToggle="True" Output="1" FalseOutput="0" State="True" PickingTime="0" CanBePicked="True" LockGuiFramePosition="False" GuiFrameOffset="0,0" AllowInGameEditing="True" Msg="ItemMsgPressSelect">
      <requireditem items="" type="Picked" characterinventoryslottype="None" optional="false" ignoreineditor="false" excludebroken="true" requireempty="false" excludefullcondition="false" targetslot="-1" allowvariants="true" rotation="0" setactive="false" msg="ItemMsgUnauthorizedAccess" />
    </Controller>
    <ConnectionPanel Locked="False" PickingTime="0" CanBePicked="False" LockGuiFramePosition="False" GuiFrameOffset="0,0" AllowInGameEditing="True" Msg="ItemMsgRewireScrewdriver">
      <requireditem items="screwdriver" type="Equipped" characterinventoryslottype="None" optional="false" ignoreineditor="false" excludebroken="true" requireempty="false" excludefullcondition="false" targetslot="-1" allowvariants="true" rotation="0" setactive="false" />
      <output name="signal_out" />
    </ConnectionPanel>
  </Item>"""

_ITEM_OPEN_TAG_RE = re.compile(r'<Item\b(?:[^>"\']|"[^"]*"|\'[^\']*\')*>')
_RECT_ATTR_RE = re.compile(r'(\srect="[^"]*")')
_LINKED_ATTR_RE = re.compile(r'\slinked="([^"]*)"')
_HULL_RECT_RE = re.compile(r'^  <Hull\b[^>]*?\srect="([^"]*)"', re.M)
_STRUCTURE_OPEN_RE = re.compile(
    r'^  <Structure\b(?:[^>"\']|"[^"]*"|\'[^\']*\')*>', re.M
)
_ATTR_RE = re.compile(r'\s([\w.]+)="([^"]*)"')


def _parse_rect(rect_str: str) -> tuple[int, int, int, int]:
    """Parse `"x,y,w,h"` into integer bounds."""
    parts = [int(float(v)) for v in rect_str.split(",")]
    if len(parts) != 4:
        raise XmlEditError(f"Malformed rect string {rect_str!r}")
    return (parts[0], parts[1], parts[2], parts[3])


def _rects_overlap(
    rect_a: tuple[int, int, int, int],
    rect_b: tuple[int, int, int, int],
    margin: int = 0,
) -> bool:
    """Return True if two Barotrauma rects `(x, top_y, w, h)` overlap within `margin` px."""
    ax, ay, aw, ah = rect_a
    bx, by, bw, bh = rect_b
    return not (
        ax + aw + margin <= bx
        or bx + bw + margin <= ax
        or ay + margin <= by - bh
        or by + margin <= ay - ah
    )


def _rect_inside(
    inner: tuple[int, int, int, int], outer: tuple[int, int, int, int]
) -> bool:
    """Return True if Barotrauma rect `inner` lies fully inside rect `outer`."""
    ix, iy, iw, ih = inner
    ox, oy, ow, oh = outer
    return ix >= ox and ix + iw <= ox + ow and iy <= oy and iy - ih >= oy - oh


def _contained_ids(blocks: list[ItemBlock]) -> set[int]:
    """Collect item IDs stored inside any item container."""
    contained: set[int] = set()
    for block in blocks:
        for child in block.elem:
            raw = child.get("contained")
            if not raw:
                continue
            for ref in re.split("[,;]", raw):
                if ref:
                    contained.add(int(ref))
    return contained


def _append_item_linked(block_text: str, target_id: int) -> str:
    """Append `target_id` to an `<Item>`'s `linked` attribute, adding it after `rect` if absent.

    Matches vanilla Orca pump XML attribute placement (`rect="..." linked="..."`).

    Args:
        block_text: Raw `<Item>` XML block text.
        target_id: Entity ID to add to the item's `linked` attribute.

    Returns:
        Updated `<Item>` XML block text.

    Raises:
        XmlEditError: If the `<Item>` tag or `rect` attribute cannot be matched, or
            `target_id` is already present in `linked`.
    """
    open_match = _ITEM_OPEN_TAG_RE.search(block_text)
    if open_match is None:
        raise XmlEditError("Opening <Item> tag not found when adding linked attribute")
    open_tag = open_match.group(0)
    linked_match = _LINKED_ATTR_RE.search(open_tag)
    if linked_match is not None:
        existing = [ref for ref in linked_match.group(1).split(",") if ref]
        if str(target_id) in existing:
            raise XmlEditError(f"Item already links entity {target_id}")
        new_linked = ",".join([*existing, str(target_id)])
        return set_attr_in_tag(block_text, "Item", "linked", new_linked)

    rect_matches = list(_RECT_ATTR_RE.finditer(open_tag))
    if len(rect_matches) != 1:
        raise XmlEditError(
            f"Expected 1 rect attribute on <Item> when inserting linked, found {len(rect_matches)}"
        )
    insert_at = open_match.start() + rect_matches[0].end()
    return block_text[:insert_at] + f' linked="{target_id}"' + block_text[insert_at:]


def solid_structures(text: str) -> list[tuple[int, str, tuple[int, int, int, int]]]:
    """List the main sub's solid structures as `(id, identifier, rect)`.

    A structure is solid when its prefab has a body, is not a platform, and the
    instance keeps collision on (`Structure.cs:98-100, 113-115, 122`). Top-level
    `<Structure>` elements only; an embedded sub's structures are not included.

    Args:
        text: Submarine XML text.

    Returns:
        Solid structures in document order.

    Raises:
        XmlEditError: If a structure's identifier has no prefab in the game.
        RuntimeError: If the game's structure prefabs cannot be loaded.
    """
    prefabs = subnet.structure_prefabs()
    solids: list[tuple[int, str, tuple[int, int, int, int]]] = []
    for match in _STRUCTURE_OPEN_RE.finditer(text):
        attrs = dict(_ATTR_RE.findall(match.group(0)))
        identifier = attrs.get("identifier", "")
        prefab = prefabs.get(identifier.lower())
        if prefab is None:
            raise XmlEditError(f"No structure prefab for {identifier!r}")
        if not prefab["body"] or prefab["platform"]:
            continue
        if attrs.get("DisableCollision", "False").lower() == "true":
            continue
        solids.append((int(attrs["ID"]), identifier, _parse_rect(attrs["rect"])))
    return solids


def fix(text: str) -> str:
    """Apply Fix D (ballast pipe valve) to submarine XML text.

    Args:
        text: Submarine XML text.

    Returns:
        Updated submarine XML text with one valve per spec, linked both ways
        with its pump.

    Raises:
        XmlEditError: If the pump or hull is missing, Fix D is already applied,
            or the valve is not inside its hull, not 4 px clear of every
            non-wire, non-contained item, or overlaps a solid structure.
    """
    nl = detect_newline(text)
    blocks = iter_item_blocks(text)
    hull_rects = {_parse_rect(raw) for raw in _HULL_RECT_RE.findall(text)}

    for block in blocks:
        if block.identifier == "valve":
            raise XmlEditError(f"Fix D already applied: valve present at {block.xy}")

    contained = _contained_ids(blocks)
    obstacles = [
        block
        for block in blocks
        if block.item_id not in contained and not is_wire_item(block.elem)
    ]
    solids = solid_structures(text)

    for label, _, valve_rect_str, hull in BALLAST_VALVE_SPECS:
        rect = _parse_rect(valve_rect_str)
        if hull not in hull_rects:
            raise XmlEditError(f"{label} valve: no Hull with rect {hull}")
        if not _rect_inside(rect, hull):
            raise XmlEditError(
                f"{label} valve at {valve_rect_str} is not inside its hull {hull}"
            )
        for obs in obstacles:
            if _rects_overlap(rect, obs.rect, margin=VALVE_CLEARANCE_PX):
                raise XmlEditError(
                    f"{label} valve at {valve_rect_str} violates "
                    f"{VALVE_CLEARANCE_PX} px clearance against "
                    f"{obs.identifier}#{obs.item_id}@{obs.elem.get('rect')}"
                )
        for solid_id, solid_identifier, solid_rect in solids:
            if _rects_overlap(rect, solid_rect):
                raise XmlEditError(
                    f"{label} valve at {valve_rect_str} overlaps solid structure "
                    f"{solid_identifier}#{solid_id}@{solid_rect}"
                )

    valve_tpl = _VALVE_TEMPLATE_LF.replace("\n", nl)
    alloc = IdAllocator(text)
    replacements: list[tuple[int, int, str]] = []
    new_blocks: list[str] = []

    for label, pump_rect, valve_rect_str, _ in BALLAST_VALVE_SPECS:
        pump = find_one(
            blocks, identifier="pump", rect=pump_rect, label=f"{label} pump"
        )
        valve_id = alloc.next_id()
        # Links both ways: valve -> "<pump>", pump -> "<valve>".
        new_blocks.append(
            clone_item_block(
                valve_tpl,
                new_id=valve_id,
                new_rect=valve_rect_str,
                item_attrs={"linked": str(pump.item_id), "Rotation": "0"},
            )
        )
        replacements.append(
            (pump.start, pump.end, _append_item_linked(pump.text, valve_id))
        )

    updated = apply_replacements(text, replacements)
    return insert_items_before_closing(updated, new_blocks)
