"""REST: commands through the shared handler, and reads."""

from typing import Any

from fastapi.testclient import TestClient

from artifactr.workspace import Limits, integration_gate
from lattice_core.context import UNKNOWN_WINDOW, ContextWindow, estimate_tokens
from lattice_core.refusals import Refused, RejectionDetail
from lattice_core.settings import context_max
from tests.agent.conftest import Script, call, say
from tests.fastapi.conftest import build, command, wait_for
from tests.workspace.gating import NOTES, Switch, key_of

BASE = "/v1/workspaces/w1"


def test_a_command_is_carried_out_through_the_runner(client: TestClient) -> None:
    create = command("c1", type="create_thread", thread_id="t1", title="Launch")
    first = client.post(f"{BASE}/commands", json=create)
    assert first.json() == {
        "type": "command_result",
        "command_id": "c1",
        "ok": True,
        "outcome": {"type": "recorded", "seq": 1, "run_id": None},
        "rejection": None,
    }
    again = client.post(f"{BASE}/commands", json=create)
    assert again.json() == first.json(), "a repeated command id returns the same result"


def test_what_was_said_in_a_thread_is_found_by_its_words(client: TestClient) -> None:
    client.post(f"{BASE}/commands", json=command("c1", type="create_thread", thread_id="t1"))
    search = f"{BASE}/threads/t1/search"
    assert client.get(search, params={"q": "launch"}).json() == {"hits": [], "next": None}
    client.post(
        f"{BASE}/commands",
        json=command("c2", type="post_message", thread_id="t1", content="Plan the launch"),
    )
    found = client.get(search, params={"q": "laun", "limit": 5}).json()
    assert [(hit["kind"], hit["extract"]) for hit in found["hits"]] == [
        ("message", "Plan the launch")
    ]
    assert found["hits"][0]["matches"] == [[9, 15]]
    assert client.get(search, params={"q": ""}).status_code == 422
    assert client.get(search, params={"q": "x", "before": "nonsense"}).status_code == 422
    assert client.get(f"{BASE}/threads/nowhere/search", params={"q": "x"}).json()["hits"] == []


def test_rejections_map_to_status_codes(client: TestClient) -> None:
    missing = client.post(
        f"{BASE}/commands", json=command("c1", type="post_message", thread_id="t9", content="hi")
    )
    assert missing.status_code == 404
    assert missing.json()["rejection"]["type"] == "not_found"
    client.post(f"{BASE}/commands", json=command("c2", type="create_thread", thread_id="t1"))
    exists = client.post(
        f"{BASE}/commands", json=command("c3", type="create_thread", thread_id="t1")
    )
    assert exists.status_code == 409
    watch = client.post(f"{BASE}/commands", json=command("c4", type="watch_run", run_id="r1"))
    assert watch.status_code == 409
    assert watch.json()["rejection"]["message"] == "watch_run needs a WebSocket"
    unknown = client.post(
        f"{BASE}/commands", json=command("c5", type="create_artifact", kind="x", data={})
    )
    assert unknown.status_code == 404


def test_an_integration_switched_off_is_a_conflict_and_reads_still_work() -> None:
    switch = Switch()
    app, _ = build(Script(), gate=integration_gate(switch, key_of))
    with TestClient(app) as client:
        create = command("c1", type="create_artifact", artifact_id="n1", kind="note", data={})
        assert client.post(f"{BASE}/commands", json=create).status_code == 200
        switch.off.add(("tenant", "w1", NOTES))
        edit = command(
            "c2",
            type="edit_artifact",
            artifact_id="n1",
            base_version=1,
            patch={"kind": "json_patch", "ops": [{"op": "add", "path": "/title", "value": "x"}]},
        )
        refused = client.post(f"{BASE}/commands", json=edit)
        assert refused.status_code == 409
        assert refused.json()["rejection"] == {
            "type": "not_enabled",
            "message": "notes is not available in this workspace",
            "integration": "notes",
        }
        assert client.get(f"{BASE}/artifacts/n1").json()["version"] == 1
        archive = command("c3", type="archive_artifact", artifact_id="n1", base_version=1)
        assert client.post(f"{BASE}/commands", json=archive).status_code == 200


def test_authentication_and_authorization(client: TestClient) -> None:
    assert client.get(f"{BASE}/threads", headers={"x-token": "bad"}).status_code == 401
    refused = client.get("/v1/workspaces/secret/threads")
    assert refused.status_code == 403
    assert refused.json()["detail"] == {
        "type": "forbidden",
        "message": "artifactr:open is refused in this workspace",
    }, "a rejection's payload, as every REST error"


def test_a_tenants_workspaces_are_those_the_caller_may_open(client: TestClient) -> None:
    for workspace_id in ("w2", "w1", "w3"):
        create = command("c1", type="create_thread")
        client.post(f"/v1/workspaces/{workspace_id}/commands", json=create)
    assert client.get("/v1/workspaces").json() == ["w1", "w2", "w3"]
    assert client.get("/v1/workspaces", params={"after": "w1", "limit": 1}).json() == ["w2"]
    assert client.get("/v1/workspaces", headers={"x-user": "bob"}).json() == ["w1", "w3"]
    assert client.get("/v1/workspaces", headers={"x-tenant": "other"}).json() == []
    assert client.get("/v1/workspaces", params={"limit": 0}).status_code == 422
    assert client.get("/v1/workspaces", headers={"x-token": "bad"}).status_code == 401


def test_reads(client: TestClient) -> None:
    def post(command_id: str, **fields: Any) -> None:
        client.post(f"{BASE}/commands", json=command(command_id, **fields))

    post("c1", type="create_thread", thread_id="t1")
    post("c2", type="create_thread", thread_id="t2")
    post("c3", type="create_artifact", artifact_id="n1", kind="note", data={"text": "Friday"})
    post("c4", type="create_artifact", artifact_id="n2", kind="note", data={})
    post(
        "c5",
        type="edit_artifact",
        artifact_id="n1",
        base_version=1,
        patch={"kind": "text_edits", "edits": [{"old": "Friday", "new": "Monday"}]},
    )
    post("c6", type="archive_artifact", artifact_id="n2", base_version=1)
    post("c7", type="post_message", thread_id="t2", content="elsewhere")
    assert [a["id"] for a in client.get(f"{BASE}/artifacts").json()] == ["n1"]
    everything = client.get(f"{BASE}/artifacts", params={"include_archived": True, "kind": "note"})
    assert [a["id"] for a in everything.json()] == ["n1", "n2"]
    assert client.get(f"{BASE}/artifacts", params={"kind": "checklist"}).json() == []
    n1 = client.get(f"{BASE}/artifacts/n1").json()
    assert (n1["kind"], n1["data"]["text"]) == ("note", "Monday")
    assert client.get(f"{BASE}/artifacts/nope").status_code == 404
    assert [r["version"] for r in client.get(f"{BASE}/artifacts/n1/revisions").json()] == [1, 2]
    assert client.get(f"{BASE}/artifacts/nope/revisions").status_code == 404
    only_t1 = client.get(f"{BASE}/events", params={"thread_id": "t1", "after_seq": 0, "limit": 10})
    assert "message_posted" not in [e["event"]["type"] for e in only_t1.json()]
    assert [t["id"] for t in client.get(f"{BASE}/threads").json()] == ["t1", "t2"]
    assert client.get(f"{BASE}/threads/t1").json()["mode"] == "edit"
    assert client.get(f"{BASE}/threads/t9").status_code == 404
    assert client.get(f"{BASE}/proposals").json() == []
    assert client.get(f"{BASE}/proposals", params={"status": "accepted"}).json() == []
    assert client.get(f"{BASE}/runs/r1").status_code == 404


def test_the_log_is_read_from_its_end_and_backwards(client: TestClient) -> None:
    for number, thread_id in enumerate(("t1", "t2", "t3", "t4"), start=1):
        client.post(
            f"{BASE}/commands",
            json=command(f"c{number}", type="create_thread", thread_id=thread_id),
        )

    def seqs(**params: int | list[str]) -> list[int]:
        return [e["seq"] for e in client.get(f"{BASE}/events", params=params).json()]

    assert seqs(last=2) == [3, 4]
    assert seqs(last=2, thread_id=["t1", "t3"]) == [1, 3]
    assert seqs(last=2, before_seq=3) == [1, 2]
    assert seqs(after_seq=1, before_seq=4) == [2, 3]
    both = client.get(f"{BASE}/events", params={"limit": 1, "last": 1})
    assert (both.status_code, both.json()["detail"]) == (
        422,
        {"type": "validation_failed", "message": "give limit or last, not both", "errors": []},
    )
    assert client.get(f"{BASE}/events", params={"before_seq": -1}).status_code == 422


def test_a_posted_message_runs_the_agent() -> None:
    app, _ = build(
        Script(call("create_artifact", kind="note", data={"text": "Plan"}), say("Done."))
    )
    with TestClient(app) as client:
        client.post(f"{BASE}/commands", json=command("c1", type="create_thread", thread_id="t1"))
        posted = client.post(
            f"{BASE}/commands",
            json=command("c2", type="post_message", thread_id="t1", content="Draft"),
        )
        outcome = posted.json()["outcome"]
        assert outcome["type"] == "recorded"
        run_id = outcome["run_id"]

        def ended() -> bool:
            return "run_ended" in [e["event"]["type"] for e in client.get(f"{BASE}/events").json()]

        wait_for(ended)
        assert {e["run_id"] for e in client.get(f"{BASE}/events").json() if e["run_id"]} == {run_id}
        assert client.get(f"{BASE}/runs/{run_id}").json()["status"] == "completed"
        stop = client.post(f"{BASE}/commands", json=command("c3", type="stop_run", run_id=run_id))
        assert stop.status_code == 404, "a finished run cannot be stopped"
        other = client.post(
            "/v1/workspaces/w2/commands", json=command("c4", type="stop_run", run_id=run_id)
        )
        assert other.json()["rejection"]["entity"] == "run", (
            "runs of other workspaces are invisible"
        )


def test_a_notice_starts_no_run_and_reads_as_a_notice(client: TestClient) -> None:
    client.post(f"{BASE}/commands", json=command("c1", type="create_thread", thread_id="t1"))
    notice = command("c2", type="post_message", thread_id="t1", content="Deployed", kind="notice")
    posted = client.post(f"{BASE}/commands", json=notice)
    assert posted.json()["outcome"] == {"type": "recorded", "seq": 2, "run_id": None}
    [event] = client.get(f"{BASE}/events", params={"after_seq": 1}).json()
    assert (event["event"]["type"], event["event"]["kind"]) == ("message_posted", "notice")


def test_feedback_is_a_command_like_any_other(client: TestClient) -> None:
    client.post(f"{BASE}/commands", json=command("c1", type="create_thread", thread_id="t1"))
    feedback = command(
        "c2",
        type="give_feedback",
        feedback_type="helpfulness",
        target={"kind": "thread", "thread_id": "t1"},
        value={"rating": 5},
    )
    given = client.post(f"{BASE}/commands", json=feedback)
    assert given.json()["outcome"] == {"type": "recorded", "seq": 2, "run_id": None}
    [event] = client.get(f"{BASE}/events", params={"after_seq": 1}).json()
    assert event["event"]["type"] == "feedback_given"
    assert event["actor"]["id"] == "alice"
    invalid = dict(feedback, command_id="c3")
    invalid["command"] = dict(feedback["command"], value={"rating": 0})
    assert client.post(f"{BASE}/commands", json=invalid).status_code == 422


def test_a_nul_character_is_a_validation_failure(client: TestClient) -> None:
    refused = client.get(f"{BASE}/events", params={"thread_id": "\x00"})
    assert (refused.status_code, refused.json()["detail"]) == (
        422,
        {"type": "validation_failed", "message": "text cannot hold a NUL character", "errors": []},
    )


def test_refusals_answer_as_the_document_says(client: TestClient) -> None:
    missing = Refused.model_validate(client.get(f"{BASE}/artifacts/nope").json()).detail
    assert isinstance(missing, RejectionDetail)
    assert (missing.type, missing.model_extra) == (
        "not_found",
        {"entity": "artifact", "id": "nope"},
    )
    invalid = Refused.model_validate(client.get(f"{BASE}/events", params={"limit": -1}).json())
    assert isinstance(invalid.detail, list)
    assert [error.loc for error in invalid.detail] == [["query", "limit"]]


def test_a_threads_fullness_is_measured_from_its_runs_and_estimated_for_what_came_after() -> None:
    asked: list[str | None] = []

    async def window_of(model: str | None) -> ContextWindow:
        asked.append(model)
        return (
            ContextWindow(tokens=100_000, source="operator") if model == "big" else UNKNOWN_WINDOW
        )

    app, _ = build(Script(say("Done.")), window_of=window_of)
    with TestClient(app) as client:
        context = f"{BASE}/threads/t1/context"
        assert client.get(context).status_code == 404
        client.post(f"{BASE}/commands", json=command("c1", type="create_thread", thread_id="t1"))
        before = client.get(context).json()
        assert before["fill"]["basis"] == "not_measured", "no run yet is not an empty chat"
        assert before["fill"]["fraction"] is None
        assert before["fill"]["window"] == {"tokens": None, "source": None}

        client.post(
            f"{BASE}/commands",
            json=command("c2", type="post_message", thread_id="t1", content="Draft a note"),
        )

        def counted() -> bool:
            return client.get(context).json()["fill"]["basis"] == "measured"

        wait_for(counted)
        measured = client.get(context).json()["fill"]
        assert measured["measured_tokens"] > 0
        assert measured["estimated_tokens"] == 0
        assert (measured["used_tokens"], measured["fraction"]) == (
            measured["measured_tokens"],
            None,
        )

        client.post(
            f"{BASE}/commands",
            json=command("c3", type="post_message", thread_id="t1", kind="notice", content="Later"),
        )
        later = client.get(context, params={"model": "big"}).json()
        assert later["model"] == "big"
        assert later["fill"]["basis"] == "other_model", "the run asked for the agent's own"
        assert later["fill"]["window"] == {"tokens": 100_000, "source": "operator"}
        assert later["fill"]["estimated_tokens"] == estimate_tokens("Later")
        assert later["fill"]["fraction"] == later["fill"]["used_tokens"] / 100_000
        assert asked[-1] == "big"
        assert "big" not in asked[:-1]
        assert client.get(context, params={"model": ""}).status_code == 422


def test_without_a_host_that_knows_model_sizes_every_window_is_unknown(client: TestClient) -> None:
    client.post(f"{BASE}/commands", json=command("c1", type="create_thread", thread_id="t1"))
    context = client.get(f"{BASE}/threads/t1/context", params={"model": "local"}).json()
    assert context["fill"]["window"] == {"tokens": None, "source": None}
    assert context["model"] == "local"


def test_a_threads_limits_say_who_set_each_and_how_full_it_is_of_the_maximum_in_use() -> None:
    async def window_of(_model: str | None) -> ContextWindow:
        return ContextWindow(tokens=100_000, source="operator")

    async def never(_model: str | None) -> ContextWindow:
        raise AssertionError("the workspaces' own limits say what a model can read")

    limits = Limits(
        context_max=context_max(("local",), high=1_000_000),
        window_of=window_of,
        own_model="local",
    )
    app, _ = build(Script(say("Done.")), limits=limits, window_of=never)
    with TestClient(app) as client:

        def send(number: int, **fields: Any) -> Any:
            return client.post(f"{BASE}/commands", json=command(f"c{number}", **fields))

        def own(number: int, **fields: Any) -> Any:
            return send(number, type="set_thread_setting", thread_id="t1", **fields)

        context = f"{BASE}/threads/t1/context"
        send(1, type="create_thread", thread_id="t1")
        before = client.get(context).json()
        assert before["fraction_of_maximum"] is None, "nothing has measured it yet"
        assert before["limits"] == {
            "model": "local",
            "unread": False,
            "compact_auto": {"value": True, "source": "workspace", "workspace": True},
            "compact_at": {
                "value": 80,
                "source": "workspace",
                "workspace": 80,
                "tokens": 80_000,
            },
            "compact_how": {"value": "newest", "source": "workspace", "workspace": "newest"},
            "compact_keep": {"value": 40, "source": "workspace", "workspace": 40},
            "context_max": {
                "value": 100_000,
                "source": "model",
                "workspace": None,
                "ceiling": 100_000,
            },
        }

        send(2, type="post_message", thread_id="t1", content="Draft a note")
        wait_for(lambda: client.get(context).json()["fill"]["basis"] == "measured")
        assert own(3, key="context-max", model="local", value=1000).json()["ok"] is True
        after = client.get(context).json()
        used = after["fill"]["used_tokens"]
        assert after["fill"]["fraction"] == used / 100_000, "fill is of what the model reads"
        assert after["fraction_of_maximum"] == used / 1000
        assert after["limits"]["context_max"]["source"] == "chat"
        assert after["limits"]["compact_at"]["tokens"] == 800
        named = client.get(context, params={"model": "local"}).json()
        assert named["fill"] == after["fill"], "the agent's own model, asked for by its name"

        refused = own(4, key="context-max", model="local", value=100_001)
        assert refused.status_code == 409
        assert refused.json()["rejection"]["reason"] == "above_ceiling"
        assert refused.json()["rejection"]["ceiling"] == 100_000
        assert own(5, key="compact:at", value=99).status_code == 422
        assert own(6, key="compact:at", value=True).status_code == 422


def test_an_application_with_no_settings_has_the_defaults_and_what_the_model_can_read() -> None:
    async def window_of(_model: str | None) -> ContextWindow:
        return ContextWindow(tokens=32_000, source="gateway")

    app, _ = build(Script(), window_of=window_of)
    with TestClient(app) as client:
        client.post(f"{BASE}/commands", json=command("c1", type="create_thread", thread_id="t1"))
        limits = client.get(f"{BASE}/threads/t1/context", params={"model": "x"}).json()["limits"]
    assert limits["compact_auto"]["value"] is True
    assert (limits["compact_at"]["value"], limits["compact_at"]["tokens"]) == (80, 25_600)
    assert (limits["context_max"]["value"], limits["context_max"]["source"]) == (32_000, "model")
