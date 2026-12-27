# lattice: the application, and `setup`, in one image (RFC-0019, stackr ADR-0056). Built from
# lattice's root (deploy/image-archive), from this checkout and nothing fetched but what it pins:
#
#   - the application is the template's, rendered with APP_ANSWERS (scripts/render-app), so the
#     image has one definition of it, which compose.yaml's `app` service is drawn from too;
#   - lattice's libraries are this checkout's, installed from packages/, and every other
#     dependency is the version the repository's own uv.lock pins: uv.lock goes through
#     `uv export` into constraints, and the build fails if anything is installed that they don't
#     name, or at another version (the `verify` step);
#   - portalr's UIs are built from this checkout's own sources and bun.lock;
#   - `setup` is stackr's script, at /opt/lattice/packages/stackr, with the dependencies of
#     stackr's `setup` group, as uv.lock pins them, in an environment of its own.
#
# It runs as a user that isn't root, with nothing written to its own file system.
#   docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/setup" IMAGE setup
#   docker run IMAGE            the application (`lattice`)
# Both task boards' adapters (#1625) and the crafting apps' side (#1624) are not in it: the
# template takes one `tracker` answer, and native files' workers are images of their own.
#
# Python 3.12 is the version lattice's own tests run on (.python-version).
ARG PYTHON=python:3.12.16-slim-trixie@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

# ── the application, rendered from the template ────────────────────────────────────────────────
FROM ${PYTHON} AS render
COPY --from=ghcr.io/astral-sh/uv:0.12.24@sha256:3af4716e991d6956a41e573eab705d0ee08500cd829ed30293eb8472f372c65a /uv /bin/uv
WORKDIR /src
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PYTHON=/usr/local/bin/python \
    UV_PROJECT_ENVIRONMENT=/opt/render
COPY . .
# lattice's libraries and the application, as wheels: `uv pip install` of a directory that has
# tool.uv.sources makes editable installs of the checkout, and an image must hold copies. uv builds
# a uv_build project itself, with the one it is, so no other version of the backend is fetched.
RUN --mount=type=cache,target=/root/.cache/uv \
  uv sync --locked --no-install-workspace --package stackr --only-group render \
  && render=/opt/render/bin/python \
  && $render packages/stackr/scripts/render-app render /app --libraries /src/packages \
  && for path in $($render packages/stackr/scripts/render-app paths /app); do \
       uv build --offline --wheel --out-dir /wheels "$path" || exit 1; \
     done \
  && $render packages/stackr/scripts/render-app requirements /app --wheels /wheels >/tmp/requirements.txt

# ── the dependencies uv.lock pins ──────────────────────────────────────────────────────────────
FROM ${PYTHON} AS build
# The release's build time (deploy/image-archive): with it, Python writes each .pyc against its
# source's hash, not its time, which BuildKit's rewrite-timestamp would leave stale.
ARG SOURCE_DATE_EPOCH
COPY --from=ghcr.io/astral-sh/uv:0.12.24@sha256:3af4716e991d6956a41e573eab705d0ee08500cd829ed30293eb8472f372c65a /uv /bin/uv
WORKDIR /src
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PYTHON=/usr/local/bin/python \
    UV_COMPILE_BYTECODE=1 UV_COMPILE_BYTECODE_TIMEOUT=0
COPY . .
COPY --from=render /wheels /wheels
COPY --from=render /tmp/requirements.txt /tmp/requirements.txt
# Everything lattice's workspace locks, with every extra: the versions a dependency may have.
RUN uv export --frozen --all-packages --all-extras --no-dev --no-emit-workspace --no-hashes \
      --no-header --output-file /tmp/constraints.txt
RUN --mount=type=cache,target=/root/.cache/uv \
  uv venv /app/.venv \
  && uv pip install --python /app/.venv/bin/python --constraints /tmp/constraints.txt \
       --requirements /tmp/requirements.txt \
  && /app/.venv/bin/python /src/packages/stackr/deploy/lattice/verify.py /tmp/constraints.txt /wheels \
  && chmod -R a=rX /app/.venv
# No editable install of the checkout, which a .pth file or a direct_url.json would show.
RUN ! find /app/.venv -name '*.pth' -not -name '_virtualenv.pth' | grep -q . \
  && ! grep -rlE '"editable": *true' /app/.venv --include=direct_url.json

# setup's environment: stackr's `setup` group alone.
FROM build AS setup-venv
ENV UV_PROJECT_ENVIRONMENT=/opt/setup UV_COMPILE_BYTECODE=1
RUN --mount=type=cache,target=/root/.cache/uv \
  uv sync --locked --no-install-workspace --package stackr --only-group setup \
  && chmod -R a=rX /opt/setup

# ── portalr's UIs, from this checkout ──────────────────────────────────────────────────────────
# What packages/stackr/template/.../scripts/build-portal-ui.sh does from a commit it clones:
# here the sources are the checkout's, at the bun.lock it has. Bun is lattice's own (.prototools).
FROM oven/bun:1.5.0@sha256:01967713f1169462f5d7a800801b3371a1061262bb44b9425a9049cee5d8eed8 AS portal-ui
WORKDIR /src
COPY package.json bun.lock tsconfig.base.json ./
COPY packages/portalr/web packages/portalr/web
# The app's build writes mini apps' sandbox page into the package's static files, which the second
# COPY makes room for, and which SandboxOrigin serves from the UIs' directory.
RUN mkdir -p packages/portalr/src/portalr/static
# Two files of the Python package that the app's build reads.
COPY packages/portalr/src/portalr/analytics/replay_allowlist.json packages/portalr/src/portalr/analytics/routes.json packages/portalr/src/portalr/analytics/
COPY packages/stackr/workers/diagrams/package.json packages/stackr/workers/diagrams/package.json
RUN --mount=type=cache,target=/root/.bun/install/cache \
  bun install --frozen-lockfile --filter '@portalr/app' --filter '@portalr/admin' \
  && for ui in app admin; do \
       (cd "packages/portalr/web/$ui" && bun x --bun --no-install vite build --outDir "/ui/$ui" --emptyOutDir) || exit 1; \
     done \
  && cp -R packages/portalr/src/portalr/static/sandbox /ui/sandbox \
  && chmod -R a=rX /ui

# ── the files `setup` reads, with their modes set by chmod itself ────────────────────────────────
# A symbolic mode on COPY is the builder's to read, as the frontend's feature, and a
# BuildKit that takes the capital X as nothing leaves folders nobody can enter (GitHub's runner
# did). A stage that runs `chmod` doesn't depend on which builder is asked.
FROM ${PYTHON} AS files
COPY packages/stackr /opt/lattice/packages/stackr
COPY packages/artifactr/deploy/grafana/dashboards /opt/lattice/packages/artifactr/deploy/grafana/dashboards
COPY packages/reflexr/deploy/grafana/dashboards /opt/lattice/packages/reflexr/deploy/grafana/dashboards
COPY --from=render /app/brand /brand
COPY packages/stackr/deploy/lattice/setup packages/stackr/deploy/lattice/provision /usr/local/bin/
RUN chmod -R u=rwX,go=rX /opt/lattice /brand \
  && chmod 0755 /usr/local/bin/setup /usr/local/bin/provision

# ── the image ──────────────────────────────────────────────────────────────────────────────────
FROM ${PYTHON}
LABEL org.opencontainers.image.source="https://github.com/alexnodeland/lattice"
RUN useradd --no-create-home --uid 10001 app \
  && mkdir /setup && chmod 0777 /setup \
  && rm -rf /usr/local/bin/pip* /usr/local/lib/python3.*/site-packages/pip* \
  && ! python -c 'import pip' 2>/dev/null
COPY --link --from=build /app/.venv /app/.venv
COPY --link --from=setup-venv /opt/setup /opt/setup
COPY --link --from=portal-ui /ui /ui
# The brand kit, which PORTAL_BRAND_DIR names: root's, so the application only reads it.
COPY --link --from=files /brand /brand
# What `setup` reads of stackr, where stackr has it relative to the libraries (the Grafana
# dashboards of artifactr and reflexr are ../artifactr/deploy/grafana/dashboards).
COPY --link --from=files /opt/lattice /opt/lattice
COPY --link --from=files /usr/local/bin/setup /usr/local/bin/provision /usr/local/bin/

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    APP_HOST=0.0.0.0 \
    APP_PORT=8000 \
    OTEL_PYTHON_FASTAPI_EXCLUDED_URLS=healthz \
    PORTAL_UI_DIR=/ui
# The name this image goes by, which `setup` writes into the folder it makes, so that Compose starts
# this image and no other (docker build --build-arg LATTICE_IMAGE=lattice:local); empty for a
# release's, which compose.yaml names by its version.
ARG LATTICE_IMAGE=""
ENV LATTICE_IMAGE=${LATTICE_IMAGE}
WORKDIR /setup
USER app
# Held here, in the build, as the user the image runs as: every file and folder `setup`,
# `provision` and the application read can be read, and every folder entered.
RUN test -z "$(find /opt/lattice /opt/setup /app/.venv /brand /ui /usr/local/bin/setup /usr/local/bin/provision \( ! -readable -o \( -type d ! -executable \) \) -print | head -5)" \
  && test -x /usr/local/bin/setup && test -x /usr/local/bin/provision
EXPOSE 8000
CMD ["lattice"]
