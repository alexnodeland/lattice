# Architecture

> **Status:** accepted design, built in the phases of [RFC-0001](rfcs/0001-v0.1-implementation-plan.md). This document is evergreen: it describes what exists, and is updated in the same pull request as the change it describes. Decisions are recorded in [`adr/`](adr/README.md), and proposals in [`rfcs/`](rfcs/README.md).

## What stackr is

stackr is the **infrastructure template** for applications built on [artifactr](../artifactr/index.md), [reflexr](../reflexr/index.md) and [evalr](../evalr/index.md). It has two parts:

- **The stack:** the services those applications run on (a database platform, an LLM gateway, telemetry and LLM observability), as one Docker Compose project with profiles, beside local Supabase.
- **The application template:** a Copier template that scaffolds an application already wired to the stack.

The libraries emit OpenTelemetry through its API only, reach models through the LiteLLM proxy, and ship their own Grafana dashboards. stackr is where those pieces are configured to meet.

## Ports and adapters

Applications talk only to **ports**: a stable protocol at a stable address, configured by a few settings. Behind each port is an **adapter**, the service that implements it, and swapping an adapter changes stackr's configuration, never an application's ([ADR-0005](adr/0005-ports-and-adapters-for-the-stack.md)). Compose profiles are adapter sets.

| Port | Contract | Settings an application reads | Default adapter |
|---|---|---|---|
| Telemetry | OTLP to the Collector: gRPC 4317, HTTP 4318 | `OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_EXPORTER_OTLP_PROTOCOL`, `OTEL_SERVICE_NAME`, `OTEL_RESOURCE_ATTRIBUTES` | The Collector, exporting to Tempo, Prometheus, Loki and Langfuse |
| Profiles | Pyroscope's push API | `PYROSCOPE_SERVER_ADDRESS` | Pyroscope |
| LLM gateway | OpenAI-compatible HTTP API, with models named by alias or group | `LITELLM_BASE_URL`, `LITELLM_API_KEY`; `OPENAI_BASE_URL`, `OPENAI_API_KEY` for OpenAI SDKs | The LiteLLM proxy |
| Database | A PostgreSQL connection string | `DATABASE_URL` | Local Supabase's PostgreSQL; plain PostgreSQL as the alternative |
| Object storage | The S3 API | `S3_ENDPOINT_URL`, `S3_REGION`, `S3_BUCKET`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, `S3_FORCE_PATH_STYLE` | MinIO |
| Identity | JWTs, verified against the issuer's key set (or a shared secret, for HS256) | `AUTH_JWKS_URL`, `AUTH_ISSUER`, `AUTH_AUDIENCE`; `AUTH_JWT_SECRET`; `AUTH_SERVICE_ROLE_KEY` and `AUTH_ADMIN_URL` with grantr, `AUTH_TENANT_CLAIM` without | Supabase Auth; GoTrue alone, the `auth` profile, on the `postgres` adapter |
| Evaluation data | Langfuse's public API, for scores and datasets | `LANGFUSE_BASE_URL`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | Self-hosted Langfuse |

The settings are a contract with the libraries' extras and the application template, which generates applications wired to these ports only, and reads the settings of the ports it uses: every port but profiles and object storage, which nothing in a generated application uses yet ([ADR-0005's amendment](adr/0005-ports-and-adapters-for-the-stack.md#amendment-2026-09-29-the-template-reads-the-settings-of-the-ports-it-uses)). The stack's own services use the same ports: Langfuse and the gateway reach PostgreSQL, S3 and the Redis protocol through settings in `.env`, and the gateway sends its telemetry to the Collector, so their adapters can change as well. Profiles and evaluation data are the two narrow ports: profiles go to Pyroscope directly until OTLP profiles are stable in the Collector, and Langfuse's API carries scores and datasets, never traces.

## Layout

In lattice, stackr is `packages/stackr/`:

```
compose.yaml        the stack: one Compose project, with profiles
copier.yml          the application template's questions; its files are in template/
template/           the application template (Copier): an application on artifactr, reflexr or both
.env.example        settings and placeholders; `make env` turns it into .env
versions.env        versions pinned outside compose.yaml: the Supabase CLI
deploy/<service>/   each service's configuration, mounted read-only, and, for the AWS recipe, the
                    Dockerfile of its thin image (deploy/build-images builds and checks them)
deploy/host/        the single host (RFC-0004): the overlay that puts Caddy in front, its Caddyfile,
                    bootstrap, which prepares a VM, PostgreSQL's image with pgBackRest, the backups,
                    the restore drill and their systemd timers
deploy/aws/         the AWS recipe (RFC-0004), in OpenTofu: its modules, with stack, which puts them
                    together; its roots, envs/prod, which an operator applies, and envs/floci, for
                    tier 2; their tests against a mocked AWS, check (tier 1), the plugins proto
                    installs OpenTofu and TFLint with, and state-host/, the Compose its EC2 state
                    host runs
deploy/postgres/    init.sql: each service's role and database, created by db-init
trackers/           the task trackers' opt-in recipes (lattice RFC-0004): plane/ and vikunja/, each
                    a Compose project beside the stack, with the NOTICE.md of the images it runs
supabase/           the Supabase CLI project: config.toml (project id stackr-supabase) and seed.sql
scripts/            setup-env, validate, smoke, create-tenant, check-config, check-template, check-app,
                    tracker-check and docs-reference, run by make, moon and CI; _env.py reads the settings files
                    for the Python ones; auth-keys, the AWS recipe's one-off task, which writes
                    _auth_keys.py's keys to Secrets Manager; setup and check-published, with
                    _published.py, _setup.py and _setup_env.py, the published Compose file
```

stackr's documentation, this page, its ADRs and its RFCs included, is lattice's `docs/stackr/`, which lattice's one docs build makes into stackr's section of the site.

## Conventions

- **One Compose project, named `stackr`,** with profiles, so only what a task needs runs ([ADR-0001](adr/0001-compose-first-with-profiles.md)).
- **A fixed network name, `stackr`.** Applications, and the libraries' reference implementations, join it as an external network and reach every service by name, such as `otel-collector:4317` ([ADR-0006](adr/0006-networks-and-published-ports.md)).
- **Published ports bind to `STACKR_BIND`,** `127.0.0.1` by default, so the stack is reachable from this machine only. Each port is a setting in `.env`. Local Supabase's do too: `make up` creates the network its CLI runs it on to publish at `STACKR_BIND` ([ADR-0028](adr/0028-local-supabase-on-the-loopback.md)), and refuses to start it on an engine that ignores that ([ADR-0045](adr/0045-local-supabase-only-where-docker-keeps-it-on-the-loopback.md)).
- **Images run natively.** `make` unexports `DOCKER_DEFAULT_PLATFORM`, which would otherwise run them under emulation.
- **Images are pinned** to versions, and Renovate proposes updates.
- **Secrets are generated** into a gitignored `.env` by `scripts/setup-env`. `.env.example` holds only settings and placeholders. Compose fails when a required value is missing, rather than starting a service with an empty secret.

## The observability profile

| Service | Image | Role | Published port |
|---|---|---|---|
| `otel-collector` | `otel/opentelemetry-collector-contrib` | The telemetry port: receives OTLP, exports each signal to its backend | 4317 (gRPC), 4318 (HTTP) |
| `tempo` | `grafana/tempo` | Traces, with its metrics generator for span metrics and service graphs | 3200 |
| `prometheus` | `prom/prometheus` | Metrics: OTLP from the Collector, remote write from Tempo, and scrapes of the stack's own services | 9090 |
| `loki` | `grafana/loki` | Logs, over OTLP | 3100 |
| `pyroscope` | `grafana/pyroscope` | Profiles, pushed by applications | 4040 |
| `grafana` | `grafana/grafana` | Dashboards and exploration; signs in as `admin` with `GRAFANA_ADMIN_PASSWORD` from `.env` | 3000 |

The image versions are pinned in `compose.yaml`.

### The telemetry path

```mermaid
graph LR
    app["application<br/>(artifactr, reflexr, evalr)"] -- "OTLP" --> collector["otel-collector"]
    collector -- "OTLP gRPC" --> tempo["tempo"]
    collector -- "OTLP HTTP /api/v1/otlp" --> prometheus["prometheus"]
    collector -- "OTLP HTTP /otlp" --> loki["loki"]
    collector -- "OTLP HTTP /api/public/otel<br/>+ x-langfuse-ingestion-version: 4" --> langfuse["langfuse-web"]
    app -- "OpenAI API + traceparent" --> litellm["litellm"]
    litellm -- "OTLP HTTP" --> collector
    tempo -- "span metrics, service graphs<br/>(remote write)" --> prometheus
    app -- "profiles" --> pyroscope["pyroscope"]
    grafana["grafana"] --> tempo & prometheus & loki & pyroscope
```

How each signal is routed, and why metrics use Prometheus's OTLP receiver, is in [ADR-0007](adr/0007-how-telemetry-reaches-the-backends.md). The Collector's configuration is `deploy/otel-collector/config.yaml`; replacing a backend means replacing its exporter there. Traces go to Langfuse only when the `langfuse` profile runs: the traces pipeline takes its exporters from `STACKR_TRACES_EXPORTERS`, which `make up` sets from the chosen profiles.

### Metric names in Prometheus

Prometheus translates OTLP metrics with its default strategy. The libraries' dashboards query the translated names:

| OTLP metric (unit) | Kind | In Prometheus |
|---|---|---|
| `artifactr.commands` (`1`) | Counter | `artifactr_commands_total` |
| `artifactr.commit.duration` (`s`) | Histogram | `artifactr_commit_duration_seconds_bucket`, `_sum`, `_count` |
| `artifactr.stream.connections` (`{connection}`) | Up-down counter | `artifactr_stream_connections` |

- `service.name` becomes the `job` label. `deployment.environment.name` and `service.version` are copied from the resource onto every series (as `deployment_environment_name` and `service_version`); other resource attributes are on `target_info`.
- Data point attributes become labels with dots turned into underscores: `artifactr.command.type` becomes `artifactr_command_type`.
- Tempo's metrics generator adds `traces_spanmetrics_calls_total`, `traces_spanmetrics_latency_bucket` and `traces_service_graph_request_total`, labelled by `service`, `span_name`, `span_kind` and `status_code`.
- The gateway adds `gen_ai_client_token_usage`, `gen_ai_usage_cost_USD` and `gen_ai_client_operation_duration_seconds` (histograms, with `job="litellm"`), labelled by model, provider and the tenant's team (`metadata_user_api_key_team_id`).

### Grafana

- **Data sources** are provisioned with fixed uids, which dashboards refer to: `prometheus`, `tempo`, `loki` and `pyroscope`.
- **Links between signals:** a span links to its service's logs around the span's time, filtered to the trace (Loki); to its service's span metrics (Prometheus); and to its service's CPU profile (Pyroscope). Log lines with a `trace_id` link to the trace, and histogram exemplars link to the trace that produced them. Tempo's service map and node graph read the service graph metrics.
- **Dashboards** are files under `deploy/grafana/dashboards/`, one folder per directory:
  - `stackr/` is committed. **Collector health** (`stackr-collector`) shows what the Collector receives, what each backend receives, send failures, queues, memory and CPU, and whether each of the stack's services is up.
  - `artifactr/` and `reflexr/` are the libraries' own dashboards, mounted from the libraries' directories in lattice.

### The libraries' dashboards

Each library generates its dashboards into its own `deploy/grafana/dashboards/`, and tests them against its metric registry. `compose.yaml` mounts each library's directory, `packages/<library>/deploy/grafana/dashboards/` in lattice, read-only as a folder of its own beside stackr's, so Grafana shows the dashboards of the checkout the stack runs from. Nothing is downloaded or pinned.

## The langfuse profile

Self-hosted Langfuse 4, for LLM traces, sessions, scores and datasets ([ADR-0008](adr/0008-langfuse-and-its-services.md)).

| Service | Image | Role | Published port |
|---|---|---|---|
| `langfuse-web` | `langfuse/langfuse` | The UI and the public API; receives traces from the Collector; runs the PostgreSQL and ClickHouse migrations on start | 3300 |
| `langfuse-worker` | `langfuse/langfuse-worker` | Processes ingestion and evaluation jobs from the queues | none |
| `clickhouse` | `clickhouse/clickhouse-server` | Traces, observations and scores | none |
| `redis` | `valkey/valkey` | The Redis protocol: Langfuse's queues and cache (database 0), shared with the gateway (database 1), with `noeviction` | none |
| `minio` | `cgr.dev/chainguard/minio`, by digest | The S3 port: Langfuse's event and media bucket, `langfuse` | 9000 (S3), 9001 (console) |
| `db-init` | `postgres` | Creates each service's role and database on the database adapter, then exits | none |

- **First start** creates an organisation and project (`stackr`), the project's API keys (`LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`) and an admin user (`LANGFUSE_ADMIN_EMAIL`, `LANGFUSE_ADMIN_PASSWORD`), all from `.env`. Sign-up is disabled. The UI is at <http://localhost:3300>.
- **Traces arrive through the Collector,** never directly: its `otlp_http/langfuse` exporter sends them to `/api/public/otel` with Basic credentials derived from the project's keys (`LANGFUSE_OTLP_AUTH`) and the `x-langfuse-ingestion-version: 4` header. Applications use Langfuse's API only for scores and datasets, the evaluation data port.
- **Langfuse 4 reads trace-level attributes from every span:** `session.id`, `user.id`, `langfuse.trace.name` and tags must be on each span the libraries own, not only the root.

## The gateway profile

The LiteLLM proxy is the LLM gateway port: an OpenAI-compatible API at <http://localhost:4400> (`litellm:4000` on the network) in front of the providers and local model servers ([ADR-0010](adr/0010-the-llm-gateway.md)). Its configuration is `deploy/litellm/config.yaml`.

| Model name | Routes to | Falls back to |
|---|---|---|
| `default` | Claude Sonnet | `gpt-4o`, then `gemini-2.5-pro` |
| `fast` | Claude Haiku | `gpt-4o-mini`, then `gemini-2.5-flash` |
| `claude-sonnet`, `claude-opus`, `claude-haiku` | Anthropic | |
| `gpt-4o`, `gpt-4o-mini` | OpenAI | |
| `gemini-2.5-pro`, `gemini-2.5-flash` | Gemini | |
| `openrouter/<vendor>/<model>` | Any OpenRouter model | |
| `lmstudio`, `omlx/<model>` | LM Studio and oMLX on this machine, through `host.docker.internal` (`LM_STUDIO_API_BASE`, `OMLX_API_BASE`) | |

- **Provider keys** (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`) go in `.env`. A missing one fails only the requests that need it, and the router falls back.
- **Tenants:** each tenant is a team, `tenant-<name>`, with a budget per period (calendar-aligned: `30d` resets on the 1st) and optional rate limits and model list. `make tenant NAME=acme` (or `scripts/create-tenant acme --max-budget 20 --rpm-limit 60`) creates the team and a key, and prints the settings an application reads: `LITELLM_BASE_URL` and `LITELLM_API_KEY`. Running it again keeps the team and creates a key only for a new `--key-alias`. The master key (`LITELLM_MASTER_KEY`) only administers the proxy; the admin UI is at <http://localhost:4400/ui>, as `admin` with the master key.
- **Guardrails,** `pii-mask` on every request, and `prompt-injection` on those with `"guardrails": ["prompt-injection"]` in the request body:

  | Name | What it does |
  |---|---|
  | `pii-mask` | Masks email addresses, US phone and social security numbers, card numbers, and AWS and GitHub credentials before the request reaches the model |
  | `prompt-injection` | Blocks jailbreak, system-prompt and data-exfiltration attempts, with HTTP 400 naming the guardrail |

  The response header `x-litellm-applied-guardrails` lists the guardrails that ran and those the request asked for. Attaching guardrails to a team or key needs an Enterprise licence, so the libraries choose `prompt-injection` per request, from each workspace's or rule's policy. An administrator can take a tenant out of `pii-mask` ([the gateway guide](guides/gateway.md#guardrails)).

- **Telemetry:** the proxy continues the caller's trace from its `traceparent` header, so one trace runs from the application through the proxy to the model call, in Tempo and Langfuse. Prompts and responses are not put on spans. Its metrics carry the tenant's team, not per-key ids. Both are on when the `observability` profile runs.
- **State:** its database `litellm` on the database adapter, created by `db-init`; routing state and a 10-minute response cache in database 1 of the shared Valkey.

## A single host

With `STACKR_RECIPE=host`, `make` adds `deploy/host/compose.prod.yaml` to the stack: Caddy publishes 80 and 443 and serves `app.<domain>` and `auth.<domain>`, the admin UIs keep their ports on `127.0.0.1` for SSH tunnels, and the rest publish nothing. It runs on the `postgres` adapter with the `auth` profile, GoTrue alone ([RFC-0004](rfcs/0004-hosting-recipes.md), [ADR-0026](adr/0026-the-single-host.md)). It backs up PostgreSQL with pgBackRest and ClickHouse with its own `BACKUP` to a bucket off the host, nightly, and a weekly restore drill checks them ([ADR-0027](adr/0027-the-single-hosts-backups.md)). [A single host](guides/single-host.md) covers it.

## Task trackers

relayr's tracker connector files rules' work in a task tracker and reads people's changes back ([lattice RFC-0004](../rfcs/0004-relayr-and-task-trackers.md)). Two opt-in recipes run one beside the stack, each a Compose project of its own that joins the `stackr` network and publishes one port at `STACKR_BIND`: Plane's Community edition (`make tracker-up TRACKER=plane`) and Vikunja (`TRACKER=vikunja`). Each tenant has a tracker workspace and a tracker user of its own, provisioned by a checklist and checked by `make tracker-check`; the template's `tracker` question wires an application to one ([ADR-0039](adr/0039-the-task-trackers-recipes-checker-and-question.md)). [Task trackers](guides/trackers.md) covers it.

## The published Compose file

An install with no clone and no `make` is one folder: `compose.yaml`, `config/` and `.env`, so that `docker compose up --detach --wait` starts lattice's own services ([lattice RFC-0019](../rfcs/0019-installing-lattice-one-compose-file-every-part-optional-and-your-own-services.md), [ADR-0055](adr/0055-the-published-compose-file-and-setup.md)). It is not a second copy of the stack. `scripts/_published.py` reads `compose.yaml`, the trackers' files and the template's `app` service, and writes the one file; four tables at the top of that module hold everything it changes, each with its reason:

- `PROFILE_PARTS`: each of stackr's profiles, and the part it becomes. PostgreSQL, `db-init`, GoTrue, Valkey and LiteLLM have no profile (they always run); `observability` is `monitoring`, `langfuse` is `model-traces`, ClickHouse is both `model-traces` and `analytics`, and the smoke test's two tools are left out.
- `NETWORKS`: the `stackr` network is the file's default, local Supabase's is left out (PostgreSQL is on the default network), Umami's ingest is declared `internal`, as `make up` creates it, and each tracker's own network keeps its name.
- `REWRITES`: the database's host and admin password, where `make up` sets them, and the message that names the command that makes secrets.
- `DIFFERENCES`: the only two services whose image, limits, user, capabilities, networks or health check differ from stackr's own (`grafana` and `app`, whose images are published ones, not built), checked by `tests/test_stackr_published.py`.

Each bind mount becomes a file under `config/`, since Compose refuses inline `content:` for a read-only container. `config/` is 0755 and 0644 whatever the umask, so a container that runs as another user reads it; `.env` is 0600 and the person's own, written all or nothing by `_setup_env.py`, which `setup-env` uses too.

`scripts/setup` writes the folder, and `add`, `remove`, `check` and `list` change it. A part is a Compose profile; `add` and `remove` write `COMPOSE_PROFILES`, and the two settings `make up` computes from the profiles, in `.env`. They never talk to Docker: `remove` keeps the part's data and prints the command that stops the services no other part still uses. Every secret is made when the folder is, since Compose reads `${X:?}` in every service of a file, whether its profile is on or not. `scripts/check-published` starts the file for real, in a project named at random (`moon run stackr:published`).

## The database

The stack's services keep their data in PostgreSQL through the database port. One setting in `.env`, `STACKR_DATABASE`, chooses the adapter, and `make` derives the rest ([ADR-0009](adr/0009-local-supabase-as-the-database-adapter.md)):

| `STACKR_DATABASE` | Adapter | Started by | Host on the network | Admin | Published port |
|---|---|---|---|---|---|
| `supabase` (default) | Local Supabase's PostgreSQL | `make up`, through the Supabase CLI | `supabase_db_stackr-supabase` | `postgres`, with Supabase's fixed local password `postgres` | 54322 |
| `postgres` | Plain PostgreSQL, the `postgres` profile | `make up`, through Compose | `postgres` | `postgres`, with `POSTGRES_ADMIN_PASSWORD` from `.env` | 55432 |

- **Supabase starts with the profiles that need it:** `make up` runs `supabase start` when a profile that keeps data in PostgreSQL (`langfuse`, `gateway`) is chosen. `make up PROFILES=observability` leaves it off.
- **`db-init`** runs `deploy/postgres/init.sql` with `psql` on every start, before the services that need it. For each service (Langfuse and the gateway) it creates a login role with the password from `.env`, resets the password so the two stay in step, and creates the service's database, owned by its role and in UTC. On Supabase, whose `postgres` role is not a superuser, it first grants itself the role, which PostgreSQL 16 and later require for creating a database owned by it.
- **After `supabase db reset` or `supabase stop --no-backup`,** which delete Supabase's database volume, the next `make up` recreates the stack's databases, empty.

## Local Supabase

The `supabase/` directory is a Supabase CLI project, close to what `supabase init` generates. Its project id is `stackr-supabase`: it names the containers and the network, and differs from the Compose project's name because the CLI labels its containers as a Compose project too. The CLI version is pinned in `versions.env`; `make` uses an installed `supabase`, or runs the pinned version through `npx`.

| Service | Address on the host | On the network |
|---|---|---|
| API gateway (REST, Auth, Storage, Realtime, GraphQL) | <http://localhost:54321> | `supabase_kong_stackr-supabase:8000` |
| PostgreSQL | `postgresql://postgres:postgres@localhost:54322/postgres` | `supabase_db_stackr-supabase:5432` |
| Studio | <http://localhost:54323> | |
| Mailpit (the emails Auth would send) | <http://localhost:54324> | |
| Analytics | <http://localhost:54327> | |

- **Networking:** Supabase's containers are on `supabase_network_stackr-supabase`. `make up` creates that network before `supabase start`, so the CLI joins it rather than owning it, and `supabase stop` leaves it in place. The services that use PostgreSQL join it as well as `stackr`. A dev container that needs Supabase's PostgreSQL by name joins it too, or uses port 54322 on the host.
- **Keys and URLs:** `supabase status` prints the API URL, the local publishable and secret keys, and the rest. They are Supabase's well-known local development values.
- **Skipping services:** `make up SUPABASE_START_FLAGS="-x studio,imgproxy"` passes flags to `supabase start`; CI uses this to start only what the smoke test needs.

## The application template

A Copier template generates an application on artifactr, reflexr or both, wired to the stack's ports only ([ADR-0004](adr/0004-the-application-template.md), [ADR-0011](adr/0011-the-application-template-in-detail.md), [ADR-0015](adr/0015-telemetry-mirrors-shutdown-and-namespaces-in-the-template.md)). Its questions are in stackr's `copier.yml`, which the `copier.yml` at lattice's root includes, since Copier reads a repository's root, and its files in `template/`:

```bash
uvx copier copy gh:alexnodeland/lattice my-app    # or a path to a clone of lattice
cd my-app && git init && make install && make env && make check
uvx copier update                                # later: the template's improvements
```

It asks for the application's name, slug and description, which libraries it uses (`artifactr`, `reflexr` or `both`), whether to include evals, the Python version and the published port; [Template questions](reference/template.md) lists each, generated from `copier.yml`. The libraries' revisions aren't questions: an application installs artifactr, reflexr and evalr from lattice at the commit the template was rendered from, so `copier update` moves the template's code and the libraries together. CI's Template job installs them from the checkout instead (`libraries_path`), and runs when stackr or a library changes, so a library's change and the template's are checked in one pull request ([ADR-0018](adr/0018-the-template-pins-the-libraries-at-its-own-commit.md)).

A generated application:

| Part | Where | What |
|---|---|---|
| Surfaces | `app.py`, `collaboration.py`, `automation.py` | FastAPI with each library's REST and WebSocket routes and MCP server under its name: `/artifactr/v1`, `/artifactr/mcp/`, `/reflexr/v1`, `/reflexr/mcp/`; the reactor runs while the application is up, and stops gracefully with it, within the app profile's stop period |
| Examples | `notes.py`, `tickets.py` | A `note` artifact type, its agent and a `rating` of turns (and, with the portal, the `thumbs` its UIs give); `ticket.opened` and `ticket.triaged` events, a `triage` rule, its agent, and a `triage-review` of runs (and `thumbs`), reflexr's names qualified with the application's namespace, its package's name |
| Identity | `auth.py` | Supabase's access tokens, verified against its published keys (`AUTH_JWKS_URL`), or with a legacy HS256 secret (`AUTH_JWT_SECRET`); the user is `sub`, and with `access=none` the tenant `app_metadata.tenant_id`; anything else is 401, the MCP servers included; a request with a body is asked first, once, before the body is read, except the routes `portal.py` and `tracking.py` list ([ADR-0057](adr/0057-who-is-asking-is-known-before-the-body-is-read.md)) |
| Access | `access.py`, `admin.py`, `access.md` | With `access=grantr`, the default: the tenant the request names, checked against grantr's memberships; keys in place of tokens; grantr's hook on both libraries' `Workspaces`; its admin API at `/grantr/v1`; the deployment's own commands; every role against every action, committed and tested ([ADR-0019](adr/0019-access-with-grantr-in-the-template.md)); and the sweep, which closes the approvals past their deadline every minute while the application runs, since nothing else does (grantr ADR-0038) |
| Controls | `controls.py` | Every call of an agent's own tools goes through lattice-core's enforcer where it runs ([ADR-0050](../adr/0050-an-agents-own-tools-go-through-the-enforcer-where-they-run-each-named-as-the-capability-it-is.md)): `Enforced` around the notes agent's and the triage agent's tools, each named as the capability it is, one registry of artifactr's and reflexr's providers and the application's own capabilities, and each agent's own ceiling of tiers, `read` and `write`, in one place. With grantr, grantr decides the integration, the grant (`Access.call_subject`, which agrees with the actors' own subjects) and the settings, keeps the approvals the runner waits on, and audits each call; with `access=none`, everyone is allowed, settings are their defaults, a call that needs a person is refused saying so, and each call is a `lattice.calls` line in the log, never its arguments' values. A tool added to an agent without a name stops its run before the model is asked, and `tests/test_controls.py` fails |
| Limits | `app.py`, `settings.py`, `files.py` | A request's body and a WebSocket's message have a limit ([ADR-0053](../adr/0053-a-limit-on-the-size-of-a-requests-body-and-a-websockets-message-set-where-the-application-is-built.md)): FastAPI's `max_body_size` on the application, 4 MiB by default (`BODY_LIMIT_BYTES`), answers 413 from `Content-Length` and counts a body that has none as it arrives; uvicorn's `ws_max_size` (`WS_MESSAGE_LIMIT_BYTES`) closes a connection over a message; native files' routes have the file store's limit and stream |
| Database | `database.py` | The libraries' SQL storage on `DATABASE_URL`, migrated at startup, in a schema of the application's own (`DATABASE_SCHEMA`), since Supabase's Data API serves `public` |
| Telemetry | `telemetry.py` | `configure_telemetry`, once for both libraries, when `OTEL_EXPORTER_OTLP_ENDPOINT` is set: FastAPI, SQLAlchemy and httpx traced, the libraries' polling untraced; Langfuse's client, when `LANGFUSE_PUBLIC_KEY` is set, for trace attributes and scores only, while traces reach Langfuse through the Collector |
| Gateway | `gateway.py` | Agents on `litellm_model("default")` with `LiteLLMGateway`: each request with its tenant's key and the `pii-mask` and `prompt-injection` guardrails |
| Feedback | `scores.py` | A `FeedbackMirror` to Langfuse scores for each workspace the application uses, a score per field by evalr's score mapping, carrying on after its cursor when the application restarts, and the score configs, created at startup |
| Evals | `evals/` | The agents on a few examples, judged by evaluators of the feedback types: offline with a scripted model (`make evals`), or in Langfuse with the gateway's model (`make evals-langfuse`) |
| Quality gates | `pyproject.toml`, `Makefile`, `.github/workflows/ci.yml`, `.pre-commit-config.yaml` | uv, ruff, pyright in strict mode, pytest with warnings as errors and 100% branch coverage, Conventional Commits; tests need no network or stack |
| The `app` profile | `compose.yaml`, `Dockerfile`, `.env.example`, `stackr.env` | The application beside the stack (`make up`), on the `stackr` network and local Supabase's, where it reaches the stack's services by name, at the addresses in `stackr.env` |
| Dev container | `.devcontainer/` | Joins the stack's networks when the stack is running, with the addresses in `stackr.env` |

## Commands

Every command is a `make` target, and `make` on its own lists them. [Makefile targets](reference/makefile.md) describes each one, generated from the Makefile.

## Validation

CI checks the stack two ways on every pull request that changes stackr or a library it generates applications on, with the same scripts you run locally. `make validate` checks every configuration without starting anything, with each service's own validator and with stackr's checks where a service has none. `make smoke` runs against a started stack, on each database adapter, and follows telemetry and a gateway request to where they land; `make smoke-app` follows an application generated from the template the same way. lattice's one docs build, `moon run lattice:docs`, builds this site with the other packages' sections ([ADR-0014](adr/0014-one-docs-build.md)). [Validation and CI](guides/validation.md) and [The smoke tests](guides/smoke-tests.md) describe each check.
