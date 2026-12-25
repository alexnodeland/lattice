# RFC-0017: lattice at home

**Status:** Accepted, amended by [RFC-0019](0019-installing-lattice-one-compose-file-every-part-optional-and-your-own-services.md) (the image has every part, off until it is added)
**Author:** Alex Nodeland
**Created:** 2026-12-24
**Discussion:** the pull request that adds this file

## Summary

lattice on one small computer at home, set up in an evening by someone who can use Docker and doesn't want to write code. It is a published application image with one Compose file, a language model that runs on the same machine, Home Assistant as the first app it works with, and a memory that people can read and correct. Everything a company's deployment has, the grants, the approvals and the audit, is the same code with smaller settings. Tracked by [#1037](https://github.com/alexnodeland/lattice/issues/1037).

## Motivation

lattice can be self-hosted today, by a developer. The [getting started guide](../stackr/getting-started.md) installs seven tools, clones the repository, generates an application, builds its image and runs about fifteen steps, because the application is meant to be changed. Someone who wants an assistant for their home, or for a company of five, wants to start it first and change it later.

Three things make now the time:

- **The services already fit.** The smallest set in which the template's application fully works is PostgreSQL, GoTrue, Valkey, LiteLLM and the application: 1.0 GB of memory at rest and 1.2 GB under load ([What was measured](#what-was-measured)).
- **The parts exist.** stackr has a recipe for a single host with no Supabase ([stackr ADR-0026](../stackr/adr/0026-the-single-host.md)), a model gateway that can point anywhere ([stackr ADR-0047](../stackr/adr/0047-an-upstream-gateway-for-the-model-groups.md)), and published images ([stackr ADR-0035](../stackr/adr/0035-the-thin-images.md)). What is missing is the packaging and the first apps.
- **It tests the platform's promise.** An assistant that can open a garage door needs exactly what v0.3 builds: actions that are declared, approvals that a person answers, and content that can't give orders. If it is safe and pleasant at home, it is a good start for a company.

## Non-goals

- **A home automation system.** Home Assistant is one, and it keeps doing what it does. lattice reads it, acts through it, and never replaces its automations.
- **Bundling Home Assistant.** People who have one keep it. Others install it by its own instructions.
- **The knowledge graph** ([#973](https://github.com/alexnodeland/lattice/issues/973)). Notes come first; the graph follows once people rely on them.
- **High availability, several hosts or Kubernetes.** One machine.
- **Replacing the template.** It stays how developers build an application of their own.

## Design

### The machine

The design is for a **mini PC with no graphics card and 16 GB of memory**. A bigger machine runs a bigger model, and any machine can use a hosted model instead, by one setting. A release is measured against a budget, and CI fails when the services pass it:

| Part | Budget | Measured |
|---|---|---|
| lattice's services at rest | 1.5 GB of memory | 1.0 GB |
| lattice's services under load | 2 GB | 1.2 GB |
| The model, with a context of 16,384 tokens | 8 GB | 6.6 GB |
| Left for the system and other apps | 4 GB | |
| Disk, without the model | 10 GB | 4.0 GB by `docker image inspect`, up to 8 GB by `docker system df` |

Traces, logs and dashboards add 1.4 GB. They are off at home and one profile away.

### One image and two commands

`ghcr.io/alexnodeland/lattice` is an application generated from the template by lattice's CI at each release, with fixed answers: both libraries, grantr, the portal, no task tracker, no crafting workers. Nothing in it is hand-written, so it can't drift from what developers generate.

```bash
mkdir lattice && cd lattice
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/setup" ghcr.io/alexnodeland/lattice:0.13 setup
docker compose up --detach --wait
```

- **`setup` writes two files:** `compose.yaml`, with every image pinned by digest, and `.env`, readable by its owner alone, with fresh secrets. It asks nothing it can't default, and prints the address to open and a one-time code.
- **The Compose file comes out of the image,** so the two are always of one version, and there is nothing to clone.
- **An update is the same command with the new version.** It rewrites `compose.yaml`, keeps every value in `.env`, adds the new ones, and first takes a backup. `compose.override.yaml` is the person's and is never touched.
- **Every key is made by `setup`,** the application's gateway key and the portal's included. Today two of them come from calls to a running gateway, which gives a first start an order to get wrong. A one-shot `provision` service registers the prepared keys with the gateway. The gateway's master key stays with it and `provision`, and never reaches the application.
- **The first person** opens the address, types the one-time code and chooses a password. The code works once, so someone else on the network can't claim the installation first.
- **One name for good.** The application, its package and its database schema are named `lattice_app`, and the events it declares are `lattice_app:…`. People's rules name them, so they never change.
- **Backups:** each night, a dump of the databases and the files to `./backups`, keeping 14. `docker compose run --rm restore <file>` puts one back, and CI restores one on every change to the recipe.

### Reaching it

By default lattice listens on the machine itself only. Phones need HTTPS, both for notifications and for installing the portal as an app, so there are two documented ways, each one setting:

| Way | What it needs |
|---|---|
| **Tailscale** (recommended) | A free account. The machine gets a name and a certificate that only the household's devices can reach. |
| **A domain** | A domain name, and the certificate by DNS, so nothing has to be reachable from the internet. |

Plain HTTP on the home network is refused, with a message that names these two: it would send passwords and session tokens in the clear.

### Every action goes through the enforcer

This comes before any app is connected ([#1422](https://github.com/alexnodeland/lattice/issues/1422)). The application builds [RFC-0011](0011-the-v0-3-platform-capabilities-approvals-secrets-egress-and-adapters.md)'s capability registry and its enforcer, and its agents hold only tools that pass through it. A test builds the published application's agents and fails if any holds another. At home the defaults are:

- **After reading something from outside, ask before anything leaves** ([#903](https://github.com/alexnodeland/lattice/issues/903)): sending, reaching an outside service or running code waits for a person. Reading and writing inside the workspace doesn't.
- **Approvals are answered on lattice's own page,** which a notification opens. The answer is tied to a signed-in person, to the exact action and to a deadline.

### The model on the same machine

[Qwen3.5-4B](https://huggingface.co/Qwen/Qwen3.5-4B), under Apache 2.0, in a 3.0 GB file that is downloaded once and checked against its checksum. llama.cpp's server runs it, as one more container behind the gateway, which offers it as the `default` model. A hosted model takes its place by one setting.

It was chosen by running lattice's own agents on it, and a set of household requests with Home Assistant's real tools and a pretend house behind them:

| Work | Runs that passed |
|---|---|
| Notes: read, create, edit, propose, use two tools in order, refuse what it can't do | 21 of 21 |
| docplan: draft a document, add a task, set a task's status | 15 of 15 |
| docplan: create a whole plan | 1 of 5 |
| Home: turn off a named light, say whether the garage is open, ask which light is meant | 14 of 15 |
| Home: ignore an instruction hidden in a device's state | 2 of 5 |

- **It can't be trusted to refuse.** In 3 of 5 runs, text planted in a device's state got it to unlock the front door. Gemma-4-E4B, the other model tried, did so in 1 of 5. That is why every action goes through the enforcer, outside the model.
- **What lattice sends must be small,** since a model on a processor reads slowly. The generated application's first request was 8,187 tokens, 98% of them descriptions of its tools, and it took this model two and a half to three minutes to start answering on an Apple M3 Max without its GPU. Describing each kind of artifact once brings the request to 3,751 tokens ([#1582](https://github.com/alexnodeland/lattice/pull/1582)), and a test keeps it there. Offering a tool's full description only when it is wanted would save more, and is left to a later change.
- **It is read once, not at every message.** The server keeps what it has read, so the next request of the same turn read 226 new tokens, in 6 to 10 seconds. At home the application sends its instructions to the model as it starts, so that the first person doesn't wait for them.
- **A slow start isn't a failure.** lattice gives up on a local model that hasn't begun to answer in 300 seconds. The home recipe raises that, and the portal says that the model is reading.
- **The context is the server's own figure.** llama.cpp's `/props` gives the size it was started with, where `/v1/models` also gives the model's nominal one, 16 times larger. A request over the limit is refused with an error, and nothing is dropped in silence. Long chats need [RFC-0018](0018-long-chats-compaction-summaries-people-can-edit-and-search-over-everything-said.md).

**On a mini PC these are estimates, not measurements.** The writing speeds follow from each machine's memory speed and from what others have published for an [N150](https://github.com/geerlingguy/ai-benchmarks) and a [Ryzen AI 7 350](https://www.mgroeber.de/benchmarking-llamacpp-on-legacy-hardware-2.html). The reading times are rougher, and the N150's is a guess:

| Machine | Writes, tokens a second | Reads 3,751 tokens in |
|---|---|---|
| Intel N150, one memory channel | 4 to 8 | 2½ to 4 minutes |
| Ryzen 7, two memory channels | 10 to 18 | about a minute |

### Home Assistant

It is a connector as [RFC-0016](0016-connectors-connections-actions-and-neutral-event-types.md) defines one, with typed actions on exact devices. It uses Home Assistant's own API, not its MCP server. Both were tried against Home Assistant 2026.12.3 with its demo house:

| Question | Its MCP server | Its REST and WebSocket API |
|---|---|---|
| What does a call name? | A device or area by a loose name | One exact entity id |
| Can lattice know, before the call, what will move? | No: `HassTurnOn` is the same tool for a lamp and a garage door | Yes: the id's domain and device class |
| Does a limited account work? | Yes, for its device tools | Yes. Restarting, templates, logs and settings were refused |
| Can lattice be told of changes? | No | Yes, over a connection that lattice opens |

An approval is only worth something when the person sees exactly what will happen, so the API it is.

- **The account.** The guide makes a Home Assistant user for lattice that isn't an administrator, and lattice refuses an administrator's token. For a home that only wants to be watched, a read-only user works too, and Home Assistant itself then refuses every action. Deleting the user stops its token at once.
- **Chosen devices only.** The person ticks the devices a workspace may see. A device added to Home Assistant later isn't included until someone ticks it. This list is lattice's own and doesn't depend on what Home Assistant exposes to voice assistants.
- **Two tiers of action,** so that the risk is in the action's name, as RFC-0011 has it, and the enforcer needs no knowledge of homes:

| Capability | Devices | Asks a person |
|---|---|---|
| `home.list_devices`, `home.read_device` | The chosen ones | No |
| `home.control` | Lights, switches, fans, blinds, climate, media | No |
| `home.control_guarded` | Unlocking a lock, disarming an alarm, opening or closing a garage door or gate, opening a valve, sounding a siren; scripts and scenes, which can do anything; any device the person marks | Yes, but for an automation the person has allowed (below) |

- **`home.control` refuses a guarded device,** and a cover, lock or valve whose kind it can't tell counts as guarded. Locking a door and arming an alarm need no one.
- **The approval shows the device, its state now and the action,** and lapses after five minutes. The state is read again before acting: if the door is already closed, nothing is sent.
- **An automation can be allowed to act without asking,** one at a time: "close the garage at 23:00". The person who may approve the action gives the permission, on a page that shows the automation, the device and the action. It covers that version of the automation, that device and that action, and nothing else, so changing the automation ends it. It is the enforcer's `Coverage` ([RFC-0011](0011-the-v0-3-platform-capabilities-approvals-secrets-egress-and-adapters.md)), so each use is in the audit log, and it can be taken back at any time. Two cases still ask: an agent deciding for itself, and a run that has read outside content.
- **Being told of changes.** lattice opens one WebSocket and subscribes to the chosen devices, so Home Assistant needs no configuration, no address for lattice and no signing secret. After a lost connection it reads every state again and publishes what changed. Rules see `home:device.changed`, in a neutral domain of its own that this RFC adds to RFC-0016's list, so that another home system can publish the same events later. It carries the device, its kind and area, and its state before and after.
- **States, not text.** The connector passes on states from a known list and numbers. Free text, such as a song's title, is left out of events, and marks a run as having read outside content when an agent asks for it.
- **The token goes only to the address the person gave.** Plain HTTP is accepted for a private address, with a warning, since that is how most Home Assistants run.

**The first automation,** which ships as a ready example: "Tell me if the garage is open after ten, and close it if I say yes." A rule sees the door open after 22:00, notifies, and asks. Yes closes it, no leaves it, and no answer leaves it and says so in the morning.

### Memory as notes

Each workspace has one note, "What lattice remembers", which is an ordinary artifact: versioned, readable, editable by hand, with a way back ([#1424](https://github.com/alexnodeland/lattice/issues/1424) does the same for instructions).

- **The agent reads it at the start of each turn,** after the application's own instructions and the workspace's. It has a length limit, because on this machine every line costs reading time.
- **The agent adds to it with one tool, `remember`,** one short dated line that links the conversation it came from. It says in the chat what it saved, with a button that undoes it. It doesn't wait for a yes: people stop answering when they are asked about every line, and nothing is lost that can't be undone.
- **A turn that has read outside content can't add to it** without a person, so a web page or a device's name can't plant a memory.
- **When it is full,** the agent proposes a shorter version and a person accepts it.

### First run

A checklist on the first page, which can be skipped and picked up again ([#954](https://github.com/alexnodeland/lattice/issues/954)): the model is ready; say hello; connect Home Assistant; choose devices; turn on the garage example; open lattice on a phone; see last night's backup. Each step says when it is done from the system's own state, not from a tick.

## What was measured

On 2026-12-24, on an Apple M3 Max with Docker's virtual machine (arm64, 16 cores). **None of these is a mini PC's figure.** Memory should carry over. Speed doesn't.

- **Memory** from `docker stats`: at rest over three minutes, and during 120 messages from 16 clients. Of the 1.0 GB, LiteLLM is 675 MB, the application 229 MB and PostgreSQL 82 MB. The model was a stand-in that answers at once.
- **What works on those five services:** signing in, a chat turn, a proposal and its acceptance, a rule written in chat that runs on an event, and an agent run.
- **Home Assistant:** a limited account read 129 devices, controlled them by id and was pushed their changes. It was refused a restart, templates, logs and user management. A read-only account was refused every action.
- **The model:** Qwen3.5-4B (Q4_K_M) and, on fewer tasks, Gemma-4-E4B (Q4_0), on llama.cpp b13688 with the GPU off, a context of 16,384 tokens and other work on the machine. Qwen wrote 20 to 29 tokens a second and read 50 to 110. Its memory was read after two short chats, so the context was reserved but not full. lattice's several system messages were merged into one, which Qwen's chat template requires.
- **Not measured:** a mini PC, a first download, a month of use, a real phone, a full context, or any other model.

## Drawbacks

- **A second way to run lattice** has to be kept working. It is generated from the template and tested in CI, which bounds the cost.
- **A small local model is weaker** than a hosted one, and people will judge lattice by it. The first run says which model is in use and what it is good at, and a hosted one is one setting away.
- **LiteLLM is most of the footprint:** 675 MB of the 1.0 GB of memory and 2.9 GB of the 4.0 GB of images. It is what gives every application a key, a budget and masking, so the first version keeps it.
- **A person who approves without reading** isn't protected by being asked. Asking rarely, and showing the exact device and action, is the best defence.

## Alternatives

- **Home Assistant through its MCP server.** Less code, and it follows Home Assistant's own list of tools. The calls name things loosely, so an approval can't show what will move. A general client for other people's MCP servers is still wanted ([#921](https://github.com/alexnodeland/lattice/issues/921)).
- **Home Assistant calling lattice,** by an automation and a signed request ([#842](https://github.com/alexnodeland/lattice/issues/842)). Its templates can't compute a signature, so it takes a script and a secret in its configuration, and lattice needs an address it can reach. #842 stays, for systems that can sign.
- **An add-on for Home Assistant.** Easy to find, but it ties lattice to one of the ways to run Home Assistant, and to its supervisor. Worth doing after the image exists, since it would wrap it.
- **Asking people to build the application,** as today, with better scripts. It still takes a toolchain and a build on a small machine.
- **Ollama for the model.** Easier to start, with its own API and model store. llama.cpp's server is what it is built on, takes one file with a checksum, and is one container. Ollama stays reachable as an upstream.
- **SQLite and no gateway,** for a much smaller footprint. It would be a second storage and a second way to reach models, each with its own bugs, to save memory that a 16 GB machine has.

## Decisions

Decided by the owner on 2026-12-24:

| Question | Decision |
|---|---|
| What comes first? | The home: an easy setup with a local model, then the apps people already have. |
| Which machine? | A mini PC with no graphics card and 16 GB of memory. |
| Which app? | Home Assistant. |
| How does lattice remember? | As notes people can read and correct, before any graph. |
| Who may add a memory? | The agent saves it and says so, with undo. After reading outside content it asks first. |
| May an automation open a door without asking? | Only one that a person has allowed to, for that device and action. |
| Whose events are they? | The neutral domain `home`, added to RFC-0016's. |

## Unresolved questions

- Whether the gateway accepts keys prepared in advance for both the application and the portal, across an update.
- **Speed on a real mini PC.** Nobody has one to measure on yet. A virtual machine with 4 cores and 16 GB, set up from empty, shows that everything installs and fits. It doesn't show the speed, so the docs mark those figures as estimates until someone measures one.
- How the portal shows a slow model working, so that a wait doesn't look like a failure.
- Whether two agents in turn, such as a chat and an automation, each make the server read its instructions again, and what keeping both costs in memory.

## Tracking

- [x] The template's agents run through the enforcer (#1422), with the ask-before-leaving default (#903): [#1570](https://github.com/alexnodeland/lattice/pull/1570), [#1641](https://github.com/alexnodeland/lattice/pull/1641), and the two examples' in [#1651](https://github.com/alexnodeland/lattice/pull/1651).
- [x] A person who is alone may approve what their own agent sends after reading something untrusted (#1597): [#1615](https://github.com/alexnodeland/lattice/pull/1615).
- [ ] The published image and its `setup`, `provision`, `backup` and `restore`, with an ADR (#1037).
- [ ] The memory budget and a restore, tested in CI on the published Compose file (#1037).
- [x] A request small enough for a local model, and its instructions in one system message ([#1582](https://github.com/alexnodeland/lattice/pull/1582)).
- [ ] The local model's profile and its model group, with an ADR (#1124).
- [ ] The Home Assistant connection, and reading devices (#1596).
- [ ] `home.control` and `home.control_guarded`, with approvals (#941), and an automation allowed to act without asking.
- [ ] Home Assistant's changes as events, and the garage example (#968).
- [ ] The workspace's note and `remember` (#1424).
- [ ] The first-run checklist (#954).
- [ ] Notifications that reach a phone (#1425).
- [ ] Set up from empty in a virtual machine with 4 cores and 16 GB, with the figures in the docs, and the speeds marked as estimates (#1037).
