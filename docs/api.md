# HTTP-API für einen Such-Agenten (`wipro serve`)

`wipro serve` stellt die Polyglot-Persistence-Datenbasis (PostgreSQL JSONB, `pgvector`, ParadeDB BM25 und Apache AGE) über eine einfache, lokale HTTP/JSON-Schnittstelle bereit, ohne die Evaluationspipeline (`wipro evaluate`, `scripts/run_evaluation.py`) zu verändern.

## Starten

```sh
DATABASE_URL=postgresql://wipro:<passwort>@127.0.0.1:55432/wipro_v3 \
  uv run wipro serve --host 127.0.0.1 --port 8080
```

Wichtige Optionen:

- `--host` / `--port`: Bind-Adresse (Standard `127.0.0.1:8080`)
- `--slm-model` / `--answer-model`: lokales Ollama-Modell (Standard `gemma4:e4b`), beim ersten V3-/Antwortaufruf geprüft
- `--no-graph`: V3 ohne AGE-Graphsuche (entspricht Ablation A2)
- `--no-interval-filter`: V3 ohne Intervallfilter (entspricht Ablation A1)
- `--no-answer`: deaktiviert `--answer` auf `/search`

Katalog (Dokumentnamen, Kunden, Graph-Entitäten) und Vertragsparteien für V3 lädt `serve` beim ersten
V3-Aufruf. Vor jeder V3-Anfrage vergleicht er die Schreibzähler von `documents` und den Graphtabellen
(`pg_stat_user_tables`); nach `ingest`, `import-extractions` oder `sync-graph` lädt er beide neu, ohne
Neustart. `wipro evaluate` lädt sie wie bisher einmal pro Lauf.

## Endpunkte

| Methode & Pfad | Zweck |
|---|---|
| `GET /health` | Status, `config_id`, verfügbare Varianten und Modellkonfiguration |
| `GET /openapi.json` | Kurzes OpenAPI-3.1-Schema vom Server; die vollständige Spezifikation mit Antwortschemas liegt in [openapi.yaml](openapi.yaml) |
| `POST /search` | Retrieval (`v3` als Standard, oder `v1`, `v2`, `bm25`) und optionale Antwortgenerierung |
| `GET /documents` | Strukturierte Suche über bestätigte Dokumentfelder (`document_type`, `document_form`, `document_identifier`, `customer`, `validity_status`, `valid_on`, `limit`, `offset`) |
| `GET /documents/{doc_id}` | Strukturiertes Dokument (JSONB-Attribute, bestätigte Felder, Graph-Nachbarn aus AGE, Originaltext) |

## Ablauf einer Anfrage

```mermaid
sequenceDiagram
    autonumber
    participant A as Such-Agent
    participant API as wipro serve
    participant O as Ollama
    participant PG as PostgreSQL (JSONB, pgvector, pg_search, AGE)

    A->>API: POST /search {query, variant, as_of, answer}
    alt variant = v3
        API->>O: Anfrage interpretieren (gemma4:e4b)
        API->>PG: Entitäten auflösen (Katalog aus JSONB und AGE)
        API->>PG: Graphsuche, bis 3 Hops (Cypher)
        API->>PG: Ausschlussfilter (Partei, Gültigkeit, Entwurf, Versionen)
    end
    API->>O: Frage einbetten (embeddinggemma), ausser bm25
    API->>PG: Ranking (Cosine, BM25 oder RRF)
    PG-->>API: bis zu 5 Chunks
    opt answer = true
        API->>O: Antwort mit Zitaten [S1]–[S5]
    end
    API-->>A: hits (+ v3_summary, answer)
```

Die API ist nur lesend. Der Datenbestand wird offline mit der `wipro`-CLI aufgebaut (`ingest`,
`import-extractions`, `project-attributes`, `sync-graph`). Bei V3 trägt jeder Treffer `source`:
`graph` (aus der Graphsuche) oder `all_admissible` (Auffüllen aus allen zulässigen Dokumenten,
Rangfolge A' in [v3-retrieval.md](v3-retrieval.md)).

## Beispiele

### 1. Suche mit V3 und belegter Antwort

```sh
curl -sS -X POST http://127.0.0.1:8080/search \
  -H 'Content-Type: application/json' \
  -d '{"query":"Which H100 rate applies to Nimbusforge?","variant":"v3","as_of":"2026-06-15","answer":true}'
```

Antwortfelder (Auszug):

- `hits`: bis zu 5 Chunks mit `chunk_id`, `doc_id`, `chunk_text`, `source` (`graph` / `all_admissible`)
- `v3_summary`: kompakte Entscheidungszusammenfassung (`intent`, `organizations`, `candidates`, `exclusions`, `fallback`); mit `"include_details": true` wird zusätzlich das vollständige `v3`-Protokoll zurückgegeben
- `answer`: Antwort mit Quellenkennungen `[S1]…[S5]` aus dem gemeinsamen Antwortmodul (`answer_generation.py`)

### 2. Strukturierte Dokumentabfrage

```sh
curl -sS "http://127.0.0.1:8080/documents?document_type=colocation_agreement&valid_on=2026-05-07&limit=10"
curl -sS "http://127.0.0.1:8080/documents/<doc_id>?include_text=false"
```
