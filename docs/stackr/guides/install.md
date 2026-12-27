# Install lattice

!!! note "Works from the next release"
    This page describes the install of [ADR-0056](../adr/0056-lattice-s-image-setup-from-it-the-application-in-the-core-and-the-first-administrator.md), which is on `main` and not in a release yet. Until then, build the image from a clone (below) and use `lattice:local` where the page says `ghcr.io/alexnodeland/lattice`, and leave out `--pull always` and `docker compose pull`, which have nowhere to pull `lattice:local` from and fail.

From an empty folder, with Docker and nothing else: no clone, no `make`.

## 1. Write the folder

```bash
mkdir lattice && cd lattice
docker run --rm --pull always --network none --user "$(id -u):$(id -g)" -v "$PWD:/setup" ghcr.io/alexnodeland/lattice setup
```

`--pull always` makes Docker fetch the newest release, and not use an older one it has kept. `setup` writes `compose.yaml`, `config/`, `.env` and `app.env`, and makes every key and password, and a name for the Compose project (`COMPOSE_PROJECT_NAME`, `lattice-` and six hex digits) that it never changes. The two env files are yours alone (mode 600): keep them out of Git and backups you share. It runs with no network, and the files it writes belong to you, not to root.

From a clone, build the image first, and name it so that `setup` writes the name in:

```bash
docker build -f packages/stackr/deploy/lattice/Dockerfile --build-arg LATTICE_IMAGE=lattice:local -t lattice:local .
```

With that image, run the first command as `docker run --rm --network none --user "$(id -u):$(id -g)" -v "$PWD:/setup" lattice:local setup`, with no `--pull always`.

## 2. Start it

```bash
docker compose up --detach --wait
```

PostgreSQL, GoTrue, Valkey, LiteLLM and lattice start. `provision`, a one-shot, makes the application's database role and registers its keys with the gateway, and exits.

Open the portal at <http://127.0.0.1:8800/portalr/app/> (`setup` printed the address), and sign in once you have made yourself the first administrator, next. It listens on this machine only. To reach it from others, set `APP_BIND` in `.env` to the machine's address (`0.0.0.0` for every address it has), run `setup` again, which prints the address to open and makes the portal's own address (and its mini apps') follow it, and start again with `docker compose up --detach --wait`. Anyone who can reach the port can reach the sign-in page: put a firewall or a proxy with TLS in front of it first.

## 3. Make the first administrator

```bash
docker compose run --rm admin first-run you@example.com
```

It asks for a password twice, without echo. For a script, `--password-stdin` reads one line from standard input. It makes your account, a tenant (`home`, or what `LATTICE_TENANT` in `.env` says) and a workspace, and makes you the deployment's operator. Run again, it changes nothing. Give it an email address: it refuses anything else, so a mistyped word doesn't become the operator.

If you made the wrong person the operator (a mistyped address is still an address), hand the role to the right one. It makes their account if there is none (asking for a password, or one line from `--password-stdin`), makes them the operator and an owner of the tenants the mistyped account owned, and takes both from it, which stays a member. Only someone who can run `docker compose run admin` on the server can:

```bash
docker compose run --rm admin replace-operator right@example.com
```

Each change is an entry in the audit log, made by no one: it is the server's command, and not any account's. The mistyped account is still a member; take it out with `docker compose run --rm admin remove-person wrong@example.com`.

## Add a second person

```bash
docker compose run --rm admin add-person friend@example.com --role editor
```

It makes their account if they have none (asking you for a password to give them, twice, or one line from `--password-stdin`), adds them to the tenant and gives them the role (`viewer`, `editor`, `admin`) in its workspace. Tell them the password another way than in a chat that is kept. The portal has no page to change a password yet: to change one (theirs, or yours if you lose it), run `docker compose run --rm admin set-password friend@example.com` (it asks twice, or reads one line with `--password-stdin`). A role is checked before anything is made, and a new role replaces the one they held in the workspace, and says so. Run again, it changes nothing.

To take them out again:

```bash
docker compose run --rm admin remove-person friend@example.com
```

That ends their access to the tenant and every role they held in it; their account stays. Then run `docker compose restart app`, which closes any page they still have open.

## Invite a person by email

The portal's invitation emails a link, and for that the sign-in service needs an outgoing mail server of yours: lattice doesn't run one. Put its address in `.env`, then run `docker compose up --detach` so the sign-in service starts again with it:

```bash
AUTH_SMTP_HOST=smtp.example.com
AUTH_SMTP_PORT=587
AUTH_SMTP_USER=lattice
AUTH_SMTP_PASSWORD=a-password
AUTH_SMTP_SENDER=lattice@example.com
```

Without `AUTH_SMTP_HOST` the portal still answers that the person is invited, makes their account and adds them to the tenant, and no email is sent: they can't know. Set the mail server first, or use `add-person` ([ADR-0058](../adr/0058-the-portal-refuses-an-invitation-when-the-sign-in-service-has-no-mail-server.md) proposes that the portal refuse instead). With it set, the portal also names people by email where it shows them. The portal asks the sign-in service at its own address (`PORTAL_AUTH_URL`, with `PORTAL_AUTH_PREFIX` for what comes before its paths): `setup` writes both for this install, and the prefix is `/`, as GoTrue alone serves its paths at its root, where Supabase's gateway puts them under `/auth/v1`. An invitation to someone who has an account sends nothing and adds them to the tenant. `add-person` needs no mail server, and is what to use until you have one.

CI tries it: `scripts/check-published` starts a mail catcher beside the install, sets `AUTH_SMTP_*` as above, invites someone through the portal's route, and reads the email from the catcher.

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
docker run --rm --pull always --network none --user "$(id -u):$(id -g)" -v "$PWD:/setup" ghcr.io/alexnodeland/lattice:NEW-VERSION setup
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
(umask 077; docker compose exec -T postgres pg_dumpall --username postgres --clean --if-exists > lattice-backup.sql)
cp -p .env app.env /somewhere/safe/
```

The dump holds every account and the password hashes: treat it as you treat `.env` (the `umask` makes it yours alone). To restore into a new install, make the folder (step 1), put the saved `.env` and `app.env` in it in place of the ones `setup` wrote, start PostgreSQL alone, load the dump, and start the rest. If the old install is still there, set `COMPOSE_PROJECT_NAME` in the saved `.env` to a name of its own first, adding the line if it isn't there (a saved `.env` from before the name was written has none), and the ports, as below, or the two share their volumes:

```bash
docker compose up --detach --wait postgres
docker compose exec -T postgres psql --username postgres --dbname postgres < lattice-backup.sql
docker compose up --detach --wait
```

PostgreSQL prints two errors while it loads the dump, `current user cannot be dropped` and `role "postgres" already exists`: they are the dump meeting the account that is loading it, and the rest of it loads. Sign in to see that your accounts are there.

The parts keep their own data in volumes (monitoring's graphs, Vikunja's boards, ...): back those up as you do any Docker volume if you want them.

## Two installs on one machine, or a fresh start in a new folder

Each folder `setup` writes has a Compose project name of its own in `.env` (`COMPOSE_PROJECT_NAME=lattice-` and six hex digits), which names its containers and volumes, so a second folder doesn't stop or share the first's. What they share is the machine's ports. Give the second one its own, in its `.env`, after `setup` and before the first `up`; the portal's addresses follow them (`APP_PORT`, `APPS_PORT`) when Compose starts, and so does the line `setup` prints if you run it again:

```ini
APP_PORT=8810
APPS_PORT=8811
POSTGRES_PORT=55442
AUTH_PORT=9989
LITELLM_PORT=4410
```

Each part's own ports (`GRAFANA_PORT`, `TEMPO_PORT`, ...) are set the same way. A folder made before the name was written is named `lattice`, as it always was: give the second folder a different one. A new folder made while an old one's volumes are still there has a name of its own, so it starts empty, with other passwords than the old data's: to use the old data, copy the old folder's `.env` and `app.env` (both, as they are, never one line of them) into it, or restore a backup. The passwords are in those files and in the database, not in the name. To start over in the *same* name, remove the old data first (`docker compose --profile '*' down --volumes` in the old folder): otherwise `docker compose up` stops at `db-init`, which says `password authentication failed for user "postgres"`.

## What is not here yet

The crafting apps' images, task boards by connection, and your own PostgreSQL at setup are not in this install. The [ADR](../adr/0056-lattice-s-image-setup-from-it-the-application-in-the-core-and-the-first-administrator.md) lists what was not verified.
