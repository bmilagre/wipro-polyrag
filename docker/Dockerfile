# WIPRO-Datenbankimage: PostgreSQL 18.4 + pgvector 0.8.2 (V1) + pg_search (V2/BM25).
# Gleiches Basisimage wie V1, daher bleibt das bestehende Daten-Volume nutzbar.
# pg_search muss über shared_preload_libraries geladen werden (siehe compose.yaml).
# Linux-Container: native Builds für amd64 (Intel/AMD) und arm64 (z. B. Apple Silicon).
FROM pgvector/pgvector:0.8.2-pg18

ARG PG_SEARCH_VERSION=0.26.3
ARG PG_SEARCH_SHA256_AMD64=7a3429c998e2bfd8f12b025ff7fc13b02060b3ec96ed2dd416f04713d40a3714
ARG PG_SEARCH_SHA256_ARM64=ab554b531d1e1d644a1d0a6e75eda06ffbb3448ad19502b8ff584ba1e0bd0433

RUN set -eux; \
    arch="$(dpkg --print-architecture)"; \
    case "$arch" in \
      amd64) pg_search_sha256="$PG_SEARCH_SHA256_AMD64" ;; \
      arm64) pg_search_sha256="$PG_SEARCH_SHA256_ARM64" ;; \
      *) echo "Nicht unterstützte Architektur für pg_search: $arch" >&2; exit 1 ;; \
    esac; \
    apt-get update; \
    apt-get install -y --no-install-recommends ca-certificates curl; \
    curl -fsSL -o /tmp/pg_search.deb \
      "https://github.com/paradedb/paradedb/releases/download/v${PG_SEARCH_VERSION}/postgresql-18-pg-search_${PG_SEARCH_VERSION}-1PARADEDB-bookworm_${arch}.deb"; \
    echo "${pg_search_sha256}  /tmp/pg_search.deb" | sha256sum -c -; \
    apt-get install -y --no-install-recommends /tmp/pg_search.deb; \
    rm /tmp/pg_search.deb; \
    apt-get purge -y --auto-remove curl; \
    rm -rf /var/lib/apt/lists/*
