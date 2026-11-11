# V1, V2 und BM25 auf dem gemeinsamen Suchkorpus E24-v2

Stand: 11.11.2026. Laufordner unter `results/server-runs/*-20261111-*`.
Baseline-Messung für den Hauptvergleich (E24, E32, E35). Kein abschliessendes Ergebnis:
V3, die Antwortgenerierung und die eingefrorene Testkonfiguration fehlen noch.

## Bestand und Provenienz

| Punkt | Wert |
|---|---|
| Datenbank | `wipro_v3` auf dem Projektserver (PostgreSQL 18.4, pgvector 0.8.2, pg_search 0.26.3, AGE 1.7.0, keine GPU) |
| Korpus | E24-v2: 50'000 EnterpriseRAG-Dokumente (E31-Auswahl, identisch mit E24) und 281 Redwood-0.4.0-Dokumente, insgesamt 50'281; Manifest [search-corpus-e24-v2.json](manifeste/search-corpus-e24-v2.json) |
| Korpus-SHA-256 (`corpus.jsonl`) | `91ee5827902f70505a745e9e01bc4c042c289cefc2ebc3bfb732b3da9bec7f2b` |
| Chunks | 160'186 kopiert + 2'443 neu eingebettete EnterpriseRAG-Chunks + 281 Redwood-Chunks |
| Embedding-Konfiguration | `config_id 91d23770…` (embeddinggemma, 768 Dimensionen, 500/100 Tokens `cl100k_base`) |
| BM25 | `config_id cd0baefa…`, an denselben Korpus-Hash gebunden |
| Code | `a4e6229` (`feat/corpus-extension`) |

**Embeddings.** Die Embeddings der 50'000 EnterpriseRAG-Dokumente stammen aus der
Vollkorpus-Datenbank `wipro` (Ollama 0.40.7) und wurden mit `scripts/reuse_embeddings.py`
übernommen; 448 Dokumente und alle Redwood-Dokumente wurden auf dem Server mit Ollama
0.40.13 eingebettet. Der reguläre Import hat jedes übernommene Dokument gegen die Korpusdatei
geprüft (Text, Metadaten, neu berechnete Chunk-IDs). Für 2'443 Chunks, die in beiden
Versionen vorliegen, beträgt der Kosinus mindestens 0.999956 (Median 0.999993). Die
Abfragen laufen mit Ollama 0.40.13, wie bei den Vollkorpus-Läufen vom 29.10.2026.

## Originalbenchmark (500 Fragen, 470 mit Relevanzlabels)

Recall@5 und MRR@5 über `relevant_doc_ids`; Latenz pro Frage (Retrieval).

| Variante | Recall@5 | MRR@5 | Latenz Median | p95 |
|---|---:|---:|---:|---:|
| V1 Vektor | 0.658 | 0.621 | 0.66 s | 0.74 s |
| V2 BM25 + Vektor (RRF) | 0.739 | 0.725 | 0.69 s | 0.77 s |
| BM25 allein | 0.741 | 0.724 | 0.02 s | 0.02 s |

Zum Vergleich V1 auf dem Vollkorpus (29.10.2026): Recall@5 0.477, Median 5.4 s. Der
Unterschied geht auf den kleineren Suchraum zurück; der Vollkorpuslauf ist keine
unmittelbare Baseline (E32).

## Redwood 0.4.0 (296 Fragen)

Über `relevant_doc_ids` (Muss und Darf): V1 0.701 / MRR 0.719, V2 0.687 / 0.631,
BM25 0.628 / 0.481. Massgeblich ist die Muss-/Darf-nicht-Auswertung unten.

## Fachliche und zeitliche Quellenwahl (Testkatalog)

`scripts/evaluate_testkatalog.py`: Recall@5 nur über Muss-Dokumente; Zeitlich@5 und
Fachlich@5 = mittlere Anzahl Darf-nicht-Dokumente im Kontext; „mit ungültigem“ = Anteil der
Fragen mit mindestens einem Darf-nicht-Dokument; Dokumente dedupliziert.

### Redwood, Test (11 Szenarien, 245 Fragen)

| Klasse | n | Recall@5 V1 / V2 / BM25 | Zeitlich@5 V1 / V2 / BM25 | Fachlich@5 V1 / V2 / BM25 | mit ungültigem V1 / V2 / BM25 |
|---|---:|---|---|---|---|
| Z1 | 32 | 0.81 / 0.72 / 0.56 | 2.25 / 2.69 / 2.47 | 0.06 / 0.00 / 0.00 | 100 % / 94 % / 91 % |
| Z2 | 124 | 0.90 / 0.86 / 0.77 | 1.94 / 2.06 / 2.11 | 0.10 / 0.03 / 0.00 | 95 % / 90 % / 87 % |
| Z3 | 32 | 0.88 / 0.75 / 0.72 | 2.22 / 2.31 / 2.38 | 0.06 / 0.00 / 0.03 | 100 % / 91 % / 94 % |
| W | 7 | 0.29 / 0.36 / 0.50 | 0.00 / 0.00 / 0.71 | 0.00 / 0.00 / 0.00 | 0 % / 0 % / 71 % |
| F | 25 | 0.88 / 0.60 / 0.40 | 0.96 / 0.80 / 1.12 | 0.24 / 0.00 / 0.08 | 72 % / 48 % / 60 % |
| K | 25 | 0.96 / 0.92 / 0.88 | 0.04 / 0.04 / 0.04 | 0.16 / 0.12 / 0.00 | 12 % / 12 % / 4 % |

### Redwood, Entwicklung (Nimbusforge, Kaldera; 51 Fragen)

| Klasse | n | Recall@5 V1 / V2 / BM25 | Zeitlich@5 V1 / V2 / BM25 |
|---|---:|---|---|
| Z1 | 6 | 0.83 / 0.83 / 0.83 | 2.50 / 3.33 / 3.17 |
| Z2 | 26 | 0.88 / 0.88 / 0.85 | 2.35 / 2.38 / 2.42 |
| Z3 | 10 | 0.90 / 0.90 / 0.80 | 2.10 / 2.40 / 2.30 |
| W | 2 | 0.50 / 0.00 / 0.50 | 0 / 0 / 0 |
| F | 4 | 0.75 / 0.75 / 0.50 | 2.25 / 2.25 / 3.00 |
| K | 3 | 1.00 / 1.00 / 1.00 | 0 / 0 / 0 |

### EnterpriseRAG-Annotationen (F-01–F-30, Z1-01–Z1-19)

| Klasse | n | Recall@5 V1 / V2 / BM25 | Zeitlich@5 V1 / V2 / BM25 | Fachlich@5 V1 / V2 / BM25 | mit ungültigem V1 / V2 / BM25 |
|---|---:|---|---|---|---|
| F | 30 | 0.92 / 0.90 / 0.85 | 0.07 / 0.07 / 0.07 | 0.53 / 0.43 / 0.57 | 40 % / 27 % / 37 % |
| Z1 | 19 | 0.63 / 0.84 / 0.95 | 0.58 / 0.63 / 0.74 | 0.00 / 0.00 / 0.00 | 58 % / 63 % / 74 % |

## Einordnung

- **Zeitliche Gültigkeit ist die Lücke der Baselines.** Bei Redwood-Z-Fragen enthält der
  Kontext aller drei Varianten in 87–100 % der Fragen mindestens ein zeitlich ungültiges
  Dokument, im Mittel etwa zwei der fünf Treffer. Das ist der Bereich, den V3 adressiert (H1).
- **Muss-Recall ist hoch**, die Baselines finden die richtige Version meist, aber zusammen
  mit veralteten oder noch nicht gültigen Versionen.
- **V2 und BM25** sind auf dem Originalbenchmark besser als V1, auf Redwood schlechter: Die
  Redwood-Dokumente einer Zeitachse teilen Vertragsnummern und Begriffe, die lexikalische
  Suche trennt die Versionen kaum.
- **W** (Widerspruch, 7 Testfragen): Ticket und Vertrag werden selten zusammen gefunden; nur
  deskriptiv auswertbar.
- **K** (Kontrollgruppe): hoher Recall, kaum ungültige Dokumente.
- Fragen derselben Zeitachse sind nicht unabhängig; die Testfragen stammen aus elf
  Szenarien eines Generators. Die Zahlen sind beschreibend; ein Unsicherheitsverfahren wird
  vor der Hauptmessung festgelegt.
- Die Testfälle sind bekannt (Erstellung und Prüfung durch das Projektteam); die
  Testkonfiguration ist noch nicht eingefroren.
