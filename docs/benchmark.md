# EnterpriseRAG-Bench herunterladen und importieren

## Downloader und Loader

Der **Downloader** holt Dokumente und Fragen von Hugging Face und legt sie lokal
ab. Er erstellt dabei das JSONL-Format für WIPRO. Er benötigt weder Ollama noch
eine Datenbank und berechnet keine Embeddings.

Der **Loader** ist bei uns `wipro ingest`. Er prüft die Dokumente, übernimmt ihre
Original-IDs und Texte, zerlegt die Texte in Chunks, berechnet lokale Embeddings
und speichert Dokumente und Chunks in PostgreSQL. Erst danach sind die Inhalte
mit `wipro search` durchsuchbar.

```text
Hugging Face → Downloader → corpus.jsonl → Loader → PostgreSQL/pgvector
                         ↘ questions.jsonl → Retrieval-Evaluation
```

## Download

```sh
uv sync --frozen --extra benchmark --extra dev
uv run wipro download-benchmark --out data/enterpriserag-pilot --sample-size 5000
```

Quelle: [onyx-dot-app/EnterpriseRAG-Bench](https://huggingface.co/datasets/onyx-dot-app/EnterpriseRAG-Bench).
Der Downloader bezieht `data/documents/test.parquet`, `data/questions/test.parquet`
und die Dataset-Beschreibung. Er löst die gewünschte Revision zuerst zu einer
festen Commit-ID auf und verwendet dieselbe ID für alle Dateien.

Die Quelldateien umfassen ungefähr **1,4 GB**. Auch ein Pilotlauf lädt den gesamten
Dokumentbestand in den Hugging-Face-Cache: Die Stichprobe verkleinert den Export
und den späteren Embeddingaufwand, nicht den erstmaligen Download. Für Quelldaten,
JSONL-Export und spätere Datenbank ist zusätzlicher Speicherplatz erforderlich.

`--sample-size 5000` bedeutet eine reproduzierbare Hash-Stichprobe mit ungefähr
5'000 Dokumenten **zuzüglich aller referenzierten Gold-Dokumente**, soweit sie
nicht bereits ausgewählt sind. Es ist keine harte Obergrenze. Die Auswahl ist
unabhängig von der Reihenfolge der Dokumente. Ein Pilotlauf ist nicht mit einem
Leaderboardlauf auf dem vollständigen Korpus vergleichbar.

Vollständiger Export einer ausdrücklich festgelegten Revision:

```sh
uv run wipro download-benchmark \
  --revision 69916e31c68aa5963c00248fd7f0bc12d04fd235 \
  --out data/enterpriserag-full
```

Ohne `--revision` wird `main` aufgelöst und die resultierende Commit-ID im
Manifest gespeichert. `--cache-dir data/hf-cache` setzt bei Bedarf einen eigenen
Cachepfad. Einen bestehenden Ausgabeordner überschreibt der Downloader nicht.

## Ausgabedateien

| Datei | Inhalt |
|---|---|
| `corpus.jsonl` | Importierbare Originaltexte, IDs, Titel und Quellmetadaten |
| `questions.jsonl` | V1-Fragen, sämtliche relevanten Dokument-IDs und Referenzantworten |
| `questions.raw.jsonl` | Vollständige ursprüngliche Fragenzeilen |
| `dataset-card.md` | Beschreibung und Lizenzangaben des Datensatzes |
| `manifest.json` | Revision, Auswahlregel, Mengen, Dateihashes und Bibliotheksversionen |

`content` wird unverändert nach `text` abgebildet. Titel werden separat gespeichert.
Auch E-Mails bleiben unverändert; es gibt keine EML-Konvertierung, Headertrennung
oder Entfernung von Antwortketten. `source_type` und andere Quellattribute werden
als `source_metadata` erhalten. V1 verwendet sie nicht zum Filtern oder Ranken.

Fragen mit mehreren Referenzen behalten alle Referenzen. Fehlt ein referenziertes
Dokument, bricht der Export ab, statt Relevanzlabels oder Fragen zu entfernen.
Leere Dokumenttexte bleiben erhalten. Ungültige IDs, doppelte IDs oder nicht
speicherbare Texte werden sichtbar zurückgewiesen.

Fragen der Kategorie `info_not_found` sind als unbeantwortbar markiert. Fragen
der Kategorie `high_level` haben ebenfalls keine konkreten Dokumentreferenzen,
sind deshalb aber nicht unbeantwortbar. Beide Gruppen bleiben im Export;
Recall/MRR sind ohne Relevanzlabels nicht definiert und werden separat gezählt.

## Laden und evaluieren

Zuerst Modell, Tokenizer und eine leere Datenbank gemäss
[V1-Startanleitung](v1-start.md) einrichten:

```sh
uv run wipro preflight
uv run wipro init-db
uv run wipro ingest data/enterpriserag-pilot/corpus.jsonl
uv run wipro search "What are the file upload size limits?"
uv run wipro evaluate data/enterpriserag-pilot/questions.jsonl
```

Pilot und Vollkorpus benötigen getrennte Experimentdatenbanken. Der Import bindet
seinen Bestand an den Hash der gesamten `corpus.jsonl` und die Modellkonfiguration.
Ein identischer Lauf kann nach einem Fehler wiederholt werden. Erfolgreich
importierte Dokumente werden geprüft und übersprungen.

Der Loader validiert JSONL zeilenweise in einem ersten Durchlauf und importiert
in einem zweiten. Er hält nur die ID-Menge sowie jeweils ein Dokument im Speicher.
Hashes vor und nach der Verarbeitung erkennen Änderungen der Eingabedatei;
bei Fehlern bleibt der Bestand für Retrieval gesperrt. Während eines Imports darf
die Quelldatei nicht verändert werden.

## Herkunft und Prüfung

Der Downloader adaptiert das Dataset-Mapping und die Hash-Stichprobe aus
`public_arm/backend/eval/public/fetch_enterpriserag.py`; Lizenz und Herkunft stehen
in [NOTICE.md](../NOTICE.md). Die alte Anpassung an Vespa-Verzeichnisse wird nicht
übernommen. Die Softwarelizenz und die Dataset-Lizenz sind getrennte Regelungen.

Am 20. Oktober 2026 wurden die öffentlichen Hub-Metadaten, die Dataset-Beschreibung
und die echte Tabelle mit 500 Fragen geprüft. Der Export wird mit kleinen
Parquet-Testdaten auf Texttreue, Mehrfachreferenzen, Stichprobenauswahl und
Fehlerbehandlung getestet. Der vollständige Dokumentdownload und ein echter
Embeddinglauf wurden noch nicht ausgeführt.
