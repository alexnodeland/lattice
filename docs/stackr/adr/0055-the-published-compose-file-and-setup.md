# ADR-0055: The published Compose file, made from stackr's own, and `setup`

**Status:** Accepted
**Date:** 2026-12-24
**Deciders:** Alex Nodeland

Builds the first slice of [lattice RFC-0019](../../rfcs/0019-installing-lattice-one-compose-file-every-part-optional-and-your-own-services.md) ([#1623](https://github.com/alexnodeland/lattice/issues/1623)): one `compose.yaml`, a `config/` folder and a `.env`, from which plain `docker compose up --detach --wait` starts lattice's own services with no clone and no `make`, and `setup`'s `add`, `remove`, `check` and `list`. It leaves out what the RFC's other items cover: the application's image and its publishing, `provision`, the crafting apps' workers ([#1624](https://github.com/alexnodeland/lattice/issues/1624)), the local model, your own services at setup, backups and updates.

## Context

stackr already runs every one of these services: `compose.yaml` and its profiles, Plane's and Vikunja's recipes in `trackers/`, the application's service in the template, and `scripts/setup-env`, which makes the secrets. The RFC asks for a published install made *from* those files, with a test that fails when the two differ, and the owner asked that stackr not be reinvented. `make` does four things the file has to do by itself: it creates networks, runs the one-off jobs, computes two settings from the profiles (which traces go to Langfuse, whether the gateway sends telemetry), and supplies the database's host and password.

## Decision

- **It lives in stackr's scripts,** `packages/stackr/scripts/`: `_published.py` (the generator), `_setup.py` and `setup` (the command), `_setup_env.py` (what `setup-env` does, moved out of it so both call one function), and `check-published` (the real check). Nothing is a package: stackr ships no wheel. The image that RFC-0019 has run `setup` copies `packages/stackr/` and the libraries' dashboards (`packages/*/deploy/grafana/dashboards`, which `config/` holds), and that is the next slice.
- **The generator reads stackr's files and changes only what is in four tables,** each entry with its reason, at the top of `_published.py`:
  - `PROFILE_PARTS`: each of stackr's profiles and the part it becomes. PostgreSQL, `db-init`, GoTrue, Valkey and LiteLLM have no profile and always run; `observability` is `monitoring`, `langfuse` is `model-traces`, ClickHouse belongs to both `model-traces` and `analytics`, and `telemetrygen` and `probe` are left out.
  - `NETWORKS`: `stackr` is the file's default network, local Supabase's is left out, Umami's ingest is declared `internal` (as `make up` creates it), and each tracker's own `default` becomes a network named for it. Plane's proxy finds its servers by the aliases `web`, `api` and `admin`, which no other service may share.
  - `REWRITES`: the database's host and admin password, and the command that makes secrets.
  - `DIFFERENCES`: every other difference in a service's image, limits, user, capabilities, networks or health check. There are two, both images: Grafana's, which stackr builds on each machine and the release publishes (`ghcr.io/alexnodeland/stackr-grafana`, at stackr's version, not yet pinned by digest), and the application's, which a setting names.
- **One more table, `ONE_SHOT_WAITERS`,** adds a `depends_on` to two services so that `up --wait` accepts the one-off jobs `make up` runs with `docker compose run`.
- **Every bind mount becomes a file or folder under `config/`,** copied from where stackr has it; a mount with a variable in its path (the gateway's model groups) keeps the variable and takes the folder. Compose refuses inline `content:` for a read-only container. `config/` is 0755 and 0644 whatever the writer's umask, an executable stays one, and every file is written beside its place and renamed into it.
- **`setup`** writes the folder (`write`, the default), `add` and `remove` a part by its name or an app's, `check` and `list`. It never talks to Docker. `.env` is made through `setup-env`'s code, with every secret, and kept across runs; it is 0600 and the writer's own, written all or nothing, which `setup-env` now is too. A part is a Compose profile, and `COMPOSE_PROFILES`, `STACKR_TRACES_EXPORTERS` and `STACKR_GATEWAY_TELEMETRY` are written in `.env` as `make up` computes them, with `STACKR_DATABASE=postgres`, which is what `scripts/wire-app` reads to know the adapter. `remove` keeps the data and prints `docker compose stop` with the services no part still on keeps running. An unknown part names the nearest and lists them all; a part that isn't built yet, and every crafting app, says why and changes nothing.
- **A drift test** (`tests/test_stackr_published.py`) reads stackr's own files itself and fails when a service of the published file differs in an image, `mem_limit`, `memswap_limit`, `cpus`, `pids_limit`, user, `read_only`, capabilities, `security_opt`, `init`, `tmpfs`, networks or health check from its own, except as `DIFFERENCES` lists, or when a listed difference no longer differs.
- **The application has its service, behind the `app` profile,** drawn from the template's own `app` service with fixed answers (`APP_CONTEXT`), its image named by `LATTICE_IMAGE`, and its settings in an `app.env` of its own, so it never reads the stack's secrets. It can't be added yet.

## What was tried

On 2026-12-24, with Docker 29.10.1 and Compose 5.8.1, on macOS, with `scripts/check-published` (`moon run stackr:published`): a Compose project named at random, in a folder `setup` wrote, every service held to a memory limit, a subnet of its own in 10.231 to 10.236, and free ports.

| Question | Result |
|---|---|
| Does the core start from an empty folder? | Yes: PostgreSQL, `db-init`, GoTrue, Valkey and LiteLLM, 20 s with the images on the machine, and 83 s on the first run, which pulled some. GoTrue and the gateway answer on their ports. |
| Does a part start beside what runs? | Yes, for `monitoring` and `vikunja`: each came up with `up --detach --wait`, answered, and left every container that ran as it was, but one. `add monitoring` recreates LiteLLM: it sets `STACKR_GATEWAY_TELEMETRY=true`, as `make up` does, and the gateway's environment changed. `setup` says so. |
| Does `up` twice change anything? | No, for every part tried: the same containers, started at the same time. |
| Do `remove` and the printed command stop a part, and only it? | Yes, for all five parts tried. The command ran as printed. Another part's containers kept running. |
| Is a part's data there when it is added back? | Yes: a row in Vikunja's PostgreSQL and a file in Prometheus's volume, after `remove`, the printed stop, and `add`. |
| Does `plane` fit? `model-traces`? `analytics`? | Yes, each alone beside the core, within the limits (below). |
| Does Compose read `${X:?}` in a service of a profile that is off? | **Yes**: `docker compose config` fails on it. So a secret can't be made when its part is added: `setup` makes every secret once, as `make env` does, and a part is switched on by name alone. |
| Does `--profile` add to `COMPOSE_PROFILES`? | No, it replaces it. The printed stop command names services, not profiles. |
| Does `up --wait` accept a one-off job? | **Only if another service waits for it.** Run as plain services, `clickhouse-init` and `umami-init` made `up --wait` fail with `exited (0)`; `db-init` and `vikunja-files` don't, since a service depends on each. `ONE_SHOT_WAITERS` gives each of the two one. |
| Does the application's service start? | Yes, once it is wired, by hand, with stackr's own `scripts/wire-app`. With `LATTICE_IMAGE=portal:local` (an image the template made on this machine earlier, at a commit not known here, and not mine), its profile on and no other change, it started on the file's network and exited: it looked for local Supabase's database by name, `stackr.env`'s default. `wire-app APP --stack FOLDER` read the folder's `.env` as it is and wrote the application's settings; with the `STACK_*` lines of them in the folder's `.env` (Compose fills `stackr.env`'s `${STACK_DATABASE_URL}` from the project's environment, not from another `env_file`) and the rest in `app.env`, `db-roles` ran, and `docker compose up --wait app` came up healthy and answered `/healthz`. That wiring is `provision`'s, which this slice leaves out; nothing automated tries it yet. |
| Can `setup` run from `packages/stackr/` alone? | No: Grafana's dashboards of artifactr and reflexr are `../artifactr/deploy/grafana/dashboards`. Found by running it in a container that had stackr's folder only. |
| On Linux, with another user and a umask of 077? | `setup`, `add vikunja` and `check`, as uid 4242 writing to a Docker volume, left `.env` 4242's and 0600, `compose.yaml` 0644, `config/` 0755 and its files 0644. As uids 65534 (Prometheus), 101 (ClickHouse), 70 (PostgreSQL) and 1000 (Vikunja), all of `config/` was readable and `.env` was not. |

Each part's memory at rest is the sum of the median `docker stats` figure of its own services over three minutes, sampled every ten seconds once it had run for half a minute. The core is 0.84 GB on its own (LiteLLM is 0.65 to 0.76 of it); RFC-0017 has it at 1.0 GB.

| Part | Services that stay up | At rest, median | Largest sample | Largest service |
|---|---|---|---|---|
| core | 4 | 838 MiB | 842 MiB | LiteLLM, 743 MiB |
| `monitoring` | 7 | 810 MiB | 848 MiB | Grafana, 398 MiB |
| `vikunja` | 2 | 66 MiB | 74 MiB | its PostgreSQL, 40 MiB |
| `plane` | 9 | 744 MiB | 775 MiB | the worker, 249 MiB |
| `model-traces` | 4 | 1,730 MiB | 1,749 MiB | Langfuse's web server, 696 MiB |
| `analytics` | 3 | 431 MiB | 436 MiB | ClickHouse, 284 MiB |

Each row is that part's services alone: `db-init` and the other one-off jobs have exited and use nothing. ClickHouse is in both `model-traces` and `analytics`, and its figure is each run's own (527 MiB under Langfuse, 284 MiB under Umami), so the two parts together are less than the sum. PostgreSQL is in the core, which grows by 40 to 90 MiB when a part that keeps data in it is on. `analytics` was measured twice. The run above started from an empty folder. An earlier one, in the same project after `model-traces` had run on the same volume, had ClickHouse at 488 MiB and Umami at 257, 747 MiB in all, which is the figure to plan with until a Linux runner says otherwise. These are runs on Docker Desktop for macOS, the figures to check against a Linux runner in CI (RFC-0019's tracking); the limits held each service to 512 MiB, or more where `check-published` says.

**Not tried:** the application's image built for this check (the template's image installs the libraries from GitHub at a commit on `origin`, which `origin/main` is, and the build wasn't attempted); the application started by any automated check; `model-traces` added while `monitoring` is on (the Collector's exporters change, so it should be recreated); that the data is in the volumes and not in a container that was kept (`remove` stops containers and never removes them, so the check doesn't tell the two apart); any part on a Linux Docker engine (the Docker here is Docker Desktop's VM); the second architecture; an upgrade from an earlier folder; `domain`.

## Options considered

| Option | For | Against |
|---|---|---|
| **A generator in stackr's scripts (chosen)** | One definition of each service, and the drift test is a comparison with the file it comes from; `setup-env` shared, not copied | The image has to carry stackr's tree and two libraries' dashboards |
| A hand-written published file, tested for drift | Readable in the repository | A second copy of seventy-odd service definitions: the thing the owner said not to make |
| A package of its own (a wheel) | Installable on its own | stackr ships no wheel, and [lattice ADR-0026](../../adr/0026-a-distribution-needs-a-reason-integrations-are-extras.md) wants a reason for each distribution |
| Secrets made per part, when it is added | Fewer secrets on a machine that has few parts | Compose reads every service's `${X:?}`, so the file would need `:-` instead and lose its refusal of a missing secret |
| Run the one-off jobs with `docker compose run`, as `make` does | No added dependency | The install is `docker compose up`, with no `make` or script to run the jobs |

## Consequences

- Easier: a change to a service in stackr is the published file's change, and CI fails where the two would differ.
- Harder: a service added to `compose.yaml` needs its profile in `PROFILE_PARTS`, or the generator fails with a `KeyError` naming it. `setup`'s `check` compares `compose.yaml` with what `setup` writes, so a person's edit is refused (their changes belong in `compose.override.yaml`).
- `check` looks at the folder's files only. It doesn't yet try a service of your own (the RFC's later item), and `add` doesn't say what a part costs: the figures above are not yet in `setup`.
- `setup` writes `config/` again on an update and leaves a file it no longer writes where it is.
- Next: the application's image and `provision`; the crafting apps' images; the image that runs `setup`; the memory figures measured in CI; `domain`; digests for Grafana's image.
