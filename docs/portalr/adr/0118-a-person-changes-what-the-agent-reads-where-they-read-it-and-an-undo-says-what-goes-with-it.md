# ADR-0118: A person changes what the agent reads where they read it, and an undo says what goes with it

**Status:** Proposed
**Date:** 2026-12-26
**Deciders:** Alex Nodeland
**Implements:** taking lines out, adding one and undo of [RFC-0018](../../rfcs/0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md#what-people-see) ([#1423](https://github.com/alexnodeland/lattice/issues/1423)), over artifactr's commands. Having a summary written again comes later

## Context

A line in the chat opens what its agent reads in place of the older messages ([ADR-0117](0117-a-chat-says-where-it-was-compacted-and-opens-what-its-agent-reads-there.md)). artifactr can now take lines out of it, add people's own, and put an earlier version back ([artifactr ADR-0117](../../artifactr/adr/0117-people-take-lines-out-of-a-summary-and-add-their-own-and-every-version-can-be-put-back.md)). Two things about those commands shape the page:

- **Each one changes the start of what the agent is sent,** which a provider's prompt cache pays for once. Five corrections sent one by one would cost five times what they do together.
- **An automatic compaction happened because the chat was nearly full.** Put back as it was, the chat would be compacted again before its next answer. artifactr refuses such an undo and says why.

The owner decided three things for the page on 2026-12-26: the two steps of such an undo are one press that names both; there may be 20 lines of people's own on every model; and the window shows how many tokens they take.

## Decision

**1. The controls are in the summary's own window,** under its lines, for whoever may compact the chat. Everyone else reads it as before. Only the compaction that the agent reads by has them.

**2. Changing is a mode, and is saved as one change.** "Change the summary" puts "Take out" beside each line and a box under the ones people added. A line taken out is struck through, with "Keep" in its button's place, until "Save" sends everything together. What is still in the box is saved too.

- A line of which the person sees only the quote has no button, and neither has one from before lines had an id. The window says so.
- If someone else changes the summary meanwhile, the window shows it as it is now, says so, and keeps what was begun. A line that is gone by then is left out of what is sent.

**3. What people's lines take is shown wherever they are,** as they are read and as they are written: "3 of at most 20 lines, about 120 tokens of each request". It is estimated as the server does it, with the words sent around the lines. A test holds the page's numbers to the server's.

**4. An undo is asked about first, and says what it does:** what the agent will read, that each request is then longer, and how many of the lines people added go with it. The count compares the two versions, so that a line which was there before isn't counted. Where the page can't tell which version came before, it offers no undo. If someone else changes the summary while a person is being asked, the page says so and undoes nothing, so that nobody's change goes unseen.

**5. It undoes one step at a time,** and names the step: "Undo the last change" for a change of the summary, and "Undo the compaction" for the compaction itself. After an undo, "Put the change back" or "Put it back" undoes that.

**6. Where the chat would be compacted again at once,** the window says why, and offers "Stop compacting by itself, and undo". That is two commands. If the second isn't done, the window says that the first was. Someone who may not change the chat's limits is told that it takes someone who may.

**7. An undone compaction keeps its line in the chat,** which then says "Compaction undone here". Everyone sees that the agent reads the messages again, and the window still has what the summary said and the button that puts it back. The line goes when the chat is next compacted, or when what the agent reads is changed.

**8. The line says that the chat was compacted, and about how much that saved:** "Compacted here, about 17,000 tokens saved", with an icon, on a pill. The owner asked for this on 2026-12-26. It takes the place of the words of [ADR-0117](0117-a-chat-says-where-it-was-compacted-and-opens-what-its-agent-reads-there.md)'s point 1, which said what the agent reads and never that the chat was compacted; the window it opens still says that. The figure is what each request is shorter by, as the server estimated it, to two figures. A line that people add makes it smaller. Where nothing was saved, the line says only "Compacted here".

**9. Why something wasn't done is said in the page's own words,** by the reason the server names, never in the server's.

## Options considered

| Option | Why not |
|---|---|
| **Send each line as it is taken out** | It is one press less, and each costs the prompt cache once. It also leaves nothing to cancel. |
| **Remove the line of an undone compaction** | The way to put it back would go with it, and so would the window the person has open. Others would see a line vanish without a word. |
| **Look ahead, and offer both steps from the start** | The page would have to work out what the server decides, from figures that may be older. Asking costs one press, and only where it is refused. |
| **A list of every version, to pick from** | The log has them all. One step back, and back again, is what people reach for; a list can come if someone asks for it. |
| **Turn automatic compaction on again if the undo then fails** | It would be a third command, which may fail as well. Saying what was done is certain. |

## Consequences

- The window's part of the page grows from about 2 to about 5 kB, loaded when one is first opened (`summary` in the [size budgets](0040-scenarios-against-a-generated-application-and-size-budgets.md)).
- The page keeps, for each version it has seen, which one came before. That comes from the log it already follows.
- An undo to before several compactions takes one press for each.
