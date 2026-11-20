# E24-Extraktion: Modal-Lauf plus Nacharbeit zusammenführen

Stand: 21.11.2026. Entscheidung [E40](entscheidungen.md). Ausgangslage und Übergabepaket: [Nacharbeit](extraktion-nacharbeit.md), Hauptlauf: [Modal](extraktion-modal.md).

## Ausgangslage

Der Modal-Lauf `full-e24-v2b` (vLLM 0.33.0, `google/gemma-4-E4B-it` BF16, Revision `4ecc2ba6…`) hat alle 50'281 Dokumente verarbeitet. Bei 761 Dokumenten sind Fenster fehlgeschlagen:

| Job | Dokumente | Fenster | Zustand im Modal-Lauf |
|---|---:|---:|---|
| Attribute | 489 | 489 | Zeile vorhanden, Funde des fehlgeschlagenen Fensters fehlen (bei einem einzigen Fenster: keine Kandidaten) |
| Beziehungen | 277 | 281 | Zeile `complete: false`; 167 von 256 Shards dadurch unvollständig |

Fünf Dokumente sind in beiden Gruppen. Ohne Nacharbeit sind die Beziehungen nicht importierbar (`sync-graph` lehnt unvollständige Läufe ab), und 489 Dokumente hätten keine oder zu wenige Attribute.

## Entscheidung

Importiert wird der Modal-Lauf **plus** die Nacharbeit. Für die 761 betroffenen Dokumente ersetzt der geprüfte Nacharbeitsdatensatz die Modal-Zeile. Damit stammen bei rund 1.5 % der Dokumente die zuvor fehlgeschlagenen Fenster aus einer anderen Laufzeit (Ollama, quantisiert). Alle übrigen Fenster und Dokumente sind unveränderte Modal-Ergebnisse. Die Regel „Modal und Ollama nie mischen“ ([Modal](extraktion-modal.md)) gilt weiterhin für den Vergleichslauf `full-e24-v2b-onprem`; diese Ausnahme ist bewusst, auf die Nacharbeit beschränkt und pro Dokument nachvollziehbar.

Alternative „nur Modal“: rein vLLM/BF16, aber 489 Dokumente ohne vollständige Attribute und kein Beziehungsimport ohne Codeänderung. Verworfen.

## Nacharbeitslauf (20.11.2026)

| Punkt | Wert |
|---|---|
| Gerät | Laptop RTX 3060 (6 GB) |
| Laufzeit | Ollama 0.40.16, `gemma4:e4b` Q4_K_M, Digest `dc35e8d9c6061baa6f0fa870975ab6932e2542b579b13ea0f199fa4bb7300c9c` (identisch mit dem Registry-Tag `gemma4:e4b` und den On-Prem-Shards) |
| Code | `scripts/nacharbeit_review.py`, Profil `nacharbeit-v1` |
| Änderungen gegenüber Modal | Attribute: `maxLength` für kopierte Texte im JSON-Schema (`document_type` 200, sonst 300 Zeichen), Antwortgrenze 2048 statt 1024. Beziehungen: Prompt, Schema und Grenze 4096 unverändert |
| Eingaben | Originaltexte und Fensterpositionen aus dem Paket, unverändert |
| Ergebnis | 766 von 766 Aufgaben `resolved`, 0 `blocked`; 54 Beziehungsfenster offline neu geparst (`reparse`), 716 Fenster neu gerechnet |
| Dauer | ca. 1.5 h; alle Antworten mit `done_reason: stop` (Attribute ca. 150–250, Beziehungen ca. 1500–2200 Tokens) |

BF16 über Ollama (`gemma4:e4b-it-bf16`, 16 GB) wurde nicht verwendet: passt nicht in 6 GB VRAM. Die Ergebnisse haben den Status `resolved_not_reviewed`: technisch geprüft (Schema, Quellenbindung, Regeln), fachlich nicht freigegeben.

Stichprobe (24 Werte von Hand gegen den Quelltext): alle Belegspannen exakt, Werte plausibel. Schwachpunkt ist `document_type`: korrekte Labels werden verworfen, weil das Label nicht im Text steht, und angenommene Werte sind oft kopierte Textausschnitte. Das Muster besteht bereits im Modal- und On-Prem-Lauf und ist keine Folge der Nacharbeit.

## Zusammenführen

`run_shards.py merge` lehnt diesen Lauf aus zwei dokumentierten Gründen ab: Die Labels-Pack-Prüfsumme unterscheidet sich zwischen Shard 1–206 (CRLF, `a90f2f…`) und 207–256 (LF, `16b50a…`), und 167 Beziehungs-Shards sind unvollständig. Dafür gibt es `scripts/merge_nacharbeit.py`:

```bash
uv run python scripts/merge_nacharbeit.py runs/full-e24-v2b --job attributes
uv run python scripts/merge_nacharbeit.py runs/full-e24-v2b --job relations
```

Voraussetzungen: `runs/full-e24-v2b/` (Originaldownload, gegen `FINAL-DOWNLOAD-MANIFEST.json` geprüft), `runs/nacharbeit-20261119/` (Paket) und `runs/nacharbeit-20261119-review/` (Journal, Konfiguration, `ergebnisse/`).

Das Skript prüft und bricht sonst ab:

- jede Shard-Ausgabe gegen ihr Manifest; gleiche Konfiguration aller Shards;
- Labels-Pack: nur die CRLF- und LF-Form der Pack-Datei dieses Checkouts; das Manifest nennt dann beide Varianten (`labels_pack_sha256_variants`) statt einer Prüfsumme;
- jede Ersetzung gegen die Paketaufgabe (Dokument, Text-Hash, Shard), gegen den Digest der ursprünglichen Modal-Zeile und gegen das Journal (Aufgabe `resolved` mit genau diesen Versuchen);
- jede Aufgabe hat eine Ersetzung, jede Ersetzung eine Aufgabe; danach sind alle Beziehungsdokumente vollständig.

Ausgabe je Job unter `runs/full-e24-v2b/<job>/merged/`:

| Datei | Inhalt |
|---|---|
| `candidates.jsonl` / `relations.jsonl` | 50'281 Zeilen; 489 bzw. 277 aus der Nacharbeit (mit Feld `nacharbeit`), sonst Modal unverändert |
| `*.manifest.json` | Konfiguration des Modal-Laufs, `nacharbeit` (Anzahl, Ollama-Modell mit Digest, Profil, Prüfsummen von Review-Konfiguration, Paket und Ersetzungsliste), `nul_repairs`, Verweis auf `shards.json` |
| `nacharbeit-ersetzungen.json` | pro Dokument: Fall, Shard, Versuche, Modell je Versuch, Digest der Modal-Zeile und der Ersetzung |
| `shards.json` | die 256 Shard-Ausgaben mit Manifest- und Ausgabeprüfsummen |

Die Shardliste steht in `shards.json` (per Prüfsumme im Manifest gebunden), weil beide Importe das Manifest in jedes Dokument kopieren: Mit der Liste wären es rund 75 KB pro Dokument (≈ 3.8 GB), so 5.6 KB (Attribute) bzw. 3.4 KB (Beziehungen).

### NUL-Zeichen

PostgreSQL-JSONB kann kein NUL speichern. Im Korpus gibt es keins; das Modell hat aber in einem Modal-Dokument (`dsid_3b4aba67cea243faaeb0be8ae6a1ab24`, Shard 2) den wörtlichen Text `\u0000` aus einem Chat als echtes NUL ausgegeben. Der Kandidat (`document_type`) ist bereits `rejected`. Ohne Reparatur scheitert der gesamte Attributimport (eine Transaktion). Das Skript ersetzt NUL **nur** in bereits verworfenen Kandidaten durch U+FFFD und listet jede Ersetzung mit dem Digest des Originalkandidaten unter `nul_repairs`; jedes andere NUL bricht ab. Der wörtliche Text `\u0000` als Ersatz scheidet aus, weil die NUL-Prüfung des Imports auch ihn ablehnt.

## Prüfung ohne Datenbank (21.11.2026)

Auf dem Laptop mit `data/search-corpus-e24-v2/corpus.jsonl`:

- Attribute: Nachverarbeitung wie dokumentiert (`role-context-v1`, `supersedes-trigger-v1`, danach `date-cue-v1`). `ExtractionRun.load` und `validate_corpus` für `merged` und `final`: 50'281 Dokumente, Text-Hashes und Belegspannen stimmen. Herkunft: `gemma4:e4b`, Revision `vllm:google/gemma-4-E4B-it@4ecc2ba6…`, Manifestkette 3.
- Beziehungen: `RelationRun.load`: 50'281 Dokumente, alle vollständig, keine Text-Hash-Abweichung zum Korpus.

Nicht geprüft (braucht die Datenbank): Chunk-Zuordnung der Belege und Endpunktauflösung im Graph. Das zeigt der `--dry-run` auf dem Server.

## Import auf dem Server

Den Ordner `runs/full-e24-v2b/` (mit `merged/`, `rules/`, `final/`) und das Skript auf den Server bringen, oder das Zusammenführen dort mit denselben drei Ordnern wiederholen (deterministisch, gleiche Prüfsummen). Dann:

```bash
C=data/search-corpus-e24-v2/corpus.jsonl; R=runs/full-e24-v2b/attributes
uv run python scripts/postprocess_candidates.py $R/merged/candidates.jsonl $C \
  --rule role-context-v1 --rule supersedes-trigger-v1 --output $R/rules/candidates.jsonl
uv run python scripts/postprocess_candidates.py $R/rules/candidates.jsonl $C \
  --rule date-cue-v1 --output $R/final/candidates.jsonl
uv run wipro import-extractions $R/final/candidates.jsonl --dry-run
uv run wipro import-extractions $R/final/candidates.jsonl
uv run wipro sync-graph runs/full-e24-v2b/relations/merged/relations.jsonl --dry-run
uv run wipro sync-graph runs/full-e24-v2b/relations/merged/relations.jsonl
```

Die Nachverarbeitung entfällt, wenn `rules/` und `final/` mitkopiert werden. Vorhandene, abweichende JSONB-Extraktionen werden nur mit `--replace` ersetzt.

## Für den Bericht

- Die Extraktion beruht für 49'520 Dokumente vollständig auf vLLM/BF16; bei 761 Dokumenten (1.5 %) stammen die zuvor fehlgeschlagenen Fenster aus Ollama/Q4_K_M mit Profil `nacharbeit-v1`. Ollama und vLLM liefern ähnliche, nicht identische Ergebnisse ([Modal](extraktion-modal.md)).
- Ursache der Ausfälle: Tokenlimit bei kopierten Textausschnitten (Attribute) und Whitespace-Schleifen in der vLLM-JSON-Grammatik (Beziehungen); 54 Beziehungsfenster nur wegen eines wörtlichen Zeilenumbruchs im JSON-String.
- Eine NUL-Reparatur in einem verworfenen Kandidaten; kein angenommener Kandidat betroffen.
- Alle Kandidaten bleiben unbestätigt (`candidate`/`rejected`); keine fachliche Freigabe durch die Nacharbeit.
