# syntax=docker/dockerfile:1.29.0@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
# stackr-grafana: the Grafana compose.yaml pins, with stackr's provisioning and the dashboards of
# stackr, artifactr and reflexr in it, as compose.yaml mounts them, for the AWS recipe's Fargate
# task (RFC-0004, ADR-0034). Its data sources' addresses come from the environment: Compose's names
# by default. Built from lattice's root (deploy/build-images), and by compose.yaml, so one machine
# runs the same image. It carries ClickHouse's data source plugin (ADR-0048), fetched as the image
# is built, pinned by version and by each architecture's sha256, and signed by Grafana Labs: it
# loads without a network, and no unsigned plugin is allowed.

# The plugin's archive for each architecture the image is built for. Renovate lists a new version
# on its Dependency Dashboard (renovate.json's grafana-plugins), and opens a pull request only when
# it is ticked there; that pull request moves the version in the URL alone, and fails the check
# below until both digests move with it. To move it, take the version and each architecture's
# sha256 from grafana.com's list of its versions
# (https://grafana.com/api/plugins/grafana-clickhouse-datasource/versions/<version>, `packages`),
# and check each against the download itself:
#   curl -fsSL '<the URL below, at the new version, os and arch>' | sha256sum
# Fetched with curl, not ADD (ADR-0051): ADD has no timeout, and one stalled download held CI for minutes
# before it failed. Each try is bounded, a failed one is tried again, and the archive is checked
# against its sha256 before anything uses it, as ADD's --checksum did. The curl image is the one
# compose.yaml pins.
FROM --platform=$BUILDPLATFORM curlimages/curl:8.22.0@sha256:58adaa4e8dca9c988bae2aba4ab3434a0bb2da16bbe3f92dec39ec7785166777 AS clickhouse-plugin
ARG TARGETARCH
WORKDIR /tmp
RUN case "$TARGETARCH" in \
      amd64) sha256=fc8b4a4ff71e7db614a3560e5b5678bbab523578abca280a195e0bd30d9a52d5 ;; \
      arm64) sha256=c9140657df5c87d1736cee522dd4f213395138fa88c84559660376f3b609a8a5 ;; \
      *) echo "no ClickHouse plugin pinned for $TARGETARCH" >&2; exit 1 ;; \
    esac && \
    curl --fail --silent --show-error --location --connect-timeout 10 --max-time 120 \
      --retry 4 --retry-delay 5 --retry-all-errors --output plugin.zip \
      "https://grafana.com/api/plugins/grafana-clickhouse-datasource/versions/4.22.1/download?os=linux&arch=$TARGETARCH" && \
    echo "$sha256  plugin.zip" | sha256sum -c -

FROM grafana/grafana:13.4.1@sha256:5733544633c2af3000acf7cb689848aaa9a87f8562d15e3f27b3f0f1341263a7 AS grafana

# The folders, with their modes made here and not by COPY --chmod=a=rX: BuildKit v0.20.2 reads
# that symbolic mode without its capital X, so a folder inside a copied one loses its x bit and the
# grafana user can't enter it (v0.16.0 refuses the mode, v0.23.2 and later apply it). These
# folders have none inside them today; a dashboard in a folder of its own would. A chmod run
# here is the same on every BuildKit. Files of a person's checkout may be 0600 under a umask of 077.
FROM grafana AS files
USER root
COPY packages/stackr/deploy/grafana/provisioning/datasources /files/provisioning/datasources
COPY packages/stackr/deploy/grafana/provisioning/dashboards /files/provisioning/dashboards
COPY packages/stackr/deploy/grafana/dashboards/stackr /files/dashboards/stackr
COPY packages/artifactr/deploy/grafana/dashboards /files/dashboards/artifactr
COPY packages/reflexr/deploy/grafana/dashboards /files/dashboards/reflexr
RUN chmod -R u=rwX,go=rX /files

FROM grafana
LABEL org.opencontainers.image.source="https://github.com/alexnodeland/lattice"

ENV PROMETHEUS_ADDRESS=prometheus \
    TEMPO_ADDRESS=tempo \
    LOKI_ADDRESS=loki \
    PYROSCOPE_ADDRESS=pyroscope \
    CLICKHOUSE_ADDRESS=clickhouse \
    GF_PATHS_PLUGINS=/usr/share/grafana/plugins-baked \
    GF_PLUGINS_PREINSTALL_DISABLED=true \
    GF_ANALYTICS_REPORTING_ENABLED=false \
    GF_ANALYTICS_CHECK_FOR_UPDATES=false \
    GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES=false \
    GF_NEWS_NEWS_FEED_ENABLED=false
# Outside /var/lib/grafana, so the data volume Compose mounts there doesn't hide it.
USER root
RUN --mount=type=bind,from=clickhouse-plugin,source=/tmp/plugin.zip,target=/tmp/plugin.zip \
    mkdir -p /usr/share/grafana/plugins-baked && \
    unzip -q /tmp/plugin.zip -d /usr/share/grafana/plugins-baked && \
    chmod -R a=rX /usr/share/grafana/plugins-baked && \
    chmod a+x /usr/share/grafana/plugins-baked/grafana-clickhouse-datasource/gpx_clickhouse_linux_*
USER grafana
# Not --link: that would make /var/lib/grafana, Grafana's own, root's.
COPY --from=files /files/provisioning /etc/grafana/provisioning
COPY --from=files /files/dashboards /var/lib/grafana/dashboards
# What Grafana reads, as the user it runs as: every file readable and every folder enterable by
# others than root (this image's find is BusyBox's, which has no -readable).
RUN test -z "$(find /etc/grafana/provisioning /var/lib/grafana/dashboards \( -type d ! -perm -o=x \) -o \( -type f ! -perm -o=r \) | head -5)"
