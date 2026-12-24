"""Models over a LiteLLM proxy: the ``litellm`` extra."""

import asyncio
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Final, cast

import httpx2
from opentelemetry import context
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.profiles.openai import OpenAIModelProfile
from pydantic_ai.providers.litellm import LiteLLMProvider
from pydantic_ai.settings import ModelSettings

from lattice_core.context import gateway_windows
from lattice_core.models import is_local_model

__all__ = [
    "PROPAGATED_TAG_PREFIXES",
    "GatewayWindows",
    "add_propagated_tags",
    "fetch_windows",
    "litellm_model",
]

_PROPAGATED_TAGS: Final = "langfuse.propagated.tags"
"""The key Langfuse's ``propagate_attributes(tags=...)`` keeps a trace's tags under in
OpenTelemetry's context. It is Langfuse's internal one, built by ``_get_propagated_context_key``
in ``langfuse/_client/propagation.py`` (the SDK has no public getter), and verified in the version
the lockfile holds, langfuse 4.16.0, of the supported range. The libraries' gateway tests set tags
with ``propagate_attributes`` and read them in the request, so a release that renames the key
fails there (lattice ADR-0022)."""

PROPAGATED_TAG_PREFIXES: Final = ("rule:", "kind:")
"""The kinds of trace tag that reach LiteLLM: a rule's name and an artifact's kind, which are as
many as the application defines. ``thread:`` and ``chain:`` tags stay in Langfuse, since each
thread and each chain would add a row to LiteLLM's tag spend per day, without bound; a thread's
cost is read from Langfuse's session. ``tenant:`` and ``workspace:`` are in a request already."""


def litellm_model(
    model: str,
    *,
    api_base: str | None = None,
    api_key: str | None = None,
    http_client: httpx2.AsyncClient | None = None,
    settings: ModelSettings | None = None,
    local: bool | None = None,
) -> OpenAIChatModel:
    """Return a pydantic-ai model that calls a LiteLLM proxy's model group.

    Routing, fallbacks, budgets and guardrails are the proxy's configuration; the model only
    names the group.

    Args:
        model: The proxy's model group, such as ``claude-sonnet``.
        api_base: The proxy's URL, such as ``http://litellm:4000``. Defaults to the provider's
            environment variables.
        api_key: The proxy key used when a request carries no tenant's key.
        http_client: The HTTP client, for tests or a shared connection pool.
        settings: The model's default settings, as every pydantic-ai model takes them, such as
            a ``temperature``. An agent's or a run's ``model_settings`` override them key by
            key.
        local: Whether the group is served on the operator's own hardware; told by its name
            (:func:`~lattice_core.models.is_local_model`) if omitted. An agent's instructions
            are several system messages, which some local models' chat templates refuse, so a
            local model is sent them as one. A hosted model is sent them apart, since a
            provider's prompt cache can then keep those that never change.
    """
    if http_client is None:
        provider = LiteLLMProvider(api_key=api_key, api_base=api_base)
    else:
        provider = LiteLLMProvider(api_key=api_key, api_base=api_base, http_client=http_client)
    merged = is_local_model(model) if local is None else local
    profile = OpenAIModelProfile(openai_chat_supports_multiple_system_messages=not merged)
    return OpenAIChatModel(model, provider=provider, settings=settings, profile=profile)


def add_propagated_tags(tags: Sequence[str]) -> list[str]:
    """Return ``tags`` and the bounded trace tags Langfuse is propagating in the current context.

    The trace tags whose prefix is in :data:`PROPAGATED_TAG_PREFIXES`, such as ``rule:<name>`` or
    ``kind:<artifact kind>``, reach LiteLLM's spend and logs this way, whichever package set them
    (lattice ADR-0022). A tag already in ``tags`` is not added again, so the request lists each
    once, in order: ``tags``, then the propagated tags in the order Langfuse holds them. Without
    Langfuse, or outside a ``propagate_attributes`` block, it returns ``tags``.

    Args:
        tags: The tags a request carries already.
    """
    propagated = context.get_value(_PROPAGATED_TAGS)
    held = cast("list[object]", propagated) if isinstance(propagated, list) else []
    extra = (
        tag for tag in held if isinstance(tag, str) and tag.startswith(PROPAGATED_TAG_PREFIXES)
    )
    return list(dict.fromkeys([*tags, *extra]))


async def fetch_windows(
    client: httpx2.AsyncClient | None = None, *, api_base: str, api_key: str | None = None
) -> dict[str, int]:
    """Return what each model group holds, in tokens, as the proxy's model list says.

    The proxy's ``GET /v1/models``, which any key it knows may read, gives a group's
    ``max_input_tokens`` when the proxy has one: from a group's ``model_info`` in its config,
    or from LiteLLM's bundled prices. The proxy never asks a local server (llama.cpp's
    ``/props``) what it was started with, so a local group has a figure only where the operator
    wrote it, and a group the proxy knows by name may give the model's nominal size, which the
    operator's own figure overrides (:func:`~lattice_core.context.window_of`).

    A proxy that can't be reached, refuses, or answers anything but a model list gives no
    figures, so every model is unknown rather than the request failing.

    Args:
        client: The HTTP client, for a shared connection pool or a test's transport; one that
            waits ten seconds at most is made for the call if omitted.
        api_base: The proxy's URL, such as ``http://litellm:4000``.
        api_key: The key to read the list with; none sends no ``Authorization`` header.
    """
    headers = {} if api_key is None else {"Authorization": f"Bearer {api_key}"}
    url = f"{api_base.rstrip('/')}/v1/models"
    try:
        if client is None:
            async with httpx2.AsyncClient(timeout=10.0) as own:
                response = await own.get(url, headers=headers)
        else:
            response = await client.get(url, headers=headers)
        response.raise_for_status()
        payload: object = response.json()
    except (httpx2.HTTPError, ValueError):
        return {}
    return gateway_windows(payload)


class GatewayWindows:
    """The proxy's figures, read when first asked and again after a while.

    Calling it gives :func:`fetch_windows`'s answer, kept ``ttl`` seconds; an empty answer, which
    a proxy that was down or refused gives, is kept only ``retry`` seconds, so a proxy that
    starts later is asked again soon. Asked at once from several tasks, it asks the proxy once.

    Args:
        api_base: The proxy's URL.
        api_key: The key to read the list with.
        ttl: Seconds an answer holds.
        retry: Seconds an empty answer holds.
        client: The HTTP client, as :func:`fetch_windows` takes it.
        clock: The monotonic time in seconds, for a test's.
    """

    def __init__(
        self,
        api_base: str,
        api_key: str | None = None,
        *,
        ttl: float = 300.0,
        retry: float = 30.0,
        client: httpx2.AsyncClient | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._api_base = api_base
        self._api_key = api_key
        self._ttl = ttl
        self._retry = retry
        self._client = client
        self._clock = clock
        self._lock = asyncio.Lock()
        self._windows: dict[str, int] = {}
        self._until = float("-inf")

    async def __call__(self) -> Mapping[str, int]:
        """Return what each model group holds, as of the last time the proxy was asked."""
        async with self._lock:
            now = self._clock()
            if now >= self._until:
                self._windows = await fetch_windows(
                    self._client, api_base=self._api_base, api_key=self._api_key
                )
                self._until = now + (self._ttl if self._windows else self._retry)
            return self._windows
