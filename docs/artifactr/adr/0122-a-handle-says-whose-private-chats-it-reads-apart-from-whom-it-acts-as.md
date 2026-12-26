# ADR-0122: A handle says whose private chats it reads, apart from whom it acts as

**Status:** Proposed
**Date:** 2026-12-26
**Deciders:** Alex Nodeland

[Lattice RFC-0020](../../rfcs/0020-home-one-main-chat-a-feed-and-projects.md#how-it-is-kept) gives each person a main chat that only they read, and files in it that are theirs until shared. This is the first of its steps: how the code knows whose private chats and files a piece of work may read. Nothing can be made private yet, and nothing that a handle reads changes.

## Context

A `Workspace` handle has one actor, and everything is asked about it: what it may do, and what is hidden from it. That isn't enough for a private chat, because who acts in one is often not whose chat it is.

- The agent in your main chat has to read all of it. The same agent, working for you in a chat that others read, may read none of it: they would read it in what the agent says.
- The Runner acts as itself in your chat: it claims it, posts notices, and takes the message that waited.
- Someone else may approve a call your agent asked for. The log must say that they answered, and the run must then go on in your chat. They may read nothing of it.
- The jobs that delete what nothing names, and the one that takes up what a dead process left, work on every chat. A job that couldn't see a private file would delete its bytes as unused.

Working the reader out from the actor fails every one of these: as the person for an agent acting for them, it leaks; as nobody, it loses messages and bytes.

## Decision

**1. A handle has a reader, beside its actor.** A `Reader` says whose private chats and files are read: one person's, everybody's, or nobody's, which is the default. It may be narrowed to threads, `within`. The actor stays what the log and `authorize` hear.

| Reader | Reads what is private to |
|---|---|
| nobody | no one |
| a person | them |
| a person, within threads | them, if each of those threads is private to them; otherwise no one |
| everyone | anyone |
| everyone, within threads | the one person each of those threads is private to; if there is none, no one |

**2. It is worked out as the handle is used.** A handle holds what to ask, not the answer, and the storage will look at the threads in each transaction. So making a handle reads nothing and can't fail, and one kept while a chat is shared reads nothing private from then on.

**3. It only narrows.** There are five ways to get a handle:

| Way | Its reader |
|---|---|
| `Workspaces.open(actor=)` | The person, if the actor is one; nobody for an agent, a connected app or the system |
| `Workspaces.keeper(actor=)` | Everyone. For the application's own jobs |
| `as_actor(x)` | The same if `x` is the reader's own person; otherwise nobody. A keeper's within threads gives a person theirs, as a handle of their own would |
| `acting_in(x, thread_id)` | The same, narrowed to that thread too, whoever `x` is |
| `lend(x)` | The same. For the application's look-ups before it knows the thread |

No handle leaves the threads of the one it was made from, whoever it acts as. So an agent of a shared chat that acts in a private one of the same person is within both, and reads nothing private. `keeper` and `lend` take a `SystemActor` alone, so neither can be given a person, an agent or a client.

**4. Work done for a thread uses `acting_in`:** the agent's, the Runner's, a file the agent makes as its person, a compaction, and an answer the Runner takes from the store of approvals or from a reply. The Runner uses `lend` twice: to find the thread of a run that is answered, and to list what a recovery starts from. Everything it then does is within one thread. A person's own command, a message or an answer sent with the Runner, is committed by their own handle, which reads what is theirs. Anyone else's finds no private chat, so the store of approvals is how someone else answers for one.

**5. A keeper is asked for by name.** The template and docplan open one for `Runner.recover`, `NativeFiles.collect` and `sweep_tombstones`. An ordinary handle still works for each, since nothing is private. The step that adds private rows makes the jobs that delete refuse one where there are any. `thin_revisions` takes the storage itself, which only the application holds, so its caller changes nothing; it will ask the storage for everyone's.

## Options considered

### Option A: Work the reader out from the actor

One less thing on a handle. It has no right answer for an agent, the Runner or an approver, as above. Rejected.

### Option B: Look the thread up as a handle is made

`acting_in` would read the thread and hold the answer. Every place that makes a handle would become asynchronous, among them the hand-over in a cancelled run's `finally`, where a read that is itself cancelled loses the message that waited. It would add a read for each handle, and a handle that outlives the sharing of a chat would go on reading as its person. Rejected.

### Option C: Ask `authorize` or grantr

grantr would have to know of each private chat, and applications without it would have none. What it hides is a set asked for every 30 seconds, which is too late and too large for this. Rejected in RFC-0020.

### Option D: A reader that is a value, worked out in use (chosen)

It costs a look at the chat's row in each transaction of a narrowed handle, which none of a person's own handles is.

## Trade-off analysis

A forgotten `acting_in` makes a private chat's work read nothing. That leaks nothing, and loses the work: the message isn't found, and is taken for one already answered. A test can't wait for private rows to show that, so the agent's tests watch every handle now: whatever the Runner or an agent asks must come from a handle within its own thread and no other. Tests that follow each path hold that it also keeps whose chat it is.

## Consequences

- Private rows can be added without changing how handles are made. Each method of the storage will take the reader, as an argument that can't be left out.
- The Runner still has to change with them: it reads a thread before it takes its log past a message, so that a handle that can't see a chat takes nothing from it; and it gives no evaluator a private chat.
- An application's own code that makes an agent's handle with `as_actor` goes on working, and will read nothing in a private chat until it uses `acting_in`. The guides say so.
- To settle with side chats: a side chat's handle is within the main chat as well, because the agent there started it. It then loses its work if the main chat is erased, and can't post the main chat's card once the side chat is shared.

## Action items

1. [x] `Reader`, the five ways, and every handle of the Runner, a session and the forms' checks.
2. [x] A keeper in the template and docplan.
3. [ ] Private rows: the columns, filters, policies and the rule for writing, with nothing that makes a row private.
4. [ ] Making a chat and a file private, behind a setting of its own.
