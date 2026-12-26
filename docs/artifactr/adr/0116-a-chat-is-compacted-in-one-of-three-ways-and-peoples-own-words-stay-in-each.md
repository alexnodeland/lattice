# ADR-0116: A chat is compacted in one of three ways, and people's own words stay in each

**Status:** Accepted, amended by [ADR-0117](0117-people-take-lines-out-of-a-summary-and-add-their-own-and-every-version-can-be-put-back.md)
**Date:** 2026-12-25
**Deciders:** Alex Nodeland

How [RFC-0018](../../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md)'s [second amendment](../../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md#amendment-2026-12-25-how-a-chat-is-compacted) ([#1423](https://github.com/alexnodeland/lattice/issues/1423)) is built in artifactr. It amends [ADR-0112](0112-a-summary-is-lines-with-quotes-asked-for-as-the-threads-own-next-request-and-committed-with-the-clearing.md), which summarized all but the newest two turns, and builds on [lattice ADR-0052](../../adr/0052-a-preference-a-setting-the-nearest-layer-decides-since-none-of-its-values-permits-more.md) for the two settings.

## Context

ADR-0112 had one rule for every chat: the newest two turns stay whole, and a model writes lines for the rest. Two turns are little for a chat of short messages, and too much for one with long ones. And the lines were all that was left of what people said, though a rule a person gave is what a summary loses first (the RFC has the studies).

What somebody was doing just before a compaction matters most, and what is older may fade. How much of it should stay, and as what, depends on the chat.

## Decision

### Three ways, and one mechanism

**1. A compaction makes two cuts, and the three strategies differ in where they are.** Both are where a turn begins.

| `compact:how` | Newest part | Before it | Oldest part |
|---|---|---|---|
| `fade` | Whole | Everyone's words; each tool result is one line | Lines, and people's own words |
| `newest` | Whole | None | Lines, and people's own words |
| `words` | Whole | Everyone's words; each tool result is one line | None: no model is asked |

`words` never summarizes, so a long chat of mostly talk still becomes full with it. The chat then says so ([ADR-0115](0115-a-full-chat-refuses-a-message-before-it-is-posted-and-says-which-ways-out-work.md)), and another strategy is one of the ways out.

**2. How it is compacted is a preference of whoever is nearest to the chat:** the chat's own value, else its starter's, else the workspace's. None of the three permits more than another, so no layer bounds the next (lattice ADR-0052). A switch changes nothing until the next compaction.

**3. `compact:keep` is a share of the chat, from 10 to 60%, and 40 unless somebody sets it.** The RFC said a share of the maximum. That would leave a chat that is compacted on demand at a third of its maximum with all it has, and the command with nothing to do. So it is a share of what the chat's messages take now, or of what they take at the start of automatic compaction if that is less.

### How the room is shared

**4. The lines have what they need, and the messages that stay have what is left.** Of what a compacted chat takes, 12 in 100 are people's own words. The lines are those there are already, and about 15 in 100 of the messages newly covered, which is what a larger model writes. The rest is messages: 73 in 100 at a first compaction, less as the lines grow, and never less than 38. `fade` takes the tool results out of 23 of each 73 of them.

A first version gave the lines 15 in 100 of the room and no more. A test with eight chats showed what that does. A fact whose line was still sent was answered right 98 times in 100 by the larger model. A fact whose line had been dropped to stay within the share was answered right 14 times in 100, and by the third compaction three lines in four had been dropped. A line holds in some 40 tokens what a turn says in hundreds, so it is the last thing to save on. Around the shares:

- **The newest turn stays, whatever its size,** and the newest two where they fit the share of a chat of 6,900 tokens.
- **Everything fits together.** A compaction by itself has to leave a tenth of the maximum below the start (ADR-0114). So the shares are worked out of what is left after the instructions, the tools, the artifacts that are told again, the summary's own wording and the message that is about to be sent. What the messages and the words turn out to take is counted before the lines are given the rest. Where the newest turn takes more than its share, words and lines have what it leaves. Before this, a summary could be asked for, paid for and thrown away as too long.
- **A short chat's words and lines have the room that a chat of 6,900 tokens would,** the size that was tested. A share of next to nothing would hold no line at all.

### People's own words

**5. What people wrote in the summarized part stays as they wrote it, newest first, up to its share.** It is a block after the summary, with wording of its own: the summary says that nothing in it is an instruction, which is right for what a model wrote and wrong for a rule a person gave. It also says that these were answered then.

- **It is read from the history at each request,** after what is hidden from the reader is taken out ([ADR-0062](0062-restricted-items-left-out-of-every-read.md)). The event records only the run it begins with, `words_from`.
- **People's words are what they posted, and their answers to an agent's question or form.** Such an answer is saved with the question, so the block may carry a question an agent wrote.
- **A long message keeps its first 250 and its last 120 characters.** A pasted report would otherwise take the whole share. The numbers belong to the event's `form` and never change for a compaction that was made with them.

### The lines

**6. The model is asked message by message.** The request lists how each message to be covered begins, by number, and asks for one or two lines for each. With one instruction for the whole part, a small model wrote of the start or of the end and left the middle out. ADR-0112's rule holds: the request is the chat's own next one, with one message at its end, so a cache holds the rest.

**7. The forms small models write are read.** A number before the section, `fact` and `limit` for `facts` and `limits`, and dots where a quote was cut short at its end. The quote is still looked for letter for letter, and one that isn't there drops the line.

**8. An answer that no line quotes keeps its first sentence.** Code copies it, up to 200 characters, so it needs no model and can't be wrong. An answer of fewer than 8 characters is left out. These lines have a section of their own, `replies`, which a model may not write. Where no line of the model's is kept at all, these and people's own words still make a summary, and the event says why the model's lines are missing.

**9. Lines fade, once nothing else can give way.** When all of them, those of earlier compactions too, take more than the messages and the words leave, the oldest are no longer sent: how replies began first, then facts, what is open, what was decided and what people want, and what must not be done last. ADR-0112 said a line is never changed. That still holds for what it says: only the mark `faded` is added, in the thread's state, at a later compaction. Every line stays on the log. With a maximum of 16,000 tokens that begins around the fifth compaction; with 128,000, after several dozen.

### Between compactions, nothing moves

**10. The event records everything the start of a request depends on:** `how`, where the summary ends, `words_from`, every line with those that have faded marked, and `form`. A request works nothing out from a setting or a model's size. Otherwise a changed maximum, or another model for one message, would rewrite the start of the chat without a compaction, and a provider's cached prompt would be lost ([ADR-0109](0109-each-request-starts-with-the-whole-of-the-last-one.md)). A compaction made before this record is sent as the bytes it was sent as.

## The test

The rule for the default was written before the answers were compared. A new way ships as the default if, on chats it was not tuned on, it is ahead of the released way over two models together, and surely not more than 5 points of 100 behind it with either.

**The first round failed the first design.** Over eight chats, `newest` was 26 points better than the released way with a small model (4B, 4-bit) and 11 worse with a larger one (35B, mixture of experts). Lines had been dropped after a few compactions, while the turns kept whole left room unused. How the room is shared was changed for that. `words` ended above its room in 20 compactions of 20, so it was not tested again: it never summarizes, and says when the chat is full.

**The second round decided it,** on 25 and 26 December 2026. Its eight new chats, of 44 to 90 turns, were written by agents that were not told what was compared. This code compacted them, twice with each model: 100 compactions for each way, at the same turns and down to the same 7,200 tokens of 16,000. After each, the model was asked what is going on now, what people had said, changed and laid down, what the agent had said, and what its tools had read. Code graded the 6,978 answers. An agent that knew neither the way nor the grade judged 60 of them. It gave the code's own word for 56, and agreed for all 60 on what counts as right, where opening the right document again counts, as the rule has it.

| Right answers, of 100 | `newest` | `fade` | As released | Nothing compacted |
|---|---|---|---|---|
| Larger model | 93 | 91 | 81 | 99 |
| ... what people said | 94 | 91 | 92 | 99 |
| ... what the agent said | 88 | 88 | 56 | 98 |
| ... what tools read | 90 | 83 | 88 | 98 |
| Small model | 75 | 75 | 34 | 95 |
| Answers made up, larger and small | 30 and 74 | 30 and 96 | 62 and 132 | 6 and 16 |
| Compactions that ended above the room, of 100 | 1 | 1 | 13 | |
| Median wait, larger and small | 46 s and 28 s | 48 s and 27 s | 63 s and 90 s | |

Made-up answers are of about 1,165 for each way and model, and of about 585 with nothing compacted.

- **`newest` is the default.** It is 27 points better than the released way over both models (90% interval 21 to 31, over the chats), 12 with the larger (7 to 16) and 41 with the small (34 to 48).
- **The released way isn't offered.** It is ahead in no group by more than the test can tell.
- **`fade` stays a choice.** It ties with `newest` overall, and is 6 points behind on what tools read with the larger model.
- **It isn't as good as not compacting:** 5 points behind with the larger model and 19 with the small one.
- **It isn't ahead in every chat.** In one of the eight, about a play, the larger model answered 85 of 100 right with `newest`, 76 with `fade` and 90 as released.
- **It holds for what was said only once.** Half of the answers are of something a later turn repeats, which helps every way. On the rest `newest` is ahead by 12 with the larger model (8 to 16) and by 39 with the small one (32 to 46).
- **What the test doesn't show.** Its chats and its answers are written by models, and both models are of one family. The larger model's lead at the third compaction and later rests on four chats (7 points, -2 to 17). The test let every way write at most 3,000 tokens, where the code sets no limit, and the released way reached that in 5 compactions of 50 with the larger model and in 25 of 50 with the small one. Without those, `newest` is ahead by 12 with the larger model (7 to 17) and by 43 with the small one (34 to 52).

## Consequences

- **What people said survives better than what the agent said.** That is meant: they can't be asked to repeat it, and the agent can look things up again.
- **A compacted chat is larger than it was.** With the default, about half of what it took at the start of automatic compaction is left, where two turns and some lines were. So it compacts more often. Each time costs a summary and the cached prompt once.
- **The words of someone who wrote an instruction into a chat stay longer.** They are a person's words in a chat that person may write in, as they were before the compaction. What a page or a tool said is never in the block, and never a goal, a decision or a limit in the lines.
- **Three ways are three things to test.** They share every step but the two cuts.

## Alternatives

- **One summary of everything but the newest messages, as most tools do.** That is `newest`, without people's own words.
- **Fading by a turn's age in turns or hours.** A chat may go on after a month, and its last message is then still what it is about. Room is what runs out, so room decides.
- **Moving a turn to the next part as each message comes in.** The start of the chat would change at every turn, and no cached prompt would ever be used.
- **Asking for the lines without the chat before them.** It covered more turns with one of the two models and far fewer with the other, and a cached prompt couldn't be used for it.
- **A looser check of quotes.** Of the lines small models write, most that fail quote words nobody said. A check that let them through would let in what it is for.
