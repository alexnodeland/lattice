"""Every tool an agent is given is named as a capability for lattice's ``Enforced``.

Each toolset is built with every option on, so a tool added without a name fails here, and a
name left behind for a tool that is gone does too. Each name must be a capability a registry
offers: artifactr's provider's, or an agent's own tool's, declared beside its toolset
(lattice ADR-0050).
"""

from typing import Any, cast

from pydantic_ai import FunctionToolset, Tool
from pydantic_ai.toolsets import AbstractToolset, WrapperToolset

from artifactr.agent import (
    ARTIFACT_ARGUMENT,
    ARTIFACT_TOOLS,
    ASK_USER,
    SEARCH_CAPABILITIES,
    artifact_tools,
)
from artifactr.capabilities import ArtifactrProvider
from artifactr.connect import BLENDER, FREECAD, connected_app_capabilities
from artifactr.excalidraw import (
    DIAGRAM_CAPABILITIES,
    DIAGRAM_TOOLS,
    FakeConverter,
    diagram_tools,
)
from artifactr.files.native import NativeFiles
from artifactr.files.tools import NATIVE_FILE_CAPABILITIES, NATIVE_FILE_TOOLS, native_file_tools
from artifactr.ui.agent import UI_CAPABILITIES, UI_TOOLS, ui_tools
from artifactr.workspace import InMemoryStorage, Workspaces
from lattice_core.capabilities import OwnTools, Registry, Scope
from tests.artifact_types import Note

HERE = Scope(tenant_id="acme", workspace_id="docs")


def functions(toolset: AbstractToolset[Any]) -> dict[str, Tool[Any]]:
    while isinstance(toolset, WrapperToolset):
        toolset = cast("AbstractToolset[Any]", toolset.wrapped)
    assert isinstance(toolset, FunctionToolset)
    return toolset.tools


def tool_names(toolset: AbstractToolset[Any]) -> set[str]:
    return set(functions(toolset))


FILES = cast("NativeFiles", object())
CONNECTED = {server.app: connected_app_capabilities(server) for server in (FREECAD, BLENDER)}
REGISTRY = Registry(
    ArtifactrProvider(Workspaces(InMemoryStorage()), types=[Note]),
    OwnTools(
        ASK_USER,
        *SEARCH_CAPABILITIES,
        *UI_CAPABILITIES,
        *DIAGRAM_CAPABILITIES,
        *NATIVE_FILE_CAPABILITIES,
        *(capability for _, capabilities in CONNECTED.values() for capability in capabilities),
    ),
)


def test_every_tool_of_every_toolset_has_a_name_and_each_name_a_tool() -> None:
    sets = {
        "artifact_tools": (tool_names(artifact_tools([Note], ask=True)), ARTIFACT_TOOLS),
        "ui_tools": (tool_names(ui_tools()), UI_TOOLS),
        "diagram_tools": (
            tool_names(diagram_tools(FakeConverter(), view=True)),
            DIAGRAM_TOOLS,
        ),
        "native_file_tools": (tool_names(native_file_tools(FILES, view=True)), NATIVE_FILE_TOOLS),
    }
    for built, (tools, names) in sets.items():
        assert tools == set(names), built


def test_every_tool_says_which_artifact_it_is_about_or_is_known_to_be_about_none() -> None:
    """A call is recorded with the artifact it names, so it is as hidden (ADR-0084)."""
    toolsets = [
        artifact_tools([Note], ask=True),
        ui_tools(),
        diagram_tools(FakeConverter(), view=True),
        native_file_tools(FILES, view=True),
    ]
    about_none: set[str] = set()
    for toolset in toolsets:
        for name, tool in functions(toolset).items():
            said = (tool.metadata or {}).get(ARTIFACT_ARGUMENT, "artifact_id")
            if said not in tool.function_schema.json_schema["properties"]:
                about_none.add(name)
    # Each makes something new, whose id its result says, or asks, or lists.
    assert about_none == {
        "ask_form",
        "ask_user",
        "create_app",
        "create_artifact",
        "create_form",
        "create_native_file",
        "list_artifacts",
        "read_conversation",
        "read_summaries",
        "search_conversation",
        "show_dashboard",
    }


def test_every_name_is_a_capability_the_registry_offers() -> None:
    names = {*ARTIFACT_TOOLS.values(), *UI_TOOLS.values(), *DIAGRAM_TOOLS.values()}
    names |= set(NATIVE_FILE_TOOLS.values())
    names |= {name for tools, _ in CONNECTED.values() for name in tools.values()}
    assert [name for name in sorted(names) if REGISTRY.find(HERE, name) is None] == []


def test_a_connected_apps_tools_are_named_but_for_the_ones_never_offered() -> None:
    for server in (FREECAD, BLENDER):
        tools, capabilities = CONNECTED[server.app]
        offered = {f"{server.app}_{name}" for name, v in server.tools.items() if v.risk != "host"}
        assert set(tools) == offered
        assert {c.name for c in capabilities} == set(tools.values())


def test_a_connected_tool_is_the_tier_of_its_risk_and_gated_by_the_switch_of_its_app() -> None:
    seen: dict[str, tuple[str, frozenset[str], str | None]] = {}
    for server in (FREECAD, BLENDER):
        _, capabilities = CONNECTED[server.app]
        for capability in capabilities:
            tool = capability.name.split(".")[-1]
            risk = server.tools[tool].risk
            seen[risk] = (capability.tier, capability.effects, capability.gate.integration)
            assert capability.gate.integration == (
                server.code_key if risk in {"code", "network"} else server.key
            )
    assert {risk: tier for risk, (tier, _, _) in seen.items()} == {
        "read": "read",
        "edit": "write",
        "code": "run_code",
        "network": "outbound",
    }
    assert seen["network"][1] == {"reads_untrusted", "sends_out"}
    assert seen["code"][1] == {"reads_private", "reads_untrusted", "sends_out"}, (
        "it may do them all"
    )
    assert seen["read"][1] == {"reads_private"}


def test_a_connected_edit_that_deletes_is_the_one_edit_nothing_brings_back() -> None:
    _, capabilities = CONNECTED[FREECAD.app]
    edits = {c.name.split(".")[-1]: c.reversibility for c in capabilities if c.tier == "write"}
    assert {tool for tool, how in edits.items() if how == "irreversible"} == {"delete_object"}
    assert set(edits) > {"delete_object"}


def test_ask_user_asks_the_threads_own_person_a_read_that_changes_and_reads_nothing() -> None:
    capability = ASK_USER
    assert (capability.tier, capability.effects, capability.gate.integration) == (
        "read",
        frozenset(),
        None,
    )
    assert ARTIFACT_TOOLS["ask_user"] == capability.name


def test_the_tools_that_are_providers_capabilities_are_checked_as_those_capabilities() -> None:
    for tool in ("list_artifacts", "read_artifact", "create_artifact", "edit_text"):
        found = REGISTRY.find(HERE, ARTIFACT_TOOLS[tool])
        assert found is not None
        assert isinstance(found.provider, ArtifactrProvider)
    archive = REGISTRY.find(HERE, ARTIFACT_TOOLS["archive_artifact"])
    assert archive is not None
    assert (archive.capability.tier, archive.capability.reversibility) == ("write", "irreversible")
