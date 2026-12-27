"""What a chat's limits are decided from: the settings and what each model can read (ADR-0113).

:class:`Limits` is the one object that gathers them. :class:`~artifactr.workspace.Workspaces`
holds it, so what is refused as a chat's own value is set, what the context read answers and,
later, what a turn goes by can't disagree. It decides nothing:
:func:`~artifactr.core.limits_in_effect` and :func:`~artifactr.core.ceiling_of` do.
"""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import suppress
from typing import Final

from artifactr.core import (
    STRATEGIES,
    Ceiling,
    NotFound,
    SetThreadSetting,
    SettingValues,
    TenantId,
    Thread,
    ThreadLimits,
    ValidationFailed,
    WorkspaceId,
    ceiling_of,
    limits_in_effect,
)
from lattice_core.context import UNKNOWN_WINDOW, ContextWindow
from lattice_core.settings import (
    CHAT_NAME,
    COMPACT_AT,
    COMPACT_AUTO,
    COMPACT_HOW,
    COMPACT_KEEP,
    CONTEXT_MAX,
    KNOWN_SETTINGS,
    TURN_REQUESTS,
    AmountMap,
    Amounts,
    FailedRead,
    PersonSettings,
    Setting,
    SettingsDefaults,
    Value,
)

WindowOf = Callable[[str | None], Awaitable[ContextWindow]]
"""What a model holds, in tokens, or unknown: the host's answer for a model by the name a message
gives it, and for ``None``, the agent's own (ADR-0108)."""

_OURS: Final = (COMPACT_AUTO, COMPACT_AT, COMPACT_HOW, COMPACT_KEEP)
_DECLARED: Final = {key: KNOWN_SETTINGS[key] for key in _OURS}
"""lattice-core's own. ``context-max`` is each application's, over the models it offers."""


_TURN_REQUESTS: Final = KNOWN_SETTINGS[TURN_REQUESTS]
_CHAT_NAME: Final = KNOWN_SETTINGS[CHAT_NAME]
_KEYS: Final = (*_OURS, CONTEXT_MAX)
_NO_MAXIMUM: Final = AmountMap()
"""What ``context-max`` is where no layer sets one, and where the application declares none."""


class Limits:
    """Where a chat's limits come from. Give it to ``Workspaces(limits=...)``.

    Without any argument every chat follows lattice-core's defaults, may have its own ``compact:``
    values below them, and has no maximum but what its model can read, which nobody said.

    Args:
        settings: The settings' port, such as grantr's ``Grants``. It is asked with no person for
            the workspace's values, which bound every chat's, and with whoever started a chat for
            theirs. A key it doesn't know has lattice-core's default. Without one, every key has.
        context_max: The application's ``context-max``, as its settings' registry declares it
            (:func:`lattice_core.settings.context_max`): the models a chat may have a maximum of
            its own for, and between which numbers. Without it none can be set for a chat; what
            the port answers for the workspace and the starter still holds.
        window_of: What a model can read (ADR-0108); without it, unknown for every model.
        own_model: The host's name for the agent's own model, which a message that names none is
            answered with, and which ``context-max`` keeps its maximum by.

    Raises:
        ValueError: If ``context_max`` isn't ``context-max``, a number for each of some names.
    """

    def __init__(
        self,
        settings: PersonSettings | None = None,
        *,
        context_max: Setting | None = None,
        window_of: WindowOf | None = None,
        own_model: str | None = None,
    ) -> None:
        self._settings = settings or SettingsDefaults()
        self._window_of = window_of
        self.own_model: Final = own_model
        self._declared: Mapping[str, Setting] = _DECLARED
        self._models: frozenset[str] = frozenset()
        if context_max is not None:
            if context_max.key != CONTEXT_MAX or not isinstance(context_max.kind, Amounts):
                raise ValueError(f"{context_max.key} isn't {CONTEXT_MAX}, a number for each model")
            self._declared = {**_DECLARED, CONTEXT_MAX: context_max}
            self._models = context_max.kind.universe

    async def window(
        self, model: str | None, *, otherwise: WindowOf | None = None
    ) -> ContextWindow:
        """What ``model`` can read, as the host says, or as ``otherwise`` does if it gave no way.

        The agent's own model is asked for as such, by its name too: a host may know the name
        only as its own, and what is refused as a maximum is set must be what is read.
        """
        window_of = self._window_of or otherwise
        if model == self.own_model:
            model = None
        return UNKNOWN_WINDOW if window_of is None else await window_of(model)

    async def in_effect(
        self,
        tenant_id: TenantId,
        workspace_id: WorkspaceId,
        thread: Thread,
        *,
        model: str | None,
        window: ContextWindow,
    ) -> ThreadLimits:
        """A thread's limits with ``model``, which can read ``window``.

        Raises:
            TypeError: If the settings' port answers a key with a value of another kind.
        """
        named = self.own_model if model is None else model
        workspace, unread = await self._values(tenant_id, workspace_id, None, named)
        starter = workspace
        if thread.started_by is not None:
            person = thread.started_by.id
            starter, theirs = await self._values(tenant_id, workspace_id, person, named)
            unread = unread or theirs
        return limits_in_effect(
            thread.settings,
            model=named,
            starter=starter,
            workspace=workspace,
            window=window,
            unread=unread,
        )

    async def turn_requests(
        self, tenant_id: TenantId, workspace_id: WorkspaceId, person: str | None
    ) -> int:
        """The most requests to the model one turn may make, for the person it acts for.

        It is the setting's value for them: the operator's, lowered by their tenant, workspace
        and own layers (lattice ADR-0051). With no person, the workspace's. A key the port
        doesn't know, or can't read, has what lattice-core declares.

        Raises:
            TypeError: If the settings' port answers with a value that isn't a number.
        """
        declared = _TURN_REQUESTS.default
        found = await self._ask(tenant_id, workspace_id, person, (TURN_REQUESTS,))
        limit = found.get(TURN_REQUESTS, declared)
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise TypeError(f"{TURN_REQUESTS} is a number")
        return limit

    async def names_chats(
        self, tenant_id: TenantId, workspace_id: WorkspaceId, person: str | None
    ) -> bool:
        """Whether a new chat is named by itself, for the person who started it (ADR-0123).

        It is the setting ``chat:name``'s value for them: on unless their tenant, workspace or
        they turned it off. With no person, the workspace's. A key the port doesn't know has what
        lattice-core declares; one it can't read is off, the harmless answer.

        Raises:
            TypeError: If the settings' port answers with a value that isn't on or off.
        """
        found = await self._ask(tenant_id, workspace_id, person, (CHAT_NAME,))
        on = found.get(CHAT_NAME, _CHAT_NAME.default)
        if not isinstance(on, bool):
            raise TypeError(f"{CHAT_NAME} is on or off")
        return on

    async def ceiling(
        self, tenant_id: TenantId, workspace_id: WorkspaceId, command: SetThreadSetting
    ) -> Ceiling | None:
        """The most a thread's own value may be, or ``None`` for one that follows the settings.

        The workspace's values alone bound it, never its starter's, and what they are is not
        said.

        Raises:
            NotFound: If the application has no such setting, or offers no such model.
            ValidationFailed: If the value isn't one the setting may have anywhere.
            TypeError: If the settings' port answers a key with a value of another kind.
        """
        key, model, value = command.key, command.model, command.value
        if value is None:
            return None
        setting = self._declared.get(key)
        if setting is None:
            raise NotFound("setting", key)
        if model is not None and model not in self._models:
            raise NotFound("model", model)
        try:
            setting.value(value if model is None else {model: value})
        except ValueError as error:
            raise ValidationFailed(f"{key} must be {error}", []) from None
        workspace, _ = await self._values(tenant_id, workspace_id, None, model)
        window = UNKNOWN_WINDOW if model is None else await self.window(model)
        return ceiling_of(key, workspace, window)

    async def _values(
        self, tenant_id: TenantId, workspace_id: WorkspaceId, person: str | None, model: str | None
    ) -> tuple[SettingValues, bool]:
        """What the port answers for a workspace, or for a person in it, for one model.

        With it comes whether the port says that it couldn't read its store.
        """
        found = await self._ask(tenant_id, workspace_id, person, _KEYS)
        auto = found.get(COMPACT_AUTO, _DECLARED[COMPACT_AUTO].default)
        at = found.get(COMPACT_AT, _DECLARED[COMPACT_AT].default)
        how = found.get(COMPACT_HOW, _DECLARED[COMPACT_HOW].default)
        keep = found.get(COMPACT_KEEP, _DECLARED[COMPACT_KEEP].default)
        most = found.get(CONTEXT_MAX, _NO_MAXIMUM)
        if not isinstance(auto, bool) or isinstance(at, bool) or not isinstance(at, int):
            raise TypeError(f"{COMPACT_AUTO} is on or off, and {COMPACT_AT} a number")
        if not isinstance(how, str) or how not in STRATEGIES:
            raise TypeError(f"{COMPACT_HOW} is one of {', '.join(STRATEGIES)}")
        if isinstance(keep, bool) or not isinstance(keep, int):
            raise TypeError(f"{COMPACT_KEEP} is a number")
        if not isinstance(most, Mapping):
            raise TypeError(f"{CONTEXT_MAX} is a number for each model")
        values = SettingValues(
            auto,
            at,
            None if model is None else most.get(model),
            compact_how=how,
            compact_keep=keep,
        )
        return values, isinstance(found, FailedRead)

    async def _ask(
        self,
        tenant_id: TenantId,
        workspace_id: WorkspaceId,
        person: str | None,
        keys: Sequence[str],
    ) -> Mapping[str, Value]:
        """The port's answers, in one call, or one for each key if it doesn't know them all.

        A port raises for the whole call where it doesn't know one key, and what it does know of
        the others, such as that an admin turned compaction off, must not be lost with it.
        """
        try:
            return await self._settings.values(tenant_id, workspace_id, person, keys)
        except KeyError:
            found: dict[str, Value] = {}
            unread = False
            for key in keys:
                with suppress(KeyError):
                    one = await self._settings.values(tenant_id, workspace_id, person, (key,))
                    unread = unread or isinstance(one, FailedRead)
                    found.update(one)
            return FailedRead(found) if unread else found
