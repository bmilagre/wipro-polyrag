# V3: Entwicklungsdurchläufe auf Redwood-Entwicklung

Stand: 25.11.2026. Laufordner: `results/v3-dev-20261125/`. Design: [v3-retrieval.md](v3-retrieval.md).
Entwicklungsmessung, **kein Ergebnis für den Bericht**: Nur Entwicklungsfragen, Testsplit unberührt
(E23, E35), Konfiguration nicht eingefroren.

> **Bemerkung (25.11.2026):** Der Code-Stand bleibt `155f83f` (Schritt 2). Ein Versuch mit
> Rangfolge „Graph zuerst“ (Variante A), geschärftem Interpretationsprompt, `kind_fallback` und
> schnelleren Graphabfragen wurde gemessen, verschlechterte die Quellenwahl stark (Recall@5 0.024)
> und ist **nicht übernommen**. Befunde unten unter „Versuch Variante A“; der Code-Stand liegt als
> [variante-a-verworfen.patch](../results/v3-dev-20261125/variante-a-verworfen.patch)
> (`git apply`) bei den Ergebnissen.

## Aufbau

| Punkt | Wert |
|---|---|
| Fragen | 51 Redwood-Entwicklungsfragen (Familien Nimbusforge `NFC` 36, Kaldera `KLD` 15), [fragen-entwicklung.jsonl](../results/v3-dev-20261125/fragen-entwicklung.jsonl); `as_of` aus der Fragedatei |
| Datenbestand | `wipro_v3` vom Projektserver: 50'281 Dokumente, 162'910 Chunks; Graph 150'196 Kanten (`MENTIONS` 150'173, `SUPERSEDES` 12 aus E44, `DESCRIBES` 10, `APPLIES_TO` 1); 37 Dokumente mit bestätigter Gültigkeit |
| Bewertung | `wipro evaluate` (Recall@5, MRR@5 über `relevant_doc_ids`) und Testkatalog (`wipro.testkatalog`): Muss-Recall und Anteil Fragen mit zeitlich oder fachlich ungültigem Dokument im Kontext |
| Zugriff | nur lesend: Verbindung mit `PGOPTIONS="-c default_transaction_read_only=on"` |
| Modelle | `gemma4:e4b` (Digest `dc35e8d9…`) für die Interpretation, `embeddinggemma` (Digest `85462619…`) |

| Lauf | Code | Umgebung |
|---|---|---|
| **Vorher** | `155f83f` (Schritt 2: Graph begrenzt die Kandidaten) | Projektserver, 8 CPU-Kerne, keine GPU, Ollama 0.40.13 |
| **Versuch A** (verworfen) | `155f83f` plus Patch `variante-a-verworfen.patch` | Laptop M1 Max, 32 GB, Ollama 0.40.17; `wipro_v3` per `pg_dump` vom Server übernommen |

**Vergleichbarkeit:** Die Latenzen stammen aus verschiedenen Umgebungen und sind nicht direkt
vergleichbar. V1 liefert in beiden Umgebungen identische Treffer. Die SLM-Interpretation kann
zwischen den Ollama-Versionen abweichen; ein Teillauf des Codes `155f83f` lokal (33 Fragen) zeigte
dasselbe Muster wie auf dem Server.

## Ergebnisse

| Lauf | Recall@5 | MRR@5 | Muss-Recall | Fragen mit ungültigem Dokument | Latenz Median |
|---|---:|---:|---:|---:|---:|
| V1 (beide Umgebungen) | 0.619 | 0.716 | 0.863 | 90 % | 0.7 s / 0.4 s |
| V3 vorher (Server) | 0.445 | 0.490 | 0.529 | 75 % | 42.6 s |
| V3 Versuch A (lokal, verworfen) | 0.024 | 0.059 | 0.059 | 14 % | 27.0 s |

Median der V3-Zeitanteile:

| Schritt | vorher (Server) | Versuch A (lokal) |
|---|---:|---:|
| Interpretation | 32.5 s | 11.1 s |
| Entitätsauflösung | 0.0 s | 0.3 s |
| Graphsuche | 10.3 s | 2.2 s |
| Filter | 0.7 s | 4.3 s |
| Vektorsuche | 0.1 s | 0.2 s |

Vorher pro Testkatalog-Klasse (Anzahl, Recall@5, Muss-Recall, Fragen mit ungültigem Dokument):

| Klasse | V1 | V3 vorher |
|---|---|---|
| F | 4 · 0.36 · 0.75 · 100 % | 4 · 0.47 · 0.25 · 75 % |
| K | 3 · 1.00 · 1.00 · 0 % | 3 · 0.33 · 0.33 · 0 % |
| W | 2 · 0.67 · 0.50 · 0 % | 2 · 0.00 · 0.00 · 100 % |
| Z1 | 6 · 0.33 · 0.83 · 100 % | 6 · 0.40 · 0.50 · 67 % |
| Z2 | 26 · 0.73 · 0.88 · 100 % | 26 · 0.48 · 0.54 · 77 % |
| Z3 | 10 · 0.49 · 0.90 · 100 % | 10 · 0.49 · 0.80 · 90 % |

## Vorher: Befunde

- **Die Filter arbeiten wie vorgesehen.** Von 22 fehlenden Muss-Dokumenten (erste 45 Fragen) war
  keines über den Zeitraum ausgeschlossen, eines über den Fachtyp.
- **21 von 22 fehlenden Muss-Dokumenten waren nicht unter den Graph-Kandidaten.** V3 suchte
  ausschliesslich innerhalb der Kandidaten; der Graph besteht fast nur aus `MENTIONS`, die
  Kandidaten waren unvollständig oder stammten aus einer anderen Familie (z. B. Kaldera-Dokument
  über das Produkt „H100 SXM“ bei einer Nimbusforge-Frage).
- **Interpretation:** „Redwood“ in allen Fragen als *Person*, „Nimbusforge GPU reservation“ als
  *Produkt*; die Organisationen wurden nie aufgelöst. In 20 Fragen keine Entität aufgelöst
  (Rückfall auf Attributfilter), 9-mal `constraint_ignored`.
- **Graphsuche langsam:** `MATCH (n) WHERE n.entity_id IN $ids MATCH (n)-[r]-(m)` ohne Label und
  Richtung durchsucht alle Label-Tabellen (lokal gemessen 30 s für einen Knoten).

## Versuch Variante A (verworfen)

Geändert gegenüber `155f83f` (nicht übernommen):


1. **Rangfolge „Graph zuerst“ (Variante A):** Zuerst die besten Chunks der zulässigen
   Graph-Kandidaten, die übrigen Plätze bis 5 aus allen zulässigen Dokumenten. Belegte Ausschlüsse
   gelten immer; Treffer tragen `source` (`graph`, `all_admissible`). Grund: E21, „nicht erreichte
   Dokumente gelten nicht automatisch als ungültig“.
2. **Interpretationsprompt `v3-interpretation-v2`:** nur der Name ohne folgendes Nomen,
   Possessiv „Redwood's“ ist die Organisation „Redwood“, Firmen nie *Person*.
3. **Rückfall bei der Art (`kind_fallback`):** Findet ein Name unter der vom Modell genannten Art
   nichts, wird er mit denselben Regeln als Organisation geprüft („Kaldera“ als *Product* →
   „Kaldera Cloud Oy“ über `name_prefix`).
4. **Graphabfragen mit Label und Richtung:** `MATCH (n:Label {entity_id: $id})-[r]->(m)` bzw.
   `<-[r]-` nutzt die GIN- und Start/End-Indizes (1–3 ms statt 30 s). Startpunkte über den
   gespeicherten Namen (`{name: $name}`): Organisationen ohne Rechtsform existieren pro Dokument,
   „Redwood“ hat 2'190 Knoten; 2 Abfragen statt 4'380 (0.6 s statt 20 s). Eine Abfrage mit
   ID-Liste (`IN $ids`, mit Label) war mit 33 s langsamer.
5. **Protokoll kompakter:** Entitäten mit Trefferzahl, Namen und höchstens 10 Beispielen;
   Graphpfade nur für Dokumente im Kontext (vorher bis 1 MB pro Frage).

### Befunde des Versuchs

- **Interpretation und Auflösung wirken:** Organisationen in 51/51 Fragen aufgelöst (`exact`),
  Nimbusforge/Kaldera in 51/51 über `kind_fallback+name_prefix`. Graphsuche 2.2 s statt 10.3 s.
- **Die Qualität bricht ein (Recall@5 0.024):** Die konkreteste Nennung ist jetzt oft ein Ort oder
  Produkt mit sehr wenigen `MENTIONS`-Dokumenten („Helsinki“ → 1 Dokument, „H100 SXM“ → 7). Die
  weiteren Nennungen hätten die Schnittmenge geleert und wurden verworfen
  (67-mal `constraint_ignored`).
- **„Graph zuerst“ verstärkt das:** Die wenigen Kandidaten füllen mit mehreren Chunks alle fünf
  Plätze (253 von 255 Treffern aus dem Graphen). In 48 von 51 Fragen war kein Muss-Dokument unter
  den Graph-Kandidaten.
- Der niedrige Anteil ungültiger Dokumente (14 %) ist deshalb **kein Erfolg**, sondern Folge davon,
  dass kaum noch Redwood-Vertragsdokumente im Kontext stehen.
- Filter langsamer (4.3 s): Die Zahl der Ausschlüsse ist unverändert; vermutlich Umgebung. Nicht weiter untersucht; in A' lag der Filter bei 1.2 s.

## Folgerungen

- Mit einem Graphen aus fast nur `MENTIONS` liefern Graph-Kandidaten keine verlässliche Auswahl.
  Weder „nur Graph“ (vorher) noch „Graph zuerst“ (Versuch A) erreicht V1.
- Belastbar sind die Ausschlüsse über bestätigte Attribute (und künftig Versionskanten).
- Nächster Entscheid: (B) Graph nur für Versionskanten-Ausschlüsse, Rangfolge über alle zulässigen
  Dokumente; oder Graph-Vorrang nur für Kandidaten über typisierte Kanten (`DESCRIBES`,
  `HAS_PARTY`, `AMENDS`, `SUPERSEDES`, …), nicht über `MENTIONS`.
- Interpretationsprompt, `kind_fallback`, die schnellen Graphabfragen und das kompakte Protokoll
  sind unabhängig vom Rangfolge-Entscheid sinnvoll und können aus dem Patch wieder übernommen
  werden. Im Stand `155f83f` sind die Graphabfragen langsam (10 s pro Frage auf dem Server; bei
  Organisationen mit vielen Knoten wie „Redwood“ deutlich mehr) und das Protokoll kann pro Frage
  bis 1 MB gross werden.

## Durchlauf A' (26.11.2026)

Code `9d23324` (A': Graph nur über typisierte Kanten, Graph zuerst und Auffüllen, Ausschlüsse
Leistungsperiode/Partei/Entwurf, `scope_kind`, Laufzeitende), Projektserver mit E45–E47
eingespielt, gleiche Modelle und Fragen. Laufordner `a-strich-vm/`.

| Lauf | Recall@5 | MRR@5 | Muss-Recall | Fragen mit ungültigem Dokument | Zeitlich@5 (Mittel) | Latenz Median |
|---|---:|---:|---:|---:|---:|---:|
| V1 | 0.619 | 0.716 | 0.863 | 90 % | 2.08 | 0.7 s |
| V3 vorher | 0.445 | 0.490 | 0.529 | 75 % | 1.47 | 42.6 s |
| **V3 A'** | **0.659** | **0.789** | **0.892** | 80 % | 1.20 | 32.8 s |

Pro Klasse (Anzahl, Muss-Recall, Fragen mit ungültigem Dokument):

| Klasse | V1 | V3 A' |
|---|---|---|
| F | 4 · 0.75 · 100 % | 4 · 0.75 · 100 % |
| K | 3 · 1.00 · 0 % | 3 · 1.00 · 0 % |
| W | 2 · 0.50 · 0 % | 2 · 0.25 · 0 % |
| Z1 | 6 · 0.83 · 100 % | 6 · 1.00 · 100 % |
| Z2 | 26 · 0.88 · 100 % | 26 · 0.92 · 81 % |
| Z3 | 10 · 0.90 · 100 % | 10 · 0.90 · 100 % |

- **Erstmals über V1** bei Recall@5, MRR@5 und Muss-Recall; weniger veraltete Dokumente im Kontext
  (1.20 statt 2.08 pro Frage), aber noch 80 % der Fragen mit mindestens einem ungültigen Dokument.
- Kein Rückfall; in allen 51 Fragen Graph-Kandidaten, 183 von 255 Treffern aus dem Graphen, 72 aufgefüllt.
- Ausschlüsse pro Frage (Median): Partei 206, Leistungsperiode 177 (35 Fragen), Kunde 82,
  Zeitraum 10 (34 Fragen), Entwurf 4.
- Zeitanteile (Median): Interpretation 30.9 s, Graphsuche 0.1 s, Filter 1.2 s, Vektorsuche 0.8 s.
  Die Interpretation auf der CPU bestimmt die Latenz.
- Offen: Klasse W fällt (ein Muss-Dokument weniger); Z1/Z3 und F behalten in jeder Frage ein
  ungültiges Dokument. Ursachen noch nicht pro Frage untersucht. Nachtrag: Ursachen im nächsten
  Abschnitt untersucht; W nach Korrektur W wieder auf dem Stand von V1 (0.50), das fehlende Ticket
  ergänzt E49 (V3 Muss-Recall der W-Fragen 0.5 → 1.0, siehe
  [E49](extraktion-rechnungen-vertragsfamilien.md#e49-tickets-verweisen-auf-die-genannten-dokumente)).

### Ursachen in A' (Analyse 26.11.2026, mit Zweitmeinung GPT)

41 Fragen mit ungültigem Dokument; kein ungültiges Dokument stand auf einer Ausschlussliste, es
fehlten Belege. Ursachen (Fragen; davon einzige Ursache):

| | Ursache | Fragen |
|---|---|---:|
| A | „As of X, what is the current …“: X nur als Beurteilungszeitpunkt erkannt, kein Zeitraum, damit kein Zeitfilter | 12 (12) |
| B | Auffüllen bringt Wiki-Seiten und Chats ohne bestätigte Attribute | 24 (11) |
| C | Nachtrag NFC-A1 ohne bestätigtes Ende bleibt nach Ende des Basisvertrags zulässig (Ende steht in §1.3) | 8 (0) |
| D | Teilersatz (Kaldera Annex 1) lässt den Basisvertrag stehen; Änderungen ohne Kante (KLD-TRM-2026-01, NFC-Anpassung USD 2.31) | 8 (4) |
| E | Laufzeitende-Ausnahme auch bei Fragen in der Vergangenheit | 1 (1) |
| W | Fachtyp `invoice` schliesst den Vertrag aus, obwohl die Frage vergleicht | 2 |

Zweitmeinung: einverstanden mit A–E und W; gegen eine Whitelist nach Dokumentform (B) und gegen
pauschale Vererbung des Vertragsendes (C); Wortüberlappung zwischen Scope und Fakt belegt keinen
Ausschluss (D, E16). Umgesetzt: A, W, E (`de1c16d`).

## Durchlauf A' + Korrekturen A, W, E (26.11.2026)

Code `de1c16d`, sonst wie A'. Laufordner `fix123-vm/`.

| Lauf | Recall@5 | MRR@5 | Muss-Recall | Fragen mit ungültigem Dokument | Zeitlich@5 (Mittel) | Latenz Median |
|---|---:|---:|---:|---:|---:|---:|
| V1 | 0.619 | 0.716 | 0.863 | 90 % | 2.08 | 0.7 s |
| V3 A' | 0.659 | 0.789 | 0.892 | 80 % | 1.20 | 32.8 s |
| **V3 A' + A, W, E** | **0.661** | **0.832** | **0.922** | **73 %** | **1.10** | 33.5 s |

Pro Klasse (Muss-Recall, Fragen mit ungültigem Dokument): F 1.00 · 100 %, K 1.00 · 0 %,
W 0.50 · 0 %, Z1 1.00 · 100 %, Z2 0.92 · 77 %, Z3 0.90 · 70 %.

- Zeitraum aus dem Beurteilungszeitpunkt in 12 Fragen. Basisverträge und Verlängerungen werden
  dort jetzt über das Intervall ausgeschlossen; F-GPU-KLD-01 findet das Muss-Dokument.
- W zurück auf dem Stand von V1 (0.50); Z2-GPU-NFC-10 ohne ungültiges Dokument.
- **Verbleibend vor allem B:** 37 von 56 ungültigen Treffern stammen aus dem Auffüllen (Wiki
  „GPU Capacity – Suppliers & Contracts“, Kaldera-Wiki, Chats); in 18 Fragen sind es die einzigen.
  In F-GPU-KLD-01 rücken nach dem Zeitfilter zwei davon nach. Danach C/D (Extraktion).

## Durchlauf C/D als Simulation (26.11.2026, E48)

Korrekturen für C und D, mit Cyrill abgesprochen: `version-edges-v2` (Modalwort nur vor dem
Änderungsverb, Ziel aus `Contract: X`, Datum aus `effective <Datum>`, `changed_terms` an jeder
Versionskante) und in V3 der Ausschluss `superseded_term` (`v3-retrieval-v6`); Einzelheiten in
[Versionskanten](extraktion-versionskanten.md) und [V3-Retrieval](v3-retrieval.md).

**Simulation, nicht synchronisiert:** `wipro_v3` ist unverändert. Ein Hilfslauf löst die Redwood-
Relationen mit v2 im Speicher auf und legt die 13 Versionskanten (12 bestehende mit
`changed_terms`, neu die Kaldera-Mitteilung KLD-TRM-2026-01 → KLD-RSV-2025-03 ab 2026-01-28)
über die Antwort von `GraphReader.version_edges`; Graphsuche und alles andere lesen AGE wie
bisher. Die Mitteilung ist über `REFERENCES` schon erreichbar, die Erreichbarkeit ändert sich
also nicht. Laufordner `cd-sim-vm/`, Skript `scripts/simulate_version_edges_v3.py`.

| Lauf | Recall@5 | MRR@5 | Muss-Recall | Fragen mit ungültigem Dokument | Zeitlich@5 (Mittel) | Latenz Median |
|---|---:|---:|---:|---:|---:|---:|
| V3 A' + A, W, E | 0.661 | 0.832 | 0.922 | 73 % (37) | 1.10 | 33.5 s |
| **V3 + C/D (Simulation)** | **0.661** | **0.908** | **0.922** | **67 % (34)** | **0.86** | 33.9 s |

Pro Klasse (Muss-Recall, Fragen mit ungültigem Dokument): F 1.00 · 100 %, K 1.00 · 0 %,
W 0.50 · 0 %, Z1 1.00 · 100 %, Z2 0.92 · 62 %, Z3 0.90 · 80 %.

- Ungültige Dokumente im Kontext 56 → 44. Aus dem Graphen 19 → 4, aus dem Auffüllen 37 → 40.
  Kein Muss-Dokument ausgeschlossen.
- **D:** Kaldera-Basisvertrag bei Kapazität und Rate ab 2025-09-01 (Z2-GPU-KLD-02/04/07/08) und
  beim Laufzeitende nach der Mitteilung (Z1-GPU-KLD-01, Z2-GPU-KLD-06, F-GPU-KLD-01) ausgeschlossen.
- **C:** Nimbusforge A1 bei den B200-Fragen ab Februar 2026 ausgeschlossen, weil die Renewal R1
  die B200-Werte neu festlegt (Z1-GPU-NFC-03, Z2-GPU-NFC-17, Z3-GPU-NFC-06). Die Fragen bleiben
  trotzdem ungültig: Auf den frei gewordenen Platz rückt das Wiki oder ein Chat nach (B).
- Z3-GPU-NFC-05 neu ungültig: Der veraltete Basisvertrag fällt zu Recht weg, nachgerückt ist der
  Chat `capacity-planning` (B).
- **Verbleibend fast nur B:** 40 der 44 ungültigen Treffer stammen aus dem Auffüllen; in 30 Fragen
  sind es die einzigen.
- Vor einer Übernahme in `wipro_v3`: Backup, dann `sync-graph --rule version-edges-v2 --rule
  contract-family-v1` (siehe Versionskanten); danach echter Lauf statt Simulation.

## Übernahme aus PR #23 (27.11.2026)

Cyrill hat A' parallel auf einem älteren Stand umgesetzt (`feat/v3-typed-edges`, PR #23). Der
Branch lässt sich nicht mergen (Konflikte in zehn Dateien). Übernommen in `feat/v3-retrieval`:

- Gemeinsame Antwortgenerierung `answer_generation.py` mit `--answer` (siehe
  [v3-retrieval.md](v3-retrieval.md), Schritt 6) und deren Tests.
- `run_evaluation.py`: Ablationen `v3-a1`/`v3-a2` als eigene Varianten, `--db`, `--answer`,
  `--testkatalog`.
- Abrechnungsmonat aus der Frage als Fenster für den Leistungszeitraum (`v3-retrieval-v7`). Betrifft
  auf der Entwicklung die beiden W-Fragen: Bisher hätte das Referenzdatum (6. Dezember 2025 bzw.
  6. März 2026) die Rechnung des gefragten Vormonats ausgeschlossen, sobald ihr Leistungszeitraum
  bestätigt ist.

Schon vorhanden und daher nicht übernommen: Entwürfe ausschliessen, Laufzeitende behält spätere
Dokumente (bei uns zusätzlich nur im Präsens), Datum des ändernden Dokuments für undatierte
Kanten, kein Fachtyp-Filter bei Vergleichsfragen (bei uns über Vergleichswörter statt zweier
genannter Typen), Prompt-Präzisierung zu Organisationen. Ein Lauf mit Antworten auf diesem Stand
stand zunächst aus; nachgeholt im folgenden Abschnitt (Code `498ece1`, `v3-retrieval-v7`).

## Alle Varianten mit Antworten (27.–29.11.2026)

Code `498ece1` (`v3-retrieval-v7`, `answer-v1`), Graph wie A' (vor E48, ohne `sync-graph`),
Projektserver (8 CPU-Kerne, keine GPU), nur lesend. Antwortmodell `gemma4:e4b`, gleicher Prompt für
alle Varianten. Laufordner [v3-dev-20261127](../results/v3-dev-20261127/), Ablauf `run_all.sh`
(entspricht `run_evaluation.py`, schreibt aber nicht in `runs/` auf dem Server). V2 brach im ersten
Versuch nach 47 Fragen mit einem Timeout ab und wurde am 29.11. vollständig wiederholt.

| Variante | Recall@5 | MRR@5 | Muss-Recall | Fragen mit ungültigem Dokument | zeitlich ungültige Dok. pro Frage | Anteil veraltet | erwartete Werte genannt | ungültige Werte genannt | Retrieval Median | Antwort Median |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| V1 | 0.619 | 0.716 | 0.863 | 46 (90 %) | 2.08 | 0.42 | 47/53 | 23/95 | 1.1 s | 46 s |
| V2 | 0.612 | 0.551 | 0.843 | 46 (90 %) | 2.25 | 0.45 | 47/53 | 20/95 | 1.2 s | 43 s |
| **V3** | **0.661** | **0.832** | **0.922** | **37 (73 %)** | **1.10** | **0.22** | **53/53** | **12/95** | 46.3 s | 56 s |
| V3-A1 (ohne Zeitfilter) | 0.658 | 0.739 | 0.863 | 45 (88 %) | 1.69 | 0.34 | 46/53 | 14/95 | 44.9 s | 55 s |
| V3-A2 (ohne Graph) | 0.602 | 0.765 | 0.863 | 38 (75 %) | 1.16 | 0.24 | 49/53 | 17/95 | 45.1 s | 57 s |

Die beiden Wertspalten sind eine grobe Wortprüfung gegen `answer_facts`
(`scripts/compare_v3_runs.py`, `$\times$` aus der Antwort zählt als `×`), keine Bewertung nach E27; für V1 ergibt sie dieselben Zahlen wie
Cyrills Prüfung in PR #23 (47/53, 23/95). Quellenangaben: eine Antwort in V3-A1 ohne oder mit
ungültiger Kennung, sonst keine.

Befunde:

- **V3 ist in allen Massen vor V1 und V2.** Im Kontext stehen halb so viele zeitlich ungültige
  Dokumente (1.10 statt 2.08), und die Antworten nennen etwa halb so oft einen ungültigen Wert
  (12 statt 23 von 95).
- **Zeitfilter (A1):** Ohne ihn steigen die Fragen mit ungültigem Dokument von 73 % auf 88 % und
  der Muss-Recall fällt auf V1-Niveau.
- **Graph (A2):** Ohne ihn fallen Recall@5 (0.602) und MRR (0.765); die Ausschlüsse wirken weiter,
  daher bleibt der Anteil ungültiger Dokumente nahe bei V3.
- **Gegenüber PR #23** (gleiche Fragen, älterer Stand): MRR 0.832 statt 0.779, Muss-Recall 0.922
  statt 0.902, Fragen mit ungültigem Dokument 73 % statt 80 %, ungültige Werte 12 statt 14.
- **Retrieval unverändert gegenüber `fix123-vm`:** Der Abrechnungsmonat ändert auf der Entwicklung
  kein Ergebnis. Die W-Fragen verlieren weiter je ein Muss-Dokument (Muss-Recall 0.5).
- **Latenz:** V3 braucht im Median 46 s für das Retrieval, fast ganz für die Anfrageinterpretation
  auf der CPU; die Antwort dauert in allen Varianten rund eine Minute.
- Die Wertspalten sind grob: Eine Antwort, die den alten Wert als „previously …“ nennt, zählt
  als ungültiger Wert; ein Datum als „April 30, 2026“ statt „2026-04-30“ fehlt.

## Durchlauf nach `sync-graph` mit E48 (30.11.2026)

Backup `backups/wipro_v3-before-e48-20261127-1334.dump`, dann `sync-graph --rule version-edges-v2
--rule contract-family-v1` auf `wipro_v3` (Probelauf und Lauf je rund 3 min, Befehl unter
[Versionskanten](extraktion-versionskanten.md)): `edges_inserted` 1, `edges_updated` 12,
`edges_deleted` 0, `jsonb_updated` 13, wie erwartet. Danach V3 und V3-A1 mit Antworten, sonst wie
oben (Code `498ece1`). Ordner [nachher](../results/v3-dev-20261127/nachher/), Protokolle
`sync-dry-run.json` und `sync.json`.

| Variante | Recall@5 | MRR@5 | Muss-Recall | Fragen mit ungültigem Dokument | zeitlich ungültige Dok. pro Frage | Anteil veraltet | erwartete Werte genannt | ungültige Werte genannt | Retrieval Median | Antwort Median |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| V3 vorher | 0.661 | 0.832 | 0.922 | 37 (73 %) | 1.10 | 0.22 | 53/53 | 12/95 | 46.3 s | 56 s |
| **V3 nachher** | **0.661** | **0.908** | **0.922** | **34 (67 %)** | **0.86** | **0.18** | 52/53 | 13/95 | 45.3 s | 55 s |
| V3-A1 vorher | 0.658 | 0.739 | 0.863 | 45 (88 %) | 1.69 | 0.34 | 46/53 | 14/95 | 44.9 s | 55 s |
| V3-A1 nachher | 0.671 | 0.833 | 0.863 | 42 (82 %) | 1.59 | 0.32 | 48/53 | 15/95 | 43.4 s | 51 s |

Befunde:

- **Die Simulation stimmt.** V3 nachher trifft sie in allen Retrieval-Massen genau (MRR 0.908,
  34 Fragen mit ungültigem Dokument, 0.86 pro Frage). Ungültige Dokumente im Kontext 56 → 44,
  aus dem Graphen 19 → 4, aus dem Auffüllen 37 → 40.
- **Recall@5 und Muss-Recall bleiben gleich;** die neuen Kanten verschieben gültige Dokumente nach
  vorn (MRR +0.08) und schliessen veraltete aus, holen aber kein fehlendes Muss-Dokument.
- **Ohne Zeitfilter (A1)** wirkt der Graph ebenfalls: MRR 0.739 → 0.833, 45 → 42 Fragen.
- **Antworten praktisch gleich.** Die Unterschiede in den Wertspalten sind Formulierungen
  (alter Wert als „previously …“, Datum ausgeschrieben), kein Inhalt. Der Gewinn liegt im
  Kontext, den das Modell bekommt, nicht in den gezählten Werten.
- **Restfehler kommen aus dem Auffüllen** (40 von 44 ungültigen Dokumenten): Dokumente ohne
  Kante zum gefundenen Vertrag. Nächster Hebel ist dort, nicht im Graphen.

## Hinweis: Restore von `wipro_v3` mit AGE

Nach `pg_restore` verweist `ag_catalog.ag_graph.graphid` noch auf die Namespace-OID des Servers;
jede Cypher-Abfrage scheitert mit „graph with oid … does not exist“. Korrektur in der
wiederhergestellten Datenbank (eine Transaktion):

```sql
BEGIN;
ALTER TABLE ag_catalog.ag_label DROP CONSTRAINT fk_graph_oid;
UPDATE ag_catalog.ag_graph SET graphid = namespace::oid WHERE name = 'wipro_knowledge';
UPDATE ag_catalog.ag_label SET graph = (SELECT graphid FROM ag_catalog.ag_graph WHERE name = 'wipro_knowledge')
 WHERE graph = <alte graphid>;
ALTER TABLE ag_catalog.ag_label ADD CONSTRAINT fk_graph_oid FOREIGN KEY (graph) REFERENCES ag_catalog.ag_graph(graphid);
COMMIT;
```

## Reproduzieren

```sh
export DATABASE_URL=postgresql://wipro:<passwort>@127.0.0.1:55432/wipro_v3
export PGOPTIONS="-c default_transaction_read_only=on"
uv run wipro evaluate --variant v1 results/v3-dev-20261125/fragen-entwicklung.jsonl > v1.jsonl
uv run wipro evaluate --variant v3 results/v3-dev-20261125/fragen-entwicklung.jsonl > v3.jsonl
```
