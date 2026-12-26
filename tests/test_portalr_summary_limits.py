"""The portal's limits for a line that people add to a chat's summary are the server's.

The page says how many lines there may be, stops a line at its greatest length, and works out
about how many tokens they take as someone writes (portalr ADR-0118). Each is a copy.
"""

import re
from pathlib import Path

from artifactr.agent.compaction import added_to
from artifactr.core import AddedLine, Compaction, UserActor
from artifactr.core.commands import MOST_ADDED, EditSummary
from lattice_core.context import BYTES_PER_TOKEN

COMPACTING_TS = (
    Path(__file__).parents[1] / "packages/portalr/web/client/src/compacting.ts"
).read_text()


def test_the_most_lines_and_the_longest_are_the_servers() -> None:
    limits = re.search(r"ADDED_LINES = \{ most: (\d+), longest: (\d+) \}", COMPACTING_TS)
    assert limits is not None
    adds = EditSummary.model_json_schema()["properties"]["adds"]
    assert [int(each) for each in limits.groups()] == [MOST_ADDED, adds["items"]["maxLength"]]
    assert adds["maxItems"] == MOST_ADDED


def test_the_bytes_of_a_token_are_the_servers() -> None:
    assert f"const BYTES_PER_TOKEN = {BYTES_PER_TOKEN};" in COMPACTING_TS


def test_lines_and_what_is_sent_around_them_are_counted_as_the_server_sends_them() -> None:
    assert "encode(`- ${text}\\n`)" in COMPACTING_TS
    line = AddedLine.model_validate(
        {"id": "ln_1", "text": "Ask Dana.", "by": UserActor(id="bob"), "at": "2026-12-26T09:00:00Z"}
    )
    sent = added_to(Compaction.model_construct(added=(line,)))
    assert "\n- Ask Dana.\n" in sent
    # With the line break that joins it to the summary.
    around = len(f"\n{sent}".encode()) - len(b"- Ask Dana.\n")
    assert f"const AROUND_LINES = {around};" in COMPACTING_TS
