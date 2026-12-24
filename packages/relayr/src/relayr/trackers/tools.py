"""The tools [`TrackerCapability`][relayr.trackers.TrackerCapability] gives an agent.

An agent names an item by the key it filed it by, which the ledger maps to the item.
"""

from typing import Any, Final

from pydantic_ai import FunctionToolset, ModelRetry, RunContext

from artifactr.agent import own_capability
from lattice_core.capabilities import Capability
from reflexr.workspace import Reaction
from relayr.outbound import NotAllowed
from relayr.trackers.actions import Deleted, TrackerActions, TrackerRefused, Trackers
from relayr.trackers.port import ItemDraft, ItemRef, Priority, State

TRACKER_TOOLS: Final = {
    "file_item": "relayr.file_item",
    "comment_on_item": "relayr.comment_on_item",
    "set_item_state": "relayr.set_item_state",
    "read_item": "relayr.read_item",
}
"""The capability each of ``tracker_tools``' tools is, for lattice-core's ``Enforced``."""

TRACKER_CAPABILITIES: Final[tuple[Capability, ...]] = (
    own_capability(
        "relayr.file_item",
        "File an item in the workspace's tracker, or find the one filed by the same key.",
        tier="outbound",
        action="reflexr:publish",
        effects=frozenset({"sends_out"}),
        reversibility="compensable",
    ),
    own_capability(
        "relayr.comment_on_item",
        "Comment on an item the workspace filed in its tracker.",
        tier="outbound",
        action="reflexr:publish",
        effects=frozenset({"sends_out"}),
        reversibility="irreversible",
    ),
    own_capability(
        "relayr.set_item_state",
        "Move an item the workspace filed in its tracker to a state.",
        tier="outbound",
        action="reflexr:publish",
        effects=frozenset({"sends_out"}),
        reversibility="compensable",
    ),
    own_capability(
        "relayr.read_item",
        "Read an item the workspace filed in its tracker.",
        tier="outbound",
        action="reflexr:read_runs",
        effects=frozenset({"reads_untrusted"}),
    ),
)
"""The capabilities :data:`TRACKER_TOOLS` are, for lattice-core's ``OwnTools``.

All four reach the tracker, outside the deployment, so tier ``outbound``. The three writes
send the model's words out (``sends_out``), so a run that has read untrusted content is asked
before them. ``read_item`` reads what anyone with access to the tracker may have written, a
title, a body, a state a stranger set: untrusted (``reads_untrusted``), so a run that read an item
is asked before it sends anything out. They are gated by reflexr's actions for what a run writes
and reads (``reflexr:publish``, ``reflexr:read_runs``), for lack of a tracker action of grantr's;
the connector's own integration switch and rule allowlist still apply inside each tool."""

# Tools annotate their context as RunContext[...] literally: pydantic-ai detects context-taking
# tools by that annotation, and a type alias would hide it.


def tracker_tools(trackers: Trackers) -> FunctionToolset[Reaction[Any]]:
    """Build the tools for writing to the workspace's tracker through `trackers`."""
    toolset = FunctionToolset[Reaction[Any]]()

    @toolset.tool
    async def file_item(
        ctx: RunContext[Reaction[Any]],
        key: str,
        title: str,
        description: str = "",
        priority: Priority | None = None,
        labels: list[str] | None = None,
    ) -> str:
        """File an item in the tracker, or find the one filed by the same key before.

        Args:
            key: What the item is filed by: the same key always names the same item, such as
                `incident/<id>`.
            title: Its title.
            description: Its body, as HTML.
            priority: How urgent it is.
            labels: Label names.
        """
        draft = ItemDraft(
            title=title, description=description, priority=priority, labels=tuple(labels or ())
        )
        acting = trackers.acting(ctx.deps)
        try:
            filed = await acting.ensure_item(draft, key=key)
            if isinstance(filed, Deleted):
                return f"A person deleted the item {key} filed; it isn't filed again."
            return f"Filed as {filed.name}: {await acting.link(filed)}"
        except (NotAllowed, TrackerRefused) as refused:
            raise ModelRetry(str(refused)) from refused

    @toolset.tool
    async def comment_on_item(ctx: RunContext[Reaction[Any]], key: str, body: str) -> str:
        """Comment on the item filed by a key.

        Args:
            key: The key the item was filed by.
            body: What the comment says, as HTML.
        """
        acting = trackers.acting(ctx.deps)
        try:
            await acting.comment(await _filed(acting, key), body)
        except (NotAllowed, TrackerRefused) as refused:
            raise ModelRetry(str(refused)) from refused
        return "Done."

    @toolset.tool
    async def set_item_state(ctx: RunContext[Reaction[Any]], key: str, state: State) -> str:
        """Move the item filed by a key to a state.

        Args:
            key: The key the item was filed by.
            state: Where it goes.
        """
        acting = trackers.acting(ctx.deps)
        try:
            await acting.set_state(await _filed(acting, key), state)
        except (NotAllowed, TrackerRefused) as refused:
            raise ModelRetry(str(refused)) from refused
        return "Done."

    @toolset.tool
    async def read_item(ctx: RunContext[Reaction[Any]], key: str) -> str:
        """Read the item filed by a key: its title, body, state, priority and labels, as JSON.

        Args:
            key: The key the item was filed by.
        """
        acting = trackers.acting(ctx.deps)
        try:
            item = await acting.read(await _filed(acting, key))
        except (NotAllowed, TrackerRefused) as refused:
            raise ModelRetry(str(refused)) from refused
        if item is None:
            raise ModelRetry(f"the item {key} filed was deleted")
        return item.model_dump_json(include={"title", "description", "state", "priority", "labels"})

    return toolset


async def _filed(acting: TrackerActions, key: str) -> ItemRef:
    filed = await acting.filed(key)
    if filed is None:
        raise ModelRetry(f"no item is filed by {key}; file one first")
    return filed
