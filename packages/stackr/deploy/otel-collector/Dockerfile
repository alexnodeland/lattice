# stackr-otel-collector: the Collector compose.yaml pins, with stackr's configuration in it, for the
# AWS recipe's Fargate task (RFC-0004, ADR-0034), which can't mount a checkout. Built from lattice's
# root (deploy/build-images).
FROM otel/opentelemetry-collector-contrib:0.167.0@sha256:f563e1c93442c64c14b6922c9ec92ef611b74af509987e17014e685d64f2b8d0
LABEL org.opencontainers.image.source="https://github.com/alexnodeland/lattice"

COPY --link --chmod=a=rX packages/stackr/deploy/otel-collector/config.yaml /etc/otelcol-contrib/config.yaml
CMD ["--config=/etc/otelcol-contrib/config.yaml"]
