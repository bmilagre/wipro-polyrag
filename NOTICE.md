# Herkunft und Nutzung

Teile dieser Implementierung basieren auf `public_arm` von Samuel Paul,
Copyright (c) 2026, bereitgestellt als `public_arm.zip`.

SHA-256 des erhaltenen Archivs:
`1589d9cac76f500272043888a141838703761aa3002d9f7acebbd8aa9b00a6a9`

- `src/wipro/tokens.py`: aus `backend/app/rag/tokens.py` übernommen.
- `src/wipro/chunking.py`: Fensterverfahren aus `backend/app/rag/chunker.py`
  angepasst; exakte Quelltextspannen, Unicode-Grenzen und stabile IDs ergänzt.
- `src/wipro/embedding.py`: Ollama-Client aus `backend/app/rag/embedder.py`
  als Grundlage; Einzel- und Batchaufrufe mit lokaler Tokenlimitprüfung,
  Runtime-Tokenabgleich, Modellbindung und strikter Validierung ergänzt.
- `src/wipro/benchmark.py`: Dataset-Mapping und Hash-Stichprobe aus
  `backend/eval/public/fetch_enterpriserag.py` adaptiert. Originaltexte und IDs
  bleiben erhalten; Export als JSONL mit Revision und Dateihashes ergänzt.

Die Original-Lizenz liegt unverändert in
[licenses/public_arm-LICENSE.txt](licenses/public_arm-LICENSE.txt).
Sie erlaubt Nutzung, Kopie und Änderungen für Lehre, Studium und Forschung
innerhalb der HSLU. Dieses abgeleitete Projekt wird nicht als Open Source
freigegeben. Die Beschränkungen der ursprünglichen Lizenz sind zu beachten.

Vespa, Reranker und die Agentenlogik wurden für V1 nicht übernommen.
Abhängigkeiten und Modelle unterliegen ihren jeweiligen eigenen Lizenzen.

# Fremdkomponenten, Modelle und Datensätze

Stand: 08.12.2026. Die Spalte „Beleg“ nennt, woher die Lizenzangabe stammt. Angaben
mit „laut Projektseite“ bzw. „laut Modellkarte“ sind weder im Repo noch in lokal
vorhandenen Metadaten belegt und **vor einer Weitergabe zu prüfen**. Die Tabellen ersetzen
keine Lizenztexte; massgeblich sind die Lizenzen der jeweiligen Projekte. Keine der
Komponenten ist im Repo enthalten; sie werden beim Bauen, bei `uv sync` oder über Ollama bzw.
Hugging Face bezogen.

## Datenbank und Laufzeit

| Komponente | Version | Lizenz | Beleg | Nutzung |
|---|---|---|---|---|
| PostgreSQL | 18.4 (Basisimage `pgvector/pgvector:0.8.2-pg18`) | PostgreSQL License | `/usr/share/doc/postgresql-18/copyright` im Image | Datenbankserver |
| pgvector | 0.8.2 | PostgreSQL License | `/usr/share/doc/pgvector/LICENSE` im Image | Vektorspeicher und exakte Cosine-Suche |
| ParadeDB `pg_search` | 0.26.3 | **AGPL-3.0-or-later** | `/usr/share/doc/postgresql-18-pg-search/copyright` im Image | BM25 für V2 |
| Apache AGE | 1.7.0 | Apache-2.0 | laut Projektseite (Quellpaket von archive.apache.org, Lizenztext nicht ins Image installiert) | Graph für V3 |
| pg_cron | 1.6.7 | PostgreSQL License | laut Projektseite (aus dem Quellarchiv gebaut, Lizenztext nicht ins Image installiert) | Zeitsteuerung der Pflege (E55) |
| Ollama | Messung 0.40.13 | MIT | laut Projektseite | lokale Laufzeit für Embedding-, Interpretations- und Antwortmodell |
| vLLM | 0.33.0 | Apache-2.0 | laut Projektseite | nur im Modal-Extraktionslauf (`scripts/modal_extract.py`), keine Abhängigkeit des Pakets |

Image und Versionen: [docker/Dockerfile](docker/Dockerfile), [compose.yaml](compose.yaml).

**Einordnung `pg_search` (AGPL-3.0).** `pg_search` wird beim Bauen als offizielles
Debian-Paket von ParadeDB (Prüfsumme fest im Dockerfile) unverändert in das lokale
Datenbankimage installiert. Das Image wird nur intern für Entwicklung und Messung genutzt
und weder veröffentlicht noch weitergegeben; der Projektcode ruft `pg_search` nur über SQL auf
und enthält keinen Code daraus. Wird das Image (oder ein daraus abgeleitetes) weitergegeben
oder eine geänderte Fassung Dritten über ein Netzwerk angeboten, gelten die Pflichten der
AGPL-3.0 (u. a. Bereitstellung des Quellcodes und des Lizenztexts). Vor einer solchen Nutzung
ist die Lizenzlage zu prüfen.

## Python-Abhängigkeiten

Direkte Abhängigkeiten aus [pyproject.toml](pyproject.toml); Lizenz aus den Paketmetadaten
der installierten Fassung in `.venv` (`License-Expression`, `License` bzw. Classifier).
Transitive Abhängigkeiten aus `uv.lock` sind nicht einzeln aufgeführt.

| Paket | Extra | Geprüfte Version | Lizenz laut Metadaten |
|---|---|---|---|
| httpx | – | 0.28.1 | BSD-3-Clause |
| psycopg / psycopg-binary | – | 3.3.6 | LGPL-3.0-only |
| tiktoken | – | 0.14.0 | MIT |
| tokenizers | – | 0.23.3 | Apache-2.0 (Classifier) |
| tqdm | – | 4.70.1 | MPL-2.0 AND MIT |
| huggingface-hub | `benchmark` | 2.2.0 | Apache-2.0 |
| pyarrow | `benchmark` | 23.0.1 | Apache-2.0 |
| pytest | `dev` | 9.1.1 | MIT |
| gliner2 | `extraction` | 2.1.0 | Apache-2.0 |
| torch (CPU-Build) | `extraction` | 2.15.0+cpu | Apache-2.0 AND Apache-2.0 WITH LLVM-exception AND BSD-2-Clause AND BSD-3-Clause AND BSL-1.0 AND ISC AND MIT AND Zlib |

psycopg wird unverändert als Bibliothek verwendet.

## Modelle und Tokenizer

| Modell | Einsatz | Lizenz | Beleg |
|---|---|---|---|
| `embeddinggemma:latest` (Ollama, Digest `85462619ee72…`) | Embeddings V1–V3 | Gemma Terms of Use | Lizenzschicht des lokal installierten Ollama-Modells; Tokenizer `google/embeddinggemma-300m` nur nach Annahme der Nutzungsbedingungen auf Hugging Face ([V1 starten](docs/v1-start.md#tokenizer-installieren)) |
| `gemma4:e4b` (Ollama, Digest `dc35e8d9c606…`) bzw. `google/gemma-4-E4B-it` (vLLM, Revision `4ecc2ba6…`) | Attribut- und Relationsextraktion, V3-Anfrageinterpretation, Antworten | Apache-2.0 laut Lizenzschicht des lokal installierten Ollama-Modells | geprüft an einer lokalen Fassung mit anderem Digest als in der Messung; für den Messdigest und die Hugging-Face-Revision vor Weitergabe prüfen |
| `qwen3:4b-instruct-2507` (Qwen3-4B-Instruct-2507) | nur Vergleich in TF1 (E37, Nachtrag) | Apache-2.0 | laut Modellkarte |
| `fastino/gliner2.5-multi-v1`, Revision `cf5593a5d45e3bbf204b9df621b13b1c0cf25ee3` | GLiNER-Vergleich in TF1 ([GLiNER-Extraktion](docs/extraktion-gliner.md)) | Apache-2.0 | Modellkarte dieser Revision im lokalen Hugging-Face-Cache |
| `cl100k_base` | Chunking (500/100 Tokens) | über tiktoken (MIT) bezogen; für die Kodierungsdatei selbst ist keine eigene Lizenz angegeben | Paketmetadaten tiktoken |

Modellgewichte und Tokenizerdateien liegen nicht im Repo (`models/` ist ausgeschlossen).

## Datensätze

| Datensatz | Rolle | Lizenz | Beleg |
|---|---|---|---|
| [EnterpriseRAG-Bench](https://huggingface.co/datasets/onyx-dot-app/EnterpriseRAG-Bench), Revision `69916e31c68aa5963c00248fd7f0bc12d04fd235` | Basiskorpus und 500 Fragen | MIT, Copyright (c) 2026 DanswerAI, Inc. | Dataset Card dieser Revision (`license: mit`, wird als `dataset-card.md` mitexportiert); Copyright laut NOTICE des Datensatz-Repos |
| `redwood-contracts-ext` (Repo `wipro-rag-datasets`, Redwood 0.4.0 im Korpus, Fragen und Split 0.5.0) | eigener synthetischer Zusatzdatensatz: Vertragsfamilien mit Zeitachsen, deterministisch aus Vorlagen erzeugt | MIT, Copyright (c) 2026 Cyrill Ettlin, Bruno Ricardo Milagre | README und NOTICE des Datensatz-Repos |
| [CUAD](https://www.atticusprojectai.org/cuad) (The Atticus Project) | externer Extraktionstest (E25), nicht im Suchkorpus | CC BY 4.0 (Namensnennung) | NOTICE und CUAD-README des Datensatz-Repos |

Redwood übernimmt aus EnterpriseRAG-Bench nur das fiktive Firmenszenario, Produktnamen,
Textlayout und den Canary-Hinweis, keine Dokumente oder Fragen. Alle Personen, Firmen und
Beträge in Redwood sind erfunden. CUAD-Texte liegen weder in diesem Repo noch im
Datensatz-Repo; dort liegt nur ein Umwandlungsskript.

**Auszüge im Repo.** Folgende Dateien enthalten Auszüge aus den Datensätzen und unterliegen
deren Lizenz (bei EnterpriseRAG-Bench und Redwood: MIT-Hinweis bei Weitergabe beilegen):

- `results/**/retrieval.jsonl`: Fragen und gefundene Chunks (`chunk_text`) aus EnterpriseRAG-Bench
  und Redwood, bei Läufen mit Antworten zusätzlich die erzeugten Antworten.
- `results/v3-dev-*/fragen-*.jsonl` und weitere Fragedateien: Redwood-Fragen.
- `annotations/` (Testkatalog, Extraktionsgold, Beispiele): Fragen, Referenzantworten und
  Belegstellen aus EnterpriseRAG-Bench.

Datenexporte, Korpora und Datenbankdumps (`data/`, `runs/`, `modal-results/`, `dump.sql.gz`)
sind vom Repo ausgeschlossen.
