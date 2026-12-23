# PostgreSQL with pgBackRest, for a single host (RFC-0004): the image compose.yaml pins, which
# scripts/check-config holds this one to, with Alpine's pgbackrest package at a pinned version.
FROM postgres:17.11-alpine@sha256:e5d2edd28b1f8d40a0a6c0c9cdc545b19b56a0d5d88f94bc11a97d970d4700d0

RUN apk add --no-cache pgbackrest=2.58.0-r0
COPY pgbackrest-conf stackr-entrypoint /usr/local/bin/

ENTRYPOINT ["stackr-entrypoint"]
CMD ["postgres"]
