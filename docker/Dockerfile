# Apache AGE 1.7.0 for PostgreSQL 17 + pgvector.
#
# Image pin decision (verified against Docker Hub API, 2026-08-24):
#   apache/age:release_PG17_1.7.0 does NOT exist. Closest PG17 release tag is
#   apache/age:release_PG17_1.6.0 — pinned below by multi-arch index digest. Recorded in docs/archive/plans/v0.1.md
#   appendix "Image pin"; bump to release_PG17_1.7.x if/when published.
FROM apache/age:release_PG17_1.6.0@sha256:fe8b33905a61549a067f8512808b88011bdcaa82ab65d8788f39fb07a04aa5be

# pgvector via apt (PGDG package). Clean lists to keep the layer thin.
# The base image ships the PGDG source as http:// and has no CA certificates,
# so switching PGDG to https:// before ca-certificates is installed makes the
# first apt-get update fail TLS verification for apt.postgresql.org (apt
# ignores it, but every build log carries the SSL error). Order matters:
# update with the original http sources, install ca-certificates, then switch
# PGDG to https:// and install pgvector over verified TLS, so the build does
# not depend on plain HTTP for the package itself (blocked on some networks).
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates \
    && find /etc/apt -type f \( -name '*.list' -o -name '*.sources' \) \
        -exec sed -i 's#http://apt.postgresql.org#https://apt.postgresql.org#g' {} + \
    && grep -rq 'https://apt.postgresql.org' /etc/apt/sources.list.d/ \
    && apt-get update \
    && apt-get install -y --no-install-recommends postgresql-17-pgvector \
    && rm -rf /var/lib/apt/lists/*
