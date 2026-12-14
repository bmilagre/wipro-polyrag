# WIPRO-Datenbankimage: PostgreSQL 18.4 + pgvector 0.8.2 + pg_search + Apache AGE + pg_cron.
# Gleiches Basisimage wie V1, daher bleibt das bestehende Daten-Volume nutzbar.
# pg_search, AGE und pg_cron werden über shared_preload_libraries geladen (compose.yaml).
# Linux-Container: native Builds für amd64 (Intel/AMD) und arm64 (z. B. Apple Silicon).
# Debian-Codename gepinnt: pg_search-Paket und pgdg-Archiv unten setzen bookworm voraus.
# 0.8.2-pg18-bookworm = bisheriges 0.8.2-pg18 (Index-Digest sha256:42e7f6b4e1ec…, geprüft 14.12.2026).
FROM pgvector/pgvector:0.8.2-pg18-bookworm AS retrieval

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

# AGE und pg_cron werden für die jeweilige Zielarchitektur gegen PostgreSQL 18 gebaut.
FROM retrieval AS ext-build

ARG AGE_VERSION=1.7.0
ARG AGE_SHA512=129e64d70ec82e0fb47202145af45915b335048472c9a869129c31e4cb59f15a271a929a36a7abb2822272591e6476786c36908cb35a10cd73f2ecd0a617d3bb
ARG PG_CRON_VERSION=1.6.7
ARG PG_CRON_SHA256=d950bc29155f31017567e23a31d268ff672e98276c0e9d062512fb7870351f03

# Header exakt auf die Serverversion des Basisimages pinnen: neuere postgresql-server-dev-18
# (z. B. 18.7) erzeugen Bibliotheken mit Symbolen, die der 18.4-Server nicht kennt
# (AGE: undefined symbol heap_datum_check). Ältere Versionen liegen nur noch im pgdg-Archiv.
RUN set -eux; \
    pg_version="$(dpkg-query -W -f='${Version}' postgresql-18)"; \
    echo "deb [ signed-by=/usr/local/share/keyrings/postgres.gpg.asc ] http://apt-archive.postgresql.org/pub/repos/apt bookworm-pgdg-archive main" \
      > /etc/apt/sources.list.d/pgdg-archive.list; \
    apt-get update; \
    apt-get install -y --no-install-recommends \
      build-essential bison flex curl "postgresql-server-dev-18=${pg_version}"; \
    curl -fsSL --connect-timeout 20 --max-time 180 -o /tmp/age.tar.gz \
      "https://archive.apache.org/dist/age/PG18/${AGE_VERSION}/apache-age-${AGE_VERSION}-src.tar.gz"; \
    echo "${AGE_SHA512}  /tmp/age.tar.gz" | sha512sum -c -; \
    mkdir /tmp/age; \
    tar -xzf /tmp/age.tar.gz -C /tmp/age --strip-components=1; \
    make -C /tmp/age PG_CONFIG=/usr/lib/postgresql/18/bin/pg_config -j2; \
    make -C /tmp/age PG_CONFIG=/usr/lib/postgresql/18/bin/pg_config DESTDIR=/opt/ext-install install; \
    curl -fsSL --connect-timeout 20 --max-time 180 -o /tmp/pg_cron.tar.gz \
      "https://github.com/citusdata/pg_cron/archive/refs/tags/v${PG_CRON_VERSION}.tar.gz"; \
    echo "${PG_CRON_SHA256}  /tmp/pg_cron.tar.gz" | sha256sum -c -; \
    mkdir /tmp/pg_cron; \
    tar -xzf /tmp/pg_cron.tar.gz -C /tmp/pg_cron --strip-components=1; \
    make -C /tmp/pg_cron PG_CONFIG=/usr/lib/postgresql/18/bin/pg_config -j2; \
    make -C /tmp/pg_cron PG_CONFIG=/usr/lib/postgresql/18/bin/pg_config DESTDIR=/opt/ext-install install

FROM retrieval AS v3
COPY --from=ext-build /opt/ext-install/ /
