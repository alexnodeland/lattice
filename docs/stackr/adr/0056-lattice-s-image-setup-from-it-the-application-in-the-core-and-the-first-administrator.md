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
   - stackr's files that `setup` writes from, and nothing of `.env`: the build context's allowlist (`Dockerfile.dockerignore`) excludes every `.env*` but the two examples, and a test and the image check both look.
   It runs as uid 10001, with a read-only root file system in Compose, and `/setup`, the mounted folder, is the only place it writes.
2. **`setup` runs from it** on the mounted folder alone: `docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/setup" lattice:local setup`, with `add`, `remove`, `check` and `list`. The written `compose.yaml` has a `setup` service in its own profile (no network, a read-only root, all capabilities dropped, `user: ${SETUP_USER}` which `setup` wrote as the one who ran it), so `docker compose run --rm setup add monitoring` works. It never gets Docker's socket, and the files belong to whoever ran it. `LATTICE_IMAGE` is written into `.env` when the image knows its own name (a local build bakes it in; a release's default is `ghcr.io/alexnodeland/lattice:<stackr version>`).
3. **The application is in the core,** on by default, with a one-shot `provision` service it waits for (`service_completed_successfully`, so `up --wait` accepts the exit):
   - `setup` makes every key: the application's role password, its gateway key and the portal's key, as well as the stack's. The application reads its own `app.env` (0600, `setup` writes it; its own lines are kept), and the file holds neither the gateway's master key nor the stack's passwords.
   - `provision` creates the database role (`lattice-admin db-roles`, as the owner of the database, which only `provision` and `admin` hold) and registers the **prepared** keys with the gateway (`create_tenant(key=...)`, `provision(key=...)`): it asks the gateway whether it knows a key and creates it at the prepared value if not, or replaces the one under the same alias. Run again, it changes nothing. It never prints a key. The master key stays with the gateway and `provision`.
   - The code is shared, not copied: the values the application reads from the stack are `_wiring.py` (which `wire-app` uses on a clone), and tenants and the portal's key are in `_gateway.py` (which `create-tenant` and `create-portal-key` use).
4. **The first administrator is made by `docker compose run --rm admin first-run EMAIL`,** where `admin` is another service in its own profile with the application's image and settings. The password is asked for twice with no echo, so it is on no command line and in no log. For a script, `--password-stdin` reads one line. `first-run` already made the account, the tenant and the workspace, and made the person the deployment's operator; run again, it leaves them as they are.
5. **`scripts/check-published` starts all of it,** from an empty folder, with the image, as a user that isn't root with umask 077: up, `provision` finished, the first administrator made and signed in through GoTrue, the portal's page, a chat message answered by a scripted model, `provision` again, `down`, `up`, and the chat still there; then the parts as before and the files' owners and modes. CI runs it as the `install` job in the merge queue, on a standard runner.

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

Rejected: it would give the application the master key and the database owner's URL for its whole life. As a one-shot, only the one-shot has the master key. (`admin` does hold the owner's URL, as `lattice-admin db-roles` and `first-run` need it, and it runs only when a person asks.)

## Trade-off analysis

The prepared keys cost a gateway call to ask whether a key exists; in return `setup` can write every file before anything runs, nothing reads a key from another container's output, and the keys are the same on every `up`.

## Consequences

- **Size** (arm64, uncompressed, 558 MB): the Python environment is 239 MB (the biggest: `openai` 33 MB, `pydantic_ai` 32 MB, `sqlalchemy` 30 MB, `uvloop` 16 MB, `cryptography` 15 MB, `asyncpg` 14 MB), the `setup` environment 22 MB, the interpreter and system 33 MB beside the base's own, the UIs 9 MB, the rest 2 MB. The Debian base and the interpreter are the largest part, then the environment. A registry's compressed size and amd64's were not measured (see below).
- **Both task-board adapters are not in the image:** the template takes one `tracker` answer, so the image has none (`tracker: none`), until [#1625](https://github.com/alexnodeland/lattice/issues/1625) replaces the question by connections.
- **Native files and the diagrams worker are off,** with the crafting apps ([#1624](https://github.com/alexnodeland/lattice/issues/1624)).
- **The application's role is `lattice_app`,** and the rendered package is `lattice`: [RFC-0017](../../rfcs/0017-lattice-at-home.md)'s "one name for good" has to decide the product's name, and that renames both.
- **The portal UIs are built twice:** the image's Bun stage and the template's `build-portal-ui.sh` do the same work. One should call the other.
- The `app` profile of ADR-0055 is gone; a folder written by it is read by `setup` again and gets the new files.

## Not done, not verified

- amd64 was not built here (this machine is arm64); CI's `release-images` builds both. The `install` job tries amd64.
- The image's compressed size, and `image-archive` for `lattice`, were not run here: its builder has no processor limit.
- Hashes from the lock are not enforced at install, the versions are (`verify.py`).
- Your own PostgreSQL, `domain`, memory figures in `setup`, MinIO's retirement and the crafting apps' images are out of scope.

## Action items

1. [ ] Decide the product's name against the role's and the package's.
2. [ ] The onboarding page and its one-time code ([#954](https://github.com/alexnodeland/lattice/issues/954)), which would replace `first-run` for a person at home.
3. [ ] Build the portal UIs once.
