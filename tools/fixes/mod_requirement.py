"""Fix A: name the exosuit locker's content package as a requirement of the sub.

The engine room holds an `EXOdivingsuitlocker`, an item from the Workshop mod
"Exosuit Platform - H&H Updated" (3854510115), so the sub needs that package.

The game reads `requiredcontentpackages` with `GetAttributeStringArray`
(`SubmarineInfo.cs:592`), which splits on ',' and trims each name
(`XMLExtensions.cs:316-333`), and writes it back joined with ", "
(`Submarine.cs:2155`). Each name is matched against the enabled packages'
`Name` or `AltNames` (`SubmarineInfo.cs:288`, `ContentPackage.cs:546-547`)
as an `Identifier`, which compares case-insensitively (`Identifier.cs:87-88`).
About half of the vanilla subs carry `requiredcontentpackages="Vanilla"` (11 of 23
in game 1.15.38.1). The campaign setup marks
a sub whose required packages are not all enabled and warns before starting with
it (`SinglePlayerCampaignSetupUI.cs:418-424, 553-557`).
"""

from __future__ import annotations

from xml.sax.saxutils import escape

from tools.xmltext import set_attr_in_tag

VANILLA_PACKAGE = "Vanilla"
EXOSUIT_PACKAGE = "Exosuit Platform - H&H Updated"
REQUIRED_PACKAGES = (VANILLA_PACKAGE, EXOSUIT_PACKAGE)


def fix(text: str) -> str:
    """Set the root `<Submarine requiredcontentpackages>` to Vanilla plus the exosuit mod.

    Args:
        text: Submarine XML text.

    Returns:
        Updated submarine XML text.

    Raises:
        XmlEditError: If the root attribute is missing or no longer empty.
    """
    value = escape(", ".join(REQUIRED_PACKAGES), {'"': "&quot;"})
    return set_attr_in_tag(
        text,
        "Submarine",
        "requiredcontentpackages",
        value,
        expected_old="",
    )
