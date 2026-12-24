"""litellm_model: a pydantic-ai model over a LiteLLM proxy's model group."""

import json

import httpx2
import pytest
from langfuse import propagate_attributes
from opentelemetry import context as otel_context
from pydantic_ai import Agent

from lattice_core.litellm import (
    PROPAGATED_TAG_PREFIXES,
    add_propagated_tags,
    fetch_windows,
    litellm_model,
)


def test_a_model_names_the_proxys_group() -> None:
    model = litellm_model("claude-sonnet", api_base="http://litellm:4000", api_key="sk-proxy")
    assert (model.model_name, model.system) == ("claude-sonnet", "litellm")
    assert str(model.client.base_url).rstrip("/") == "http://litellm:4000"


async def test_a_model_calls_the_proxy_through_its_http_client_with_its_settings() -> None:
    bodies: list[dict[str, object]] = []

    def proxy(request: httpx2.Request) -> httpx2.Response:
        bodies.append(json.loads(request.content))
        reply = {"role": "assistant", "content": "Done."}
        return httpx2.Response(
            200,
            json={
                "id": "chatcmpl-1",
                "object": "chat.completion",
                "created": 0,
                "model": "claude-sonnet",
                "choices": [{"index": 0, "message": reply, "finish_reason": "stop"}],
            },
        )

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(proxy))
    model = litellm_model(
        "claude-sonnet",
        api_base="http://litellm.test",
        api_key="sk-proxy",
        http_client=client,
        settings={"temperature": 0.0},
    )
    result = await Agent(model).run("Hello")
    assert result.output == "Done."
    [body] = bodies
    assert (body["model"], body["temperature"]) == ("claude-sonnet", 0.0)


@pytest.mark.parametrize(
    ("group", "local", "system"),
    [
        ("claude-sonnet", None, ["Be brief.", "It is Friday."]),
        ("ollama/qwen", None, ["Be brief.\n\nIt is Friday."]),
        ("default", True, ["Be brief.\n\nIt is Friday."]),
        ("ollama/qwen", False, ["Be brief.", "It is Friday."]),
    ],
)
async def test_a_local_model_is_sent_its_instructions_as_one_system_message(
    group: str, local: bool | None, system: list[str]
) -> None:
    sent: list[dict[str, str]] = []

    def proxy(request: httpx2.Request) -> httpx2.Response:
        sent.extend(json.loads(request.content)["messages"])
        choice = {"index": 0, "message": {"role": "assistant", "content": "Done."}}
        reply = {"id": "chatcmpl-1", "object": "chat.completion", "created": 0, "model": group}
        return httpx2.Response(
            200, json={**reply, "choices": [{**choice, "finish_reason": "stop"}]}
        )

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(proxy))
    model = litellm_model(group, api_base="http://litellm.test", http_client=client, local=local)
    agent = Agent(model, instructions=["Be brief.", lambda: "It is Friday."])
    await agent.run("Hello")
    assert [m["content"] for m in sent if m["role"] == "system"] == system
    assert sent[-1]["content"] == "Hello"


def test_only_the_bounded_trace_tags_follow_a_requests_own_each_once() -> None:
    own = ["lib", "tenant:acme", "rule:page"]
    assert add_propagated_tags(own) == own, "outside a propagate_attributes block"
    tags = ["tenant:acme", "rule:page", "kind:note", "thread:th_1", "chain:c1", "other"]
    with propagate_attributes(tags=tags):
        with propagate_attributes(tags=["kind:note", "rule:review"]):
            assert add_propagated_tags(own) == [*own, "kind:note", "rule:review"]
        assert add_propagated_tags(own) == [*own, "kind:note"]
    assert add_propagated_tags(own) == own, "and after it"


def test_thread_and_chain_tags_stay_in_langfuse() -> None:
    assert PROPAGATED_TAG_PREFIXES == ("rule:", "kind:")
    with propagate_attributes(tags=["thread:th_1", "chain:c1", "tenant:acme", "workspace:launch"]):
        assert add_propagated_tags(["lib"]) == ["lib"]


@pytest.mark.parametrize("held", ["not a list", None, 7])
def test_something_other_than_a_list_of_tags_is_ignored(held: object) -> None:
    token = otel_context.attach(otel_context.set_value("langfuse.propagated.tags", held))
    try:
        assert add_propagated_tags(["lib"]) == ["lib"]
    finally:
        otel_context.detach(token)


def test_a_tag_that_is_not_text_is_dropped() -> None:
    token = otel_context.attach(otel_context.set_value("langfuse.propagated.tags", ["rule:a", 1]))
    try:
        assert add_propagated_tags([]) == ["rule:a"]
    finally:
        otel_context.detach(token)


async def test_the_models_figures_are_read_from_the_proxys_list_with_its_key() -> None:
    seen: list[httpx2.Request] = []

    def proxy(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        data = [{"id": "local", "max_input_tokens": 4096}, {"id": "claude"}]
        return httpx2.Response(200, json={"data": data})

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(proxy))
    windows = await fetch_windows(client, api_base="http://litellm.test/", api_key="sk-proxy")
    assert windows == {"local": 4096}, "a model the proxy gives no figure for has none"
    [request] = seen
    assert str(request.url) == "http://litellm.test/v1/models"
    assert request.headers["authorization"] == "Bearer sk-proxy"
    await fetch_windows(client, api_base="http://litellm.test")
    assert "authorization" not in seen[1].headers


@pytest.mark.parametrize(
    "answer",
    [
        httpx2.Response(401, json={"error": "no"}),
        httpx2.Response(500),
        httpx2.Response(200, content=b"<html>not json"),
        httpx2.Response(200, json=["not", "a", "list"]),
    ],
)
async def test_a_proxy_that_cannot_say_leaves_every_model_unknown(answer: httpx2.Response) -> None:
    client = httpx2.AsyncClient(transport=httpx2.MockTransport(lambda _: answer))
    assert await fetch_windows(client, api_base="http://litellm.test") == {}


async def test_an_unreachable_proxy_leaves_every_model_unknown() -> None:
    def down(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused", request=request)

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(down))
    assert await fetch_windows(client, api_base="http://litellm.test") == {}
