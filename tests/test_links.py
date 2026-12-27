"""Every relative link in the Markdown names a file that is there.

Nightly's lychee checks the links to the web too, but only after a merge; and the site's strict
build passes a link that leaves docs/, which one did for weeks.
"""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent.parent

FENCE = re.compile(r"^( *)(`{3,}|~{3,}).*?^\1\2 *$", re.DOTALL | re.MULTILINE)
CODE = re.compile(r"(`+)(?!`).*?(?<!`)\1(?!`)", re.DOTALL)
LINK = re.compile(r"\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
ELSEWHERE = re.compile(r"[a-z][a-z0-9+.-]*:|#|//", re.IGNORECASE)
"""An address with a scheme, a part of the same page, or another host."""


def missing(page: Path, text: str) -> list[str]:
    """The relative links of a page's text that name nothing."""
    prose = CODE.sub("", FENCE.sub("", text))
    links = [link for link in LINK.findall(prose) if not ELSEWHERE.match(link)]
    return [link for link in links if not (page.parent / re.split("[#?]", link)[0]).exists()]


def test_a_relative_link_names_a_file_that_is_there() -> None:
    listed = subprocess.run(
        ["git", "ls-files", "-z", "*.md"], cwd=ROOT, capture_output=True, text=True, check=True
    )
    pages = [ROOT / name for name in listed.stdout.split("\0") if name]
    pages = [page for page in pages if page.exists()]  # not one deleted and not yet committed
    assert len(pages) > 500, "git lists the pages"
    broken = {str(page.relative_to(ROOT)): missing(page, page.read_text()) for page in pages}
    assert {page: links for page, links in broken.items() if links} == {}


def test_what_counts_as_a_link(tmp_path: Path) -> None:
    (tmp_path / "there.md").touch()
    page = tmp_path / "page.md"
    good = '[a](there.md) [b](there.md#part "A title") [c](https://x.test/y) [d](#part) [e](.)'
    assert missing(page, good) == []
    assert missing(page, "[a](gone.md) ![b](<gone.png>)") == ["gone.md", "gone.png"]
    assert missing(page, "`[a](gone.md)`\n\n```md\n[b](gone.md)\n```\n") == []
