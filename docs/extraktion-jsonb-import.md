# Extraktionen nach JSONB importieren

Voraussetzung: `DATABASE_URL` zeigt auf die gewünschte PostgreSQL-Datenbank mit dem bestehenden WIPRO-Schema. Extraktionen liegen als `extraction-candidates-v2`-JSONL mit zugehöriger `.manifest.json` vor.

## Zusammen mit Dokumenten und Embeddings

```sh
uv run wipro ingest \
  ../wipro-rag-datasets/datasets/redwood-contracts-ext/build/corpus.jsonl \
  --extractions runs/slm-13-dev/candidates.jsonl
```

Dokument, Chunks, Embeddings und JSONB werden je Dokument gemeinsam gespeichert. Bereits vorhandene Dokumente erhalten die Extraktionen ohne neue Embeddings. Für Korpusdokumente ohne Extraktion bleibt JSONB unverändert. Extraktions-IDs müssen im angegebenen Korpus vorkommen.

## Nachträglich für vorhandene Dokumente

```sh
uv run wipro import-extractions runs/slm-13-dev/candidates.jsonl --dry-run
uv run wipro import-extractions runs/slm-13-dev/candidates.jsonl
```

Dieser Aufruf benötigt weder Ollama noch eine Embedding-Konfiguration. Alle referenzierten Dokumente müssen bereits importiert sein. Die komplette Datei wird in einer Transaktion übernommen; bei einem Fehler wird nichts davon gespeichert.

Identische Importe sind unverändert. Abweichende vorhandene JSONB-Daten werden standardmässig abgelehnt. Bewusst ersetzen:

```sh
uv run wipro import-extractions runs/slm-13-dev/candidates.jsonl --replace
```

Beim gemeinsamen Import entsprechend `--replace-extractions` verwenden. Eine Ersetzung tauscht den bisherigen JSONB-Stand des betroffenen Dokuments aus; es wird keine zusätzliche Historientabelle angelegt. Dokumente ohne Extraktion sind davon nicht betroffen.

## Speicherung

- `documents.extraction_candidates`: alle Modellfunde mit Status, Beleg, Dokument-/Chunk-IDs und stabiler Kandidaten-ID.
- `documents.attributes.values`: ausschliesslich bereits bestätigte Werte, nach Kandidaten-ID geordnet.
- `documents.attributes.provenance`: Modell, Revision, Datei-/Manifest-Hashes und stabile Run-ID. Auch ohne bestätigte Werte bleibt die Herkunft gespeichert.

Das Format heisst `extraction-jsonb-v1`. Bestätigungen werden aus den Kandidaten abgeleitet und gegen `confirmed_attributes` geprüft. Der Import bestätigt keine zusätzlichen Werte und liest keine Gold-Annotationen. Text-Hashes und Belegspannen müssen mit den Originaldokumenten übereinstimmen; gültige Belege werden den überlappenden Chunks zugeordnet. Verworfene Funde ohne gültigen Beleg bleiben als solche nachvollziehbar.

Die vorhandenen Filterspalten wie `document_version`, `valid_from` und `valid_to` sowie AGE-Kanten werden durch diesen Attributimport nicht verändert. Für Beziehungen gibt es die separate [Relationsextraktion und AGE-Synchronisierung](graph-erstellung.md). Die Filterspalten füllt danach `wipro project-attributes` aus den bestätigten Werten ([Bestätigung und Projektion](extraktion-bestaetigung.md), E41).

Nachverarbeitete Dateien wie `final.jsonl` werden ebenfalls unterstützt. Deren Manifestkette muss bis zum ursprünglichen Extraktionslauf auflösbar sein; Originaldatei und Manifeste deshalb mit aufbewahren. Einen abweichenden Manifestpfad über `--manifest` beziehungsweise beim gemeinsamen Import über `--extraction-manifest` angeben.

## Python-Funktion

```python
from pathlib import Path
from wipro.extraction_import import ExtractionRun
from wipro.store import Store

run = ExtractionRun.load(Path("runs/slm-13-dev/candidates.jsonl"))
store = Store(dsn)  # bestehende PostgreSQL-Verbindungszeichenfolge
try:
    result = store.import_extractions(run)  # optional: dry_run=True oder replace=True
finally:
    store.close()
```
