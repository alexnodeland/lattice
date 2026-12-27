# Install lattice

!!! note "Works from the next release"
    This page describes the install of [ADR-0056](../adr/0056-lattice-s-image-setup-from-it-the-application-in-the-core-and-the-first-administrator.md), which is on `main` and not in a release yet. Until then, build the image from a clone (below) and use `lattice:local` where the page says `ghcr.io/alexnodeland/lattice`.

From an empty folder, with Docker and nothing else: no clone, no `make`.

## 1. Write the folder

```bash
mkdir lattice && cd lattice
docker run --rm --network none --user "$(id -u):$(id -g)" -v "$PWD:/setup" ghcr.io/alexnodeland/lattice setup
```

`setup` writes `compose.yaml`, `config/`, `.env` and `app.env`, and makes every key and password. The two env files are yours alone (mode 600): keep them out of Git and backups you share. It runs with no network, and the files it writes belong to you, not to root.

From a clone, build the image first, and name it so that `setup` writes the name in:

```bash
docker build -f packages/stackr/deploy/lattice/Dockerfile --build-arg LATTICE_IMAGE=lattice:local -t lattice:local .
```

## 2. Start it

```bash
docker compose up --detach --wait
```

PostgreSQL, GoTrue, Valkey, LiteLLM and lattice start. `provision`, a one-shot, makes the application's database role and registers its keys with the gateway, and exits.

## 3. Make the first administrator

```bash
docker compose run --rm admin first-run you@example.com
```

It asks for a password twice, without echo. For a script, `--password-stdin` reads one line from standard input. It makes your account, a tenant (`home`, or what `LATTICE_TENANT` in `.env` says) and a workspace, and makes you the deployment's operator. Run again, it changes nothing. Give it an email address: it refuses anything else, so a mistyped word doesn't become the operator.

If you made the wrong person the operator (a mistyped address is still an address), hand the role to the right one. Only someone who can run `docker compose run admin` on the server can:

```bash
docker compose run --rm admin replace-operator right@example.com
```

It makes that account the operator and takes the role from the others, and both are entries in the audit log.

Open the portal at <http://127.0.0.1:8800/portalr/app/> and sign in with that email and password. (`setup` prints the address too. It is `APP_PORT` in `.env`, 8800 unless you set another, and on your machine alone unless you set `APP_BIND`.)

## Add a second person

```bash
docker compose run --rm admin add-person friend@example.com --role editor
```

It makes their account if they have none (asking you for a password to give them, twice, or one line from `--password-stdin`), adds them to the tenant and gives them the role (`viewer`, `editor`, `admin`) in its workspace. Tell them the password another way than in a chat that is kept, and they can change it after they sign in. Run again, it changes nothing.

The portal's own invitation, which emails a link, does not work in this install yet: it needs an outgoing mail server for the sign-in service (`AUTH_SMTP_HOST`, `AUTH_SMTP_PORT`, `AUTH_SMTP_USER`, `AUTH_SMTP_PASSWORD` and `AUTH_SMTP_SENDER` in `.env`), and the portal asks for it at an address that the sign-in service alone doesn't serve. Use `add-person` until then.

## Add and remove parts

```bash
docker compose run --rm setup add monitoring
docker compose run --rm setup list
docker compose run --rm setup check
docker compose up --detach --wait
```

`setup` has no network and no access to Docker; it only writes the folder.

## Give it a model

Until you do, the portal signs you in and the gateway has nothing to answer with. Put the lines in `.env`, then apply them: `docker compose up --detach --wait` restarts the gateway with them. Your keys stay in `.env`, which only you can read.

A hosted provider: the key of the one you use, as `default` and `fast` ask for Anthropic's models first and OpenAI's and Gemini's after:

```env
ANTHROPIC_API_KEY=sk-ant-...
OPENAI_API_KEY=sk-...
GEMINI_API_KEY=...
```

A model server on the same machine, LM Studio or Ollama. The gateway reaches your machine as `host.docker.internal` (the written `compose.yaml` maps it on Linux too). Name the model as the server does (`curl http://127.0.0.1:1234/v1/models` for LM Studio, `ollama list` for Ollama), and load it first:

```env
STACKR_GATEWAY_MODELS=upstream
STACKR_UPSTREAM_URL=http://host.docker.internal:1234/v1
STACKR_UPSTREAM_API_KEY=lm-studio
STACKR_UPSTREAM_DEFAULT_MODEL=the-model-id
STACKR_UPSTREAM_FAST_MODEL=the-model-id
```

For Ollama the address is `http://host.docker.internal:11434/v1`, the key `ollama` and the model one of `ollama list`. On Linux the server must listen beyond loopback (Ollama: `OLLAMA_HOST=0.0.0.0`; LM Studio: serve on the local network), since the gateway reaches it from Docker's network.

## What lattice may spend

`LATTICE_BUDGET` in `.env` is what the application's gateway team may spend on hosted models, in US dollars for 30 days. It is empty, which is no limit, so a person's own install never stops answering for want of a budget. Set a number, then `docker compose up --detach --wait`: `provision` applies it, and again only when it changes. The gateway counts the cost of the models it prices; a local model costs nothing.

## Update to a new version

Back up first (below). Then write the folder again with the new version's image, which replaces `compose.yaml` and `config/`, keeps `.env` and `app.env`'s values and makes any key the new version needs, and start it:

```bash
docker run --rm --network none --user "$(id -u):$(id -g)" -v "$PWD:/setup" ghcr.io/alexnodeland/lattice:NEW-VERSION setup
docker compose pull
docker compose up --detach --wait
```

Without a version after the name, Docker pulls `latest`, the newest release. `compose.yaml` names the version it was written by, so an update is the `setup` of the version you want and nothing before it. `provision` runs again and changes only what is new, and the application migrates its tables as it starts. `setup` refuses a `compose.yaml` or `.env` that it did not write: your changes belong in `compose.override.yaml`, which it never touches.

## Stop, start and remove

```bash
docker compose stop        # stops everything; your data stays; `docker compose start` starts it again
docker compose down        # removes the containers and the network; your data stays in its volumes
docker compose --profile '*' down --volumes   # removes all of it, parts you have taken out too, and every volume
```

The last one deletes your data (the chat, the accounts, anything the parts hold) and cannot be undone. The folder is yours to delete after it: `.env` and `app.env` hold the keys. The images stay until you remove them (`docker image rm ghcr.io/alexnodeland/lattice`).

## Back up and restore

Everything lattice keeps is in PostgreSQL (the chat, the accounts, the gateway's keys) and in `.env` and `app.env`, which hold the passwords that database's roles have. Back up both together, with the stack running:

```bash
docker compose exec -T postgres pg_dumpall --username postgres --clean --if-exists > lattice-backup.sql
cp -p .env app.env /somewhere/safe/
```

The dump holds every account and the password hashes: treat it as you treat `.env`. To restore into a new install, make the folder (step 1), put the saved `.env` and `app.env` in it in place of the ones `setup` wrote, start PostgreSQL alone, load the dump, and start the rest:

```bash
docker compose up --detach --wait postgres
docker compose exec -T postgres psql --username postgres --dbname postgres < lattice-backup.sql
docker compose up --detach --wait
```

PostgreSQL prints two errors while it loads the dump, `current user cannot be dropped` and `role "postgres" already exists`: they are the dump meeting the account that is loading it, and the rest of it loads. Sign in to see that your accounts are there.

The parts keep their own data in volumes (monitoring's graphs, Vikunja's boards, ...): back those up as you do any Docker volume if you want them.

## Two installs on one machine, or a fresh start in a new folder

Compose names the volumes and containers of a folder's project `lattice`, whatever the folder is called, so a second folder would share the first one's database, and a new folder made while the old one's volumes are still there would find a database that holds the old passwords: `docker compose up` stops at `db-init`, which says `password authentication failed for user "postgres"`. Give each install a name of its own and its own ports in `.env`, **before the first `up`**:

```ini
COMPOSE_PROJECT_NAME=lattice-work
APP_PORT=8810
APPS_PORT=8811
POSTGRES_PORT=55442
AUTH_PORT=9989
LITELLM_PORT=4410
```

Each part's own ports (`GRAFANA_PORT`, `TEMPO_PORT`, ...) are set the same way. To start over in a new folder, either remove the old one's data first (`docker compose --profile '*' down --volumes` in the old folder) or give the new folder a project name the old one doesn't have.

## What is not here yet

The crafting apps' images, task boards by connection, and your own PostgreSQL at setup are not in this install. The [ADR](../adr/0056-lattice-s-image-setup-from-it-the-application-in-the-core-and-the-first-administrator.md) lists what was not verified.
