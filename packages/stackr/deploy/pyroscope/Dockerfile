# stackr-pyroscope: the image compose.yaml pins, with stackr's configuration in it, for the AWS recipe's
# Fargate task (RFC-0004, ADR-0034), which can't mount a checkout. Its storage, a local volume or
# S3, comes from the environment. Built from lattice's root (deploy/build-images).
FROM grafana/pyroscope:2.5.1@sha256:ffa320ec820b7d0b3c4f043d50c322172a7efad3c66a2eb3e2b3d18b9f58ecbd
LABEL org.opencontainers.image.source="https://github.com/alexnodeland/lattice"

COPY --link --chmod=a=rX packages/stackr/deploy/pyroscope/config.yaml /etc/pyroscope/config.yaml
CMD ["-config.file=/etc/pyroscope/config.yaml", "-config.expand-env=true"]
