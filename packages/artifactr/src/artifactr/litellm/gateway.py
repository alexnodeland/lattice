"""LiteLLM as the model gateway: a model over the proxy, and what each request carries."""

import dataclasses
import json
import re
from collections.abc import AsyncIterable, Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, cast, override

from opentelemetry import propagate
from pydantic_ai import AgentStreamEvent, RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    RetryPromptPart,
    ToolReturnPart,
)
from pydantic_ai.models import ModelRequestContext
from pydantic_ai.settings import ModelSettings

from artifactr.agent import RunFailure, Session
from artifactr.core import TenantId, UserActor, WorkspaceId
from artifactr.telemetry import current_trace_id
from lattice_core.litellm import add_propagated_tags, litellm_model
from lattice_core.tags import request_tags

__all__ = [
    "ECHO_TOOLS",
    "GUARDRAIL_BLOCKED",
    "TOOL_RESULT_GUARDRAILS",
    "GuardrailBlocked",
    "GuardrailPolicy",
    "LiteLLMGateway",
    "TenantKey",
    "guardrail_block",
    "litellm_model",
]

TenantKey = Callable[[TenantId], Awaitable[str | None]]
"""Returns the LiteLLM virtual key of a tenant's team, or None for the model's own key.

A port the application implements (ADR-0034): keys come from its secret store, and artifactr
never logs them or puts them on spans.
"""

GuardrailPolicy = Callable[[TenantId, WorkspaceId], Awaitable[Sequence[str]]]
"""Returns the names of the LiteLLM guardrails a workspace's requests use."""

ECHO_TOOLS: Final = frozenset({"read_app"})
"""The tools whose results only repeat what a model wrote: ``read_app``, a mini app's HTML, which
only an agent writes (ADR-0098)."""

TOOL_RESULT_GUARDRAILS: Final = frozenset({"prompt-injection"})
"""The guardrails that read only a request's tool results, as stackr's proxy configures
``prompt-injection``, left out of a request whose every tool result came from an echo tool."""

GUARDRAIL_BLOCKED = "guardrail_blocked"
"""The ``run_ended`` reason of a run whose model request a guardrail blocked."""

_GUARDRAIL_NAME = re.compile(r"guardrail(?:_name)?[\"']?\s*[:=]\s*[\"']([\w.-]+)[\"']", re.I)


class GuardrailBlocked(RunFailure):
    """A model request that one of the gateway's guardrails blocked.

    The run fails with the reason ``guardrail_blocked`` and this message, which names the
    guardrail but never repeats what was blocked.

    Args:
        guardrail: The guardrail's name, when the gateway said.
    """

    def __init__(self, guardrail: str | None) -> None:
        which = f"the {guardrail} guardrail" if guardrail else "a guardrail"
        super().__init__(f"The model request was blocked by {which}.", reason=GUARDRAIL_BLOCKED)
        self.guardrail = guardrail


def guardrail_block(error: ModelHTTPError) -> GuardrailBlocked | None:
    """Return the guardrail block a model request's HTTP error reports, if it is one.

    LiteLLM answers a request a guardrail blocks with HTTP 400 and an error that names the
    guardrail; other errors are not guardrail blocks.
    """
    if error.status_code != 400:
        return None
    text = json.dumps(error.body, default=str)
    if "guardrail" not in text.lower():
        return None
    name = _GUARDRAIL_NAME.search(text)
    return GuardrailBlocked(name.group(1) if name else None)


@dataclass
class LiteLLMGateway(AbstractCapability[Session[Any]]):
    """Attach tenancy, the session, the trace, a tenant's key and guardrails to each request.

    Give it to an agent beside ``ArtifactWorkspace``, with a :func:`litellm_model`. Before each
    model request it adds, through the request's ``extra_body`` and ``extra_headers``:

    - LiteLLM metadata: the tenant, workspace, thread and run, the thread as the session, the
      person as the user, the trace id (so LiteLLM's own traces join the turn's), and tags,
      including the ``rule:`` and ``kind:`` trace tags Langfuse is propagating, such as
      relayr's for a rule's turn
    - the W3C trace context, as ``traceparent``
    - the guardrails the workspace's policy names
    - the tenant's virtual key, as the request's ``Authorization``, from ``tenant_key``

    An ``extra_body`` the settings already carry is kept beside the gateway's metadata, so a
    model's ``extra_body={"mock_response": "..."}`` still has the proxy mock its reply.

    A request a guardrail blocks fails the run with a :class:`GuardrailBlocked`, recorded as
    ``guardrail_blocked``, and is not retried.

    A guardrail that reads only tool results, such as ``prompt-injection``, is left out of a
    request whose tool results all came from tools that only repeat what a model wrote, such as
    ``read_app``: they hold nothing from outside, and the proxy already leaves the model's own
    tool arguments unscanned. Every tool result in the request counts, since the thread's
    history carries the old ones; one from anywhere else keeps the guardrail (ADR-0098).

    Args:
        tenant_key: Returns a tenant's LiteLLM key; the model's own key is used without one.
        guardrails: Returns the guardrails a workspace's requests use.
        tags: More tags for every request, such as the application's name. They must not
            repeat the gateway's own, nor start as they do: ``artifactr``, ``tenant:``,
            ``workspace:`` or ``tenant-workspace:``.
        echo_tools: The tools whose results only repeat what a model wrote; :data:`ECHO_TOOLS`
            if omitted.
        tool_result_guardrails: The guardrails that read only tool results;
            :data:`TOOL_RESULT_GUARDRAILS` if omitted.
    """

    tenant_key: TenantKey | None = None
    guardrails: GuardrailPolicy | None = None
    tags: Sequence[str] = ()
    echo_tools: Collection[str] = ECHO_TOOLS
    tool_result_guardrails: Collection[str] = TOOL_RESULT_GUARDRAILS

    @override
    async def before_model_request(
        self, ctx: RunContext[Session[Any]], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        """Add the gateway's metadata, guardrails and key to the request."""
        body, headers = await self.request_options(ctx.deps, request_context.messages)
        settings: dict[str, Any] = dict(request_context.model_settings or {})
        settings["extra_body"] = {**_mapping(settings.get("extra_body")), **body}
        settings["extra_headers"] = {**_mapping(settings.get("extra_headers")), **headers}
        return dataclasses.replace(request_context, model_settings=cast(ModelSettings, settings))

    async def request_options(
        self, session: Session[Any], messages: Sequence[ModelMessage] = ()
    ) -> tuple[dict[str, Any], dict[str, str]]:
        """Return the extra body and headers of a model request in a session's run.

        Args:
            session: The run's session.
            messages: The request's messages, whose tool results decide whether the guardrails
                that read only tool results are sent.
        """
        workspace = session.workspace
        tenant_id, workspace_id = workspace.tenant_id, workspace.workspace_id
        metadata: dict[str, Any] = {
            "tenant_id": tenant_id,
            # Not workspace_id: LiteLLM refuses it, as the name of a provider's setting.
            "workspace": workspace_id,
            "thread_id": session.thread_id,
            "run_id": session.run_id,
            "session_id": session.thread_id,
            "tags": add_propagated_tags(
                ["artifactr", *request_tags(tenant_id, workspace_id), *self.tags]
            ),
        }
        if isinstance(person := session.on_behalf_of, UserActor):
            metadata["trace_user_id"] = person.id
        if (trace_id := current_trace_id()) is not None:
            metadata["existing_trace_id"] = trace_id
        body: dict[str, Any] = {"metadata": metadata}
        names = await self.guardrails(tenant_id, workspace_id) if self.guardrails else ()
        if names and _only_echoes(messages, self.echo_tools):
            names = [name for name in names if name not in self.tool_result_guardrails]
        if names:
            body["guardrails"] = list(names)
        headers: dict[str, str] = {}
        propagate.inject(headers)
        if self.tenant_key is not None and (key := await self.tenant_key(tenant_id)):
            headers["Authorization"] = f"Bearer {key}"
        return body, headers

    @override
    async def on_model_request_error(
        self,
        ctx: RunContext[Session[Any]],
        *,
        request_context: ModelRequestContext,
        error: Exception,
    ) -> ModelResponse:
        """Turn a guardrail's block into a typed run failure; let other errors through."""
        if isinstance(error, ModelHTTPError) and (blocked := guardrail_block(error)) is not None:
            raise blocked from error
        raise error

    @override
    async def wrap_run_event_stream(
        self, ctx: RunContext[Session[Any]], *, stream: AsyncIterable[AgentStreamEvent]
    ) -> AsyncIterable[AgentStreamEvent]:
        """Turn a guardrail's block into a typed run failure in a streamed run too.

        A streamed request is sent as its events are first read, so its HTTP error surfaces
        here rather than in :meth:`on_model_request_error`.
        """
        try:
            async for event in super().wrap_run_event_stream(ctx, stream=stream):
                yield event
        except ModelHTTPError as error:
            if (blocked := guardrail_block(error)) is None:
                raise
            raise blocked from error


def _only_echoes(messages: Sequence[ModelMessage], echo_tools: Collection[str]) -> bool:
    """Whether the messages hold tool results, and each came from one of the echo tools."""
    tools = [
        part.tool_name
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, ToolReturnPart)
        or (isinstance(part, RetryPromptPart) and part.tool_name is not None)
    ]
    return bool(tools) and all(tool in echo_tools for tool in tools)


def _mapping(value: object) -> dict[str, Any]:
    return dict(cast(Mapping[str, Any], value)) if isinstance(value, Mapping) else {}
