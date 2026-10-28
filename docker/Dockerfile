# WIPRO-Datenbankimage: PostgreSQL 18.4 + pgvector 0.8.2 (V1) + pg_search (V2/BM25).
# Gleiches Basisimage wie V1, daher bleibt das bestehende Daten-Volume nutzbar.
# pg_search muss über shared_preload_libraries geladen werden (siehe compose.yaml).
FROM pgvector/pgvector:0.8.2-pg18

ARG PG_SEARCH_VERSION=0.26.3
ARG PG_SEARCH_SHA256=7a3429c998e2bfd8f12b025ff7fc13b02060b3ec96ed2dd416f04713d40a3714

RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends ca-certificates curl; \
    curl -fsSL -o /tmp/pg_search.deb \
      "https://github.com/paradedb/paradedb/releases/download/v${PG_SEARCH_VERSION}/postgresql-18-pg-search_${PG_SEARCH_VERSION}-1PARADEDB-bookworm_amd64.deb"; \
    echo "${PG_SEARCH_SHA256}  /tmp/pg_search.deb" | sha256sum -c -; \
    apt-get install -y --no-install-recommends /tmp/pg_search.deb; \
    rm /tmp/pg_search.deb; \
    apt-get purge -y --auto-remove curl; \
    rm -rf /var/lib/apt/lists/*
