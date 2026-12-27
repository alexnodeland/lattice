# The app

The app, at `/portalr/app/`, is the UI for the people who use your application: they chat with its agents and see their work. The app says **chats**, **files** and **automations**; the libraries' docs, the API and the code call them threads, artifacts and rules, and they are the same things ([ADR-0104](../adr/0104-on-screen-its-chats-files-and-automations-and-the-code-keeps-its-names.md)). It is a thin client: the browser calls artifactr's, reflexr's and grantr's own routes, and shows only what grantr says the person may see and do. This page walks its areas ([ADR-0014](../adr/0014-the-apps-shell.md) through [ADR-0022](../adr/0022-restricting-and-sharing-a-thread.md) record how each is built).

## Tenants and workspaces

After [signing in](../getting-started.md#sign-in), the app lists the tenants the person belongs to, from grantr's `/me`. A person with one goes straight to it, and with none is told they have no access. In a tenant it lists the **workspaces** they can open: grantr filters artifactr's list by what each person may open, so a workspace they have no role in isn't there. Beside them are the tenant's **approvals**, from every workspace.

Everything below is inside a workspace, `/t/<tenant>/w/<workspace>`, whose artifactr and reflexr streams are open while any of its areas is, and close when the person leaves. The streams reconnect from where they were after a drop, and with each refreshed token.

### Finding your way

On a wide window a panel at the side holds the way between workspaces, the search, the workspace's places (**Home**, **Inbox**, **Files** and **Automations**), your most recent chats, and your account. **Hide the panel** folds it away, and this browser keeps it so; what stays in the corner brings it back, searches, starts a chat, and counts what waits for you. In a narrower window it is folded to begin with, and opens over the page. On a phone the places are tabs along the foot, with **Chats** among them, and a chat has the window to itself, with the way back to **All chats** and its title at the top ([ADR-0105](../adr/0105-the-apps-frame-is-a-side-panel-and-a-phones-places-are-along-its-foot.md)).

The search finds a chat or a file by its title, and any place by its name. "/" opens it, and so does ⌘K (Ctrl+K).

### Integrations that are off

A tenant's owners and admins turn its integrations on or off, on the tenant or in one of its workspaces, in [admin](admin.md#integrations), such as diagrams, forms or Mermaid. The app reads which are on when a workspace opens, and again when the window is focused after a few minutes. Markdown draws its add-ons by them: math, which is on by default and shows as its source where it is off, and Mermaid, whose diagrams show as their source either way. Forms and dashboards follow them too: where forms are off, a form keeps its fields but can't be sent, and says **Not available in this workspace: forms are off.**, and where dashboards are off, a dashboard's charts aren't drawn and their figures show instead. Once forms are switched back on and the app reads them again, a form refused as off can be sent. An action that needs an integration that is off is refused with **Not available in this workspace.**, which also makes the app read them again. If they can't be read, each is what it is by default: mini apps, Mermaid and diagrams off, the rest on. The server checks every action, whatever the page shows ([ADR-0045](../adr/0045-integrations-in-admin-and-the-apps-read-of-them.md)).

## Home

Where a workspace opens: write to the agent, and a chat starts with your words as its first message and their first line as its name, until a small model has named it from what you wrote (a chat you named yourself keeps your name; it is set with the setting `chat:name`, which a tenant, a workspace or a person may turn off). Words not sent yet are kept in the tab while you look at something else. Beneath are the ways to carry on: the last chat, what waits for you, and the files.

## Chats

**All chats** lists every chat in the workspace, the most recently active first, with who spoke last and what they said. **Needs you** and **Working** show only those, and the address keeps the choice. A chat that has moved on since you read it in this browser is in bold, until you open it or press **Mark all as read**. **Name one first…** starts a chat by a name of your own, before anything is written in it.

Each chat is a conversation with the agent, and its page shows:

- the messages, oldest first, and what an agent's run is streaming as it writes;
- the **tool calls** the run made, each run of them one quiet line that says what they did in plain words ("Made an app, read 2 files"), shimmering while a call runs and marked where one failed. It opens a level at a time: the calls, each a verb and a line of what it was about; a call's detail, what it was asked and what it returned, with Copy; and its raw form. On a desktop the calls unfold beneath the line; on a phone they open in a sheet, where a call opens its detail and Back returns to the list ([ADR-0053](../adr/0053-the-chats-questions-tool-calls-sides-failures-and-streaming.md));
- what a **paused run waits on**: a call to approve or deny (if the agent had read something from outside before it asked, the card says what, above the call's arguments and before Approve and Deny; a long list is cut to three, and the approval's page has them all), a question to answer, or a **form** an agent asks through artifactr.ui's `ask_form` ([lattice RFC-0005](../../rfcs/0005-forms-dashboards-and-mini-apps.md)), whose fields say what they take, and say under a field what was refused; once answered, it says by whom, until the turn ends;
- the chat's **proposals**, each with its rationale and how it was resolved, to accept or reject;
- the **message box**, only where grantr allows the person to post: one line, which grows with what is written, to a height. **+** adds files, which you can also drop on it. The control before Send holds what a message is sent with, and says the model and whether the agent asks first ([ADR-0106](../adr/0106-the-message-box-is-one-line-and-one-control-holds-what-a-message-is-sent-with.md)):
  - **Model**, where the workspace offers more than one, each with how many tokens it can read at once where that is known. The chat keeps your choice in this browser, and a turn that is running keeps the model it started with.
  - **Before it changes something**: **Ask me**, and the agent proposes its changes for someone to accept, or **Go ahead**, and it makes them itself, unless review is required.
  - **Chat size**: how full the chat is, when it is compacted by itself, and where you change that ([How full a chat is](#how-full-a-chat-is)).

A turn may make only so many requests to the model (50, unless a setting lowers it). One that reaches the limit is not a failure: its chat says **This turn reached its limit of 50 requests to the model. What it did is kept.**, with the real number, and the chat's latest turn has **Go on** for whoever may post, which sends "Go on." as them. The Runs page says **Reached its limit** for it ([artifactr ADR-0119](../../artifactr/adr/0119-a-turn-that-reaches-its-limit-of-requests-stops-keeps-its-work-and-says-so.md)).

Markdown renders through Streamdown, with no raw HTML; links go to the web, mail, the page and the application only, and images only from the app's own origin. GitHub's callouts (`> [!NOTE]`, `[!TIP]`, `[!IMPORTANT]`, `[!WARNING]`, `[!CAUTION]`) show as notes with their word, and a block of code names its language, is highlighted in the common languages, and has **Wrap** and **Copy**. Math between `$$` shows as math, within a line or on lines of its own; a single `$` is a price. **Copy** under a message copies it as the Markdown it was written in. A Mermaid diagram shows as its source: diagrams aren't drawn yet, and where Mermaid is off in the workspace, the line under it says so.

### How full a chat is

Everything said in a chat is sent to the model with each message, up to a maximum number of tokens. The message box's options say how much of it the chat uses, for the model the next message will ask for: "14,200 of 32,000 tokens", with a bar.

- **It is compacted by itself** before it is full: older messages are summarized for the model, and stay in the chat for you to read. The mark on the bar is where that happens: "Compacts by itself at 25,600, the mark."
- **A model that doesn't say how many tokens it used** leaves the size unknown. The options then say so: "The model that answered last didn't say how many tokens it used, so how full this chat is isn't known, and it isn't compacted by itself." There is no figure, bar or ring, and Compact now still works. The [gateway guide](../../stackr/guides/gateway.md#getting-a-count-from-a-local-model) says which servers count ([artifactr ADR-0120](../../artifactr/adr/0120-a-request-its-provider-didnt-count-leaves-a-chats-size-unknown-and-the-chat-says-so.md)).
- **As it comes near,** a line over the message box says how many tokens are left. When it is due, it is compacted before the next answer.
- **Compact now** does it at once. It may take a minute, and the line says how it went.
- **A line in the chat** shows where it was compacted, and about how many tokens shorter each request to the model is for it ([ADR-0117](../adr/0117-a-chat-says-where-it-was-compacted-and-opens-what-its-agent-reads-there.md)). Press it to read what the agent reads in place of the older messages, each line with the words it rests on. **How it was made**, at its end, says when, by whom, and about how many tokens the messages took before and after.
- **Correct what the agent reads** there, if you may compact the chat ([ADR-0118](../adr/0118-a-person-changes-what-the-agent-reads-where-they-read-it-and-an-undo-says-what-goes-with-it.md)). **Change the summary** lets you take lines out and add up to 20 of your own, and says about how many tokens yours take. The agent goes by them where the summary says otherwise, and everyone in the chat sees them. The messages stay as they are.
- **Undo the compaction,** or the last change to the summary, in the same place. The agent then reads what it read before, and you can put back what you undid. If the chat is so full that it would be compacted again at once, one button stops it from compacting by itself and undoes.
- **Blue** means there is room, or that room is about to be made. **Orange** means that little is left and nothing makes any, and the words say so too.

**Change limits** is for everyone in the chat ([ADR-0107](../adr/0107-a-chat-says-when-it-will-be-compacted-and-its-limits-are-changed-where-its-size-is.md)):

- **Most tokens**, for the model in use, up to what it can read or what the workspace allows. A lower one sends the model less with each message, and compacts the chat sooner.
- **Compact by itself**, on or off. With it off, the line over the box says when the chat fills up, and has Compact now. A chat that is full takes no more messages until you make room or start another.
- **Compact at**, in percent of the most tokens: 20 at the least, and at the most what the workspace has.
- **How it is compacted**, one of three. In each, the newest part stays as it is, and what people wrote is kept in their own words as far as there is room.
  - **Newest part whole:** what is older is summarized.
  - **Fading with age:** what is older loses its tool results first, and is summarized later.
  - **Nothing summarized:** only old tool results are left out. The chat can still fill up, and then takes no more messages until you choose another way or start another chat.
- **Newest part**, under the three: how much of the chat stays as it is, from 10 to 60 percent, and 40 unless somebody sets it. The last message and its answer always stay.

Each says whose value it is. **Follow the settings** drops this chat's own.

**The same from the message box:** type `/` first, and it lists what it can do ([ADR-0116](../adr/0116-the-message-box-runs-a-line-that-is-a-command.md)).

- `/compact` compacts the chat now. Say what matters after it, such as `/compact keep the budget figures`.
- `/context` shows the chat's size.
- `/autocompact 200k` sets the most tokens this chat may use with the model in use, for everyone in it. `/autocompact auto` follows the settings again, and `/autocompact` alone opens Change limits.

Any other line that starts with a slash, such as a path, is sent as a message.

"About" means that part of the figure is an estimate, of what was said since the last answer. A chat that another model last counted says which, and that it counts differently. A model is named only where there is a choice of models. If the operator hasn't set a model's size (`context` in `LITELLM_MODELS`), the chat says that the most it can read isn't known. The size is read when you first click in the message box or open one of these, never as the page loads.

### Search what was said in a chat

Open the chat's title and choose **Search this chat**, type `/search` and the words in the message box, or press Ctrl+Shift+F ([ADR-0120](../adr/0120-people-search-what-was-said-in-a-chat-in-a-dialog-their-chats-menu-opens.md)). Ctrl+F and ⌘F stay your browser's. It searches everything said in the chat, what a compaction summarized or cleared too, as you type:

- **Every word has to be there,** and the last may be a beginning: "invoic" finds "invoice".
- **Each result** says who said it and when (the time for today, the date before that; hover for the whole moment), and what it was if it isn't a message: a notice, your answer to a question, or a tool's result, by what the tool does. The words found are bold and underlined in it.
- **Best first.** **Show more** reads the next page.
- **Choose one** to go to it: the chat scrolls to it, it is marked for a moment, and what holds it opens. **Back to the search** brings the results back as they were.
- **What you may not see isn't found:** a result that names a file hidden from you is left out.

### Restricting and sharing a chat

A chat's title stays at the top as you scroll, and opens a menu ([ADR-0108](../adr/0108-a-chats-title-floats-over-it-and-opens-what-can-be-done-with-it.md)). It holds **Rename…**, for whoever may write in the chat, and **Share…** and **Restrict** (or **Lift restriction**), shown only where grantr allows them on that chat; if you may do none of them, as someone who may only read the chat, the title is just the title. **Rename…** opens a small dialog with the chat's name in a field, which can be one line of up to 80 characters; **Save** gives the chat that name, and **Cancel** leaves it. If the name is still the first line, **Save** sends it even unchanged, as your own choice, which the automatic name never replaces. The new name shows at once wherever the chat is, in its page and in the panel's list, and in the page of anyone else who has it open. The log keeps the name it had, with who changed it. A chat can also be renamed from a list: each row, in the panel and on the Chats page, has a small **…** button (“Options for” the chat's name) that opens a menu with **Rename…**, the same dialog. With a mouse the button shows when the row is hovered or has the focus, and stays while its menu is open; on a touch screen it is always there. It is a stop of its own after the row's link for the keyboard, and the focus returns to it when the dialog closes. What you may do in a chat is asked when its menu opens, not as the list is drawn: for a chat you may only read, the menu says so, and once you have had such a chat open its row has no button. On a computer **Share** is also a button at the other end of the row, beside the button for the chat's **file**. A restricted chat has a lock before its title, and is hidden from everyone who doesn't hold a role on it. **Share…** lists who holds a role on the chat, each with Revoke where grantr allows it, and shares it with a person as a viewer or an editor. People are shown by email where the application names them ([Getting started](../getting-started.md#mount-the-router)), and otherwise by a short id; so is a message's author in the chat, unless they posted under a name of their own. If a chat is restricted while someone has it open, their page says "This isn't available to you any more" in place of the chat.

## Files

The workspace's files that aren't archived, the most recently made or changed first, each a card with a picture of what it holds: a note's first lines, a form's questions, a dashboard's first figures, a diagram's outlines, or a document's first page ([ADR-0110](../adr/0110-the-files-page-shows-what-each-file-holds.md)). A filter shows one group of kinds, such as **Documents**, and is kept in the address. **Upload files** is beside the title for those who may upload, and files can be dropped anywhere on the page; **Supported files**, at its foot, lists what is taken.

A file's page opens on the file itself ([ADR-0111](../adr/0111-a-files-own-page-opens-on-the-file.md)). Its title stays at the top as you scroll, and opens a menu: **Copy id**, and **Helpful** or **Not helpful**. Under it one line says what the file is, and when and by whom it was last changed; open proposals come next, then the file, then its **versions**, the latest three first, with what each changed (a diff, marked for screen readers as well as by colour). A document, a workbook or a drawing reads as in a chat: a page at a time, by its cells, or as its outline or text, with **Download** at the top of the page and, above the file, **Edit in** its app or **Check out**.

Each kind is drawn by its renderer. The app registers the template's `note` kind as Markdown, and artifactr.ui's: a `form`, to fill in and send, once in all, once a person or any number of times as it says; a `submission`, its values by field; a `dashboard`, a snapshot of figures, charts with "Show the figures", a table to sort by a column, filter and page through, and notes, as true when it says; and an `app`, a mini app the agent wrote, which runs in a sandbox on an origin of its own where the workspace has mini apps switched on, and otherwise shows its label and summary and runs nothing. Where a workspace has forms or dashboards switched off, a form keeps its fields but can't be sent, and says so. A `rule`, which the agent drafts from chat, shows as the pipeline reflexr runs, in order: that it is **disabled**, where it is, and its **description**, then its **event types**, its **filter** as sentences ("severity ≥ 7", with `all`, `any` and `not` nested as they nest), its **pattern** ("fires when 3 arrive within 1 minute, then starts over", a sequence's steps in order within its window, or "quiet for 10 minutes, per scope seen"), **dedupe**, **throttle** ("at most 1 per 15 minutes, per scope"), **scope** ("per service", or "one scope"), the **action** with its params as fields, its **retries** and **timeout**, durations in words; a setting such as `start` or `ordering`, where the automation holds one, shows under **more**. A part of a shape the app doesn't know shows as its JSON, in its place, and the rest still reads; **The automation, as JSON** folds the whole of it beneath, to copy. Where the proposal that made it previewed it, it says what the preview found ("It would have fired 4 times since …"). An application with kinds of its own adds its renderers to `src/renderers.ts` in `web/app`; a renderer's `glance` is what the kind's cards show. A kind with no renderer shows as formatted JSON.

### Files in their chat

Every kind the app draws shows in the chat it was made in, between the messages, where it was made, at its latest version: a note, a form, which is filled in and sent there, a submission, a dashboard, a native file such as a Word document, read a page at a time, an automation, and a mini app. Its header names its kind and name, with "Open its page", its revisions, and **Full view**, which fills the window with it until **Back to the page** or Escape. A mini app names itself and has a full view of its own, so its "Open its page" sits under it. When the agent updates a mini app, the app is shown again beneath its `update_app` call, as where it was made, at its latest version, the call's quiet line above it. The app runs only in its newest card; the cards before it say which version they were. A kind the app shows as JSON isn't shown in the chat ([ADR-0055](../adr/0055-every-kind-inline-and-a-native-file-read-and-edited-in-its-thread.md), [ADR-0061](../adr/0061-icon-buttons-and-the-inline-artifacts-header.md)).

**In a wide window, one of them is beside the chat,** in a pane at the window's end ([ADR-0109](../adr/0109-a-file-is-read-in-a-pane-beside-its-chat-and-is-one-box-wherever-it-is.md)): the latest the agent made, until you put another there with **Show beside the chat** on its card. Its version, at the pane's top, leads to all of them. **Close** puts it back in the chat, and the pane stays closed in that browser until you open it again, from a card or with the file's button beside the chat's title. An app goes on running as it moves, and a form keeps what you wrote.

A running mini app is shown whole, as tall as it draws, up to twice the window's height or 2,000 pixels, whichever is less, and the page scrolls past it. The app keeps running in its full view. A chat with several apps runs each at once, and the workspace's switch for mini apps stops them all ([ADR-0052](../adr/0052-artifacts-inline-in-their-thread.md)).

An app that doesn't start says so, with **Try again**. One that starts but throws an error, refuses a promise, loads what its policy refuses, or draws nothing shows **The app reported a problem** under it (and an app that starts shows, collapsed, **What the app reported**: what it drew, its window, its frames' sizes and its browser), or **The app hasn't drawn anything yet.**, and writes each line, and what it drew, to the browser's console as `[app-frame] …`. To debug an app on a phone, open the console of the portal's page (Safari's Web Inspector, from a Mac, for an iPhone) and look for those lines. They stay in the browser: nothing is sent or kept ([ADR-0051](../adr/0051-mini-apps-the-sandboxed-frame-and-its-bridge.md)).

An app that throws an error says, under it, **The app reported an error**, or, where it was animating and no frame came in the 2 seconds after, **The app stopped after an error**, with the error in the app's own words (on an iPhone too, where the browser otherwise hides it), its stack under **Details**, **Reload app**, which starts it afresh, and **Copy the error for the assistant**, which copies a sentence to paste into a message asking the agent to fix it. Where the page can't copy, as over plain HTTP, the sentence is shown and selected to copy by hand. Nothing is sent: you choose where it goes.

## Inbox

What waits for you in the workspace, to answer where it stands. **Inbox** counts it wherever you are.

- **What an agent asks you or needs your go-ahead for**, under the name of its chat. Choose an answer, or approve or deny the call, and the chat goes on. Its name opens the chat at the same question, to read what led to it or to reply in your own words.
- **The changes agents propose**, to accept or reject.
- **Other approvals**, when there are any: calls you may approve in your other workspaces, or from outside a chat. Each opens its own page. The number on **Inbox** doesn't count these.

The proposals already answered are folded beneath.

### Proposals

Every open proposal in the workspace, each linking to the file it would change, to accept or reject. A proposed automation shows as its pipeline; a proposed edit of one names each stage it changes, with what it was and what it would be ("throttle: at most 1 per 15 minutes" to "… per 5 minutes", a filter added as a line added), marked for screen readers as well as by colour, as a revision's changes are, and says which version it compares against and whether that is the latest; one whose changes can't be worked out says so, and shows them as sent. The same comparison is an automation's revisions'. An agent only proposes changes to a file it may not edit; a person with the right accepts.

## Runs

The switch at the top of **Automations** leads here and back. The automations' **runs**, then the agent's **turns** in chats, each newest first:

| What | Shows | Offers |
|---|---|---|
| An automation's run | Its automation, its attempt, how often it was retried, and *Dead-lettered* where it failed every attempt; where the workspace files into a task tracker, **Filed as** and the items its chain filed or commented on, and **From** and the items whose changes set it off | **Retry** when dead-lettered, **Skip** when dead-lettered or retrying, **Cancel** when queued, running or retrying |
| A turn | Its chat and status | **Stop**, while it runs |

An item's link opens it in its tracker, Plane or Vikunja, in a new tab; the tracker decides whether you may see it. An item a person deleted shows its name, struck through, and *deleted*. The links show whether or not the tracker is switched on in the workspace: switching it off stops filing and reading, not what was filed.

Each button shows only where grantr allows the action in that workspace: a viewer sees thumbs and none of them. Hiding a button is not the check: the server asks grantr again for every command.

**Thumbs** on a message, a file's version, or a run, with an optional comment, are the app's feedback. They go to the log, and an admin sees them in [Feedback](admin.md#feedback).

## Automations

The workspace's automations: code automations first, then stored ones, each by what it is for, in its author's words, with its id, its origin and its version if stored beneath. Write a rule's `description` and it leads the row; without one, the id does. A row's end says only what is out of the ordinary: that the automation is disabled, how many events it is behind, and how many it couldn't handle. The schedules that tick into the workspace, if there are any, are listed with their next and last ticks, in the reader's time zone.

An automation's page shows its origin and whether it is enabled, then the automation as its pipeline, the same view a file of the `rule` kind has, code automations and stored automations alike. What it leaves out is one line at the end, such as "No filter, dedupe or timeout". Its JSON is folded beneath. Where there are events it couldn't handle, the page says how many: they failed as the automation weighed them, before any run, so Runs doesn't have them. Why is in [reflexr's dead letters](../../reflexr/protocol.md), and not shown here ([ADR-0113](../adr/0113-automations-say-what-they-are-for-and-a-page-that-cant-be-read-keeps-its-frame.md)). Opened first, before any chat, an automation's page loads the chat's code too (about 280 KB compressed, against the Automations list's 96 KB): the pipeline shares its code with the files' views.

Where grantr allows, a **stored automation** can be installed from reflexr's JSON, edited and saved, under **Edit its JSON…**, or archived. The browser checks only that the text is JSON; reflexr checks the rest, and its reasons are what the field says. An update names the version it replaces: a change made over someone else's is refused, and the page says which version was saved since, with a button that loads it. Renaming an automation is installing a new one. A code automation has none of these.

!!! note "Automations from chat"

    A person can ask the agent for an automation in a chat; it arrives as a proposal like any other change ([stackr's template](../../stackr/guides/template.md) enables it). The Automations area is where it is then read and managed.

## Adding the portal to a phone or a desktop

The portal can be installed, so it opens in a window of its own, without the browser's tabs and address bar, with its own icon, name and colours: the product's, where the deployment has a brand kit ([white-labelling](white-labelling.md)). Open the app in the browser and sign in, then:

- **iPhone or iPad, in Safari:** the Share button, then **Add to Home Screen**.
- **Android, in Chrome:** the menu, then **Install app** (or **Add to Home screen**).
- **Desktop Chrome or Edge:** the install icon at the right of the address bar.

The installed portal is the same page, but on an iPhone a page added to the home screen keeps its storage apart from Safari's, so you may have to sign in once more. Admin has its own icon and name, and installs separately. It doesn't yet show notifications, which come with web push ([#952](https://github.com/alexnodeland/lattice/issues/952)).

## A new version

When the application is deployed again, a tab opened before it says so: "A new version of portalr is ready. Reload to use it.", with **Not now** and **Reload**. The tab checks every five minutes, and whenever it is shown again, and offers a build only once it has read it twice running, so a rolling deploy never flaps it. Nothing reloads by itself: a message drafted and not sent, or a native file's unsaved changes, make the browser ask before they are lost. What was typed into a form isn't kept by a reload ([ADR-0058](../adr/0058-a-new-version-offered-to-a-stale-tab.md)).

## Colour-blind friendly charts

**Colour-blind friendly charts** is a switch in the account menu, under **Colour**, in this UI and in admin. It is a setting of this browser: it is kept in the browser's local storage as the scheme is, so it is not shared with the person's other browsers or devices, and it is applied before the page first paints, so it never flashes on after the page. With it on, the charts' series take a blue, an orange or yellow and a purple that stay apart to people who see no red, no green or no blue, and every series past the first is hatched, dashed in a line and marked with a shape of its own, so no series relies on its hue ([ADR-0036](../adr/0036-the-chart-theme-and-colour-blind-mode.md)). The status colours are the same in both modes: they hold their contrast to every reader, and each status is a word and a shape too. In a high-contrast mode (forced colours) the patterns are on whatever was chosen.

## What is not here

- **No other sign-in than a password** yet: magic links and your own providers are planned for phase 7 ([ADR-0014](../adr/0014-the-apps-shell.md)), and the template's portal, the first part of it, doesn't bring them.
