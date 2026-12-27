# RFC-0019: Installing lattice: one Compose file, every part optional, and your own services

**Status:** Accepted
**Author:** Alex Nodeland
**Created:** 2026-12-24
**Discussion:** the pull request that adds this file

## Summary

Everything stackr runs beside lattice can be had without cloning anything: the monitoring, the model traces, the task boards, the crafting apps. It is one Compose file, written by lattice's own image. It starts small, and one command adds a part. A page in admin shows every service and how it is doing, and connects one you already have in place of lattice's. The same image and the same settings run on one server first, then by the AWS recipe, then on Kubernetes. Tracked by [#1037](https://github.com/alexnodeland/lattice/issues/1037).

## Motivation

[RFC-0017](0017-lattice-at-home.md) gives a home an image and a Compose file, and leaves out most of what stackr has: no task tracker, no crafting workers, and monitoring behind a profile that it only mentions. A company wants those first. Today it gets them by cloning the repository, installing seven tools and generating an application ([getting started](../stackr/getting-started.md)).

What a clone gives, and an install without one doesn't have yet:

- **Configuration files.** The stack mounts more than a dozen from the repository: the Collector's, Prometheus's, ClickHouse's, the gateway's model groups, the scripts that create databases.
- **Images built on the spot.** The application, each crafting app's worker and editor, and Grafana with its plugin.
- **`make`,** which starts parts, creates networks and runs the one-off jobs.
- **Choices fixed when the application is generated.** The task tracker is one of none, Plane or Vikunja, for good.

Connecting a service you already run is possible for most of them, by editing `.env` and restarting. Nothing says which can be, or whether it worked.

### What stackr has already, and what is new

This is packaging. stackr runs all of these services today, and the published install is made from its files, not written again:

| Reused as it is | New |
|---|---|
| Every service, its image, limits and networks (`compose.yaml`, `trackers/`, the template's workers) | One file made from them, that needs no clone |
| Compose profiles, one for each part | `add`, `remove` and `check`, in place of `make up PROFILES=…` |
| `scripts/setup-env`, which makes the secrets and keeps them across updates | Run from the image |
| `deploy/host`: Caddy, the host's defences, backups and the restore drill | The `domain` part, on the same files |
| The AWS recipe and its published images | The application's published image in it |
| The jobs that publish and attest stackr's images | The crafting apps' images, through the same jobs |
| Settings for using your own service, for most of them | The Services page, and trying an address before it is saved |

## Non-goals

- **Starting containers from the web page.** That needs control of Docker, which is control of the machine. The page shows the command instead.
- **Making every service replaceable.** Three kinds are, in three ways (below).
- **Changing the services themselves.** They run as their projects publish them.
- **Several copies of the application at once,** for no downtime. That is [#1128](https://github.com/alexnodeland/lattice/issues/1128).
- **A company's own sign-in.** It has a place in the table below and its own work later.

## Design

### Three kinds of service

What a service is for decides how it is replaced:

| Kind | Services | Your own instead |
|---|---|---|
| **lattice can't run without it** | PostgreSQL, sign-in (GoTrue), the model gateway (LiteLLM) and its Valkey | At setup, in `.env`. Never from the page: a mistake there would lock out the person fixing it |
| **It watches or measures lattice** | Traces, logs, metrics and dashboards; model traces (Langfuse); product analytics (Umami and ClickHouse) | From the page, by an operator, for the whole deployment |
| **People use it** | Task boards (Plane, Vikunja), crafting apps, Home Assistant and other connections | From the page, by an admin, for one workspace |

### One Compose file, every part in it

`setup`, in the image, writes `compose.yaml` with every service, each pinned by digest and off unless it is named. It is RFC-0017's file with more in it.

```bash
mkdir lattice && cd lattice
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/setup" ghcr.io/alexnodeland/lattice:0.13 setup
docker compose up --detach --wait
```

Later, to add a part:

```bash
docker compose run --rm setup add monitoring office
docker compose up --detach --wait
```

| Part | What it adds |
|---|---|
| *(always)* | PostgreSQL, GoTrue, Valkey, LiteLLM, lattice |
| `model` | A language model on this machine (RFC-0017) |
| `monitoring` | Traces, logs, metrics, profiles and dashboards |
| `model-traces` | Langfuse, with ClickHouse and its file storage |
| `analytics` | Umami and ClickHouse: how people use the portal |
| `vikunja`, `plane` | A task board |
| `office` | WordCraft, GridCraft, DeckCraft, PdfCraft |
| `design` | PhotoCraft, VectorCraft, DesignCraft, FigCraft |
| `media` | FilmCraft, EffectCraft, SoundCraft |
| `cad` | CADCraft, FreeCAD, and SolidCraft once it is supported ([#1605](https://github.com/alexnodeland/lattice/issues/1605)) |
| `blender`, `diagrams` | Each on its own |
| `domain` | Caddy, with a certificate for your domain ([stackr ADR-0026](../stackr/adr/0026-the-single-host.md)) |

- **A part is a Compose profile.** `add` writes its name to `COMPOSE_PROFILES` in `.env`, makes the secrets it needs, and tells the application it is there. A single app's name works too: `add freecad`.
- **`setup` never touches Docker.** It is a container with this folder mounted and nothing else, so it can only change these files. The person starts and stops things, with Docker's own commands.
- **It says what a part costs before adding it:** memory, disk, and whether the machine has them free. The figures come from CI's own measurements of the published file, not from this page.
- **`remove` takes a part out** and prints the line that stops its containers. Its data stays until the person deletes it.
- **Configuration is files beside `compose.yaml`,** in `config/`, readable by any container and holding no secrets. Compose can hold a file's text inside `compose.yaml`, but refuses to give it to a read-only container, and most of these are read-only ([What was tried](#what-was-tried)).
- **Updating is RFC-0017's:** the same command with the new version rewrites `compose.yaml` and `config/`, keeps `.env`, and never touches `compose.override.yaml`.
- **Developers keep the template,** and `make dev` keeps running everything. The published file is made from the same service definitions, and a test fails when the two differ in an image, a limit or a network.

### What lattice publishes, and what it doesn't

- **Other projects' services are pulled from them,** at the digests stackr already pins and tests. Grafana is the exception, as now: it needs a plugin, so it is stackr's published image.
- **lattice's own image** has both task boards' adapters and the crafting apps' side of the application. None of it runs until a part is added or a service connected.
- **The crafting apps' workers and editors are published too,** one image for each app. They aren't other projects' images: each is lattice's worker with the app's official release in it, and today every machine builds its own. Publishing them means lattice hands out copies of each app, under its licence. Most are MIT or Apache 2.0. FreeCAD is LGPL and Blender GPL, which ask that the source be offered. Each image carries its app's licences, as the ones built locally do, and that offer, which only Blender's has today.

### Your own services, at setup

`setup --own postgres` leaves lattice's PostgreSQL out of what starts and leaves its settings to fill in. `docker compose run --rm setup check` tries each one and says what is wrong in words.

| Service | What yours needs |
|---|---|
| PostgreSQL | Version 16 or later, and a login that may create roles and databases, used once |
| Model gateway | An address that speaks OpenAI's API behind lattice's LiteLLM ([stackr ADR-0047](../stackr/adr/0047-an-upstream-gateway-for-the-model-groups.md)), or a LiteLLM of your own in its place |
| Valkey | An address. Only the gateway and Langfuse use it |
| Sign-in | Your own Supabase. A company's identity provider comes later |
| HTTPS | Your own proxy, in place of `domain` |

### The services page

Admin gets **Services**: one row for each service lattice can use, whether or not it is on.

| Shown | Example |
|---|---|
| What it is for | "Traces, logs and dashboards" |
| How it is doing | On; Off; Not answering since 14:02, with the reason |
| Whose it is | lattice's; yours, with its address; set by this deployment's settings |
| What you can do | Connect yours; go back to lattice's; the command that adds it |

- **Only an operator changes a deployment's service,** and confirms it on admin's confirm page as an `admin_high` action ([ADR-0038](../adr/0038-approval-asked-by-tiers-a-union-resolved-setting-names-and-admin-high-confirmed-by-its-caller.md)). Where telemetry goes is where people's activity goes, so this is as sensitive as handing out access. Each change is in the audit log.
- **It is tried before it is saved.** Saving an address that doesn't answer, or a key it refuses, isn't offered.
- **Keys go to the credentials vault** ([#942](https://github.com/alexnodeland/lattice/issues/942)), and are never shown again.
- **`.env` wins.** A service set there is shown as set by the deployment and can't be changed from the page. A company that keeps its settings in Git has one place to look.
- **It takes effect when the application restarts,** which the page offers. The application finishes what it is doing and exits, and Docker starts it again, as it does after a crash. That needs no control of Docker, and it works the same on AWS and Kubernetes.
- **It moves the application's own telemetry.** The gateway and the other services send theirs where `.env` says, and the page shows the line to change.

What connecting each one takes:

| Service | Yours needs |
|---|---|
| Traces, logs and metrics | An OpenTelemetry address and its header. Grafana, Tempo, Loki and Prometheus addresses are optional, for the pages of admin that read them |
| Langfuse | Its address and a project's two keys |
| Umami | Not offered yet. Its intake accepts anything from anyone who can reach it, so lattice keeps it on a private network ([stackr ADR-0050](../stackr/adr/0050-umami-a-profile-for-operators-journeys-on-the-postgres-adapter.md)) |

This is the first use of [#944](https://github.com/alexnodeland/lattice/issues/944)'s registry: each adapter says what it needs and how to test it, and the page is drawn from that.

### Apps people use, connected by workspace

These are connections, as [RFC-0016](0016-connectors-connections-actions-and-neutral-event-types.md) has them, on admin's Connectors page ([#927](https://github.com/alexnodeland/lattice/issues/927)). A part that has been added appears there ready to use, beside "connect your own".

- **Task boards** stop being a choice made when the application is generated. Each connection names its board, so one workspace can use the Plane that came with lattice and another a Vikunja across town. The template's `tracker` question goes, with an upgrade note.
- **Crafting apps** run as workers beside lattice. A person's own open FreeCAD or Blender is a connected app ([artifactr ADR-0085](../artifactr/adr/0085-connected-apps-an-operators-own-freecad-or-blender-through-a-vetted-mcp-server.md)), which today needs lattice running on the same computer or tailnet, outside a container.

### From one server to a cloud

One image, one set of settings, three ways to run it. Each is released when it works, in this order:

1. **One server.** The Compose file with `domain`, and backups to storage elsewhere ([stackr ADR-0027](../stackr/adr/0027-the-single-hosts-backups.md)). A rented machine or one in the office.
2. **AWS.** The recipe that exists ([stackr RFC-0004](../stackr/rfcs/0004-hosting-recipes.md)), with the published image in place of one the operator builds. Its first machine stops checking out this repository for its files. It has no crafting workers or task boards, so they come after, or are connected. It has only ever been applied to a simulated AWS, and the docs say so: there is no real account to run it in for now.
3. **Kubernetes.** A Helm chart for lattice itself: the application, GoTrue, LiteLLM, Valkey, the one-off jobs and the workers. PostgreSQL is an address, from the cloud's or an operator in the cluster, and so is everything that watches lattice. Bundling charts for all of it would be the re-packaging this proposal avoids. One copy of the application runs at a time. CI installs it on a cluster of its own for each change.

The workers' isolation has to survive each move. In Compose they are on a network with no way out. On Kubernetes that is a network policy, which some clusters accept and ignore, so the chart checks that a worker can't reach the internet and doesn't start it if it can.

## What was tried

On 2026-12-24, with Docker Compose 5.8.1 on macOS:

| Question | Result |
|---|---|
| Can one file hold parts that are off, and switch one on by a line in its settings file? | Yes |
| Can a command in a container write that line, with only the folder mounted? | Yes, as the person's own user |
| Can a service that is on wait for one that may be off? | Yes, with `required: false` |
| Can configuration be written inside `compose.yaml`? | Not for a read-only container: Compose refuses |
| Can it be a file beside it? | Yes, for a read-only container with no privileges |

**Not tried:** any of it on Linux, where a file's owner and mode reach the container as they are; what is left running after a part is taken out; and the published file itself, which doesn't exist yet. **Not measured:** the memory of any part. RFC-0017 has the five core services at 1.0 GB at rest, and monitoring at 1.4 GB more.

## Changes to RFC-0017

This amends RFC-0017:

- The image has both task boards and the crafting apps' side, where it said "no task tracker, no crafting workers".
- `setup` writes a `config/` folder too, and has `add`, `remove` and `check`.
- One machine stays the home's limit. Kubernetes is this proposal's.

## Drawbacks

- **A long Compose file,** of more than seventy services, most of them off. Few people should need to read it, and `compose.override.yaml` is where they change it.
- **More to publish at each release:** about twenty images for the crafting apps and diagrams, for two kinds of processor, and Blender's for one. GitHub doesn't charge a public repository for building or keeping them.
- **lattice becomes a distributor** of the crafting apps, with the duties above.
- **Three ways to run it** are three things to keep working. Each has to earn its place by passing CI from the published files.
- **Two places to set a service,** `.env` and the page. The rule that `.env` wins, and saying so on the page, is what keeps that clear.

## Alternatives

- **Everything in one image.** One thing to run. It would mean re-packaging about thirty other projects, updating all of them together, and running what nobody asked for.
- **Give the page control of Docker,** so that it can start parts itself. Whoever reached the page would control the machine.
- **A Compose file for each part,** joined with `include`. Smaller files, but a part and what it depends on could be of different versions, and adding one means fetching a file.
- **Build the workers on each machine,** as today. lattice would hand out no copies, but a first start would take a build for each app, and a clone or its equivalent.
- **Kubernetes first.** Most people who will try lattice have one machine.
- **App stores for home servers,** such as Umbrel's or CasaOS's. Good places to be found, and each is a wrapper around this Compose file, so they come after it.

## Decisions

Decided by the owner on 2026-12-24:

| Question | Decision |
|---|---|
| One image with everything, or Compose? | Compose. The other projects aren't re-packaged, and nobody has to run them all. |
| What starts first? | Little. Parts are added later. |
| What does the settings page do? | Shows every service and connects your own. It doesn't start or stop containers. |
| Which clouds? | One server, AWS and Kubernetes, each when it works. |
| Does lattice publish the crafting apps' images? | Yes, all of them, with their licences and offers of source. |
| Does the AWS recipe run in a real account? | Not for now. The docs say that it has run only against a simulation. |

## Unresolved questions

- **What replaces MinIO** ([#1626](https://github.com/alexnodeland/lattice/issues/1626)), which Langfuse needs for its files. Its [repository was archived](https://github.com/minio/minio) in April 2026. stackr pins Chainguard's build of it.
- **How a part's containers are best stopped,** and whether Compose can be made to do it without naming them.
- **Reaching a person's own FreeCAD from a container,** which connected apps don't do today.
- **Whether two parts that share a service,** as `model-traces` and `analytics` share ClickHouse, need anything more than both naming it.

## Tracking

- [ ] The published Compose file with every part, made from stackr's own service definitions, and `setup`'s `add`, `remove` and `check`, with an ADR ([#1623](https://github.com/alexnodeland/lattice/issues/1623)). The core and five parts landed in [#1640](https://github.com/alexnodeland/lattice/pull/1640) ([stackr ADR-0055](../stackr/adr/0055-the-published-compose-file-and-setup.md)); the application's image, `setup` from it, the application in the core with `provision` and its prepared keys, and the first administrator (`first-run`) landed with [#1936](https://github.com/alexnodeland/lattice/pull/1936) ([stackr ADR-0056](../stackr/adr/0056-lattice-s-image-setup-from-it-the-application-in-the-core-and-the-first-administrator.md), Accepted), tried from an empty folder by CI's `install` job; the crafting apps remain, and so does this item's issue.
- [ ] The same, tried on Linux: files' owners and modes, a part added, taken out and added back with its data (#1623).
- [ ] Each part's memory and disk, measured in CI and written into the docs and `setup` (#1623).
- [ ] The crafting apps' workers and editors as published images, with their licences and source offers, with an ADR ([#1624](https://github.com/alexnodeland/lattice/issues/1624)).
- [ ] Your own PostgreSQL, gateway, Valkey and Supabase at setup, each tried in CI (#1623).
- [ ] The adapter registry's first services, and the Services page ([#944](https://github.com/alexnodeland/lattice/issues/944)), with their keys in the vault ([#942](https://github.com/alexnodeland/lattice/issues/942)).
- [ ] A restart that the page offers and that loses no run, with an ADR (#944).
- [ ] Task boards by connection, and the template's `tracker` question retired, with an ADR ([#1625](https://github.com/alexnodeland/lattice/issues/1625)).
- [ ] What replaces MinIO, with an ADR ([#1626](https://github.com/alexnodeland/lattice/issues/1626)).
- [ ] The AWS recipe on the published image ([#1627](https://github.com/alexnodeland/lattice/issues/1627)).
- [ ] The Helm chart, installed in CI, with the workers' isolation checked ([#1628](https://github.com/alexnodeland/lattice/issues/1628)).
