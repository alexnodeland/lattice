# stackr-loki: the image compose.yaml pins, with stackr's configuration in it, for the AWS recipe's
# Fargate task (RFC-0004, ADR-0034), which can't mount a checkout. Its storage, a local volume or
# S3, comes from the environment. Built from lattice's root (deploy/build-images).
FROM grafana/loki:3.7.11@sha256:4c86f2ad5003304c8da84d29da2279b04eb999d716f8089c88e4fa4a44b0781e
LABEL org.opencontainers.image.source="https://github.com/alexnodeland/lattice"

COPY --link --chmod=a=rX packages/stackr/deploy/loki/loki.yaml /etc/loki/loki.yaml
CMD ["-config.file=/etc/loki/loki.yaml", "-config.expand-env=true"]
