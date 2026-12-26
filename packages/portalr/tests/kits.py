"""Kits to test with."""

import json
import shutil
from pathlib import Path

BRAND = Path(__file__).parents[1] / "src" / "portalr" / "brand"


def without_icons(folder: Path, start: str = "template") -> Path:
    """A copy of a shipped kit in `folder`, with no installable icons: as a kit written before
    them, or one whose author hasn't drawn them."""
    shutil.copytree(BRAND / start, folder)
    data = json.loads((folder / "brand.json").read_text())
    del data["assets"]["icons"]
    (folder / "brand.json").write_text(json.dumps(data))
    for path in (*folder.glob("assets/icon-*.png"), folder / "assets" / "apple-touch-icon.png"):
        path.unlink()
    return folder
