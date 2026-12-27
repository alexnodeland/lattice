# Serving over WebSocket and REST

`artifactr.fastapi` (the `fastapi` extra) serves workspaces to your frontend: the thread protocol over WebSocket, and REST endpoints for the same commands and for reads. Both are one FastAPI router, and both hand every command to `Runner.execute`, so a message or an edit behaves the same whichever way it arrives ([ADR-0048](../adr/0048-surfaces-over-the-runner.md)). The wire format is specified in the [thread protocol](../protocol.md).

## Adding the router

```python
import contextlib
from collections.abc import AsyncGenerator

from fastapi import FastAPI
from starlette.requests import HTTPConnection

from artifactr import InMemoryStorage, Runner, UserActor, Workspaces
from artifactr.core import Actor, TenantId
from artifactr.fastapi import Unauthorized, artifactr_router

workspaces = Workspaces(InMemoryStorage(), types=[Plan, Brief])
runner = Runner(agent, app=None)


async def resolve_actor(connection: HTTPConnection) -> tuple[TenantId, Actor]:
    session = await sessions.load(connection.cookies.get("session"))  # your authentication
    if session is None:
        raise Unauthorized("sign in first")
    return session.tenant_id, UserActor(id=session.user_id, name=session.display_name)


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    yield
    await runner.aclose()


app = FastAPI(lifespan=lifespan)
app.include_router(artifactr_router(workspaces, runner, resolve_actor=resolve_actor), prefix="/v1")
```

The router needs no lifespan of its own, but the runner does. Keep one `Workspaces` and one `Runner` per process: the runner owns the process's runs and their live output. Its runs are tasks in the process, and at shutdown `runner.aclose()` stops every run still going and waits for each to record that it stopped. Close the runner before closing storage, such as before `await engine.dispose()` for [SQL storage](storage.md#sql-storage). A process that dies without closing it leaves its runs `running` until their threads are next claimed, when they are recorded as abandoned ([Running the agent](agent.md#running-the-agent)). As the application starts, before it yields, call `await runner.recover(workspace)` for each of its workspaces, opened with `workspaces.keeper(tenant_id, workspace_id, actor=SystemActor())`, so what a process that died was asked is taken, and the runs it left `running` are recorded as abandoned rather than listed as active in every `welcome` until someone posts; docplan's lifespan pages through `workspaces.list` to do it, and stackr's template, whose tenants are grantr's, does it the first time each workspace opens in the process. It reads every thread's cursors, one after another, so a deployment with many threads starts more slowly; it is idempotent, so a replica may run it on a schedule instead.

## Authentication and authorization

Authentication is your application's. `resolve_actor` receives the `HTTPConnection` of each REST request, and of each WebSocket before it is accepted, and returns the tenant and the actor. It can read headers, cookies or query parameters; browsers cannot set headers on a WebSocket, so a cookie or a short-lived token in the query string is usual there. Raise `Unauthorized` to refuse: REST answers 401, and the WebSocket is closed with code 4401. Raise `Forbidden` for a caller who is signed in but may not be served, such as one outside the tenant it names: 403, and 4403. An `HTTPException` it raises answers with its status, and closes the WebSocket with 4000 and the status.

The actor always comes from `resolve_actor`, never from the client's frames, so a client cannot act as someone else.

To decide what an actor may do, give `Workspaces` an `authorize` hook. It hears the tenant, the workspace, the actor and an `Access`, which names the action (one of `artifactr.workspace.ACTIONS`) and the thread or artifact it is about, when it names one:

```python
from artifactr.core import AgentActor, ExternalAgentActor
from artifactr.workspace import Access, Workspaces


def person(actor: Actor) -> str | None:
    """The user an actor is, or acts for."""
    match actor:
        case UserActor(id=user_id) | ExternalAgentActor(on_behalf_of=UserActor(id=user_id)):
            return user_id
        case AgentActor(on_behalf_of=behalf) if behalf is not None:
            return person(behalf)
        case _:
            return None


async def authorize(
    tenant_id: TenantId, workspace_id: str | None, actor: Actor, access: Access
) -> bool:
    user_id = person(actor)
    role = user_id and await roles.of(tenant_id, workspace_id, user_id)
    return bool(role) and access.action in role.actions


workspaces = Workspaces(storage, types=[Plan, Brief], authorize=authorize)
router = artifactr_router(workspaces, runner, resolve_actor=resolve_actor)
```

Every `Workspace` method asks it first, as the handle's actor ([ADR-0056](../adr/0056-access-asked-in-every-workspace-method.md)): opening the workspace is `artifactr:open`, a command is its type (`artifactr:edit_artifact`), and a read is `read_` and what it reads (`artifactr:read_artifacts`). One command is not always its type: a chat that [compacts by itself](agent.md#a-chat-that-compacts-by-itself) asks `artifactr:record` of the `Runner`, as a step of its turn. So every REST request, every command on a WebSocket, every MCP tool call and every in-process call is asked, and none can be given a different hook. `GET /workspaces` lists the workspaces the caller may open: it asks `artifactr:read_workspaces` with no workspace, then `artifactr:open` in each ([ADR-0058](../adr/0058-a-tenants-workspaces-listed-by-what-each-actor-may-open.md)). A refusal answers 403, closes a WebSocket that may not open the workspace or read its log with 4403, and answers a command on an open WebSocket with a `forbidden` result. Without `authorize`, any authenticated actor may do anything in any workspace of its own tenant.

An agent's run acts for the person whose message or answer started it, in its `on_behalf_of`, and an MCP client a person connects with their own token acts for them, so a check can ask about the person ([ADR-0057](../adr/0057-a-turn-acts-for-one-author.md)). The runner's own work, holding a thread and keeping its place in the log, is asked as `SystemActor(name="runner")`.

`Workspaces` also takes `on_open(tenant_id, workspace_id)`, called each time a workspace is opened and allowed. Start a workspace's background work there, such as a feedback mirror; it is called often, so make it idempotent. [Multi-tenancy and security](security.md) covers the rest.

## REST

Every path is relative to the router's prefix, `/v1` above:

| Method and path | Purpose |
|---|---|
| `GET /workspaces?after=&limit=` | A page of the caller's tenant's workspaces that the caller may open, as an array of ids ordered by id. Pass the last as `after` for the next page; a page shorter than `limit` (100 by default) is the last |
| `POST /workspaces/{workspace_id}/commands` | Submit one command frame; the response is its `command_result` |
| `GET /workspaces/{workspace_id}/artifacts?kind=&include_archived=` | List current artifacts |
| `GET /workspaces/{workspace_id}/artifacts/{artifact_id}` | One artifact's current version |
| `GET /workspaces/{workspace_id}/artifacts/{artifact_id}/revisions` | Its revisions, oldest first |
| `GET /workspaces/{workspace_id}/events?after_seq=&before_seq=&thread_id=&limit=&last=` | A page of the log, oldest first: the window `after_seq < seq < before_seq`, for the threads `thread_id` names (it may repeat), the first `limit` or the last `last` of it. Both `limit` and `last` is 422. |
| `GET /workspaces/{workspace_id}/threads` | Every thread |
| `GET /workspaces/{workspace_id}/threads/{thread_id}` | One thread, with its mode and focus |
| `GET /workspaces/{workspace_id}/proposals?status=` | Proposals, pending by default |
| `GET /workspaces/{workspace_id}/runs/{run_id}` | A run, with any requests it is paused on |

A command body is the same frame a WebSocket client sends:

```bash
curl -X POST localhost:8000/v1/workspaces/launch/commands \
  -H 'content-type: application/json' \
  -d '{"type": "command", "command_id": "c_1",
       "command": {"type": "post_message", "thread_id": "thr_1", "content": "Draft the plan"}}'
```

```json
{"type": "command_result", "command_id": "c_1", "ok": true, "outcome": {"seq": 12, "type": "recorded", "run_id": "run_8"}, "rejection": null}
```

A message's outcome names the run it started or resumed, which `GET /workspaces/{workspace_id}/runs/{run_id}` reads; `run_id` is `null` when the message steered the thread's active run instead, or was a notice.

A rejection answers with its status code (`STATUS_CODES`): 409 for `version_conflict`, `invalid_state` and `not_enabled`, 422 for `validation_failed` and `patch_failed`, 404 for `not_found` and 403 for `forbidden`. The body is still a `command_result`, with `ok: false` and the rejection's details.

`command_id` is chosen by the client and doubles as an idempotency key: the runner remembers the most recent results, keyed by tenant, workspace, sender and `command_id`, and answers a repeated id with the original result instead of running the command twice. Retry a command that timed out with the same id. The memory is the runner's, so REST, the WebSocket and [MCP](mcp.md#retries) share it. By default it holds the 10,000 most recent results in the process; pass the runner another `CommandResults` to change that:

```python
from artifactr.agent import InMemoryCommandResults

runner = Runner(agent, app=None, results=InMemoryCommandResults(capacity=50_000))
```

A retry that reaches another process, or arrives after its result was forgotten, is carried out again. To cover that, choose the ids of what a command creates, such as `message_id`, and repeat them on a retry: an id already used is refused with 409 `invalid_state`, which then means an earlier attempt succeeded. For `post_message` it means the message was posted, not that its turn ran: a process that died between the two leaves the message without a turn ([Deduplication](../protocol.md#deduplication)).

The router's OpenAPI document is committed as [`schemas/artifactr.openapi.json`](https://github.com/alexnodeland/lattice/blob/main/packages/artifactr/schemas/artifactr.openapi.json), with its paths relative to the prefix, so a client's types can be generated from it. It describes every refusal: a 400, 401, 403, 404, 409 or 422 answers `{"detail": ...}`, where `detail` is the rejection, the resolver's message, or FastAPI's field errors, and a refused command answers its `command_result` ([ADR-0063](../adr/0063-the-openapi-documents-describe-refusals.md)); FastAPI also serves an application's own at `/openapi.json`. A test fails when it drifts from the router. artifactr's [Bruno](https://www.usebruno.com) collection, in `packages/artifactr/bruno/`, exercises these endpoints against docplan, and Schemathesis fuzzes the document against it, in CI's Acceptance job ([lattice ADR-0015](../../adr/0015-acceptance-tests-against-the-reference-applications.md)).

## The WebSocket

A client connects to `/v1/workspaces/{workspace_id}/stream` with the subprotocol `artifactr.v1`, and sends `hello` with the last `seq` it has seen (0 the first time) and, optionally, the threads it follows:

```json
{"type": "hello", "protocol": "artifactr.v1", "resume_after_seq": 1041, "threads": ["thr_1"]}
```

The server answers `welcome`, with the log's head and the runs in progress, then replays every event after `resume_after_seq`, then sends `replay_complete`. From then on the client receives events as they commit, `command_result` frames for its commands, and live frames for runs in the threads it follows. It sends commands as command frames, and can attach to any run's live output with a `watch_run` command.

Replay and live delivery are one subscription to the log, so nothing falls between them. A client that reconnects says `hello` with its last `seq` and continues where it left off; if the server has lost events the client saw, `welcome` says `reset: true` and the client rebuilds from the replay. The subscription reads the log untraced, so a connection that is only waiting makes no traces, however often SQL storage polls for it ([Observability](observability.md#polling)).

A client that needs only what happens from now on, such as a terminal that starts a new thread, says `hello` with `from_head: true` instead:

```json
{"type": "hello", "protocol": "artifactr.v1", "from_head": true, "threads": ["thr_2"]}
```

Nothing is replayed: `welcome` carries the head and the runs in progress, as always, and `replay_complete` follows at once. The client's position is then `welcome.head_seq`, and when it reconnects it says `hello` with `resume_after_seq` from there, not with `from_head` again, so it does not miss what was committed while it was away. A `hello` with both `from_head` and a `resume_after_seq` is closed with 4400.

To show some history first, such as a thread's latest messages, read the tail over REST with `last`, then say `hello` with `resume_after_seq` set to the last `seq` it returned. The replay then brings whatever was committed in between, so nothing is lost:

```text
GET /v1/workspaces/launch/events?thread_id=thr_1&last=50
```

The [thread protocol](../protocol.md) specifies every frame and close code, and [`schemas/artifactr.v1.json`](../reference/schema.md) gives the JSON Schema to generate client types from.

## Tuning

| `artifactr_router` option | Default | Meaning |
|---|---|---|
| `hello_timeout` | 10 seconds | How long a new connection has to send `hello` before it is closed (4408) |
| `outbox_size` | 1,000 frames | How far a connection may fall behind before it is closed (4429); it reconnects and resumes by `seq` |

Each connection reads frames in one task and runs each command as its own task, so a `stop_run` is never stuck behind a slow command. All outgoing frames go through one bounded outbox. A client too slow to keep up is disconnected rather than allowed to hold events back or grow the server's memory, and nothing is lost, because it resumes from the log. A run's live frames (text, thinking and tool-argument deltas) are different: they are not in the log, and when a client watches a run in progress its buffered frames may outnumber the outbox. They wait for room, stopping short of the last tenth of the outbox, which stays free for events, results and errors; the run's channel sheds the oldest frames a watcher falls behind on. A client that leaves no room for 30 seconds is closed (4429) like any other slow one. Before that, once the outbox is more than half full, the connection drops `thinking_delta` frames: thinking is never kept, and the reply's text matters more. The server also gathers a part's deltas for 50 milliseconds before sending them, so a token-at-a-time model doesn't send a frame a token ([Live output](live-output.md#live-events)).

## More than one process

The log, the proposals and the thread claims live in storage, so several server processes can serve one workspace once storage is shared. Two things are per process in v0.1: command deduplication, with the default `InMemoryCommandResults`, and runs with their live output (`stop_run` and `watch_run` reach only runs in the process that serves the request). Route a workspace's connections to one process, or accept those limits, until a shared channel exists ([open questions](../architecture.md#open-questions)).

## Logging and startup output

artifactr logs on its own loggers: `artifactr.fastapi` for a WebSocket command that failed, `artifactr.evals` for an online evaluation that failed, `artifactr.agent` for a run's watcher that failed, and `artifactr.workspace` for a thread claim whose renewal failed. It sets no handlers, levels or environment variables unless the application asks, as `configure_telemetry` does when it adds its OTLP handler to the root logger ([Observability](observability.md#logs)). Logging is the application's, as is what it prints at startup. Two of artifactr's dependencies would otherwise decide for it:

- **The MCP SDK configures logging as its server is built.** `MCPServer` calls `logging.basicConfig`, which, when the root logger has no handlers yet, sends the whole process's logs through a rich handler at INFO. `ArtifactrMcp` puts the root logger's handlers and level back as they were once the server is built, so mounting [MCP](mcp.md) leaves logging as the application set it, or as Python's defaults leave it. An `MCPServer` you build yourself still does it, unless your application configures logging first.
- **pydantic-ai prints a banner on the first agent run** in a process, to a terminal or to a coding agent. It never prints one for an agent it instruments, such as one given `telemetry.capability()` ([Observability](observability.md)), nor under pytest or in CI. To turn it off, set `PYDANTIC_AI_NO_BANNER=1` in the environment, as in the service's container image or `.env`, or set `pydantic_ai.BANNER_ENABLED = False` in the application before its first agent run. artifactr sets neither, since both belong to the application.
