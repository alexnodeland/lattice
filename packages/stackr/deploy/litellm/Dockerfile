# stackr-litellm: the LiteLLM proxy compose.yaml pins, with stackr's configuration in it, for the
# AWS recipe's Fargate task (RFC-0004, ADR-0034). Built from lattice's root (deploy/build-images).
FROM ghcr.io/berriai/litellm-non_root:v1.108.33@sha256:a733a72e11fd4ceafb27c12185723fe4b54c848ff6ba9eac89e3a430db36027a
LABEL org.opencontainers.image.source="https://github.com/alexnodeland/lattice"

COPY --link --chmod=a=rX packages/stackr/deploy/litellm/config.yaml /etc/litellm/config.yaml
# The providers' model groups, which config.yaml includes (ADR-0047).
COPY --link --chmod=a=rX packages/stackr/deploy/litellm/groups/providers.yaml /etc/litellm/groups.yaml
CMD ["--config", "/etc/litellm/config.yaml", "--port", "4000"]
