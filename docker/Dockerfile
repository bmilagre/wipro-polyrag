# WIPRO-Datenbankimage: PostgreSQL 18.4 + pgvector 0.8.2 + pg_search + Apache AGE.
# Gleiches Basisimage wie V1, daher bleibt das bestehende Daten-Volume nutzbar.
# pg_search und AGE werden über shared_preload_libraries geladen (compose.yaml).
# Linux-Container: native Builds für amd64 (Intel/AMD) und arm64 (z. B. Apple Silicon).
FROM pgvector/pgvector:0.8.2-pg18 AS retrieval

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

# AGE wird für die jeweilige Zielarchitektur gegen PostgreSQL 18 gebaut.
FROM retrieval AS age-build

ARG AGE_VERSION=1.7.0
ARG AGE_SHA512=129e64d70ec82e0fb47202145af45915b335048472c9a869129c31e4cb59f15a271a929a36a7abb2822272591e6476786c36908cb35a10cd73f2ecd0a617d3bb

RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends \
      build-essential bison flex curl postgresql-server-dev-18; \
    curl -fsSL --connect-timeout 20 --max-time 180 -o /tmp/age.tar.gz \
      "https://archive.apache.org/dist/age/PG18/${AGE_VERSION}/apache-age-${AGE_VERSION}-src.tar.gz"; \
    echo "${AGE_SHA512}  /tmp/age.tar.gz" | sha512sum -c -; \
    mkdir /tmp/age; \
    tar -xzf /tmp/age.tar.gz -C /tmp/age --strip-components=1; \
    make -C /tmp/age PG_CONFIG=/usr/lib/postgresql/18/bin/pg_config -j2; \
    make -C /tmp/age PG_CONFIG=/usr/lib/postgresql/18/bin/pg_config DESTDIR=/opt/age-install install

FROM retrieval AS v3
COPY --from=age-build /opt/age-install/ /
