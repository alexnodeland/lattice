# ADR-0118: A chat is renamed by whoever may write in it, and its log keeps the name it had

**Status:** Accepted, amended by [ADR-0123](0123-a-new-chat-is-named-by-a-small-model-beside-its-first-turn-and-never-over-a-persons-name.md)
**Date:** 2026-12-26
**Deciders:** Alex Nodeland

## Context

A thread's title was set as it was started, and no command changed it ([#1763](https://github.com/alexnodeland/lattice/issues/1763)). A chat that began with "Quick question" kept that name however long it lived. The portal's side panel lists chats by name on every page, so an old name is in the way all day.

A name is everyone's in the chat, and it is what people look a chat up by. So who may change it, what a name may be, and what the log says of the change need deciding.

## Decision

- **`RenameThread(thread_id, title)` is a command, and `ThreadRenamed(thread_id, title, previous)` its event.** `previous` is the name it had, so that a reader of the log sees what changed without looking back for it. Who did it, and when, are the envelope's.
- **Whoever may post in a thread may rename it.** The workspace asks `authorize` for `artifactr:post_message`, not for an action of its own. A person who may only read the chat is refused. This is the way `edit_summary` asks what a compaction asks ([ADR-0117](0117-people-take-lines-out-of-a-summary-and-add-their-own-and-every-version-can-be-put-back.md)).
- **A name is one line of 1 to 80 characters.** Its whitespace is folded to single spaces, and the length is counted as it was written. 80 is where the portal already cut a new chat's name.
- **The same name records nothing,** as setting the mode it has does.
- **Connected apps may rename a chat,** over MCP and ACP, as `artifactr.rename_thread`. The thread's own agent has no tool for it. A name that an agent proposes by itself would need a model call and a setting, and is left for later.
- **A name given at the start isn't held to these rules.** `CreateThread.title` takes any string, and refusing what it takes today would break callers. A chat started with a longer name keeps it until it is renamed.
- **What the model is sent doesn't change.** A thread's name is in no request, so a rename leaves the start of the prompt as it was, and the provider's cache still serves it ([ADR-0109](0109-each-request-starts-with-the-whole-of-the-last-one.md)).

## Options considered

| Option | Why not |
|---|---|
| **An action of its own, `artifactr:rename_thread`** | Every role that may write would need it added, and a policy written before this would refuse everyone. Nobody has asked to let a person write in a chat and not name it. |
| **Only the person who started the chat, or whoever manages it** | A shared chat's subject moves with what everyone writes. The log says who renamed it and what it was called, so a wrong name is put right in the same way. |
| **A second `thread_created`, or a title on `thread_mode_changed`** | A reader would have to tell a start from a change, and nothing would hold the old name. |
| **The event without `previous`** | The old name is then one read of the whole thread away, for a line in a log that a person reads. |

## Consequences

- Protocol v1 gains a command and an event. A reader that doesn't know `thread_renamed` keeps it as an unknown event and shows the name the chat started with.
- A chat's name in a log exported or read later depends on how far it was read: the last `thread_renamed` wins.
- If a deployment needs to separate writing from naming, the command gets an action of its own, and that is a break for its policies.
