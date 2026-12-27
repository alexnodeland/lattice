# ADR-0126: A stream asks again who may read it

**Status:** Accepted
**Date:** 2026-12-27
**Deciders:** Alex Nodeland

## Context

A stream asks again, on a timetable, whether the person may still read what it carries. Someone who loses the right to read the workspace or a chat is sent nothing more, and the stream ends within about half a minute. Commands over it are refused as they arrive, and a watch on a file asks again every 30 seconds ([ADR-0093](0093-presence-who-has-an-artifact-open-passed-on-and-never-stored.md)).

## Decision

- **Both streams, artifactr's and reflexr's, ask again** about every 30 seconds, from [`lattice_core.recheck`](../../lattice-core/index.md): `until_lost` runs the library's own check on a timetable and says how to end. The first check comes after 15 to 45 seconds and each later one after 22 to 38, so that connections opened together by a restart do not ask together.
- **The question is the one asked at the start.** The check calls the same `open_workspace` with the same connection: the application's `resolve_actor` answers who is asking again (a token that has ended, a key turned off, a member removed), the workspace is opened as the first handle was and, as that, reads the log's head. For artifactr it also reads each chat the client follows (`hello.threads`). The handle it makes is used to ask and for nothing else, so it reads exactly as the first did; the connection goes on with the one it has. Nothing in the library knows what the application's `resolve_actor` is made of.
- **A right that is gone ends the connection:** `4401` when who is asking is no longer known, `4403` when they may not read, `4400` for the resolver's own 400. A chat the connection could read at an earlier check and cannot now is no longer followed, and the stream goes on. A chat it never could read stays followed, whether it is not made yet or is another person's: nothing it names tells which, and delivery goes through the reader, so none of it is sent.
- **A right that cannot be read is not a right that is gone.** It is tried again after five seconds, and the third failed read in a row ends the connection with `1013`, which a client answers by connecting again. A store that is down for a few seconds is not noticed. That includes a resolver that answers 5xx, 408 or 429, and grantr's `authorize` hook: when the grants store can't be read it raises `StoreUnreadable` and no longer answers "refused", which would have told every open page it was removed. A check, as the application's own code calls it, still answers `False`.
- **The order at a loss:** nothing more is put into the outbox or told to a peer; what is in the outbox and not yet sent is dropped; then the connection is closed. A frame already given to the socket is the only one that may follow.
- **A store that cannot be read as the stream opens ends it the same way:** `1013`, with one line in the log, and not a traceback. That is the grants store, the identity provider answering 5xx, 408 or 429, or the workspace's own reads of its log's head and runs. A store that accepts the connection and never answers is ended the same way: the opening reads, of who may open the workspace and of the log's head, have the time one check has, and then end with `1013` and one line.
- **The interval is set where the router is made.** `stream_recheck` is more than 0 seconds, or `None` to ask only as the stream opens; 0 or less is refused with a `ValueError`. One check may take its retry time, five seconds at the usual interval and in the same proportion at others, and never less than one second, so that a short interval, as a test has, does not make every check time out.
- **A close reason is cut to 123 bytes,** at a character's edge, on every path that closes a stream: a longer one makes the server close without its code, and the client could not tell why it was closed.
- **The portal** connects again, from the last `seq`, when it is told `4401`: it asks Supabase Auth for a fresh token, and if one comes, the stream is back with it before anything is shown. It signs the person out only when Supabase Auth says the session is no longer good (400, 401 or 403 for a refresh token); a 429, a 5xx and a network that cannot be reached do not, and the person may connect again. A person signed out because the session ended, here or in another tab, finds "Your session ended. Sign in again." on the sign-in page. A token is renewed at most once for each connection that went live, and not twice within a minute (a clock set back counts as time passed): a server that keeps saying `4401` ends the stream for good. Then "Connect now" connects at once, and renews the token if the last renewal is ten seconds old or more. After `4403`, which is also what someone who never had access is told, the page says "You don't have access to this workspace." and has a "Check again" button; it connects once more by itself when the page becomes visible or the network returns, and a refusal shows the same alert again. No timer. It says "connecting again" only after a connection has been down for a second and a half.
- **Failures are logged, once for each attempt, and never with what the error said.** A store or a network that could not be had (an `OSError` or timeout, what a database's driver says of its connection, httpx's) is one warning with the error's type; anything else, a fault in code or a query the database refuses, is an error with its traceback, and is answered the same way, `1013` or a 503. A connection ended for failed checks says so in a line of its own. Whoever raises `Unavailable` has said why, and it is not said again.

## Options considered

| Option | For | Against |
|---|---|---|
| **Ask again, from the library, on a timetable (chosen)** | Every application is covered; one question that is the one asked at the start | A read of the grants store per open page every 30 seconds |
| End each stream when its token ends | Cheap | Says nothing of a member removed, a role taken or a key turned off |
| Push a loss to the streams from grantr | Immediate | Every deployment would have to carry it; a missed message is a right that never ends |

## Consequences

- A stream ends within about 45 seconds of a loss, 30 on average.
- Each check of an open page costs, measured against grantr in memory, 3 reads of the grants store, and for artifactr's stream about 2.1 more for each chat the client follows (10 chats: 24 reads), and one read of the log's head, and of each chat followed, in the workspace's own store. The token is verified without storage; a service principal's key costs one row by its id as well. 200 people who follow 10 chats each cost about 160 reads of the grants store a second (200 × 24 every 30 seconds).
- A client that does not come back from `1013` and `4401` by itself is left without a stream; the portal does.
- `artifactr_router(stream_recheck=)` and reflexr's `stream_recheck` set the interval, or turn it off with `None`.

### What is not covered

- **Someone banned or deleted at Supabase Auth** keeps what their token allows until it expires, an hour by default, here and over REST: the token is verified without asking Supabase, so a stream asks again who they are, and the answer is the token's. A member removed in grantr, a role taken and a key turned off are noticed within the interval.
- **A right lost and returned between two checks** is not noticed: the stream goes on, as the person may read again.

## Action items

1. [x] `lattice_core.recheck`, the two streams, and the portal's renewal.
2. [ ] Ask once for all the chats a stream follows, and not once for each.
