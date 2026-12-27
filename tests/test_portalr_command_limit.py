"""The portal's limit on one command is the server's limit on a WebSocket message.

The client refuses a command past `COMMAND_BYTES` before it is sent, since the server would close
the connection for it (portalr web, `stream.ts`). It is a copy of lattice-core's `MESSAGE`.
"""

import re
from pathlib import Path

from lattice_core.limits import MESSAGE

STREAM_TS = (Path(__file__).parents[1] / "packages/portalr/web/client/src/stream.ts").read_text()


def test_the_most_bytes_of_a_command_is_the_servers_websocket_message_limit() -> None:
    found = re.search(r"export const COMMAND_BYTES = ([0-9 *]+);", STREAM_TS)
    assert found is not None
    size = 1
    for factor in found.group(1).split("*"):
        size *= int(factor)
    assert size == MESSAGE
