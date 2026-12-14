"""The exact change graph from the base sub to the build: Fixes A-D and nothing else."""

from __future__ import annotations

from tools import changegraph
from tools.changegraph import AttrChange, ChangeGraph

_FIX_ATTR_CHANGES = (
    *(
        AttrChange(f"battery@-301,{y}", "PowerContainer.MaxOutPut", "1300", "2300")
        for y in (-19, 109, 45)
    ),
    *(
        AttrChange(f"motiondetector@{xy}", "MotionSensor.IgnoreDead", "False", "True")
        for xy in (
            "-11,328",
            "-172,120",
            "-668,120",
            "-940,120",
            "1317,24",
            "564,120",
            "948,24",
        )
    ),
    AttrChange("pump@-567,-232", "linked", "", "1424"),
    AttrChange("relaycomponent@-351,375", "RelayComponent.MaxPower", "1000", "3100"),
    *(
        AttrChange(
            f"supercapacitor@{x},-12", "PowerContainer.RechargeSpeed", "0", "1000"
        )
        for x in (592, 672, 752)
    ),
)

EXPECTED_CHANGEGRAPH = ChangeGraph(
    root_attr_changes=(
        AttrChange("Submarine", "checkval", "321882213", "58163684"),
        AttrChange(
            "Submarine",
            "requiredcontentpackages",
            "",
            "Vanilla, Exosuit Platform - H&H Updated",
        ),
    ),
    added_items=("valve@-415,-160",),
    removed_items=(),
    item_attr_changes=_FIX_ATTR_CHANGES,
    added_connections=(),
    removed_connections=(),
    added_links=(
        ("pump@-567,-232", "valve@-415,-160"),
        ("valve@-415,-160", "pump@-567,-232"),
    ),
    removed_links=(),
    circuit_boxes=(),
)


def test_exact_changegraph(base_xml: str, built_xml: str) -> None:
    """Any extra, missing or altered item, attribute, wire or link fails."""
    actual = changegraph.compute_changegraph(base_xml, built_xml)
    assert actual == EXPECTED_CHANGEGRAPH


def test_no_wire_or_connection_changes(base_xml: str, built_xml: str) -> None:
    """The build adds and removes no wire and no pin connection."""
    actual = changegraph.compute_changegraph(base_xml, built_xml)
    assert actual.added_connections == ()
    assert actual.removed_connections == ()
    assert not any(item.split("@")[0].endswith("wire") for item in actual.added_items)
