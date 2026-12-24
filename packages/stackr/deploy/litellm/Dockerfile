# stackr-litellm: the LiteLLM proxy compose.yaml pins, with stackr's configuration in it, for the
# AWS recipe's Fargate task (RFC-0004, ADR-0034). Built from lattice's root (deploy/build-images).
FROM ghcr.io/berriai/litellm-non_root:1.110.4@sha256:c626bac46847bc539118c252a63c430728088e1cd0707ca39ff4ed5f7868057a
LABEL org.opencontainers.image.source="https://github.com/alexnodeland/lattice"

COPY --link --chmod=a=rX packages/stackr/deploy/litellm/config.yaml /etc/litellm/config.yaml
# The providers' model groups, which config.yaml includes (ADR-0047).
COPY --link --chmod=a=rX packages/stackr/deploy/litellm/groups/providers.yaml /etc/litellm/groups.yaml
CMD ["--config", "/etc/litellm/config.yaml", "--port", "4000"]
