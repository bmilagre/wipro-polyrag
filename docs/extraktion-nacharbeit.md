# Nacharbeit des Modal-Hauptlaufs: Übergabe an den Agenten

Der Lauf `full-e24-v2b` hat alle 256 Shards mit beiden Extraktionsschritten abgearbeitet. Für 761 von 50.281 Dokumenten bleiben 766 Nacharbeitsaufgaben offen: 489 Attribute und 277 Beziehungen. Fünf Dokumente sind in beiden Gruppen. Es geht um 770 fehlgeschlagene Textfenster: 489 Attributfenster und 281 Beziehungsfenster.

Die Unterlagen sind vorbereitet, noch nicht fachlich geprüft. Es gab keinen Datenbankimport. Die ursprünglichen Ausgaben behalten ihren bisherigen Vollständigkeitsstatus.

Nachtrag: Die Nacharbeit ist abgeschlossen und zusammen mit dem Hauptlauf importiert (E40, `runs/nacharbeit-20261119-review/`).

## ZIP übernehmen und prüfen

Bruno übergibt `nacharbeit-20261119.zip` separat. Dokumenttexte, Rohantworten und Kandidaten gehören zum ZIP und werden nicht in Git eingecheckt. Die festgelegten Prüfsummen und Mengen stehen in [der Übergabedatei](manifeste/nacharbeit-20261119.json).

Im Projektverzeichnis mit Python 3.11 oder neuer, ohne Modal-Zugang und ohne Modellserver:

```bash
python3 scripts/verify_nacharbeit.py /pfad/zur/nacharbeit-20261119.zip
```

Erwartet wird `status: verified_not_reviewed`, mit 761 Dokumenten, 766 Aufgaben und 770 Fenstern. Das Skript prüft die ZIP-Prüfsumme, alle Paketdateien, Aufgaben-IDs, Originaltexte, Fensterpositionen und Einzelpakete. Es entpackt nichts und ruft kein Modell auf. `verified_not_reviewed` bestätigt die Übertragung und Struktur, keine fachliche Freigabe.

Danach das ZIP unter `runs/` entpacken. Es enthält bereits den Ordner `nacharbeit-20261119/`:

```bash
mkdir -p runs
unzip /pfad/zur/nacharbeit-20261119.zip -d runs/
python3 scripts/verify_nacharbeit.py runs/nacharbeit-20261119
```

Unter Windows kann derselbe Prüfbefehl mit `python` ausgeführt und das ZIP per Explorer nach `runs` entpackt werden. Die Dateien bleiben gemäß `.gitignore` lokal.

## Inhalt des Pakets

- `START-HIER.md` und `INDEX.md`: Einstieg und Links zu allen 761 Dokumentpaketen.
- `faelle/<doc_id>.json`: vollständiges Originaldokument, offene Aufgaben, bisherige Ergebniszeilen, fehlgeschlagene Fenster und deren unveränderte Rohantworten.
- `dokumente.jsonl`: die 761 Originaldokumente im Korpusformat.
- `nacharbeit.jsonl`: 766 Aufgaben mit stabilen `case_id`-Werten und dem ursprünglichen Queue-Eintrag.
- `ORIGINAL-NACHARBEIT.json`: ursprüngliche Nacharbeitsliste.
- `MODELLEINSTELLUNGEN.json`, `PRUEFBERICHT.json`, `PAKET-MANIFEST.json`: Laufkonfiguration, Prüfungen und Datei-Prüfsummen.

`start`/`end` sind Python-Zeichenpositionen im unveränderten Originaltext; `end` ist exklusiv. Fensterindizes sind nullbasiert, Dateizeilen einsbasiert. Ein fehlgeschlagenes Beziehungsfenster kann eine Antwort und einen zusätzlichen Fehlereintrag mit denselben Positionen haben. Diese Einträge gehören zum selben Fenster.

Das ZIP reicht für Prüfung und Vorbereitung gezielter Wiederholungen der markierten Fenster. Es enthält **nicht** den vollständigen Bestand aller 50.281 Dokumente und 512 Ausgabedateien. `artifacts_relative_to_runs` verweist auf den vollständigen Originaldownload unter `runs/full-e24-v2b/`; diese Verweise sind ohne zusätzlichen Download nicht auflösbar. Die betroffenen Ergebniszeilen und fehlgeschlagenen Rohantworten sind bereits im Paket enthalten.

Der Vollbestand liegt zusätzlich im Modal-Workspace des Projekts (`<workspace>`), Volume `wipro-e24`, unter `/runs/full-e24-v2b/`. Für ein späteres Zusammenführen des gesamten Bestands wird dieser separate Originaldownload benötigt. Zugangsdaten werden nicht über das Repository verteilt.

Das im ZIP enthaltene `vorbereiten.py` dokumentiert die ursprüngliche Erstellung auf Brunos Mac. Es benötigt den vollständigen Korpus, den Originaldownload und die dortige eingefrorene Codekopie. Für die Übernahme durch den Kollegen ist ausschließlich `scripts/verify_nacharbeit.py` der Einstieg.

## Modell und Herkunft

Der Hauptlauf nutzte `google/gemma-4-E4B-it`, Revision `4ecc2ba63bcac23ba4a767fc87025b1450f84c9c`, vLLM 0.33.0/BF16, unter dem Namen `gemma4:e4b`. Ausgangscode: Commit `33f442a8eb4f43bd6aa967956952c427e5ceaa3f`. Die Prozessor- und Prompt-Prüfsummen stehen im Paket.

Attributprofil: `slm-v3-v1`, 13 Felder. Beziehungen: acht Typen, Ausgabeformat `relation-output-v3`. Fenster: 384 Wörter mit 64 Wörtern Überlappung; Temperatur 0, Seed 0, Kontext 8192. Antwortgrenzen im Hauptlauf: 1024 für Attribute und 4096 für Beziehungen, `think=false`.

Ein lokales Ollama-`gemma4:e4b` kann quantisiert sein und ist damit nicht automatisch identisch mit vLLM/BF16. Vor Wiederholungen tatsächlichen Digest, Laufzeitumgebung und Optionen erfassen. Abweichende Wiederholungen als eigenen Nacharbeitslauf aufbewahren; nicht als unveränderten ursprünglichen Modal-Lauf ausgeben.

Bei den Attributprofil-Prüfsummen gibt es eine belegte Byte-Abweichung: Shards 1–206 enthalten die CRLF-Version derselben JSON-Datei, Shards 207–256 die LF-Version. Der Inhalt ist identisch; die ursprünglichen Prüfsummen bleiben erhalten. Die Importprüfung kann diese Unterschiede weiterhin ablehnen. Dieses Übergabepaket löst keinen Merge oder Import aus.

## Auftrag zum Einfügen beim Agenten

```text
Bearbeite die Nacharbeit des Modal-Laufs full-e24-v2b anhand von
 docs/extraktion-nacharbeit.md und dem separat übergebenen ZIP.

1. Prüfe das Paket mit scripts/verify_nacharbeit.py. Lies anschließend
   START-HIER.md, MODELLEINSTELLUNGEN.json und PRUEFBERICHT.json im Paket.
2. Ordne die 766 Aufgaben anhand der konkreten Rohantworten ein.
   Prüfe insbesondere JSON-Abbruch, protokolliertes length, ungültige
   Relationseinträge und Wiederholungen/Whitespace. Ein Fehler bedeutet
   nicht automatisch, dass das Dokument fachlich keine Ergebnisse hat.
3. Bereite gezielte Wiederholungen nur der fehlgeschlagenen Fenster vor.
   Verwende unser Gemma-Modell und die ursprünglichen Prompts/Profile als
   Ausgangspunkt. Prüfe und protokolliere tatsächlichen Modelldigest,
   Revision, Quantisierung, Code, Optionen und jede bewusste Änderung.
   Nutze die Originaltexte und Fensterpositionen unverändert.
4. Erhalte Originalpaket und Originalergebnisse. Schreibe Prüfungen und
   neue Versuche in einen separaten Ordner, z.B.
   runs/nacharbeit-20261119-review/. Führe dort ein fortsetzbares Journal
   je case_id und Fenster: pending, running, resolved oder blocked,
   mit Fehlergrund, Modellkonfiguration und Pfaden zu jeder Rohantwort.
   running nach einem Abbruch gilt nicht als erfolgreich erledigt.
5. Prüfe neue Ausgaben mit den passenden Extraktions-/Relationsschemas
   und der Quellenbindung. Erfinde oder ergänze keine fehlenden Inhalte.
   Bewahre gültige bestehende Ergebnisse; jede Ersetzung muss auf einen
   konkreten Fall und Versuch zurückführbar sein. Markiere eine Aufgabe
   nur dann resolved, wenn alle betroffenen Fenster erfolgreich geprüft
   wurden. Technisch gültige Kandidaten sind noch keine fachliche Wahrheit.
6. Liefere eine kurze Übersicht: erledigt, weiterhin offen, Gründe,
   Konfigurationsänderungen und Speicherorte. Keine DB-Imports und kein
   automatischer Gesamtlauf. Kostenpflichtige Cloudläufe brauchen einen
   ausdrücklich beauftragten Kostenrahmen. Keine Zugangsdaten oder
   Dokumenttexte in Git einchecken.

Beginne mit Paketprüfung und Fehleranalyse. Leite daraus die konkrete
lokale Wiederholungsstrategie ab; starte keinen erneuten 256-Shard-Lauf.
```

Eine spätere Übernahme der Nacharbeit in den Gesamtbestand braucht eine gesonderte, nachvollziehbare Zusammenführung mit Vollständigkeitsprüfung. Dieses PR stellt die Übergabe und Paketprüfung bereit, keinen automatischen Reparatur- oder Importprozess.
