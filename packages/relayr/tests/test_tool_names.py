"""Every tool of a relayr agent toolset is named as a capability for lattice's ``Enforced``.

Each name must be one a registry offers: artifactr's catalog's, or an agent's own tool's,
declared beside its toolset and offered by lattice-core's ``OwnTools`` (lattice ADR-0050).
"""

from typing import Any, cast

from pydantic_ai import FunctionToolset
from pydantic_ai.toolsets import AbstractToolset, WrapperToolset

import reflexr.workspace as r
from artifactr.commands import CATALOG
from lattice_core.capabilities import OwnTools, Registry, Scope
from relayr.outbound import ARTIFACTR_TOOLS, Outbound
from relayr.outbound.tools import artifactr_tools
from relayr.rules import DRAFT_RULE, DRAFT_RULE_TOOLS, RuleDrafting
from relayr.trackers import TRACKER_CAPABILITIES, TRACKER_TOOLS, Trackers
from relayr.trackers.tools import tracker_tools
from tests.rules.drafts import STORED

HERE = Scope(tenant_id="acme", workspace_id="prod")


def tool_names(toolset: AbstractToolset[Any]) -> set[str]:
    while isinstance(toolset, WrapperToolset):
        toolset = cast("AbstractToolset[Any]", toolset.wrapped)
    assert isinstance(toolset, FunctionToolset)
    return set(toolset.tools)


def test_every_tool_of_every_toolset_has_a_name_and_each_name_a_tool() -> None:
    drafting = RuleDrafting(r.Workspaces(r.InMemoryStorage(), stored_rules=STORED), {})
    assert tool_names(tracker_tools(cast("Trackers", object()))) == set(TRACKER_TOOLS)
    assert tool_names(artifactr_tools(cast("Outbound", object()))) == set(ARTIFACTR_TOOLS)
    assert tool_names(drafting.get_toolset()) == set(DRAFT_RULE_TOOLS)


def test_every_name_is_a_capability_a_registry_offers() -> None:
    catalog = {command.capability.name for command in CATALOG.commands()}
    assert set(ARTIFACTR_TOOLS.values()) <= catalog
    registry = Registry(OwnTools(*TRACKER_CAPABILITIES, DRAFT_RULE))
    own = {*TRACKER_TOOLS.values(), *DRAFT_RULE_TOOLS.values()}
    assert [name for name in sorted(own) if registry.find(HERE, name) is None] == []


def test_the_tracker_tools_reach_outside_and_the_writes_send_the_model_s_words_out() -> None:
    by_name = {c.name: c for c in TRACKER_CAPABILITIES}
    assert {c.tier for c in by_name.values()} == {"outbound"}
    assert {name: set(c.effects) for name, c in by_name.items()} == {
        "relayr.file_item": {"sends_out"},
        "relayr.comment_on_item": {"sends_out"},
        "relayr.set_item_state": {"sends_out"},
        "relayr.read_item": {"reads_untrusted"},
    }


def test_drafting_a_rule_is_a_write_only_as_a_proposal() -> None:
    assert (DRAFT_RULE.tier, DRAFT_RULE.gate.action, DRAFT_RULE.reversibility) == (
        "write",
        "artifactr:propose_change",
        "undoable",
    )
