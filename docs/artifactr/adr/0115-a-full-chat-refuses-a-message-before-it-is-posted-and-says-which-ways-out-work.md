# ADR-0115: A full chat refuses a message before it is posted, and says which ways out work

**Status:** Accepted
**Date:** 2026-12-25
**Deciders:** Alex Nodeland

The second half of the second part of [RFC-0018](../../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md)'s [amendment](../../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md#amendment-2026-12-24-a-chats-own-maximum-and-when-it-compacts) ([#1423](https://github.com/alexnodeland/lattice/issues/1423)) in artifactr. [ADR-0113](0113-a-chat-has-limits-of-its-own-else-its-starters-and-its-workspace-bounds-them.md) gave a chat its limits and [ADR-0114](0114-a-chat-that-is-nearly-full-compacts-by-itself-before-a-turn-once-for-each-tenth-it-gains.md) has it compact by itself. This record says what happens when that is off, or can't help.

## Context

People may turn automatic compaction off and let a chat fill up. The next message then used to start a turn that the provider refused, with an error only an operator understands. Someone's words were in the chat with no answer, and each further message failed the same way.

A refusal is better only if it is right. One that is wrong locks people out of their chat, and unlike a failed turn they can't try again. So this record is mostly about when a message is *not* refused, and the rule behind all of it is: when in doubt, let it through. The turn then does what it did before.

## Decision

### When a message is refused

**1. A message is refused if, with it and a reply, the chat would pass its maximum, and the turn couldn't make room by itself.** That is: automatic compaction is off, or nothing it could do would be enough. It is decided in `Runner.send`, before anything is posted, so a refused message is nowhere in the chat.

**2. Room for a reply is a twentieth of the maximum, and at most 4,096 tokens.**

- 4,096 is what pydantic-ai asks for by default of a model that refuses a request whose prompt and longest reply pass its window. With less room, such a request fails.
- For a small model 4,096 may be half of it. A twentieth is what lies above the latest start a chat can have (95%), so a chat that compacts by itself is always due before it is full.

**3. It goes by what is known: the last request's count, and an estimate of the new message.** Each of these lets the message through:

| Not known | Why it lets the message through |
|---|---|
| No request has been counted, or the provider counts none | An estimate leaves out the instructions and the tools. |
| Another model made the count | Its tokenizer counts otherwise. |
| There is no maximum | There is nothing to be full of. |
| The settings couldn't be read | They then answer that automatic compaction is off, as if someone had turned it off ([lattice ADR-0051](../../adr/0051-a-persons-own-layer-a-switch-a-number-for-each-name-and-what-a-failed-read-answers.md)). The port now answers a `FailedRead`, a mapping like any other, and `ThreadLimits.unread` says so. A port that answers a plain mapping is taken at its word. |
| The last request used more than the model is said to read | That figure is wrong, then. |
| Someone compacted the chat since the count, or while that run went on | What it freed is an estimate, and the next request counts the chat again. So a compaction always lets one message through. |
| The model thought, and the provider didn't say for how much of its answer | Thinking isn't sent back. The answer then counts for what it says, by estimate. |
| Anything raised while it was asked | It is logged. |

The count is of the last run that the chat *kept*. A run that failed or was stopped leaves nothing in its history, so its size says nothing of the next request.

**4. What was only said since the count fills nothing.** The context read adds an estimate of every message since the last request. A refusal can't: notices are in no request unless the application asks for them, and neither is a message whose author may not start a turn. Only a request counts a chat again, so a chat that a bot's notices had "filled" would stay full for good.

**5. Never refused:** a notice; a message that joins a running turn, or answers a paused one; an answer to a question or an approval; and every command that helps. Someone who may not post, or who sends a message again that was posted, is told that and not that the chat is full.

### What compacting could do

**6. One answer, worked out without a model, serves the refusal, the plan and the turn** (`artifactr.agent.full`): what leaving old results out frees, and what the shortest possible summary would. If they were worked out in three places, a message could be accepted and then dropped, or a button could lead to a second refusal. What stays word for word is one function too (`stays_from`), and nothing in a refusal knows what it answers, so that it can change.

**7. At the maximum, a turn tries again whatever ADR-0114's mark says.** That mark keeps a model from being asked again until a tenth of the maximum has grown old. Below the maximum it saves money. At the maximum it would refuse a message because a summary came to nothing two turns ago. In a trial with a local model, a turn started above the maximum for that reason. So for a message that wouldn't fit:

- **A model is asked if the shortest summary could make it fit,** and not otherwise. Where even that is too long, nobody is asked at any turn, and the message is refused.
- **A summary is kept if the message and its reply fit with it,** however little it frees beyond that. The rule that a compaction leaves a tenth below the start, or frees a tenth, is about how often it is worth the cache. Here it is that or no reply.
- **One that was needed and came to nothing isn't asked for at every turn.** A second mark, the cursor `artifactr.runner/<thread>/unkept`, remembers it until a tenth has grown old, or until what it was to cover is summarized. It is saved also where someone asked for the summary.
- **Where nothing came of a summary asked for by itself, the process's log says why:** at warning level, with the thread's id, the reason and how many lines were dropped for what, and never their text. The chat's own log has nothing, since nothing took effect.

**8. A summary's request is the chat's own next request with an instruction at its end, so it may be too long too.** Then only clearing is counted on. On demand still works: the request fails, and old results are cleared alone. Where there is nothing to clear either, the refusal doesn't offer compacting, and the ways out are another model and a new chat.

### Whose maximum it is

**9. Past what the model can read, the refusal holds.** A model that never writes a usable summary leaves such a chat refused, and compacting is still offered: a summary may come out better the next time, and nothing else can be done in that chat.

**10. A maximum that somebody set never locks a chat.** The model could read more, so where such a chat can't be brought below it, the message goes through:

- A setting of a workspace's or a person's knows no chat, so it may be below what one chat's instructions and tools take. **The floor used when it is read is what the chat could be brought to:** if it would take no message even after its best compaction (one of a reply's length, with room for a reply), the setting refuses nothing in it. The setting isn't changed, and the context read still shows it.
- A chat's own maximum is held to as long as it may be raised far enough, since raising it is a way out.
- **None of them holds where a summary was needed and came to nothing a short while ago,** a chat's own among them: whoever writes may not be allowed to raise it, and a code rule can't. With a small model that is common: in two trials, a model of 4 billion parameters was asked for 12 summaries, and in 4 of them no line passed the checks. With automatic compaction on, the message goes through. With it off, one is refused, and once someone has compacted the chat in vain the next goes through. The exception is a message longer than a reply, where a shorter one would fit.

**11. A chat's own maximum can't be set below the least that would do.** `set_thread_setting` for `context-max` is refused with `reason: below_least` and the `least`: what the chat takes once compacted, and three replies' room, for a summary, a message and its reply. Only where that is known. Never where it raises the maximum or unsets it, however low: that is a way out. And not where the least is past what the chat may be given, since there would be nothing to set.

### What the refusal says

**12. `ThreadFull` is an `invalid_state` with `reason: thread_full`,** and the figures it went by: `used_tokens`, `message_tokens`, `reply_tokens`, `maximum_tokens` and `maximum_source`, `needed_tokens` (the least maximum that would hold the message), `ceiling_tokens` (the most it may be set to), the `model`, `compacting` (whether compacting could make it fit), `automatic` and `automatic_source`. `ways` is what its reader may do in this chat: of `compact`, `raise_maximum` and `turn_on_automatic`, those that would work and that the reader's access allows. Its message says the same in words, since an MCP client shows only those.

- **A page shows the refusal's figure while it shows the refusal,** and not the context read's. The two differ where there are notices, or thinking nobody counted, and a chat shown as 70% full beside "this chat is full" helps nobody.
- **What it gives away.** The count is of everything the model was sent, also of what is hidden from the reader. The context read says the same number to anyone who may read the chat. What compacting would free isn't said, only whether it is enough, as the reader sees the chat: their view leaves out what is hidden, so the answer is about what they could do.
- **Someone who may post and neither compact nor change limits is refused too,** and told to ask someone who may. None of the roles that grantr has built in for people is in that position: whoever may post may do both. The application's own role is, so a message from one of its code rules is refused in a full chat, and its run says why (point 14).

### After the fact

**13. A message that is found too long as its turn is planned gets a notice.** Two may be sent at once, or a maximum lowered between, or another author's turn may have filled the chat. The runner posts why, in people's words, with an id made of the message's place in the log, and then takes the log past it, as [ADR-0095](0095-a-run-that-waits-on-nothing-is-failed-and-a-message-that-starts-nothing-is-told.md) does for a message whose author may not start a turn. So it is planned once, told once even if the process dies between the two, and the next message gets its turn.

**14. A rule's message fails once.** relayr took any `invalid_state` from a send as "sent by an earlier attempt", so a refused message would have been reported as delivered. It now goes by the `reason`, and the run fails for good with `thread_full`. A message that a rule posts without the runner, and then asks a turn for, gets the notice.

## Out of scope

- **Room inside a running turn.** A turn whose own tool results fill the chat still fails as before.
- **The pages.** What the portal shows is [portalr ADR-0101](../../portalr/adr/0101-a-full-chat-says-so-above-the-words-it-didnt-take-with-the-ways-out-that-work.md).
- **A provider that reports no usage** ([#1710](https://github.com/alexnodeland/lattice/issues/1710)). Such a chat is never refused.

## Options considered

| Option | Why not |
|---|---|
| **Let a message through from someone who can't make room** | It was the other choice for point 12. Nobody would be stopped by a limit they can't change. But the limit would then hold for some in a chat and not for others, and past what the model reads their message only fails later, with a worse error. |
| **Refuse in `core.commit`** | Core sees neither the history nor what a model can read, and can't tell a message that starts a turn from one that joins it. |
| **Go by the context read's figure** | One number everywhere. But notices would fill a chat for good (point 4). |
| **Say how much compacting would free** | A better button ("frees about 40,000"). For whoever something is hidden from, it would tell how much. |
| **Accept the message and always tell afterwards** | One place instead of two. But then the words are in the chat with no answer, and have to be sent again after compacting. |
| **Clamp a setting that is too low, and show the clamped one** | It would differ for each chat and each turn, and the person who set it would see a number nobody chose. |
| **4,096 tokens for a reply, always** | Half of a small local model, and automatic compaction would start after the chat was already full. |

## Consequences

- **Easier:** a full chat says so before anything is lost, with ways out that work.
- **Harder:** each message reads the chat's size and its limits once more as it is sent and once as its turn is planned, which is a page or more of the log each. The history is read for it only where the chat is full.
- **A command id remembers a refusal** as it does any other result ([ADR-0048](0048-surfaces-over-the-runner.md)). After making room, a client sends the message under a new command id; the message id may stay the same.
- **`invalid_state` from `post_message` no longer means that the message is there.** A client that retries reads `reason: already_exists`. The portal does already.
- **The estimate of a message is far over in some languages** (90% for Japanese and Russian, ADR-0108), so a long message there may be refused a little early. One as long as a reply is off by less than a reply.
- **Tried with that model on a server that holds 3,072 tokens,** and with a maximum of 3,000 that someone set where it holds 16,384. With automatic compaction on, no message was refused. In both chats one summary came to nothing, the next message was past the maximum, and it was compacted and answered. With it off, the tenth message was refused with no request to the model, and after compacting it went through. The server never refused a prompt as too long.
- **To revisit:** what a person sees of a setting that refuses nothing because it is too low.

## Action items

1. [x] `full_for`, `TooFull`, `ThreadFull`, `BelowLeast`, `FailedRead`; the Runner's check at the send and at the plan; relayr
2. [ ] Room inside a running turn
3. [x] The portal shows the refusal and its buttons: [portalr ADR-0101](../../portalr/adr/0101-a-full-chat-says-so-above-the-words-it-didnt-take-with-the-ways-out-that-work.md)
