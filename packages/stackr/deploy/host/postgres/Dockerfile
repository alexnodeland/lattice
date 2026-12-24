# PostgreSQL with pgBackRest, for a single host (RFC-0004): the image compose.yaml pins, which
# scripts/check-config holds this one to, with Alpine's pgbackrest package at a pinned version.
FROM postgres:17.12-alpine@sha256:84962f84a57fd2e6333de040999ad81cb6497e10bbf428579955fec06c5db325

RUN apk add --no-cache pgbackrest=2.60.1-r0
COPY pgbackrest-conf stackr-entrypoint /usr/local/bin/

ENTRYPOINT ["stackr-entrypoint"]
CMD ["postgres"]
