"""A chat's rename over REST and the WebSocket: once per command id, and seen by all following."""

from fastapi.testclient import TestClient

from tests.fastapi.conftest import command, hello

BASE = "/v1/workspaces/w1"
STREAM = f"{BASE}/stream"


def _post(client: TestClient, command_id: str, **body: object) -> dict[str, object]:
    return client.post(f"{BASE}/commands", json=command(command_id, **body)).json()


def test_a_repeated_command_id_returns_the_first_answer_and_renames_once(
    client: TestClient,
) -> None:
    _post(client, "c1", type="create_thread", thread_id="t1", title="Quick question")
    first = _post(client, "c2", type="rename_thread", thread_id="t1", title="Launch plan")
    again = _post(client, "c2", type="rename_thread", thread_id="t1", title="Something else")
    assert first["ok"] is True
    assert again == first
    assert client.get(f"{BASE}/threads/t1").json()["title"] == "Launch plan"
    events = client.get(f"{BASE}/events", params={"thread_id": "t1"}).json()
    renamed = [e for e in events if e["event"]["type"] == "thread_renamed"]
    assert [(e["event"]["previous"], e["event"]["title"]) for e in renamed] == [
        ("Quick question", "Launch plan")
    ]


def test_a_title_that_is_not_one_line_of_up_to_80_is_not_a_command(client: TestClient) -> None:
    _post(client, "c1", type="create_thread", thread_id="t1", title="Quick question")
    for number, title in enumerate(("", "x" * 81)):
        answer = client.post(
            f"{BASE}/commands",
            json=command(f"c{number + 2}", type="rename_thread", thread_id="t1", title=title),
        )
        assert answer.status_code == 422
    assert client.get(f"{BASE}/threads/t1").json()["title"] == "Quick question"


def test_a_rename_reaches_everyone_following_the_chat_live(client: TestClient) -> None:
    _post(client, "c1", type="create_thread", thread_id="t1", title="Quick question")
    with (
        client.websocket_connect(STREAM) as bob,
        client.websocket_connect(STREAM, headers={"x-user": "bob"}) as carol,
    ):
        for socket in (bob, carol):
            socket.send_json(hello(threads=["t1"]))
            while socket.receive_json()["type"] != "replay_complete":
                pass
        _post(client, "c2", type="rename_thread", thread_id="t1", title="Launch plan")
        for socket in (bob, carol):
            frame = socket.receive_json()
            assert frame["type"] == "event"
            assert frame["event"] == {
                "type": "thread_renamed",
                "thread_id": "t1",
                "title": "Launch plan",
                "previous": "Quick question",
            }
