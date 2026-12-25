"""The operator's connection to their app: its server, spawned on stdio for each call.

The server is third-party code, run unsandboxed as the runner's user: nothing here contains a
hostile one. What is started is the vetted release's own program and nothing else, looked up
where it is installed (ADR-0105). It is started for one call, in its own process group, in an
empty temporary directory that is also its `HOME` (on Linux and macOS, where the SDK passes
`HOME` through), under a deadline, and ended with the group; its environment is the MCP SDK's
minimal one (`PATH`, `USER` and the like), the entry's own variables and the secrets the
operator names, so the runner's model keys and everything else stay out. What it prints to
stderr goes nowhere, and none of its words reach the model but its replies, which the toolset
frames. It reaches the app on the host it is given: loopback, or with `remote=True` a host of
the operator's tailnet, never without the add-on's token. Calls to one app run one at a time:
in this process by default, or in every process on one database with the application's `lock`,
such as PostgreSQL's `AdvisoryLock`. The app keeps its state, the operator's own session; the
server and lattice keep none (ADR-0085).
"""

import ipaddress
import logging
import os
import re
import shutil
import tempfile
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
from importlib.metadata import distributions
from pathlib import Path
from typing import Any, Final, Literal, Protocol, TextIO, cast

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import CallToolResult, Tool

from artifactr.connect.registry import PROTECTED, ConnectedServer, digest
from lattice_core.settings import Settings

__all__ = [
    "LOOPBACK",
    "PER_HOUR",
    "RETRY_AFTER",
    "TAILNET",
    "AppLock",
    "Connection",
    "ConnectionFailed",
    "PerHour",
    "ProcessLock",
    "ToolsFor",
    "per_hour_setting",
    "tools_setting",
]

logger = logging.getLogger("artifactr.connect")

LOOPBACK: Final = frozenset({"127.0.0.1", "::1"})
"""The hosts an app is reached on without `remote=True`: loopback's addresses, not a name that
a resolver could answer otherwise."""

TAILNET: Final = (
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("fd7a:115c:a1e0::/48"),
)
"""The addresses a tailnet gives its machines: a remote host is one of these, or a `.ts.net`
name."""

TS_NET: Final = re.compile(
    r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*\.ts\.net"
)
"""A `.ts.net` name: lowercase ASCII labels, none starting or ending with a hyphen, and nothing
else a URL could read as another host. Where it resolves isn't checked: an address is safer."""

RETRY_AFTER: Final = 30.0
"""The seconds a failed listing is remembered before the server is asked again."""


PER_HOUR: Final = 30
"""How many code and network calls each workspace may run in an hour, by default."""

PerHour = Callable[[str, str], Awaitable[int]]
"""The application's limit of a workspace's code and network calls in an hour, by its tenant and
its id."""


ToolsFor = Callable[[str, str], Awaitable[frozenset[str]]]
"""Which of an app's tools a workspace offers, by its tenant and its id."""


def tools_setting(settings: Settings, app: str) -> ToolsFor:
    """The tools a settings store holds for an app's workspaces: `connect-tools:<app>`.

    It is read each time.
    A value that isn't names raises, which `Connection` answers with no tools (lattice
    ADR-0030, artifactr ADR-0089).
    """
    key = f"connect-tools:{app}"

    async def read(tenant_id: str, workspace_id: str) -> frozenset[str]:
        value = await settings.value(tenant_id, workspace_id, key)
        if not isinstance(value, tuple):
            raise TypeError(f"{key} holds names")
        return frozenset(value)

    return read


def per_hour_setting(settings: Settings, app: str) -> PerHour:
    """The limit a settings store holds for an app: `connect-per-hour:<app>`, read each call.

    The store's own answer while it can't be read is its floor, 0; a value that isn't a number,
    or a key it doesn't declare, raises, which `Connection` answers with 0 too (lattice
    ADR-0030).
    """
    key = f"connect-per-hour:{app}"

    async def read(tenant_id: str, workspace_id: str) -> int:
        value = await settings.value(tenant_id, workspace_id, key)
        # A switch is a bool, which is an int: a number is neither it nor names nor amounts.
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"{key} holds a number")
        return value

    return read


class AppLock(Protocol):
    """What calls to one app take turns by: a lock for each app, by its server and address."""

    def held(self, key: str, *, wait: float) -> AbstractAsyncContextManager[None]:
        """Hold the key's lock, waiting for whoever holds it for at most `wait` seconds.

        Raises:
            TimeoutError: If it wasn't taken within `wait`.
        """
        ...


class ProcessLock:
    """A lock for each key in this process, on its one event loop.

    anyio's lock refuses to leave its event loop, and two runner processes don't share it: with
    more than one, on PostgreSQL, use `artifactr.sql.AdvisoryLock`; on any other database, run
    one runner process.
    """

    def __init__(self) -> None:
        self._locks: dict[str, anyio.Lock] = {}

    @asynccontextmanager
    async def held(self, key: str, *, wait: float) -> AsyncGenerator[None]:
        """Hold the key's lock, waiting at most `wait` seconds for it."""
        lock = self._locks.setdefault(key, anyio.Lock())
        with anyio.fail_after(wait):
            await lock.acquire()
        try:
            yield
        finally:
            lock.release()


PROCESS: Final = ProcessLock()
"""This process's locks, which every connection shares unless it is given another."""


class ConnectionFailed(Exception):
    """The server didn't start, didn't answer in time, made no sense, or isn't as vetted.

    Its message is lattice's own words, never the server's, so it can be shown to the model.
    """


class Connection:
    """How the runner reaches an operator's app: its vetted server, started on stdio.

    Args:
        server: The vetted server.
        command: The server's own program, installed ahead at the entry's release, so nothing
            is fetched within a call's deadline, and alone:
            `("/opt/connected/freecad/bin/freecad-mcp",)`. Each time it is started, the release
            must be installed beside it and name it as its program, or nothing runs: not a
            launcher such as `uvx`, nor a bridge to another server, whose address `host` can't
            hold to. That catches a mistake, not a forged install.
        host: The app's address, which the server is given as `--host`.
        port: The app's port, given as `--port`, for a server that takes one.
        remote: That the host is on the operator's tailnet, which encrypts and authenticates
            what the add-on's plain RPC doesn't: a tailnet's address or a `.ts.net` name.
        secrets: The names of variables in the runner's environment the server is given, such
            as `FREECAD_MCP_TOKEN`: read as it is spawned, and passed to nothing else. The
            add-on's token must then be set, or nothing is started.
        allow: The `code` and `network` tools the operator allows, by the server's name.
        unauthenticated: That the operator allows code and network tools through an add-on that
            takes no token, such as Blender's, which any local process can drive as well.
        scan: Whether a finding in the agent's code is shown to the approver (`warn`), or
            refuses the call before anyone is asked (`block`).
        deadline: The seconds one call may take, the server's start included.
        approval_ttl: The seconds an approval holds once asked: an older one runs nothing.
        lock: What calls to the app take turns by: this process's lock by default; with more
            than one runner process, PostgreSQL's `artifactr.sql.AdvisoryLock`.
        per_hour: How many tries at code and network calls each workspace may make to the app
            an hour: a number for every workspace, or the application's answer for each, by
            tenant and workspace, read each call: `per_hour_setting(grants, app)` reads the
            setting its admins narrow. Counted in the workspace's log; 0 if it can't be read.
        offer: The `read` and `edit` tools the operator offers, by the server's name: every one
            by default. With `allow`, the operator's layer of the tools a workspace may offer.
        ask: The `edit` tools that wait for a person before each call. `None` is the entry's own
            `asks`, the edits that delete; a list replaces them, so `()` asks for none and
            every edit's name asks for all. Name them all for an app whose edits act outside
            it, such as a machine. An approval is for one call, as a code call's is, but doesn't
            count toward `per_hour`, and needs no code key and no `artifactr:run_connected_code`.
        workspace_tools: Which of the app's tools each workspace offers, by tenant and
            workspace, read each listing and each call: `tools_setting(grants, app)` reads the
            setting its admins narrow. It only ever narrows `offer` and `allow`; none if it
            can't be read.

    Raises:
        ValueError: If `command` isn't one program alone; if the host isn't loopback without
            `remote`, or a tailnet's with it; if `remote` is given without the add-on's token;
            if a port is given to a server that takes none; if `allow` names a tool that isn't
            the server's `code` or `network`, or names one without the add-on's token, or, for
            an add-on that takes none, without `unauthenticated`; if `offer` names a tool that
            isn't its `read` or `edit`; if `ask` names a tool that isn't its `edit`.
    """

    def __init__(
        self,
        server: ConnectedServer,
        *,
        command: Sequence[str],
        host: str = "127.0.0.1",
        port: int | None = None,
        remote: bool = False,
        secrets: Sequence[str] = (),
        allow: Sequence[str] = (),
        unauthenticated: bool = False,
        scan: Literal["warn", "block"] = "warn",
        deadline: float = 30.0,
        approval_ttl: float = 15 * 60,
        lock: AppLock = PROCESS,
        per_hour: int | PerHour = PER_HOUR,
        offer: Sequence[str] | None = None,
        ask: Sequence[str] | None = None,
        workspace_tools: ToolsFor | None = None,
    ) -> None:
        if len(command) != 1:
            raise ValueError(
                f"a command is {server.title}'s server's own program, installed, with no arguments:"
                " its app's address is `host`"
            )
        tokened = server.token is not None and server.token in secrets
        if remote and not _tailnet(host):
            raise ValueError(f"{host} isn't a tailnet's address or .ts.net name")
        if not remote and host not in LOOPBACK:
            raise ValueError(f"{host} isn't loopback: pass remote=True for a host on your tailnet")
        if remote and not tokened:
            raise ValueError(f"a remote {server.title} needs its add-on's token in secrets")
        if port is not None and not server.ports:
            raise ValueError(f"{server.title}'s server takes no port")
        if port is not None and not 1 <= port <= 65535:
            raise ValueError(f"{port} isn't a port")
        risks = {name: tool.risk for name, tool in server.tools.items()}
        if wrong := sorted(name for name in allow if risks.get(name) not in PROTECTED):
            raise ValueError(
                f"only {server.title}'s code and network tools are allowed, not {wrong}"
            )
        open_ = {name for name, risk in risks.items() if risk in ("read", "edit")}
        if offer is not None and (wrong := sorted(set(offer) - open_)):
            raise ValueError(f"only {server.title}'s read and edit tools are offered, not {wrong}")
        edits = {name for name, risk in risks.items() if risk == "edit"}
        if ask is not None and (wrong := sorted(set(ask) - edits)):
            raise ValueError(f"only {server.title}'s edit tools are asked about, not {wrong}")
        if allow and not tokened and not (server.token is None and unauthenticated):
            raise ValueError(
                f"code and network tools need {server.token} in secrets"
                if server.token is not None
                else f"{server.title}'s add-on takes no token: allow its code and network "
                "tools only with unauthenticated=True"
            )
        if allow and not tokened:
            logger.warning(
                "%s runs code through an add-on with no token: any local process can too",
                server.title,
            )
        self._server = server
        self._allow = frozenset(allow)
        self._scan: Literal["warn", "block"] = scan
        self._deadline = deadline
        self._approval_ttl = approval_ttl
        (self._program,) = command
        self._options = ("--host", host, *(("--port", str(port)) if port is not None else ()))
        self._secrets = tuple(secrets)
        self._tools: list[Tool] | None = None
        self._failed_at: float | None = None
        self._lock = lock
        self._per_hour = per_hour
        self._offer = frozenset(open_ if offer is None else offer)
        self._ask = frozenset(server.asks if ask is None else ask)
        self._tools_for = workspace_tools
        self._key = "\0".join(("artifactr.connect", server.app, *self._options))

    @property
    def server(self) -> ConnectedServer:
        """The vetted server."""
        return self._server

    @property
    def allow(self) -> frozenset[str]:
        """The `code` and `network` tools the operator allows."""
        return self._allow

    @property
    def ask(self) -> frozenset[str]:
        """The `edit` tools that wait for a person before each call."""
        return self._ask

    async def workspace_offers(self, tenant_id: str, workspace_id: str) -> frozenset[str]:
        """The tools the workspace offers, of the operator's: read now, and none if it can't be.

        The operator's offer and `allow`, narrowed by `workspace_tools` where it is given.
        """
        operators = self._offer | self._allow
        if self._tools_for is None:
            return operators
        try:
            return operators & await self._tools_for(tenant_id, workspace_id)
        except Exception as error:
            logger.warning(
                "%s's tools in the workspace can't be read (%s): none is offered",
                self._server.title,
                type(error).__name__,
                exc_info=True,
            )
            return frozenset()

    @property
    def scan(self) -> Literal["warn", "block"]:
        """Whether a finding is shown to the approver, or refuses the call."""
        return self._scan

    @property
    def deadline(self) -> float:
        """The seconds one call may take."""
        return self._deadline

    async def per_hour(self, tenant_id: str, workspace_id: str) -> int:
        """How many tries at code and network calls the workspace may make an hour, read now.

        A `PerHour` that fails, such as a settings store that can't be read, answers 0, so the
        call is refused rather than run uncounted.
        """
        if isinstance(self._per_hour, int):
            return self._per_hour
        try:
            return await self._per_hour(tenant_id, workspace_id)
        except Exception:
            logger.warning("%s's hourly limit can't be read: none is run", self._server.title)
            return 0

    @property
    def approval_ttl(self) -> float:
        """The seconds an approval holds once asked."""
        return self._approval_ttl

    async def tools(self) -> list[Tool]:
        """The tools the server lists, read once in the process and kept.

        Raises:
            ConnectionFailed: If listing failed, now or within the last `RETRY_AFTER` seconds.
        """
        if self._tools is None:
            if self._failed_at is not None and time.monotonic() - self._failed_at < RETRY_AFTER:
                raise ConnectionFailed(f"{self._server.title} didn't answer a moment ago")
            try:
                async with self._turn():
                    listed = await self._spawn(lambda session: session.list_tools())
            except ConnectionFailed:
                self._failed_at = time.monotonic()
                raise
            self._tools = listed.tools
        return self._tools

    async def call(self, name: str, arguments: dict[str, Any]) -> CallToolResult:
        """Call one of the server's tools, once the server it spawned still says it is as vetted.

        The server is a new process for each call, so the tool is checked against its entry's
        digest in the same session that calls it. Calls to one app run one at a time.
        """

        async def checked(session: ClientSession) -> CallToolResult:
            listed = {tool.name: tool for tool in (await session.list_tools()).tools}
            tool = listed.get(name)
            vetted = self._server.tools[name].digest
            if tool is None or digest(name, tool.description, tool.input_schema) != vetted:
                raise ConnectionFailed(f"{name} isn't the tool that was vetted: it wasn't run")
            return await session.call_tool(name, arguments)

        async with self._turn():
            return await self._spawn(checked)

    @asynccontextmanager
    async def _turn(self) -> AsyncGenerator[None]:
        """Wait for the app's turn, for at most the call's deadline, and hold it."""
        async with AsyncExitStack() as stack:
            try:
                await stack.enter_async_context(self._lock.held(self._key, wait=self._deadline))
            except TimeoutError:
                logger.warning("%s: another call held it past the deadline", self._server.title)
                raise ConnectionFailed(
                    f"{self._server.title} was busy with another call past the deadline"
                ) from None
            yield

    async def _spawn[T](self, work: Callable[[ClientSession], Awaitable[T]]) -> T:
        """Start the server, do the work, and end it, within the deadline.

        Raises:
            ConnectionFailed: Past the deadline, if the add-on's token isn't set, if the server
                ended, made no sense or is another release, or if the work refused. Each is
                logged for the operator as a warning, in lattice's words, so with no secret.
        """
        try:
            return await self._spawned(work)
        except ConnectionFailed as failed:
            logger.warning("%s: %s", self._server.key, failed)
            raise

    async def _spawned[T](self, work: Callable[[ClientSession], Awaitable[T]]) -> T:
        """`_spawn`'s work, before its failure is logged."""
        server = self._server
        named = {name: os.environ.get(name, "") for name in self._secrets}
        if server.token is not None and server.token in named and not named[server.token]:
            raise ConnectionFailed(f"{server.token} isn't set: {server.title} wasn't started")
        program = _installed(self._program, server.version)
        if program is None:
            raise ConnectionFailed(
                f"{server.title}'s command isn't the program of an installed {server.version}:"
                " it wasn't started"
            )
        with (
            tempfile.TemporaryDirectory(prefix=f"connect-{server.app}-") as directory,
            _nowhere() as nowhere,
        ):
            env = {**server.env, **{n: v for n, v in named.items() if v}, "HOME": directory}
            parameters = StdioServerParameters(
                command=program, args=[*self._options], env=env, cwd=directory
            )
            try:
                # anyio's deadline: stdio_client ends the server's group in a shielded scope.
                with anyio.fail_after(self._deadline):
                    # No sampling, roots or elicitation callback: the session declares none, so
                    # a server can't drive the model or ask a person anything. Its instructions
                    # are never read.
                    async with (
                        stdio_client(parameters, errlog=nowhere) as (read, write),
                        ClientSession(read, write) as session,
                    ):
                        version = (await session.initialize()).server_info.version
                        if version != server.reported_version:
                            raise ConnectionFailed(
                                f"{server.title}'s server says it is {version!r}, not the "
                                f"vetted {server.reported_version!r}: it wasn't run"
                            )
                        return await work(session)
            except TimeoutError:
                title = server.title
                raise ConnectionFailed(f"{title} took more than {self._deadline:.3g}s") from None
            except Exception as error:
                if isinstance(refused := _innermost(error), ConnectionFailed):
                    raise refused from None
                raise ConnectionFailed(
                    f"{server.title}'s server ended, or replied with what isn't MCP"
                ) from error


def _installed(command: str, release: str) -> str | None:
    """The path of a command that is a release's own program, or None if it isn't.

    The release, such as `freecad-mcp==0.1.27`, is looked for where an installer puts a program's
    package, `lib/python*/site-packages` beside its `bin` (`Lib` beside `Scripts` on Windows), by
    the metadata the installer wrote: nothing of it is run to find out. A link to the program, as
    `uv tool install` makes, is followed.
    """
    found = shutil.which(command)
    if found is None:
        return None
    program = Path(found).resolve()
    name, _, version = release.partition("==")
    root = program.parent.parent
    beside = [*root.glob("lib/python*/site-packages"), root / "Lib" / "site-packages"]
    programs = {
        script.name
        for package in distributions(name=name, path=[str(path) for path in beside])
        if package.version == version
        for script in package.entry_points.select(group="console_scripts")
    }
    return str(program) if program.name.removesuffix(".exe") in programs else None


def _nowhere() -> TextIO:
    """Where the server's stderr goes: nowhere, so none of its words reach the model or a log."""
    return open(os.devnull, "w")


def _tailnet(host: str) -> bool:
    """Whether a host is a tailnet's: one of its addresses, or a `.ts.net` name."""
    if TS_NET.fullmatch(host):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return any(address in network for network in TAILNET)


def _innermost(error: BaseException) -> BaseException:
    """The first error an exception group holds, however deeply, or the error itself."""
    if isinstance(error, BaseExceptionGroup):
        return _innermost(cast(BaseExceptionGroup[BaseException], error).exceptions[0])
    return error
