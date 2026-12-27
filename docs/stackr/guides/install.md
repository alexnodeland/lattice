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

It asks for a password twice, without echo. For a script, `--password-stdin` reads one line from standard input. It makes your account, a tenant and a workspace, and makes you the deployment's operator. Run again, it changes nothing.

Open the portal at <http://127.0.0.1:8800/portalr/app/> and sign in with that email and password. (`setup` prints the address too. It is `APP_PORT` in `.env`, 8800 unless you set another, and on your machine alone unless you set `APP_BIND`.)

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

## What is not here yet

The crafting apps' images, task boards by connection, and your own PostgreSQL at setup are not in this install. The [ADR](../adr/0056-lattice-s-image-setup-from-it-the-application-in-the-core-and-the-first-administrator.md) lists what was not verified.
