# V1: erster Retrieval-Benchmarklauf

Stand: 27.10.2026. Lokaler Laufordner: `runs/v1-20261027-142756`.
Dies ist ein erster Ausgangswert, keine abschliessende Evaluation der Forschungsfrage.

## Daten und Provenienz

EnterpriseRAG-Bench, Revision `69916e31c68aa5963c00248fd7f0bc12d04fd235`.
Der Export berücksichtigt alle eindeutigen Quell-IDs, hält bei vier widersprüchlichen
ID-Dubletten jeweils die erste Fassung und schliesst 37 Dokumente wegen NUL-Zeichen
aus. Daher kein unveränderter vollständiger Originalkorpus: 511.962 Quellzeilen,
511.958 eindeutige IDs, 511.921 exportierte Dokumente. Das Manifest bezeichnet
`full_unique_id_selection=true`, jedoch `full_corpus=false`.

Der Nutzer hat nach SQL-Dump-Übertragung folgende DB-Abfrage zurückgemeldet:
511.921 Dokumente, 1.659.617 Chunks, `corpus_ready=true` und Korpus-SHA-256
`0ace0e3947f08cfbe89bfb2fb0cd8088586c5dc02aec927b1c6fda5613f90588`.
Anzahl und gespeicherter Importhash entsprechen dem Exportmanifest. Das ist keine
erneute unabhängige Prüfung sämtlicher DB-Texte und Vektoren nach dem Restore.

Die hier analysierten Fragen und Konfliktdatei stimmen byteweise mit den im
Exportmanifest angegebenen SHA-256-Prüfsummen überein. Alle 500 Ergebnis-IDs passen
zu den 500 Frage-IDs, jede Frage enthält fünf Treffer. Einzelmetriken wurden aus
Gold-IDs und Treffern neu berechnet und stimmen mit den gespeicherten Werten überein.

## Aufbau und Durchführung

V1 verwendet EmbeddingGemma mit 768 Dimensionen, Chunking 500 Tokens mit 100 Tokens
Überlappung (`cl100k_base`) und exakte pgvector-Cosine-Suche. Abgerufen werden fünf
Chunks, nicht fünf unterschiedliche Dokumente. Keine strukturierten Fach-/Zeitfilter,
kein Graph, kein Reranking und keine Antwortgenerierung in diesem Evaluationsbefehl.

Dokumentembeddings wurden laut Laufwarnung mit Ollama 0.40.7 erstellt; Queries
mit 0.40.11. Alle übrigen Manifestfelder wurden vom laufenden Code als gleich
akzeptiert. Das vollständige Preflight und der tatsächliche Code-Commit befinden
sich im lokalen Laufordner; sie wurden hier nicht als Dateien übermittelt. Frühere
Chat-Preflights werden nicht als Ersatz für das tatsächliche Laufmanifest verwendet.
Runtime-Äquivalenz ist nicht nachgewiesen; spätere Varianten auf derselben
Query-Runtime vergleichen. Das DB-Manifest wurde nicht überschrieben.

Aufruf: `uv run wipro evaluate data/enterpriserag-full/questions.jsonl`.
Exit-Code laut Nutzer: 0. stdout wurde in `retrieval.jsonl`, stderr in
`evaluation.log` gespeichert. Das übermittelte Log enthält 500 identische
Versionswarnungen und keine weiteren Meldungen.

## Definitionen und Resultate

Recall@5: Anzahl unterschiedlicher gefundener Gold-Dokument-IDs in den ersten fünf
Chunks geteilt durch die Anzahl unterschiedlicher erwarteter IDs. MRR@5: Kehrwert
des ersten relevanten Chunkrangs, sonst 0. Aggregation als Mittel über Fragen.
Die 10 High-Level- und 20 Info-Not-Found-Fragen haben keine Dokumentlabels und
werden nicht als Recall 0 oder 1 gewertet. Enthaltungsqualität wird nicht gemessen.

| Fragetyp | n | Recall@5 | MRR@5 |
|---|---:|---:|---:|
| Basic | 175 | 55,43 % | 0,4114 |
| Semantic | 125 | 22,40 % | 0,1483 |
| Intra-Document Reasoning | 40 | 62,50 % | 0,4988 |
| Project Related | 40 | 40,92 % | 0,6863 |
| Constrained | 30 | 75,00 % | 0,7289 |
| Conflicting Info | 20 | 52,50 % | 0,5167 |
| Completeness | 20 | 29,72 % | 0,6875 |
| Miscellaneous | 20 | 95,00 % | 0,8750 |
| Gesamt mit Labels | 470 | 47,73 % | 0,4285 |

199 Fragen erreichen Recall 1, 60 einen partiellen Recall und 211 Recall 0.
Bei 159/500 Fragen treten mehrere Chunks derselben Quelle auf; durchschnittlich
werden 4,552 unterschiedliche Dokumente geliefert. Das ist kein Fehler des
Chunkretrievals, begrenzt aber die Quellenbreite bei festem k.

Median der protokollierten Queryzeit: 3,977 s; p95: 6,171 s (lineare Interpolation),
Mittel: 4,318 s, Minimum: 3,474 s, Maximum: 20,336 s. Summe: 2.158,777 s
(ca. 35 min 59 s). Die Messung umfasst Queryembedding und Store-Suche samt
Verifikation; sie misst keine Antwortgenerierung und nicht die gesamte Prozesszeit.
Es gibt nur einen Lauf, keine getrennten Warm-/Kaltmessungen oder Wiederholungen.

## Gold-ID-Konflikt und Sensitivität

Betroffen ist `qst_0413`, Gold-ID `dsid_6df52fdb96ae4edcb76464738bca3340`.
Zwei unterschiedliche Quellfassungen teilen die ID; die Frage führt dieselbe ID
zweimal auf. Der Export behält die erste Fassung. Der Evaluator dedupliziert
korrekt nach ID und vergibt Recall/MRR 1, was die inhaltliche Richtigkeit der
gewählten Fassung nicht belegt. Ein Textvergleich mit der behaltenen Fassung
stand aus (nachgeholt, siehe unten). Die beiden Quellfassungen wurden nicht als zwei Dokumente bewertet.

Zusätzliche Sensitivitätsrechnung, ohne Änderung der ursprünglichen Messung:
469 auswertbare Fragen ohne qst_0413, Recall@5 0,4761430940535418,
MRR@5 0,42725657427149966. Dies ist eine transparent ausgewiesene Zusatzanalyse,
kein stilles Entfernen eines unerwünschten Testfalls.

**Textvergleich (14.12.2026).** Verglichen wurden im lokalen Export (Revision `69916e31…`) die
behaltene Fassung aus `corpus.jsonl` (Quellzeile 189'418, SHA-256 `51868205c18f…`) und die
verworfene aus `duplicate-conflicts.jsonl` (Quellzeile 191'030, SHA-256 `17f5e84408c4…`) mit
`qst_0413` in `questions.jsonl` (`conflicting_info`). Es ist dasselbe Jira-Ticket in zwei Ständen:

| Angabe | verworfene Fassung | behaltene Fassung |
|---|---|---|
| Wartefrist vor dem Löschen | 72h | 5 Arbeitstage („updated from 72h per infra manager guidance“) |
| Freigabe | nur Cost-Ops (Priya Desai); Frage nach Infra-Manager offen | Cost-Ops und Infra-Manager (Kommentar Nina Hwang, 2026-03-06) |
| Monatliche Kosten | ~$1.2k | ~$0.9k („down from initial ~$1.2k estimate“) |
| Gesicherte Volumes | vol-0a1b2c3d | vol-0a1b2c3d und vol-0d9e8f7a |

Referenzantwort und `answer_facts` passen zur **verworfenen** Fassung (72h, ~$1.2k, keine
Infra-Manager-Freigabe, nur vol-0a1b2c3d). Für das Retrieval ändert das nichts (gleiche ID). Eine
Antwort, die sich korrekt auf die behaltene Fassung stützt, widerspricht aber der Referenz
(„must not claim an infra manager explicitly approved“). `qst_0413` ist weder in der Stichprobe
noch in der Kalibrierung der Antwortbewertung (E56); betroffen ist nur die automatische und die
offizielle Bewertung, mit höchstens einer von 500 Fragen je Variante.

## Interpretation und Grenzen

Semantisch umformulierte Fragen sind im vorliegenden Lauf schwach: 97/125 haben
keinen Goldtreffer. Ursachen sind noch ungeklärt. Project Related und Completeness
zeigen häufig einen frühen ersten Treffer, aber unvollständige Quellenabdeckung.
Constrained ist mit Recall 75 % bereits vergleichsweise stark. Daraus folgt noch
kein Vorteil von V3 und keine Aussage zur Qualität jedes extrahierten Attributs.

26 Fragen erwarten mehr als fünf verschiedene Quellen; Recall 1 ist bei fünf
Chunks dort prinzipiell unmöglich. k=5 bleibt der geplante Hauptvergleich; ein
Lauf mit höherem k ist als Zusatzexperiment zu kennzeichnen. Kein direkter
Leaderboardvergleich: Datenbehandlung, Retrievalbudget, Modelle und Metriken
müssen übereinstimmen, was hier nicht gegeben ist. Zeitliche Gültigkeit und
Antwortqualität wurden nicht separat evaluiert.

Die beobachteten Testresultate dürfen nicht für fortlaufende Parameteroptimierung
mit anschliessender Behauptung unabhängiger Testleistung verwendet werden.
Entwicklungsfragen und verbleibende Testfragen beziehungsweise zusätzliche
Validierung vor weiterer Variantenoptimierung explizit festlegen.

## Dateien und Reproduktion

`results/v1-20261027-142756/` enthält die berechnete Analyse, Fragetyp-CSV und das
übermittelte Exportmanifest. Rohresultate, Fragebestand und Logs bleiben im
lokalen `runs/`- beziehungsweise `data/`-Verzeichnis erhalten; deren zwei
Analyse-Eingabehashes stehen in `analysis.json`. Vor langfristiger Archivierung
auch Preflight, tatsächlichen Lauf-Codecommit, Hardware und Konfiguration ohne
Zugangsdaten sichern. Die Dateien allein sind kein erneuter DB-Benchmarklauf.

Aus dem Repository-Stamm, ausschliesslich Auswertung vorhandener Dateien:

```sh
python3 scripts/summarize_retrieval.py \
  runs/v1-20261027-142756/retrieval.jsonl \
  data/enterpriserag-full/questions.jsonl \
  --out results/v1-20261027-142756
```

## Einordnung und Textvorschläge für den Bericht

### Kapitel 4: Methoden – Versuchsaufbau und Metriken

Die Vektor-Baseline wird anhand eines eingefrorenen Exports von EnterpriseRAG-Bench
untersucht. Alle Varianten sollen denselben Korpus, dieselben Chunks und Fragen
sowie ein vergleichbares Kontextbudget verwenden. Recall@5 und MRR@5 werden anhand
der Dokumentreferenzen unter den ersten fünf Chunktreffern berechnet. Fragen ohne
Dokumentreferenzen sind von diesen Metriken ausgeschlossen. Die Ergebnisse eines
Fragetypvergleichs werden getrennt ausgewiesen. Die Extraktionsqualität benötigt
eine eigenständige Bewertung und wird durch Retrievalmetriken nicht nachgewiesen.

### Kapitel 5: Realisierung – V1-Pipeline und Experimentprotokollierung

Der implementierte V1-Pfad umfasst Korpusimport, Chunking, lokale Embeddingbildung,
Speicherung in PostgreSQL/pgvector und exakte Cosine-Suche. Die Datenbank wurde auf
einem anderen Rechner erstellt und per SQL-Dump übertragen. Der gespeicherte
Korpus-Hash und die Dokumentanzahl wurden mit dem Exportmanifest abgeglichen.
Eine reine Ollama-Runtimeabweichung wird für Retrieval protokolliert zugelassen;
Import und übrige Manifestfelder bleiben strikt geprüft. Ergebnisse werden pro
Frage mit Quellen-IDs, Treffern, Laufzeit und Konfigurations-ID gespeichert.

### Kapitel 6: Validation und Evaluation – erster V1-Ausgangswert

Im ersten Lauf wurden 500 Fragen ausgeführt. Für die 470 Fragen mit
Dokumentreferenzen ergaben sich ein mittlerer Recall@5 von 47,73 % und eine MRR@5
von 0,4285. Der Recall war bei semantischen Fragen mit 22,40 % deutlich niedriger
als bei eingeschränkten Fragen mit 75,00 %. Bei dokumentübergreifenden Aufgaben
war die Quellenabdeckung trotz häufig früher relevanter Treffer begrenzt. Die
mediane Abfragezeit betrug 3,98 s, das 95. Perzentil 6,17 s. Die Werte stammen aus
einem einzelnen Lauf ohne Antwortgenerierung. Eine Runtimeabweichung sowie ein
ungeklärter Gold-ID-Konflikt werden als Einschränkungen ausgewiesen. Ohne die
betroffene Frage beträgt der Recall 47,61 % und die MRR 0,4273. Die Messung bildet
einen Ausgangswert für spätere Variantenvergleiche, keinen Nachweis eines V3-Vorteils.

### Anhang / digitale Beilage

Vollständige Fragetyp-Tabelle, Datenrevision und Bereinigungsregeln, Formeln,
Laufmanifest, Befehle, Codeversion, Prüfsummen und Verweise auf archivierte
Einzelergebnisse. Die Ergebnisinterpretation gehört in Kapitel 6, nicht nur in
den Anhang. Die genaue Gliederung an die aktuelle Berichtsvorlage anpassen.

## Quellen

- Projektcode: `src/wipro/evaluation.py`, `src/wipro/cli.py`, `src/wipro/store.py`.
- Übermittelte Dateien: retrieval.jsonl, evaluation.log, questions.jsonl,
  manifest.json und duplicate-conflicts.jsonl.
- Nutzerbestätigung der lokalen SQL-Prüfung im Projektgespräch vom 27.10.2026.
- Benchmark: https://github.com/onyx-dot-app/EnterpriseRAG-Bench
