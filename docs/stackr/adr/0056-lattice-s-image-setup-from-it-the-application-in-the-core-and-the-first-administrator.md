# ADR-0056: lattice's image, `setup` from it, the application in the core, and the first administrator

**Status:** Proposed
**Date:** 2026-12-26
**Deciders:** Alex Nodeland

Builds the second slice of [lattice RFC-0019](../../rfcs/0019-installing-lattice-one-compose-file-every-part-optional-and-your-own-services.md) ([#1623](https://github.com/alexnodeland/lattice/issues/1623)), on [ADR-0055](0055-the-published-compose-file-and-setup.md): from an empty folder, with no clone, `docker run` of one image writes the folder, `docker compose up --detach --wait` starts everything, and a person signs in to the portal as the first administrator.

## Context

ADR-0055 left the application out of the core (an `app` profile with an image nobody published) and `setup` as a script that needed a clone. Three things stood between that and an install: an image with lattice in it, a way to run `setup` without a clone, and the work `make` and a person did by hand between `up` and a first sign-in: the application's database role, its gateway key, its portal key, and the first administrator.

## Decision

1. **One image, `lattice`,** built from `packages/stackr/deploy/lattice/Dockerfile`, published as `ghcr.io/alexnodeland/lattice` (the other images keep `stackr-<name>`; `deploy/image-archive --repository` is the one place that says so). It holds:
   - the application: the template rendered with `APP_CONTEXT`'s answers by `scripts/render-app`, so the image is what `copier copy` gives, and the template's own tests keep covering it;
   - the libraries of this checkout, built as wheels (`uv build`) and installed from those wheels, never editable, and every other dependency at the version `uv.lock` pins for the same Python (`deploy/lattice/verify.py` fails the build otherwise, reading the lock's markers, since the lock forks, for example, pydantic);
   - portalr's two UIs, built from this checkout in a Bun stage, and its brand;
   - `setup` and `provision`, in a second environment that holds only what they import (22 MB), so the application's environment has none of their dependencies;
   - stackr's files that `setup` writes from, by name (its scripts, `compose.yaml`, `deploy/`, `trackers/`, the template and a few more), and nothing a checkout may hold beside them: the build context's allowlist (`Dockerfile.dockerignore`) lets in no env file but the examples, no key, certificate, `.npmrc` or `credentials.json`, and tests plant each in the checkout and read the allowlist as Docker does, and the image check looks again.
   It runs as uid 10001. In Compose the application has a read-only root, a 64 MB tmpfs for `/tmp`, all capabilities dropped, `no-new-privileges`, a limit of 256 processes and 768 MB of memory (`check-published` reads each from Docker, and measures the memory); `setup` and `provision` have the same without the tmpfs. `/setup`, the mounted folder, is the only place `setup` writes.
2. **`setup` runs from it** on the mounted folder alone: `docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/setup" lattice:local setup`, with `add`, `remove`, `check` and `list`. The written `compose.yaml` has a `setup` service in its own profile (no network, a read-only root, all capabilities dropped, `user: ${SETUP_USER}` which `setup` wrote as the one who ran it), so `docker compose run --rm setup add monitoring` works. It never gets Docker's socket, and the files belong to whoever ran it. `LATTICE_IMAGE` is written into `.env` every time `setup` runs: the image's own name when it knows it (a local build bakes it in), and empty when it doesn't, so that a release's default, `ghcr.io/alexnodeland/lattice:<stackr version>`, is what an upgrade starts and not a local build the folder began with. `setup` refuses to write over a `compose.yaml` or a `.env` it did not write, and says to run in an empty folder; one run as a user that doesn't own the folder ends in one line that names the `--user` to use. A release publishes the image as `latest` as well as its version (a prerelease does not), so `docker run … ghcr.io/alexnodeland/lattice setup` with no tag pulls.
3. **The application is in the core,** on by default, with a one-shot `provision` service it waits for (`service_completed_successfully`, so `up --wait` accepts the exit):
   - `setup` makes every key: the application's role password, its gateway key and the portal's key, as well as the stack's. The application reads its own `app.env` (0600, `setup` writes it; its own lines are kept) and the `STACK_*` addresses `.env` gives it. Between them it holds its database URLs (the role it works as, and the owner's: it migrates its tables at start and works across tenants as their owner), its gateway and portal keys, GoTrue's service-role key and Langfuse's project keys, and not the gateway's master key, the PostgreSQL superuser's URL or the other services' passwords. The owner is **not a superuser**: `lattice_owner` can't create roles or databases, bypass row-level security or replicate, owns the tables in a database of its own (`lattice`, closed to every role not granted it) and nothing in the others, and can read none of GoTrue's or the gateway's tables (`check-published` tries each as the owner and as `lattice_app`). `tests/test_stackr_provision.py` lists the secrets each service of the written file gets by name, so this sentence can't drift from the file.
   - `provision`, which alone is given the PostgreSQL superuser's URL, creates the owner and its database (`lattice-admin db-owner`) and then the role the application works as (`lattice-admin db-roles`, inside that database), and registers the **prepared** keys with the gateway (`create_tenant(key=...)`, `provision(key=...)`): it asks the gateway whether it knows a key, and takes it for there only if it is active, under the expected alias and in the expected team (the gateway answers 200 for a key it deleted); otherwise it makes it again at the prepared value. Run again, it changes nothing. It never prints a key, and asks the gateway about a key by the key's SHA-256, which the gateway stores keys by and accepts, so no key is in an address and so in no access log (the monitoring part collects them). The master key stays with the gateway and `provision`.
   - The application's gateway team has **no spending limit** by default. `LATTICE_BUDGET` in `.env` (US dollars for 30 days; empty is none) is what `provision` applies, again only when it changed, since setting a budget starts its period again. A team over its budget makes a run fail with the gateway's message ("Budget has been exceeded! Team=tenant-home …"), so a person's own install doesn't stop answering for a limit they never chose. `create-tenant`, for `make` users, keeps its default of 10 dollars.
   - The code is shared, not copied: the values the application reads from the stack are `_wiring.py` (which `wire-app` uses on a clone), and tenants and the portal's key are in `_gateway.py` (which `create-tenant` and `create-portal-key` use).
4. **The first administrator is made by `docker compose run --rm admin first-run EMAIL`,** where `admin` is another service in its own profile with the application's image and settings. The password is asked for twice with no echo, so it is on no command line and in no log. For a script, `--password-stdin` reads one line. `first-run` makes the account, the tenant and the workspace, and makes the person the deployment's operator; run again, it leaves them as they are. The tenant is one setting, `LATTICE_TENANT` (`home`), which `provision` makes the gateway's team of (`tenant-home`) and `first-run` makes the tenant of.
   - Something that isn't an email address is refused (`admin` is no one's id), and so is an id no one has; a command given an id checks that it exists.
   - **The way back from a mistake** is `docker compose run --rm admin replace-operator EMAIL`: it makes that account the operator and takes the role from the others, each an entry in the audit log (the old operator grants, the new revokes). Only someone who can run `admin`, on the server with the database's address, can.
   - **A second person** is `docker compose run --rm admin add-person EMAIL [--role editor] [--password-stdin]`: it makes their account if there is none, adds them to the tenant and gives them the role in its workspace. The portal's invitation (`POST /portalr/v1/invites`) does not work in this install, for two reasons that belong to portalr and the gateway: it calls the sign-in service at `/auth/v1/invite`, a prefix Supabase's gateway serves and GoTrue alone does not (so `PORTAL_AUTH_URL` has nowhere to point), and GoTrue sends an invitation by email, which needs SMTP (`AUTH_SMTP_*`).
5. **`docs/stackr/guides/install.md`** gives the exact lines to give the gateway a hosted provider's key or a model server on the same machine (`STACKR_GATEWAY_MODELS=upstream` with LM Studio's or Ollama's address, through `host.docker.internal`), and `setup` prints the portal's address and the first administrator's command. A test reads the guide's settings against the written `.env` and file.
6. **`scripts/check-published` starts all of it,** from an empty folder, with the image, as a user that isn't root with umask 077: up, `provision` finished, the roles' rights, the application's limits, the first administrator made and signed in through GoTrue, the portal's page, a chat message answered by a scripted model, `provision` again, `down`, `up`, and the chat still there; then the parts as before (with monitoring on, none of the keys is in a trace in Tempo, which the gateway's lookups of keys fill; with analytics on, the application has every setting the portal reads) and the files' owners and modes. CI runs it as the `install` job in the merge queue, on a standard runner.

## Options considered

### A one-time code on the first page ([RFC-0017](../../rfcs/0017-lattice-at-home.md) "First run")

The best experience, and not built: it needs the onboarding page ([#954](https://github.com/alexnodeland/lattice/issues/954)), which is out of this slice. Until then, `first-run` does what the RFC asks without the page: the person makes themselves, once, with a password only they typed.

### A password in `setup`'s output, or in `.env`

Rejected: a password in a log, on a screen others see, or in a file beside the other keys.

### The first user to sign up is the administrator

Rejected: a race anyone on the network can win.

### Pull the application from `stackr-lattice`, or keep the `app` profile

Rejected: the name is lattice's own, and a core that needs a profile is not one.

### Run `provision` from the application's start

Rejected: it would give the application the gateway's master key for its whole life, and the roles and keys would be made by a service that serves requests. As a one-shot, only the one-shot (and the gateway) has the master key. The owner's URL is not what this separates: the application has it already, to migrate and to work across tenants, and `admin` has it with the same files, as `lattice-admin db-roles` and `first-run` need it.

## Trade-off analysis

The prepared keys cost a gateway call to ask whether a key exists; in return `setup` can write every file before anything runs, nothing reads a key from another container's output, and the keys are the same on every `up`.

## Consequences

- **Size** (linux/arm64): a person downloads about 114 MB (the compressed layers; the base image is 46 MB of that) and it takes 444 MB unpacked on disk. (Docker's own figure, 558 MB, counts both: the layers it keeps compressed and the layers it unpacked.) The Python environment is the largest part, 250 MB, with the base image next at 205 MB; then the `setup` environment (23 MB), the portal UIs (10 MB) and stackr's files (2 MB). In the environment the largest packages are `openai` (33 MB), `pydantic_ai` (32 MB), `sqlalchemy` (30 MB), `uvloop` (16 MB), `cryptography` (15 MB) and `asyncpg` (14 MB).
- **Both task-board adapters are not in the image:** the template takes one `tracker` answer, so the image has none (`tracker: none`), until [#1625](https://github.com/alexnodeland/lattice/issues/1625) replaces the question by connections.
- **Native files and the diagrams worker are off,** with the crafting apps ([#1624](https://github.com/alexnodeland/lattice/issues/1624)).
- **The application's role is `lattice_app`,** and the rendered package is `lattice`: [RFC-0017](../../rfcs/0017-lattice-at-home.md)'s "one name for good" has to decide the product's name, and that renames both.
- **The portal UIs are built twice:** the image's Bun stage and the template's `build-portal-ui.sh` do the same work. One should call the other.
- The `app` profile of ADR-0055 is gone. A folder written by it holds a `compose.yaml` that begins as `setup`'s does and a `.env` with the stack's keys, so `setup` takes both as its own, writes the file again and makes what the `.env` lacks.
- **The application's telemetry is off unless monitoring is on** (`STACKR_APP_OTEL_DISABLED`, which `setup` writes with the parts): with no collector to receive it, the SDK retries as the application stops, and each stop took ten seconds and ended in a kill.
- **`setup` keeps the values in `.env` and `app.env` and not the comments** a person adds: both files say so in their headers.
- **A folder keeps its Compose project's name, `lattice`**: two installs on one machine, or a new folder beside volumes of an old one, need `COMPOSE_PROJECT_NAME` and their own ports in `.env` ([the guide](../guides/install.md)).

## Action items

1. [ ] Decide the product's name against the role's and the package's.
2. [ ] The onboarding page and its one-time code ([#954](https://github.com/alexnodeland/lattice/issues/954)), which would replace `first-run` for a person at home.
3. [ ] Build the portal UIs once.
