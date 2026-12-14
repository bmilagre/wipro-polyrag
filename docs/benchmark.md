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

## Vergleichsdesign

V1: reine Vektorsuche mit pgvector als Hauptbaseline. V2: BM25 + Vektorsuche mit RRF als ergänzende starke Baseline. V3: strukturierte Dokumentattribute aus JSONB + Apache AGE + Vektorsuche als untersuchter Ansatz. Der primäre wissenschaftliche Vergleich ist V1 vs V3; V2 wird ergänzend ausgewertet. Alle Varianten verwenden denselben eingefrorenen Korpus, dieselben Chunks und Testfragen und liefern Text-Chunks mit stabilen `doc_id`/`chunk_id`. V1/V2 verwenden keine strukturierten Zeit-/Attributfilter oder Graphbeziehungen. Für TF1 wird eine geeignete manuell annotierte Stichprobe aus diesem Bestand separat festgelegt; sie vergleicht GLiNER v2.5 beziehungsweise GLiNER2 plus GLiREL mit einem SLM. Zeitliche Zusatzfälle werden getrennt ausgewiesen; siehe [Evaluation](evaluation.md).

## Festgelegter Suchkorpus für den Hauptvergleich

Gemäss [E24](evaluation.md#gemeinsamer-suchkorpus-e24) umfasst der geplante
gemeinsame Suchbestand exakt 50'000 EnterpriseRAG-Dokumente plus 75 Dokumente
aus Redwood 0.3.0. Von den 50'000 sind 794 benötigte Referenzdokumente
verbindlich enthalten: 722 aus Original-Relevanzlabels und 72 weitere aus den
F-/Z-Zuordnungen. Die übrigen 49'206 werden deterministisch per Hash ausgewählt.

Dieser Bestand wird aus dem vorhandenen bereinigten Vollkorpusexport abgeleitet.
Ein erneuter Download ist dafür nicht nötig. Der bestehende Downloader mit
`--sample-size 50000` erzeugt noch nicht genau diesen Versuchsbestand: Er nutzt
eine ungefähre Schwellenstichprobe und nimmt die zusätzlichen F-/Z-Referenzen
nicht automatisch als Pflichtmenge auf. Die konkrete Auswahlroutine und ihr
Manifest sind noch umzusetzen; die folgenden Downloadbeispiele beschreiben die
bisherigen allgemeinen Exportmöglichkeiten.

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

### Bekannte Datenfehler: doppelte IDs und NUL-Zeichen

Der geprüfte Datensatz enthält auch unterschiedliche Dokumente mit derselben ID.
Standardmässig bricht der Export dabei ab. Für einen ausdrücklich bereinigten
Experimentbestand kann folgende Auswahlregel verwendet werden:

```sh
uv run wipro download-benchmark --out data/enterpriserag-pilot --sample-size 5000 \
  --duplicate-policy keep-first --nul-policy quarantine
```

`--duplicate-policy keep-first` übernimmt pro ID die erste Zeile der festgelegten
Datensatzrevision unverändert. Weitere abweichende Zeilen mit dieser ID werden
einschliesslich Originaltext in `duplicate-conflicts.jsonl` dokumentiert. Die
Reihenfolge ist eine technische Auswahlregel, kein Nachweis fachlicher Gültigkeit.
`is_gold_document` kennzeichnet Konflikte mit Relevanzreferenzen; deren Bedeutung
muss vor einer Evaluation geprüft werden.

PostgreSQL kann NUL-Zeichen in Textfeldern nicht speichern. `--nul-policy quarantine`
legt betroffene Originaldatensätze in `quarantined-documents.jsonl` ab und nimmt
sie nicht in den Retrievalbestand auf. Es werden keine Zeichen aus Originaltexten
entfernt. Fehlt dadurch eine von einer Frage referenzierte Quelle, bricht der Export
weiterhin ab. Die Quelldateien im Cache bleiben unverändert.

Das Manifest protokolliert beide Regeln und die betroffenen Mengen. Ein so
veränderter Bestand wird nicht als unveränderter Vollkorpus ausgewiesen. Für den
Vergleich V1/V2/V3 müssen alle Varianten denselben exportierten Bestand nutzen.

Ohne `--sample-size 5000` wird dieselbe Bereinigung auf sämtliche eindeutigen IDs
angewendet. Die Beispiele ohne Bereinigungsoptionen oben zeigen den strikten
Modus und können beim vorhandenen Datenfehler abbrechen.

## Ausgabedateien

| Datei | Inhalt |
|---|---|
| `corpus.jsonl` | Importierbare Originaltexte, IDs, Titel und Quellmetadaten |
| `questions.jsonl` | V1-Fragen, sämtliche relevanten Dokument-IDs und Referenzantworten |
| `questions.raw.jsonl` | Vollständige ursprüngliche Fragenzeilen |
| `dataset-card.md` | Beschreibung und Lizenzangaben des Datensatzes |
| `manifest.json` | Revision, Auswahlregel, Mengen, Dateihashes und Bibliotheksversionen |
| `duplicate-conflicts.jsonl` | Weitere Originalvarianten bei ID-Konflikten, Auswahl und Goldstatus |
| `quarantined-documents.jsonl` | Originaldatensätze mit nicht speicherbarem NUL-Text |

`content` wird unverändert nach `text` abgebildet. Titel werden separat gespeichert.
Auch E-Mails bleiben unverändert; es gibt keine EML-Konvertierung, Headertrennung
oder Entfernung von Antwortketten. `source_type` und andere Quellattribute werden
als `source_metadata` erhalten. V1 verwendet sie nicht zum Filtern oder Ranken.

Fragen mit mehreren Referenzen behalten alle Referenzen. Fehlt ein referenziertes
Dokument, bricht der Export ab, statt Relevanzlabels oder Fragen zu entfernen.
Leere Dokumenttexte bleiben erhalten. Wiederholt die Quelle dieselbe ID mit
vollständig identischem Text, Titel und Metadaten, wird das Dokument einmal
exportiert. Das Manifest zählt solche Zeilen als `identical_duplicate_rows`
und enthält die Zahl eindeutiger IDs unter `source_unique_documents`.
`source_documents` bezeichnet weiterhin sämtliche Quellzeilen einschliesslich
Dubletten. Unterschiedliche Inhalte unter derselben ID werden auch ausserhalb
einer Stichprobe ohne ausdrückliche Auswahlregel mit `Conflicting source document ID` zurückgewiesen.
Ungültige IDs und nicht speicherbare Texte führen ebenfalls zum Abbruch.

Nach einem Exportfehler kann derselbe Downloadbefehl erneut ausgeführt werden.
Bereits vollständig im Hugging-Face-Cache vorhandene Dateien werden wiederverwendet.
Die Windows-Warnung zu fehlenden Symlinks betrifft den Speicherbedarf des Caches;
sie verursacht keinen Fehler wegen doppelter Dokument-IDs.

Der Ordnername `enterpriserag-pilot` begrenzt die Datenmenge nicht. Ohne
`--sample-size` wird der vollständige Korpus exportiert.

### Fortschritt nach dem Download

Die Hugging-Face-Anzeige `Download complete` meldet nur das Ende des Downloads.
Anschliessend liest WIPRO alle Parquet-Dokumente, erstellt JSONL-Dateien und
berechnet Prüfsummen. Erst `Export fertig` bedeutet, dass dieser Befehl
abgeschlossen ist. Auch bei einer Stichprobe werden alle Quellzeilen gelesen,
um die Auswahl zu treffen, ID-Konflikte zu erkennen und Gold-Dokumente zu erhalten.

Der Downloader meldet nun die einzelnen Phasen, die gelesenen Zeilen, die Zahl
geschriebener Dokumente und den Fortschritt grosser Prüfsummen. Diese Meldungen
erscheinen auf stderr; die abschliessende JSON-Zusammenfassung bleibt auf stdout.
Bei grossen Dateien kann auch das erste Lesen eines Parquet-Blocks dauern.

Der ältere Stand zeigte während dieser lokalen Verarbeitung keine Ausgabe.
Ein stilles Terminal war deshalb allein noch kein Beleg für einen Stillstand.
Der vollständige lokale Export benötigte beim geprüften Lauf etwa 43 Sekunden;
andere Hardware, Datenträger oder Virenscanner können die Verarbeitung verlängern.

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

Für einen bereits exportierten Vollkorpus und eine eingerichtete Datenbank:

```sh
uv run wipro ingest data/enterpriserag-full/corpus.jsonl --batch-size 32
```

Standardmässig werden bis zu 64 Dokumente gemeinsam vorbereitet. Deren neue
Chunks füllen dokumentübergreifend Embedding-Anfragen mit bis zu 32 Eingaben.
Beide Grenzen sind einstellbar:

```sh
uv run wipro ingest data/enterpriserag-full/corpus.jsonl --batch-size 32 --document-batch-size 64
```

Die Laufzeitaufteilung und neue Dokumente/Chunks pro Sekunde stehen am Ende in
`ingestion_stats`. Details zum kontrollierten Vergleich mit dem bisherigen Import
stehen unter [Durchsatz und Laufzeit vergleichen](v1-start.md#durchsatz-und-laufzeit-vergleichen).

Der Fortschrittsbalken ist automatisch aktiv. Er zeigt Dokumentzahl, Prozent,
Geschwindigkeit, Laufzeit und Restzeitschätzung. Neu gespeicherte und bereits
vorhandene Dokumente werden getrennt gezählt; zusätzlich wird der aktuelle
Embedding-Batch beziehungsweise der Speichervorgang angezeigt. Die abschliessende
Prüfsumme folgt nach dem Dokumentbalken. Erst `ready: true` bestätigt den Abschluss.
Mit `--no-progress` lässt sich die Anzeige abschalten.

Bei einem Update des Importcodes den laufenden Prozess zuerst beenden und
anschliessend denselben Import erneut starten. Die konkreten Schritte stehen
unter [Aktualisieren und Import fortsetzen](v1-start.md#aktualisieren-und-einen-laufenden-import-fortsetzen).
Für diesen Neustart ist kein erneutes `init-db` erforderlich.

Pilot und Vollkorpus benötigen getrennte Experimentdatenbanken. Der Import bindet
seinen Bestand an den Hash der gesamten `corpus.jsonl` und die Modellkonfiguration.
Ein identischer Lauf kann nach einem Fehler wiederholt werden. Erfolgreich
importierte Dokumente werden geprüft und übersprungen.

Der Loader validiert JSONL zeilenweise in einem ersten Durchlauf und importiert
in einem zweiten. Er hält die ID-Menge und eine begrenzte Gruppe vorbereiteter Dokumente im Speicher.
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
Fehlerbehandlung getestet.

Am 21. Oktober 2026 wurde auch der vollständige Dokumentexport der Revision
`69916e31c68aa5963c00248fd7f0bc12d04fd235` mit `keep-first` und `quarantine`
geprüft: 511'962 Quellzeilen, 511'958 eindeutige IDs, vier widersprüchliche
ID-Dubletten und 37 wegen NUL-Text ausgeschlossene Dokumente. Exportiert wurden
511'921 Dokumente und sämtliche 500 Fragen. Einer der vier ID-Konflikte betrifft
eine Gold-ID; diese Quelle ist vor der Bewertung der zugehörigen Fragen zu prüfen (geprüft am
14.12.2026, siehe [Gold-ID-Konflikt](v1-baseline.md#gold-id-konflikt-und-sensitivität)).
Ein echter Embeddinglauf wurde damit noch nicht durchgeführt.
