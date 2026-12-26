# RFC-0020: Home: one main chat, a feed, and projects

**Status:** Accepted, amended on 2026-12-26 ([sharing a chat with all it used](#amendment-2026-12-26-sharing-a-chat-with-all-it-used))
**Author:** Alex Nodeland
**Created:** 2026-12-25
**Discussion:** [#1753](https://github.com/alexnodeland/lattice/pull/1753)

## Summary

The portal opens on a list of threads. This proposes that it opens on **Home**: one chat with the agent that is yours alone and never ends, with a feed beside it of what happened in the workspace. Longer jobs run in side chats, which report back to it. Chats and files can be grouped in **projects**, each with instructions for the agents that work there. Coming back after a while, you see what waits for you first. And you can say, for each kind of action, whether an agent does it, asks you or never does it. Part of [#951](https://github.com/alexnodeland/lattice/issues/951).

## Motivation

- **There is nowhere to just ask.** Every question starts a thread, which needs a place in a list, and the next question starts another. The agent knows nothing of the last one.
- **What happened is spread out.** Turns and rules' runs are on one page, proposals on another, files on a third, and unread marks live in one browser. Nobody can see "what did it do while I was asleep".
- **Nothing groups work.** A kitchen renovation is six threads and nine files in a list with everything else, and each new thread has to be told again how you want it done.
- **What an agent may do is set for a workspace, by admins.** A person can't say "never send anything for me" for themself.

## Words

On screen, threads, artifacts and rules are called **chats, files and automations**. Code, APIs and the libraries keep their names. A project is a `Folder` in code, since relayr's `ProjectId` is already a task tracker's project.

| On screen | In code |
|---|---|
| Main chat | A thread whose `main_of` is its person |
| Side chat | Any other thread |
| Project | `Folder`, in artifactr |
| Feed | Items worked out from the logs; nothing is stored |

## Design

### The places

Four: **Home, Inbox, Files, Automations.** Projects and side chats are listed under them in the side panel, which folds away. Inbox is everything that waits for you: approvals, questions, proposals.

On a wide window, Home is the main chat with the feed beside it. On a phone, a switch at the top goes between them, and a round button beside the composer opens the places.

### The main chat

**One for each person in each workspace.** It is made with the first message, by a command that can be sent twice and makes one chat. It has no name to give and can't be archived, restricted, shared or put in a project.

**It is private.** Only its person reads it. This is an exception to [grantr ADR-0003](../grantr/adr/0003-visible-to-the-workspace-unless-restricted.md), where a new thread is visible to the workspace unless someone restricts it, and an ADR amends that for private chats alone. Workspace admins and tenant owners can't read one either, through the portal or any API. Whoever runs the server can, since they hold the database, and the portal says so.

**A file made in it is private too, until you share it.** A letter you draft there shouldn't appear in everyone's Files as it is written. A file the workspace already had stays the workspace's: when your agent changes it from your main chat, the others see the change, and that your agent made it.

What is promised is that **no text, title or id** of a private chat or file reaches anyone else. That someone is active can still show: a change to a shared file has to come from somewhere, and the workspace's log counts on.

#### How it is kept

- **Private from its first row, and only ever opened.** Nothing that others could read becomes private, so no reader, cache or open stream holds something it should give back. To close a chat that others have seen, there is `restrict`, as today.
- **On the row, not in a set.** What grantr hides from a reader today is a set, small because restricting is rare, asked for again every 30 seconds, and empty for whoever may restrict. None of that suits this. So `private_to` is a column on threads, artifacts and the log.
- **A log row says two things:** whether it is private, and whether only the chat it came from is. The second kind is a change to a shared file. Others read it without the chat, the run or the trace, as a restricted thread's are now, and without the words the model wrote about it (a change's summary, a proposal's rationale), which were written in private.
- **The database holds to it as well.** Each transaction names its reader, and on PostgreSQL a row-level security policy returns a private row to that reader alone. A transaction that names nobody gets no private rows, so a read that forgets fails closed. SQLite has the filter without the policy.
- **artifactr decides, by who is asking,** since grantr doesn't know that a chat is private. An application without grantr has the same rule. Restricting a private chat is refused.
- **lattice's own keepers read everything.** Deleting the bytes that no version of a file names, thinning old versions and taking up a turn whose process died are done over a whole workspace. A keeper says that it is one. A job that deletes and isn't one refuses, or it would take a private file's bytes for leftovers.

Every reader has a test that reads as somebody else:

| Reader | What it gets of a private chat or file |
|---|---|
| Its person, signed in | Everything |
| The agent in that person's private chats | Everything |
| An agent in any other chat, also when it works for the same person | Nothing: others read what it says there |
| Lists, history, the event stream, live and presence frames, file contents, previews and pages, search, the Runs page, for anyone else | Nothing |
| A person's connected apps, and other agents, over MCP, REST or ACP | Nothing at first, though they act for the person |
| Rules, through relayr | Nothing. relayr copies what it passes on into reflexr's log |
| Someone else who has to approve a call made there | The call and its arguments, once you have pressed Send, having been shown what they will read |
| Usage and cost | Tokens and money under the person's name, as today, with ids |
| Traces | Times, the model, tokens and ids. No text, nor an error's, whatever the workspace's masking says |
| Evaluation: online evaluators, and datasets made from the log | Nothing |
| Feedback | The thumb and its reason. Not the comment |
| Audit | Who did what to what, as today, by id |

**Sharing** is its person's alone, asks first, and can't be taken back. It writes an event of its own, `artifact_shared` or `thread_shared`, with the state as it is then, since open streams and rules are already past the older rows. A file is shared from its current version on, and earlier drafts stay yours. A side chat is shared whole, and the dialog names the private files it made. The main chat can't be shared.

### It never ends

A chat you keep for years needs three things, and [RFC-0018](0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md) has most of the first.

- **Compaction,** by the same settings as any chat: when it happens, how, or not on its own. If you turn it off, or choose the way that keeps everyone's words and so can fill up, the full chat offers **Compact now** and **Start fresh**.
- **Start fresh** draws a line, in any chat. The agent is sent nothing from above it. The messages stay, you can scroll up to them, and both of you can search them. It is a compaction that keeps nothing, so it is recorded, shown and undone as one.
- **Opening it is quick however long it is.** The portal reads the newest messages and pages back as you scroll. The server reads the model's messages from where the compaction in effect ends, not from the beginning, which storage can't do yet.

**What should outlive a fresh start is a note.** [RFC-0017's memory](0017-lattice-at-home.md#memory-as-notes) is one note for each workspace, which everyone in it reads. So a private chat has another: "What lattice remembers about you", a private file. The agent reads both there, and `remember` in a private chat writes only to yours. Elsewhere it neither reads yours nor writes to it.

**Erasing it.** lattice has no way to delete a thread. A private chat needs one. Its person can erase it, after being told that it can't be undone:

- **What goes:** its messages, summaries, tool results, questions and answers, the arguments of its approvals, and its search text. The log's rows stay, emptied, so its numbering has no gaps, and `thread_erased` tells open pages.
- **Its private files** are listed, and go too if you say so. Shared ones stay.
- **What it can't reach:** backups until they expire, the model gateway's cache of answers, which lasts ten minutes, and whatever the model's provider keeps. The dialog says so.

When someone leaves, an admin can have theirs erased, without reading it.

### Side chats

A side chat is an ordinary thread. You start one, or the agent in your main chat does when a job is long:

```python
async def start_side_chat(title: str, task: str, folder_id: FolderId | None = None) -> ThreadId: ...
```

- **It runs as you,** with what you may do, as the turn that started it did. It carries over what that turn had read, so outside content read in one still makes the other ask.
- **One the agent starts from your main chat is private,** until you share it. Its first message was written from your main chat. Sharing it asks about the private files it made, by name. A chat you start yourself is visible to the workspace, as now, unless you make it private as you start it.
- **It can't start another.** At most three that the agent started work at once for one person, and a workspace may set fewer.
- **Each turn has a limit you can see.** Today a turn that passes 50 model requests fails, by a default of the library underneath, with no reason given and its work lost. A setting, `turn-requests`, takes its place, for every thread. It counts across a turn's pauses. At the limit the turn ends, says why, and keeps what it did. This comes before the tool does.
- **When its turn ends, the main chat gets a card:** the last reply's beginning, the files it changed, and a link. It is a notice, added after everything already sent, so the start of the next request is unchanged ([artifactr ADR-0109](../artifactr/adr/0109-each-request-starts-with-the-whole-of-the-last-one.md)). It starts no turn; the agent reads it at your next message, so notices are on in a main chat. The card carries what the side chat had read, so that outside content still counts as such. A turn that stops to ask you something isn't over, and its question is in Inbox and on the live line.

### Projects

```python
class Folder(BaseModel):
    id: FolderId
    name: str
    instructions: str = ""   # up to 4,000 characters
    archived: bool = False
```

- **It groups chats and files.** Each is in one project or none. A file made in a project's chat goes in the project.
- **It isn't a wall.** Everything in it keeps its own visibility, so a private side chat in a shared project shows to you alone. Access to a project as a whole can come later, as a grantr grant.
- **It has instructions,** which anyone who may edit in the workspace can change. The log keeps who changed what. An agent can only propose a change to them, as it does to a file.
- **Its files are listed for the agent** by name, once, and again only when the list changes, as the rest of the workspace's state is.
- **Its own memory** comes with lattice's.

**Where the instructions go** matters twice: the start of a request must not change between turns, or everything is read again, and a compaction must not summarize them away. So a request is, in order:

1. The tools and lattice's own instructions, the same for every chat.
2. The project's instructions, as one message, marked as such.
3. The summary, if the chat was compacted.
4. The messages.
5. The workspace's state, added at the end when it changes.

The thread records which version of the instructions is in place 2, so that it reads the same at every request. When someone edits them, or a chat moves to another project, the new text is added after the messages and applies from there. The next compaction, which changes what follows it anyway, moves the current text to place 2. None of the ways of compacting touches it.

### The feed

What happened in the workspace, newest first. It is a pure function over the two logs, artifactr's and reflexr's, merged by time, and nothing new is stored. artifactr's read gains a filter by type, as reflexr's has, so the feed doesn't load every tool call to show one line. A filtered read also says how far it looked, or a stream that is given nothing asks again without end. This is the first part of [#955](https://github.com/alexnodeland/lattice/issues/955).

| It shows | One line for | With |
|---|---|---|
| Agents: files made and changed | A turn, or a file where the turn is in a chat you can't see | Open, and Undo where it can be |
| Agents: a side chat that finished | The turn | Open |
| Agents: something proposed | The proposal | Review |
| Automations: what ran, and what failed | The run | Open, Try again |
| People: files made and changed | A person's changes to one file within an hour | Open |

- **It shows what you may read,** from reads that already leave out the rest.
- **Four filters:** All, Agents, Automations, People. The choice is in the address.
- **Try again** is `reflexr.retry_run`, for those who may.
- **Undo** puts back what one turn changed, and is offered only where that is possible. A document's change is undone by a new version with what it held before; a file the turn made is archived. If someone has changed the file since, it says so, shows both and does nothing. Archiving, diagrams and native files such as Word documents have rules of their own and offer **See versions** at first. It is the first use of [#956](https://github.com/alexnodeland/lattice/issues/956), and other kinds of action join as they say how they are undone.
- **It only reports.** Agents that act on their own and post here are left for a proposal of their own.

### Coming back

When you open Home after an hour or more and something happened, a card at the end of the chat says what: first what waits for you, then what finished, then what failed, one line each and at most three, with a link to the rest. **Code counts it, not a model,** so it costs nothing and can't be wrong about what it leaves out.

It covers everything since your mark. The mark moves when you press **Got it** or write in Home, not when you open the page, so a reload doesn't lose the card.

Marks are stored on the server: for each person and workspace, one for the feed and one for each chat read. They are private, never on the log and never shown to others, so they aren't presence ([artifactr ADR-0093](../artifactr/adr/0093-presence-who-has-an-artifact-open-passed-on-and-never-stored.md)). They replace the unread marks that live in one browser today.

### The live line

While an agent works in a chat, a line above the composer says what it is doing, with its steps a tap away. It has three actions:

- **Redirect:** write to it now. A message from the person a turn runs for already reaches it at its next step. Someone else's waits for the next turn, and the line says so.
- **Stop.** Today this reaches only a turn in the same process as the request, and an installation may have more than one ([RFC-0019](0019-installing-lattice-one-compose-file-every-part-optional-and-your-own-services.md)). The request to stop becomes a fact on the log, and the turn sees it as it sees a new message, in any process.
- **Open chat,** on Home, for a side chat's.

It reads the same data as the view of everything running ([#902](https://github.com/alexnodeland/lattice/issues/902)).

### What agents may do

A page on your account lists the kinds of action, each with **Do it**, **Ask me** or **Never**.

**Each capability says its kind** where it is declared, beside its tier and its effects. The kind can't be worked out from those: posting a message and editing a document are both `write`, and reading a task from an outside tracker is `outbound` and sends nothing.

| Kind | For example |
|---|---|
| Change files here | Edit a document, archive one |
| Run code | A script, a code session |
| Change something in *an app*, which can be undone | Label a task |
| Change something in *an app*, which can't | Merge a pull request |
| Send or post something outside | An email, a comment |

Reads have none, and neither does what an agent needs to answer at all, such as writing in its own chat. A test fails for any other capability that names none.

**You can only be stricter than your workspace.** `act:ask` and `act:never` are names added on top of what the tenant and the workspace require, as [ADR-0030](../adr/0030-settings-typed-declared-in-lattice-core-and-only-narrowed-below.md) and [ADR-0051](../adr/0051-a-persons-own-layer-a-switch-a-number-for-each-name-and-what-a-failed-read-answers.md) have it. Where the workspace already asks, the page shows **Ask me** as the loosest choice and says whose rule it is. A project or a chat can be stricter again.

- **"Ask me" is an approval that only you can answer,** in the chat, as the step that asks after outside content is now. Where the workspace wants someone else to approve, that still holds.
- **"Never" is refused by the enforcer,** which gets a step for it, and the agent is told why.
- **In a shared chat, a turn follows whoever it runs for:** the person whose message started it.
- **An automation runs for nobody,** so your choices don't reach it. The page says so, and links to the automations, which have limits of their own.
- **Some always ask,** shown with a lock: paying, deleting for good, and what [RFC-0017](0017-lattice-at-home.md#home-assistant) guards at home, with its one exception for an automation that was allowed by name. The enforcer holds these; the page only shows them.

## Order

Each step is of use on its own, and the settings that keep a chat private and a turn bounded come before what needs them. The portal's new look and the rest of long chats land first.

## Drawbacks

- **Privacy has to hold in every reader, for good.** The policy in the database is what catches one that forgets, on PostgreSQL. On SQLite only the filter and the tests do.
- **Storage's port changes,** as every read names who is asking and says how far it looked. An application with a storage adapter of its own has to change it.
- **A private chat hides work.** An admin who has to look into something sees changes to the workspace's files, approvals, costs and the audit log, and not the talk or the drafts behind them.
- **One long chat costs more than many short ones** where the model's cache has expired, since each message sends the compacted chat. On a small home model it compacts often.
- **A side chat that nobody opens can spend.** The limits bound it, and the feed and the live line show it.
- **Erasing breaks "nothing is deleted",** which the rest of artifactr counts on. It is only for private chats.

## Alternatives

- **Home as a dashboard, with chat as one card.** It shows more and asks more of you before you can start.
- **One main chat for the workspace.** Everyone would read what everyone asks, so nobody would ask much, and the agent couldn't tell whose "remind me" it is.
- **Admins may read private chats, with a record in the audit log.** A company may want it. It would have to be said on the chat itself. It can be added as a setting later, and can't well be taken away.
- **Files made in a private chat belong to the workspace at once,** as every file does today. It is simpler, and right for a team that works in the open. It would surprise everyone who takes "private" at its word.
- **A new main chat each day, joined by summaries.** What a summary drops is gone, and RFC-0018 already does this without cutting the chat in two.
- **A stored feed,** written as things happen. It would need filling for old workspaces, and rights checked again on every read.
- **A model writes the catch-up.** It reads better, costs a request at each visit, and can leave out what matters.
- **A project as a workspace.** That is a wall, with members and settings of its own, and too much for six chats about a kitchen.

## Decided

| Question | Decision, by the owner on 2026-12-25 |
|---|---|
| Who reads a main chat in the portal? | Its person alone, and no admin |
| Who sees a file made in one? | Its person, until they share it |
| Who sees a side chat the agent starts from one? | Its person, until they share it |
| May a person allow what their workspace doesn't? | No. They can only be stricter |
| Who may change a project's instructions? | Anyone who may edit in the workspace. An agent may only propose |
| Do a person's connected apps read their private chats? | Not at first |
| Does a shared chat keep its private context? (2026-12-26) | Its person chooses, with one switch as they share it ([Amendment](#amendment-2026-12-26-sharing-a-chat-with-all-it-used)) |

## Unresolved questions

- A switch on your account that lets a connected app of yours read your private chats, if a need for it shows.
- Whether a project can be private as a whole. It needs grantr's grants on a third kind of item.
- What a workspace with no model that reports its token use shows for "how full" ([#1710](https://github.com/alexnodeland/lattice/issues/1710)), which matters more in a chat that never ends.

## Tracking

- [x] `turn-requests`: a turn has a limit, and keeps its work when it reaches it ([#1752](https://github.com/alexnodeland/lattice/issues/1752); [#1883](https://github.com/alexnodeland/lattice/pull/1883), artifactr ADR-0119).
- [ ] An ADR in artifactr's series, and one in grantr's amending ADR-0003: a chat or a file can be private to one person. Who is asking, and how far a read looked, in storage's port; `private_to`; the policy; keepers; the test that reads as somebody else.
- [ ] Traces, evaluation, feedback and approvals of a private chat.
- [ ] Sharing a private file or side chat, with the switch for all that the chat used.
- [ ] The main chat's command, and reading a chat from its newest messages.
- [ ] Start fresh.
- [ ] Marks on the server, in place of the browser's.
- [ ] Reads by type in artifactr.
- [ ] Stop, from any process.
- [ ] The portal's Home: the main chat, the feed, the card for coming back, and the live line.
- [ ] Side chats the agent starts, and their cards.
- [ ] Projects: `Folder`, its instructions in a request, and its page.
- [ ] Undo for a file's changes, from the feed ([#956](https://github.com/alexnodeland/lattice/issues/956)).
- [ ] A kind on each capability, `act:ask` and `act:never`, and the page for them.
- [ ] Erasing a private chat.

## Amendment (2026-12-26): sharing a chat with all it used

A chat that is shared stops reading what is private to its person, since others now read what its agent says. If the files it used stay private, the agent loses them halfway through the work, and others see a chat with parts left out. So the dialog that shares a chat has a switch, **Share everything it used as well**, above the names of what that is: the private files the chat made, and those it read.

- **On,** those files are shared with the chat, in the same step. Everyone who can read the chat reads them, nothing in the chat is left out, and its agent goes on with all it had.
- **Off,** they stay private. The chat's messages are shared all the same. A tool's result about a file that stays private is left out of what others read and of what the agent is sent, and the dialog says so. A file can be shared later, on its own.
- **It never shares another chat.** What this one quoted from another private chat is in this one, and is shared as part of it. The other chat stays private, the main chat above all.
- **A chat can't be shared while its agent is working in it,** so nothing changes under a turn. The dialog offers to share it when the turn ends.
- **It can't be taken back,** like all sharing, so the dialog names each file before it is pressed. An earlier draft of a file stays its person's, as with any file that is shared.

Whether the switch starts on or off is decided with the ADR for sharing.
