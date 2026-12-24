"""The catalog: the event types and the actions a workspace's rules may use (ADR-0069)."""

from datetime import timedelta
from typing import Any

import pytest
from pydantic import BaseModel

from reflexr import Rule, SourceActor, UserActor, on, run
from reflexr.core import Forbidden, StoredRules
from reflexr.workspace import (
    Access,
    ActionInfo,
    Described,
    InMemoryStorage,
    Reaction,
    Reactor,
    Workspaces,
    with_params,
)
from reflexr.workspace.actions import describe
from tests.event_types import Deploy, Heartbeat, ServiceError

ADA = UserActor(id="ada")
deploys = Rule(name="app:deploys", when=on(Deploy), then=run("page"))
errors = Rule(name="app:errors", when=on(ServiceError), then=run("page"))
chat = Rule(
    name="chat:deploys",
    when=on(Deploy).at_most(10, per=timedelta(hours=1)),
    then=run("note", where="here"),
    ordering="none",
    timeout=timedelta(minutes=1),
)


class Where(BaseModel):
    where: str


async def note(reaction: Reaction[None], params: Where) -> None:
    """Note a deploy somewhere.

    The rest is not the description.
    """


async def page(reaction: Reaction[None]) -> None:
    """Page whoever is on call."""


async def silent(reaction: Reaction[None]) -> None:
    return None


def build(**options: Any) -> Workspaces:
    return Workspaces(InMemoryStorage(), rules=[deploys, errors], **options)


async def test_event_types_are_listed_by_name_with_their_schema_and_reservations() -> None:
    workspaces = build(
        events=[Deploy, Heartbeat],
        emitted=[ServiceError],
        publishers={"app:deploy.finished": [SourceActor(name="ci")], "app": [UserActor(id="eve")]},
    )
    found = await (await workspaces.open("acme", "prod", actor=ADA)).list_event_types()
    assert [(t.name, t.namespace, t.publishers, t.emitted) for t in found] == [
        ("app:deploy.finished", "app", ["source:ci"], False),
        ("app:heartbeat", "app", ["user:eve"], False),
        ("app:service.error", "app", ["user:eve"], True),
    ]
    assert found[0].json_schema == Deploy.model_json_schema()
    assert found[0].json_schema["title"] == "Deploy"


async def test_event_types_reserved_to_nobody_list_no_publishers() -> None:
    workspaces = Workspaces(InMemoryStorage(), events=[Deploy], rules=[deploys])
    found = await (await workspaces.open("acme", "prod", actor=ADA)).list_event_types()
    assert [(t.name, t.publishers) for t in found] == [("app:deploy.finished", [])]


async def test_actions_are_listed_by_name_with_the_rules_that_run_them() -> None:
    workspaces = build(stored_rules=StoredRules(actions={"note": Where}, namespaces={"chat"}))
    Reactor(
        workspaces,
        actions={"page": page, "note": with_params(note, Where), "unused": silent},
    )
    workspace = await workspaces.open("acme", "prod", actor=ADA)
    await workspace.install_rule(chat)
    found = await workspace.list_actions()
    assert [(a.name, a.kind, a.description, a.rules) for a in found] == [
        ("note", "function", "Note a deploy somewhere.", ["chat:deploys"]),
        ("page", "function", "Page whoever is on call.", ["app:deploys", "app:errors"]),
        ("unused", "function", "", []),
    ]
    assert found[0].params == Where.model_json_schema()
    assert (found[1].params, found[1].emits, found[1].mermaid) == (None, [], None)


async def test_without_a_reactor_no_action_is_known() -> None:
    assert await (await build().open("acme", "prod", actor=ADA)).list_actions() == []


async def test_a_second_reactor_replaces_what_the_catalog_describes() -> None:
    workspaces = build()
    Reactor(workspaces, actions={"page": page, "note": note_only})
    Reactor(workspaces, actions={"page": page, "note": note_only, "other": silent})
    names = [a.name for a in await (await workspaces.open("acme", "p", actor=ADA)).list_actions()]
    assert names == ["note", "other", "page"]


async def note_only(reaction: Reaction[None]) -> None:
    """Note."""


class Custom:
    """An action that describes itself."""

    kind = "graph"
    description = "Checks things."
    emits = ("app:b", "app:a")

    def mermaid(self) -> str | None:
        return "stateDiagram-v2"

    async def __call__(self, reaction: Reaction[None], /) -> None:
        return None


def test_an_action_that_describes_itself_is_described_by_what_it_says() -> None:
    assert isinstance(Custom(), Described)
    assert describe("check", Custom()) == ActionInfo(
        name="check",
        kind="graph",
        description="Checks things.",
        emits=["app:a", "app:b"],
        mermaid="stateDiagram-v2",
    )


@pytest.mark.parametrize("method", ["list_event_types", "list_actions"])
async def test_a_read_is_refused_without_the_catalog_action(method: str) -> None:
    asked: list[Access] = []

    async def authorize(tenant: str, workspace: str | None, actor: object, access: Access) -> bool:
        asked.append(access)
        return access.action == "reflexr:open"

    workspace = await build(authorize=authorize).open("acme", "prod", actor=ADA)
    with pytest.raises(Forbidden, match="reflexr:read_catalog is refused in this workspace"):
        await getattr(workspace, method)()
    assert asked[-1] == Access(action="reflexr:read_catalog")
