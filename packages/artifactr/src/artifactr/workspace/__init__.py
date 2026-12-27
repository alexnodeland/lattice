"""Tenant-scoped workspaces over pluggable storage.

Open a :class:`Workspace` with :meth:`Workspaces.open`, or, for the application's own jobs,
:meth:`Workspaces.keeper`; every read and write goes through it,
each asks the application's ``authorize`` hook, every read leaves out what its ``hidden``
hook hides, every command passes the application's ``checks``, and every write runs core's rules
in one storage transaction.
"""

from artifactr.workspace.gate import KeyOf, integration_gate
from artifactr.workspace.limits import Limits, WindowOf
from artifactr.workspace.marks import NOTHING_PRIVATE, Privately
from artifactr.workspace.memory import InMemoryStorage
from artifactr.workspace.reader import Reader
from artifactr.workspace.storage import (
    Heard,
    HistoryChunk,
    Match,
    Scope,
    Storage,
    Transaction,
    dated,
    said_rows,
    seal,
)
from artifactr.workspace.workspace import (
    ACTIONS,
    MAX_COUNT,
    Access,
    ArtifactBusy,
    ArtifactLease,
    Authorize,
    Changes,
    Check,
    DirectWrites,
    Gate,
    Hidden,
    OnOpen,
    ThreadBusy,
    Workspace,
    Workspaces,
)
from artifactr.workspace.writes import DIRECT_WRITES, direct_writes, direct_writes_from

__all__ = [
    "ACTIONS",
    "DIRECT_WRITES",
    "MAX_COUNT",
    "NOTHING_PRIVATE",
    "Access",
    "ArtifactBusy",
    "ArtifactLease",
    "Authorize",
    "Changes",
    "Check",
    "DirectWrites",
    "Gate",
    "Heard",
    "Hidden",
    "HistoryChunk",
    "InMemoryStorage",
    "KeyOf",
    "Limits",
    "Match",
    "OnOpen",
    "Privately",
    "Reader",
    "Scope",
    "Storage",
    "ThreadBusy",
    "Transaction",
    "WindowOf",
    "Workspace",
    "Workspaces",
    "dated",
    "direct_writes",
    "direct_writes_from",
    "integration_gate",
    "said_rows",
    "seal",
]
