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
>
> **Nachtrag (25.11.2026, abends):** Mit Bruno abgesprochen: Variante **A'** (Graph-Vorrang nur über
> typisierte Kanten, nie über `MENTIONS`) auf Basis des Patches, mit `scope_kind` (E45) statt
> Wortliste und den Familienkanten aus E47 in `wipro_v3`. Ergebnis unter „Variante A'“: V3 erreicht
> V1 bei der Quellenwahl (Recall@5 0.648 statt 0.619) und senkt den Anteil Fragen mit ungültigem
> Dokument leicht (80 % statt 90 %).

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
| **Variante A'** | Patch plus A' (`v3-retrieval-v4`), Branch `feat/v3-typed-edges` | Projektserver wie „vorher“; Graph mit E44–E47: `MENTIONS` 150'173, `REFERENCES` 219, `HAS_PARTY` 72, `DESCRIBES` 46, `SUPERSEDES` 12 (2 `document`, 10 `part`), `APPLIES_TO` 1 |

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
| **V3 Variante A' (Server)** | **0.648** | **0.787** | 0.843 | 80 % | 31.8 s |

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
- Filter langsamer (4.3 s): Die Zahl der Ausschlüsse ist unverändert; vermutlich Umgebung. Offen.

## Variante A' (typisierte Kanten)

Geändert gegenüber Versuch A ([typisiert-server](../results/v3-dev-20261125/typisiert-server/)):

1. **Nur typisierte Kanten machen ein Dokument zum Kandidaten.** `MENTIONS` wird in der Graphsuche
   übersprungen (weder Kandidat noch erweitert). Von einer Organisation führt der Weg über
   `HAS_PARTY` zum Vertrag, über `DESCRIBES` zu dessen Dokumenten und über `REFERENCES` zu
   Rechnungen und Änderungen (höchstens drei Kanten).
2. **Nennungen ohne typisierten Weg** (z. B. „Helsinki“, „H100 SXM“, die per-Dokument-Knoten
   „Redwood“) starten und schneiden nichts; protokolliert als `no_typed_path`.
3. **Ganzes Dokument nur über `scope_kind = document`** (E45). Die Wortliste auf dem Freitext
   `scope` entfällt; Kanten ohne `scope_kind` gelten als Teiländerung und schliessen nichts aus.
4. Übernommen aus dem Patch: Interpretationsprompt `v3-interpretation-v2`, `kind_fallback`,
   Graphabfragen mit Label und Richtung, kompaktes Protokoll, Rangfolge „Graph zuerst“.

| Klasse | n | Muss-Recall V1 → A' | Fragen mit ungültigem Dokument V1 → A' |
|---|---:|---|---|
| F | 4 | 0.75 → 0.75 | 100 % → 100 % |
| K | 3 | 1.00 → 1.00 | 0 % → 0 % |
| W | 2 | 0.50 → 0.00 | 0 % → 0 % |
| Z1 | 6 | 0.83 → 0.83 | 100 % → 100 % |
| Z2 | 26 | 0.88 → 0.88 | 100 % → 81 % |
| Z3 | 10 | 0.90 → 0.90 | 100 % → 100 % |

Befunde:

- **Der Graph trägt jetzt:** In allen 51 Fragen erreicht die genannte Familie (Nimbusforge 36,
  Kaldera 15) Kandidaten über typisierte Kanten; kein Rückfall. Alle 255 Treffer stammen aus den
  Graph-Kandidaten (13–21 Dokumente pro Frage). Recall@5 ist in 7 Fragen besser, in 3 schlechter
  als V1 (beide W-Fragen und `Z3-GPU-NFC-02`).
- **Der Zeitfilter wirkt kaum:** Ausschlüsse über den Kunden (51 Fragen), das Intervall (35) und den
  Fachtyp (2). Alle 61 geprüften Versionskanten haben **kein Datum** (`date_unconfirmed`), schliessen
  also nichts aus; dazu kommen nur 37 Dokumente mit bestätigter Gültigkeit. Deshalb bleiben in 80 %
  der Fragen ungültige Dokumente im Kontext. Hebel: Datum an den Versionskanten und mehr bestätigte
  Gültigkeit, nicht die Graphsuche.
- **W-Fragen (Widerspruch):** Muss-Recall 0 statt 0.5; der fehlerhafte Beleg liegt offenbar
  ausserhalb der Familie oder hinter den fünf Familien-Treffern. Nur 2 Fragen; ansehen.
- **Latenz:** Graphsuche 0.5 s statt 10.3 s (Median). Die Interpretation bleibt mit 30 s auf der
  CPU der grösste Anteil.

## Zeitregeln, Fachtyp und Antworten (26.11.2026)

Code `v3-retrieval-v5`, Antwort `answer-v1`, Branch `feat/v3-typed-edges`, Projektserver
(8 CPU-Kerne, keine GPU), gleicher Graph wie A'. Laufordner:
[zeitregeln-antwort](../results/v3-dev-20261125/zeitregeln-antwort/). Neu gegenüber A'
(Details in [v3-retrieval.md](v3-retrieval.md), Schritte 4 und 6):

1. **Leistungszeitraum (E46):** Rechnungen eines anderen Monats werden ausgeschlossen
   (`other_period`); ein in der Frage genannter Abrechnungsmonat geht vor.
2. **Laufzeitende:** Bei Fragen nach dem Ende einer Laufzeit bleiben später gültige Dokumente.
3. **Entwürfe** (`draft_amendment`) werden ausser bei Widerspruchsfragen ausgeschlossen.
4. **Versionskanten ohne Datum** übernehmen das bestätigte `valid_from` des ändernden Dokuments.
5. **Fachtyp:** Nennt die Frage mehrere Dokumentarten („invoiced … match the contract“), filtert V3
   nicht nach Fachtyp. Das war die Ursache der beiden W-Fehler in A'.
6. **Gemeinsame Antwortgenerierung** für alle Varianten (`--answer`).

| Lauf | Recall@5 | MRR@5 | Muss-Recall | Fragen mit ungültigem Dokument | zeitlich ungültige Dok. pro Frage | Anteil veraltet | Retrieval Median |
|---|---:|---:|---:|---:|---:|---:|---:|
| V1 | 0.619 | 0.716 | 0.863 | 90 % | 2.08 | 0.42 | 1.1 s |
| V2 | 0.612 | 0.551 | 0.843 | 90 % | 2.25 | 0.45 | 0.8 s |
| **V3** | **0.665** | **0.779** | **0.902** | 80 % | **1.20** | **0.24** | 46.6 s |
| V3-A1 (ohne Zeitfilter) | 0.658 | 0.739 | 0.863 | 88 % | 1.69 | 0.34 | 32.6 s |
| V3-A2 (ohne Graph) | 0.615 | 0.725 | 0.863 | 82 % | 1.39 | 0.28 | 32.5 s |

V3 pro Klasse (n · Muss-Recall · Fragen mit ungültigem Dokument · zeitlich ungültige pro Frage),
in Klammern V1:

| Klasse | V3 | V1 |
|---|---|---|
| F | 4 · 0.75 · 100 % · 1.25 | (0.75 · 100 % · 2.25) |
| K | 3 · 1.00 · 0 % · 0 | (1.00 · 0 % · 0) |
| W | 2 · 0.50 · 0 % · 0 | (0.50 · 0 % · 0) |
| Z1 | 6 · 1.00 · 100 % · 1.83 | (0.83 · 100 % · 2.50) |
| Z2 | 26 · 0.92 · 81 % · 1.12 | (0.88 · 100 % · 2.35) |
| Z3 | 10 · 0.90 · 100 % · 1.60 | (0.90 · 100 % · 2.10) |

**Antworten** (gleiches Modell `gemma4:e4b`, gleicher Prompt, je 51 Fragen):

| | V1 | V3 |
|---|---:|---:|
| erwartete Werte (`answer_literals`) in der Antwort | 47 / 53 | 47 / 53 |
| ausgeschlossene, ungültige Werte (`excluded_literals`) in der Antwort | 23 / 95 | **14 / 95** |
| Antworten ohne oder mit erfundener Quellenangabe | 0 | 0 |
| Kontext (Median, Tokens gezählt / vom Modell gemeldet) | 1'794 / 2'016 | 1'510 / 1'742 |
| Antwortzeit Median | 45 s | 57 s |

Die Wortprüfung ist nur eine grobe Vorabschätzung, keine Bewertung nach E27 (0–2-Skala).

Befunde:

- **V3 ist auf der Entwicklung in allen Retrieval-Massen vor V1:** mehr Muss-Dokumente (0.90 statt
  0.86) und knapp halb so viele zeitlich ungültige Dokumente im Kontext (1.2 statt 2.1 pro Frage).
  In den Antworten nennt V3 deutlich seltener einen ungültigen Wert (14 statt 23 Nennungen).
- **Ausschlussgründe:** Kunde (alle Fragen), Entwurf (alle), Leistungszeitraum (35 Fragen),
  Gültigkeit (34). Die Versionskanten schliessen auf der Entwicklung nichts aus: 47 sind
  Teiländerungen, 14 werden erst später wirksam. Kein Rückfall, kein Muss-Dokument verloren.
- **Warum noch 80 % der Fragen ein ungültiges Dokument enthalten** (61 Fälle):
  - 27 Wiki-, Chat- und Planungsseiten ohne bestätigten Fachtyp oder Gültigkeit („GPU Capacity –
    Suppliers & Contracts“, „capacity-planning“). Sie geben alte Werte wieder; nach E16 schliesst
    eine unbekannte Gültigkeit nicht aus.
  - 30 Grundverträge, Nachträge und Renewal Orders, die als Dokument gültig sind, deren
    *einzelner* Wert aber später geändert wurde (Teiländerung, E22). Sie bleiben bewusst im
    Kontext, weil die übrigen Bedingungen weiter gelten; die Antwort muss den geänderten Wert
    erkennen.
  - 4 Rechnungen ohne bestätigten Leistungszeitraum.
  Die ersten beiden Gruppen sind Grenzen des Ansatzes (E16, E22) und kein Fehler der Umsetzung;
  im Bericht so ausweisen.
- **A1** bestätigt den Beitrag des Zeitfilters: ohne ihn fallen Muss-Recall (0.86) und Anteil
  veraltet (0.34) auf das Niveau von V1 bzw. dazwischen.
- **A2** zeigt den Beitrag des Graphen: ohne ihn bleiben die Ausschlüsse, aber Recall@5 (0.615)
  und Muss-Recall (0.86) fallen auf V1-Niveau; die Graph-Kandidaten bringen die Familiendokumente
  nach vorne. Das Protokoll meldet in A2 `no_entity_resolved`, weil ohne Graph nur Dokumente und
  Kunden im Katalog stehen; das ist erwartet und kein Rückfall.
- **Latenz:** Die Interpretation (Median 44 s auf CPU, Modell und Antwort teilen sich den Server)
  dominiert. Graph, Filter und Vektorsuche zusammen unter 2.5 s.

## Folgerungen

- Überholt durch Variante A' (oben), soweit es die Kandidatenauswahl betrifft.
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

Stand 26.11.2026 (alle Varianten, mit Antworten, Testkatalog):

```sh
uv run python scripts/run_evaluation.py results/v3-dev-20261125/fragen-entwicklung.jsonl --db wipro_v3 \
  --variants v1 v2 v3 v3-a1 v3-a2 --answer \
  --testkatalog annotations/testkatalog ../wipro-rag-datasets/datasets/redwood-contracts-ext/build/testkatalog
```
