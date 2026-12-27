# Install lattice

!!! note "Works from the next release"
    This page describes the install of [ADR-0056](../adr/0056-lattice-s-image-setup-from-it-the-application-in-the-core-and-the-first-administrator.md), which is on `main` and not in a release yet. Until then, build the image from a clone (below) and use `lattice:local` where the page says `ghcr.io/alexnodeland/lattice`.

From an empty folder, with Docker and nothing else: no clone, no `make`.

## 1. Write the folder

```bash
mkdir lattice && cd lattice
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/setup" ghcr.io/alexnodeland/lattice setup
```

`setup` writes `compose.yaml`, `config/`, `.env` and `app.env`, and makes every key and password. The two env files are yours alone (mode 600): keep them out of Git and backups you share. The image has no network and your files belong to you, not to root.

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

Open the portal at `http://127.0.0.1:<port>/portalr/app/` (`docker compose port app 8000`) and sign in.

## Add and remove parts

```bash
docker compose run --rm setup add monitoring
docker compose run --rm setup list
docker compose run --rm setup check
docker compose up --detach --wait
```

`setup` has no network and no access to Docker; it only writes the folder. Without a model key, the gateway answers nothing real: add your provider's key to `.env` for LiteLLM, or point it at a local model.

## What is not here yet

The crafting apps' images, task boards by connection, and your own PostgreSQL at setup are not in this install. The [ADR](../adr/0056-lattice-s-image-setup-from-it-the-application-in-the-core-and-the-first-administrator.md) lists what was not verified.
