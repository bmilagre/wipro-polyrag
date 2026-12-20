# Graphen erstellen

Voraussetzung: `DATABASE_URL` zeigt auf die gewünschte WIPRO-Datenbank. Dokumente und Chunks sind bereits importiert, beispielsweise mit [Attributen und Embeddings](extraktion-jsonb-import.md). Ollama stellt `gemma4:e4b` bereit.

## Extrahieren und importieren

Im Repo-Stamm ausführen:

```sh
uv run wipro extract-relations \
  ../wipro-rag-datasets/datasets/redwood-contracts-ext/build/corpus.jsonl \
  --model gemma4:e4b --no-think --output runs/slm-relations-dev/relations.jsonl

uv run wipro init-graph
uv run wipro sync-graph runs/slm-relations-dev/relations.jsonl --dry-run
uv run wipro sync-graph runs/slm-relations-dev/relations.jsonl
```

Die Extraktion verarbeitet den angegebenen Korpus; mit `--doc-id` auf einzelne Dokumente begrenzen (mehrfach möglich). Dafür müssen auch referenzierte Zieldokumente in der Datenbank vorhanden sein. Für jeden neuen Lauf einen neuen Ausgabepfad verwenden. JSONL, Rohantworten und Manifest gemeinsam aufbewahren. Modellrevision, Prompt, Schema und Dateihash werden protokolliert. Dasselbe Modell wie bei der Attributextraktion wählen; eine Übereinstimmung beider Modellrevisionen wird nicht automatisch erzwungen.

`init-graph` ergänzt bei bestehenden Datenbanken die JSONB-Spalte über `database/relations.sql` und erstellt den AGE-Graphen `wipro_knowledge`. Dafür sind Rechte für die AGE-Erweiterung erforderlich. `init-graph` und `sync-graph` benötigen kein Embedding-Modell und berechnen keine neuen Embeddings. Ein anderer Graphname wird bei beiden Befehlen mit `--graph` angegeben.

Vertragsfamilien: `--rule contract-family-v1` leitet DESCRIBES, HAS_PARTY und REFERENCES aus dem Kopf von Verträgen, Nachträgen und Rechnungen ab ([Rechnungen und Vertragsfamilien](extraktion-rechnungen-vertragsfamilien.md), E47).

Versionskanten: `--rule version-edges-v2` löst ausgeführte AMENDS/SUPERSEDES-Aussagen zu ihrem Zieldokument auf und schreibt Datum und `changed_terms` an die Kante ([Versionskanten](extraktion-versionskanten.md), E44, E48). Die frühere Regel `version-edges-v1` ist durch v2 ersetzt und in der CLI nicht mehr wählbar.

Tickets: `--rule ticket-references-v1` verbindet Tickets mit den Dokumenten, deren Kennung sie nennen (E49). Die Regeln des Messstands und die Reihenfolge stehen in der [Reproduktion](reproduktion.md).

## Prüfung und Speicherung

Der separate SLM-Schritt extrahiert die [acht Beziehungstypen](ingestion.md#beziehungstypen-und-pflichtangaben). Die Attributextraktion allein erzeugt keine Graphkanten.

Das Ausgabeformat `relation-output-v2` legt Quell- und Zieltypen je Beziehung fest. Dokumentquellen bezeichnen immer das aktuelle Dokument; Vertragsquellen und Ziele benötigen einen kopierten Namen oder eine Kennung. Widersprüchliche Endpunkte machen das betreffende Fenster unvollständig und blockieren den Import. Das Manifest hält Version und Hash dieses Ausgabeformats fest. Ältere Läufe bleiben lesbar und unterliegen weiterhin den unveränderten Beleg- und Auflösungsregeln.

Bei Vertragsparteien und Produkten kann ein kurzer Modellbeleg um eine explizite Vertragskopfzeile aus demselben Eingabefenster ergänzt werden. Dabei entsteht ein zusammenhängender Originaltextbeleg; das Modellzitat und die verwendete Kopfzeile bleiben nachvollziehbar. Beliebige Erwähnungen im Fliesstext genügen nicht. Mehrere Vertragskennungen im Beleg bleiben prüfpflichtig.

- `documents.relation_candidates`: alle Relationskandidaten mit Prüfung, Modellherkunft, Belegspanne und Chunkreferenzen.
- AGE: durch die Regeln bestätigte Kanten mit stabilen IDs, Rolle, Geltungsbereich, Bedingungen und gegebenenfalls Zeitangaben. Rohdaten und Belege bleiben im Kanten-Payload erhalten.

Dokumentziele werden eindeutig über `doc_id`, Titel oder bestätigte Eigenkennung aufgelöst. Ähnliche Namen genügen nicht. Vertragsknoten benötigen eine explizite Kennung. Vollständige Organisationsnamen mit unterstütztem Rechtsformzusatz werden innerhalb des Entity-Namensraums verbunden; kurze Organisationsnamen und Personen bleiben dokumentbezogen. Standard-Namensraum ist der Graphname, anpassbar mit `--entity-namespace`.

Die Regeln prüfen Originaltext, Richtung, Endpunkttypen und explizite Beziehungshinweise. Rollen, Teiländerungen und Bedingungen bleiben erhalten. Ein blosses gemeinsames Auftreten erzeugt keine Vertrags- oder Produktzuordnung. Datumsangaben werden nur bei eindeutiger Tagesgenauigkeit übernommen; die Bedeutung einschliesslicher Enddaten bleibt für das spätere Retrieval zu berücksichtigen.

## Mehrere Rechner und Fortsetzen

`extract-relations` unterstützt `--shard i/N`, `--workers K` und `--resume` (wiederholt nur unvollständige Dokumente). Ablauf und Zusammenführen: [Extraktion auf mehreren Rechnern](extraktion-verteilt.md).

## Wiederholte Läufe

JSONB und AGE werden für die gesamte Datei atomar aktualisiert. Identische Importe ändern nichts. Der Dry-Run meldet geplante Änderungen ohne Speicherung.

Fehlgeschlagene oder abgeschnittene Extraktionen blockieren die Synchronisierung. Ungeklärte Kandidaten verhindern das Entfernen bisheriger Kanten ihres Quelldokuments; neue bestätigte Kanten können hinzukommen. Ein vollständig geprüfter Lauf ersetzt die bisherigen eigenen Kanten des Dokuments. **Eine gültige leere Relationsliste entfernt diese eigenen Kanten.** Beziehungen anderer Quelldokumente und anderer Importer bleiben erhalten. Nicht mehr verbundene Knoten werden nicht gelöscht.

Die technische Pipeline ist mit PostgreSQL/AGE getestet. Qualität und Abdeckung der Relationsregeln wurden auf den Entwicklungsdaten geprüft ([V3-Entwicklung](v3-entwicklung.md), E44–E49). V3-Retrieval ist umgesetzt und gemessen (E51), die typisierten Filterspalten werden über `project-attributes` befüllt (E41) und im Betrieb gepflegt (E55, [Pflege](pflege.md)).
