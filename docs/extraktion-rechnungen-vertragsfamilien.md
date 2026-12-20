# Rechnungsangaben und Vertragsfamilien

Stand: 25.11.2026, E49 am 01.12.2026 ergänzt. Entscheidungen [E46](entscheidungen.md), [E47](entscheidungen.md) und [E49](entscheidungen.md). Vorgänger: [Dokumentform und Fachtyp](extraktion-dokumentform-fachtyp.md) (E42), [Kunde aus Rechnungen](extraktion-kunde-rechnung.md) (E43), [Versionskanten](extraktion-versionskanten.md) (E44/E45). V3-Design: [V3-Retrieval](v3-retrieval.md).

## Ausgangslage

Ich habe geprüft, ob die in `wipro_v3` gespeicherten Extraktionen für V3 ausreichen. Massstab ist der Testkatalog (Redwood): Kann V3 die „darf nicht“-Dokumente einer Frage über bestätigte Werte ausschliessen, ohne ein „muss“-Dokument zu verlieren?

| Entwicklung (100 Fragen) | „darf nicht“ | ausschliessbar | grösste Lücke |
|---|---:|---:|---|
| zeitlich | 614 | 86 (14 %) | **412 Rechnungen** anderer Monate mit alten Preisen und Mengen |
| fachlich | 274 | 189 (69 %) | Rechnungen anderer Lieferanten (der Kunde ist dort immer Redwood) |

Der Graph verbindet nur 64 von 281 Redwood-Dokumenten. Organisationen hängen an wenigen Dokumenten (`Nimbusforge Compute, Inc.` an 6), und HAS_PARTY ist nie bestätigt: Das Modell nennt die Parteien richtig, belegt sie aber nur mit der Zeile `Contract no.: …`. Die Graphsuche von V3 erreicht von der Organisation einer Frage aus deshalb nur 48 von 97 „muss“-Dokumenten. Das deckt sich mit Brunos erstem Entwicklungslauf (`docs/v3-entwicklung.md` in PR #19).

Rechnungen und Verträge nennen beides in einem festen Kopf. Beide Lücken lassen sich ohne neuen Modelllauf schliessen.

## E46: Leistungszeitraum und Aussteller von Rechnungen

Regel `invoice-header-v1` (`src/wipro/invoice_header.py`, in `scripts/postprocess_candidates.py`, nach `document-category-v1`):

```
INVOICE
Invoice no.: RWI-2026-00020
Invoice date: 2026-02-03
Service period: January 2026
Contract: RWC-MSA-2025-0731
Issued by: Redwood Inference, Inc.
Bill to: Corvina Bank
```

- Nur Dokumente mit bestätigtem Fachtyp `invoice` (E42).
- **`service_period`** (neues Feld im Extraktionsschema, Version 1.1.0, nur regelbasiert, nicht annotiert):
  - Quelle ist genau eine Kopfzeile `Service period: <Monat> <Jahr>` (auch `Billing period`, `Leistungszeitraum`).
  - Normalisiert wird als halboffener Monat, z. B. `2026-01-01/2026-02-01`.
  - Der Leistungszeitraum ist das, was die Rechnung abrechnet, keine Gültigkeit. Er füllt deshalb nie `valid_from`/`valid_to`.
- **`supplier_name`**:
  - Quelle ist genau eine Kopfzeile `Issued by: <Name>`; der Aussteller ist der Lieferant (`role: supplier`).
  - Ein Modellkandidat auf dieser Zeile wird bestätigt. Fehlt er, wird ein Kandidat aus der Zeile abgeleitet (`validation.origin = rule`).
- Der Wert muss der ganze Rest seiner Kopfzeile sein (erste 600 Zeichen). Zwei verschiedene Werte bestätigen nichts.

**Ergebnis auf den Daten:** Alle 189 Redwood-Rechnungen erhalten Leistungszeitraum und Aussteller. Ich habe alle Werte durchgesehen:
- 9 Aussteller: Redwood 65 (= die eigenen Rechnungen aus E43), Limmatblick 24, Northgate 21, Cobaltline 17, Nimbusforge 17, Arcfield 16, Kaldera 13, Orrery 13, Fjordhall 3.
- 24 Monate von 2024-07 bis 2026-06.
- Jeder Wert ist wörtlich der Inhalt seiner Kopfzeile.

EnterpriseRAG ist nicht betroffen: Dort gibt es keine bestätigten Rechnungen.

## E47: Vertragsfamilien im Graph

Opt-in-Regel `contract-family-v1` im `Resolver` (`src/wipro/contract_family.py`, `wipro sync-graph --rule contract-family-v1`). Kategorie und Kennung kommen aus den bestätigten Spalten (`document_type`, `document_identifier`); nur Dokumente mit bestätigtem Fachtyp nehmen teil.

| Kante | wann | Beleg |
|---|---|---|
| `DESCRIBES` Dokument → Vertrag | Vertragsdokument (Vertragsarten, Order Form, Renewal Order, Nachtrag) mit eigener bestätigter Kennung | Kennungszeile `Contract no.: X`, `Amendment no.: X` … |
| `HAS_PARTY` Vertrag → Organisation | Parteien im Kopf `Name ("Rolle")`. **Kunde:** Customer, Licensee, Lessee, Tenant. **Lieferant:** Provider, Supplier, Licensor, Lessor, Landlord. | Parteizeile und Kennungszeile |
| `REFERENCES` Dokument → Dokument | Rechnung, Nachtrag, Order Form, Renewal Order oder Entwurf nennt seinen Vertrag (`Contract: X` oder `… to the <…> Agreement X`). Ziel ist das eine Dokument mit der bestätigten Kennung X, nicht das Dokument selbst. | Zeile mit der Kennung |

- Die Vertragsknoten haben dieselbe Identität wie bisher: Art `Contract` und Kennung.
- Organisationen werden wie bisher aufgelöst: mit Rechtsform global, ohne Rechtsform pro Dokument.
- Die Kanten tragen keine Gültigkeit; Daten bleiben an den Dokumenten.

**Ergebnis auf den Daten** (Simulation mit `scripts/simulate_family_graph.py`, ohne DB-Änderung):

| Redwood-Graph | vorher | mit `contract-family-v1` |
|---|---:|---:|
| verbundene Dokumente | 64 von 281 | **242 von 281** |
| DESCRIBES / HAS_PARTY / REFERENCES | 0 / 0 / 0 | 36 / 72 / 219 |

Ich habe alle 72 HAS_PARTY-Kanten durchgesehen, alle Rollen stimmen:
- Bei Lieferantenverträgen ist Redwood Kunde, bei Kundenverträgen Lieferant.
- Bei der Miete ist Limmatblick Vermieterin und Redwood Inference GmbH Mieterin.

Ein Entwurf (`LBI-MV-2024-0117-N2`) trägt dieselbe Kennung wie der ausgeführte Nachtrag N2. Er erhält korrekt keine Vertragskanten, nur `REFERENCES` auf den Grundvertrag.

## Messung (Testkatalog Redwood)

Messskripte: `scripts/simulate_v3_exclusions.py` und `scripts/simulate_family_graph.py`. Beide lesen nur.

- **Gültigkeitszeitpunkt einer Frage:**
  - bei Z2-Fragen das Datum `from <Datum>?` („As of 19 August 2025, which … will apply **from 1 September 2025**?“);
  - sonst `As of <Datum>`;
  - sonst `as_of` aus `questions.jsonl`.
- **Organisationen einer Frage:** die Vertragsparteien der „muss“-Dokumente ausser Redwood. Das steht stellvertretend für eine gelungene Entitätsauflösung.
- **Graphsuche:** wie Suche B im V3-Design.

Entwicklung zuerst, der Test einmalig nach Festlegung der Regeln:

| „darf nicht“ ausschliessbar | Entwicklung vorher | **Entwicklung mit E46** | Test vorher | **Test mit E46** |
|---|---:|---:|---:|---:|
| zeitlich | 86 / 614 (14 %) | **496 / 614 (81 %)** | 131 / 1'577 (8 %) | **1'293 / 1'577 (82 %)** |
| fachlich | 189 / 274 (69 %) | **219 / 274 (80 %)** | 359 / 561 (64 %) | **435 / 561 (78 %)** |
| „muss“ fälschlich ausgeschlossen | 0 / 103 | 0 / 103 | 6 / 203 | 6 / 203 (dieselben, nicht von E46) |

| Graphsuche erreicht „muss“ | vorher | **mit E47** |
|---|---:|---:|
| Entwicklung (94 Fragen mit Organisation) | 48 / 97 | **94 / 97** |
| Test (182 Fragen mit Organisation) | 135 / 187 | **183 / 187** |

Kandidaten pro Frage nach der Graphsuche: Entwicklung 3.3 → 17.6, Test 3.7 → 19.4. Das entspricht der Vertragsfamilie statt einzelner Erwähnungen.

**Ausschlüsse:** Gezählt werden nur Ausschlüsse über bestätigte Werte. Das sind:
- die Gültigkeit (E41);
- der Leistungszeitraum (E46);
- eine ganze Ablösung (E45, mit dem Datum des ändernden Dokuments);
- ein Entwurf (Fachtyp `draft_amendment`);
- eine andere Partei (Kunde, Aussteller oder Vertragspartei ausser Redwood).

Ob und wie V3 diese Gründe verwendet, regelt das V3-Design (siehe unten).

## Befund für V3: Laufzeitende und Nachträge

Die 6 fälschlich ausgeschlossenen „muss“-Dokumente im Test stammen **nicht** aus E46/E47, sondern aus der bestehenden Gültigkeit (E41). Alle betreffen Fragen nach dem **Ende einer Laufzeit**, zum Beispiel „What is the current end of the fixed lease term …?“ am 2026-06-15. Der Nachtrag, der die Laufzeit verlängert, ist ab 2027-01-01 gültig. Die neue Laufzeit ist aber schon vereinbart, und die Frage braucht genau diesen Nachtrag.

Ein harter Gültigkeitsfilter verliert diese Dokumente. V3 sollte bei Fragen zum Laufzeitende Nachträge mit späterer Gültigkeit nicht ausschliessen. Auf der Entwicklung trat der Fall nicht auf; deshalb ist er erst im Test sichtbar.

## Vorschlag für V3 (zur Absprache mit Bruno)

Diese Vorschläge betreffen Brunos V3-Code und das V3-Design. Umgesetzt sind sie nicht.

1. **Leistungszeitraum als Ausschluss:** Eine Rechnung mit bestätigtem `service_period`, der den Gültigkeitszeitpunkt nicht enthält, wird ausgeschlossen (`other_period`). Rechnungen ohne Zeitraum bleiben. Fragt jemand ausdrücklich nach einem Abrechnungsmonat, ist dieser Monat der Zeitpunkt.
2. **Aussteller und Parteien als fachlicher Ausschluss:** Bestätigter Aussteller (`supplier_name`) bzw. HAS_PARTY-Partei weicht von der aufgelösten Organisation der Frage ab → ausschliessen. Redwood selbst unterscheidet nichts und zählt nicht.
3. **Graphsuche über die Vertragsfamilie:** Die Suche verläuft über `HAS_PARTY`, `DESCRIBES` und `REFERENCES`. Mit Suche B erreicht V3 so innerhalb von drei Schritten Vertrag, Nachträge und Rechnungen. Organisationen bleiben Startpunkt, `MENTIONS` wird weiter nicht verfolgt.
4. **Laufzeitende:** siehe Befund oben.

## Ausführen (nach dem Merge, auf dem Server)

Vorher Backup. E46 ersetzt die JSONB-Attribute, E47 synchronisiert den Graph.

```bash
C=data/search-corpus-e24-v2/corpus.jsonl; R=runs/full-e24-v2b/attributes
uv run python scripts/postprocess_candidates.py $R/final/candidates.jsonl $C \
  --rule field-context-v2 --rule document-category-v1 --rule customer-bill-to-v1 --rule invoice-header-v1 \
  --output $R/confirmed-v5/candidates.jsonl
uv run wipro import-extractions $R/confirmed-v5/candidates.jsonl --dry-run --replace
uv run wipro import-extractions $R/confirmed-v5/candidates.jsonl --replace
uv run wipro project-attributes --dry-run      # erwartet: keine Änderung der Spalten
PGOPTIONS='-c enable_seqscan=off -c enable_mergejoin=off -c enable_hashjoin=off' \
  uv run wipro sync-graph runs/full-e24-v2b/relations/merged/relations.jsonl \
  --rule version-edges-v1 --rule contract-family-v1 --dry-run
PGOPTIONS='-c enable_seqscan=off -c enable_mergejoin=off -c enable_hashjoin=off' \
  uv run wipro sync-graph runs/full-e24-v2b/relations/merged/relations.jsonl \
  --rule version-edges-v1 --rule contract-family-v1
```

**Erwartet:**
- `import-extractions`: 50'281 Dokumente, davon 189 mit neuem Leistungszeitraum und Aussteller.
- `sync-graph`: 327 neue Kanten (36 DESCRIBES, 72 HAS_PARTY, 219 REFERENCES); die 12 SUPERSEDES und alle `MENTIONS` bleiben unverändert.

Historischer Befehl (25.11.2026): `version-edges-v1` ist durch v2 ersetzt (E48) und in der CLI nicht mehr wählbar. Für den heutigen Stand `sync-graph` mit `--rule version-edges-v2 --rule contract-family-v1 --rule ticket-references-v1` ausführen wie in der [Reproduktion](reproduktion.md) (Schritt 4).

## E49: Tickets verweisen auf die genannten Dokumente

Stand: 01.12.2026.

### Ausgangslage

Jede W-Frage („Welcher Preis wurde für Monat X verrechnet, und stimmt er mit dem Vertrag überein?“) hat drei „muss“-Dokumente: die Rechnung, das Vertragsdokument und ein Ticket zur Rechnungsprüfung, zum Beispiel:

```
description:
FIN-2264 – invoice check, November 2025.

Invoice KLD-INV-2025-1187 from Kaldera Cloud Oy does not match the contract:
- H100 SXM rate per GPU-hour: invoice states EUR 1.94, contract value for this period is EUR 1.89 (KLD-RSV-2025-03-A1).
```

V1 und V3 verpassen das Ticket in beiden W-Fragen der Entwicklung (Lauf vom 30.11., [V3-Entwicklung](v3-entwicklung.md)). In V3 erreicht die Graphsuche nur Rechnung und Vertragsdokument; die zwei übrigen Plätze füllt die Vektorsuche mit anderen Dokumenten. Das Ticket ist nicht ausgeschlossen, aber nicht verbunden: Es nennt Rechnung und Vertragsdokument nur im Fliesstext und hat keinen Fachtyp (E42: Ticket ist eine Form). `contract-family-v1` gibt ihm deshalb keine Kante.

### Regel `ticket-references-v1`

Opt-in-Regel im `Resolver` (`src/wipro/ticket_references.py`, `wipro sync-graph --rule ticket-references-v1`), ohne Modelllauf:

- Nur Dokumente der Form `issue_ticket`.
- `REFERENCES` Ticket → Dokument für jede Kennung im Text, die genau ein anderes Dokument als bestätigte Kennung (E41) trägt. Die eigene Kennung des Tickets (`FIN-2264`) zählt nicht.
- Beleg ist die Zeile mit der Kennung. Die Kante trägt keine Gültigkeit.
- Wiki-Seiten, CRM-Einträge, Mails und Chats nennen ebenfalls Kennungen (Redwood: 10, 5 und 9 Dokumente), aber als Übersicht oder Erwähnung. Sie sind kein Beleg eines einzelnen Falls und stören V3 schon heute beim Auffüllen; sie erhalten keine Kante.

V3 braucht keine Änderung: Die Graphsuche folgt `REFERENCES` bereits (E47). Ein Ticket mit Kante zum Vertragsdokument liegt im dritten Schritt (Organisation → Vertrag → Vertragsdokument → Ticket).

### Ergebnis (Simulation mit `scripts/simulate_ticket_references.py`, ohne DB-Änderung)

- **Kanten:** 15 neue REFERENCES aus allen 8 Redwood-Tickets (je Rechnung und Vertragsdokument; Arcfield nur Rechnung). EnterpriseRAG: 0 Kanten aus 4'108 Tickets, dort gibt es keine bestätigten Kennungen.
- **Graphsuche B** (wie E47, Organisationen aus den Vertragsparteien der „muss“-Dokumente). Die Regel wurde auf der Entwicklung festgelegt; Test einmalig danach.

| Graphsuche erreicht | Entwicklung vorher | **Entwicklung nachher** | Test vorher | **Test nachher** |
|---|---:|---:|---:|---:|
| „muss“ der W-Fragen | 3 / 6 | **6 / 6** | 4 / 8 | **7 / 8** |
| „muss“ alle Klassen | 94 / 97 | **97 / 97** | 183 / 187 | **186 / 187** |
| „darf nicht“ alle Klassen | 489 | 489 | 1'208 | 1'208 |
| Kandidaten (Summe) | 1'658 | 1'718 | 3'536 | 3'582 |

- Kein zusätzliches „darf nicht“-Dokument in irgendeiner Klasse; die zusätzlichen Kandidaten sind die Tickets selbst.
- **Test, nicht erreicht:** `W-GPU-ARC-01`. Das Arcfield-Ticket erhält nur die Kante zur Rechnung; über die Rechnung läge es im vierten Schritt. Erst im Test sichtbar, deshalb nicht angepasst.
- 2 W-Fragen im Test haben in der Simulation keine Organisation und sind nicht bewertet.

### V3 auf den Entwicklungsfragen (01.12.2026)

Nach `sync-graph` (unten) V3 auf den 51 Entwicklungsfragen von [V3-Entwicklung](v3-entwicklung.md), sonst wie der Lauf vom 30.11. (Code `origin/main` plus E49, Antwortmodell `gemma4:e4b`, Projektserver). Die Antwortspalten sind die grobe Wortprüfung von `scripts/compare_v3_runs.py`, keine Bewertung nach E27.

| V3 | Recall@5 | MRR@5 | Muss-Recall | Fragen mit ungültigem Dok. | zeitlich ungültig/Frage | erwartete Werte genannt | ungültige Werte genannt |
|---|---:|---:|---:|---:|---:|---:|---:|
| vorher (30.11.) | 0.661 | 0.908 | 0.922 | 34 (67 %) | 0.86 | 52/53 | 13/95 |
| **mit E49** | **0.674** | 0.908 | **0.941** | **32 (63 %)** | **0.78** | 51/53 | 14/95 |

- **W-Fragen:** Das Ticket steht in den Top 5 (Rang 3 bzw. 4), Muss-Recall 0.5 → 1.0. Beide Antworten nennen Rechnungs- und Vertragswert (EUR 1.94 / 1.89, USD 2.31 / 2.05).
- **Nebenwirkung:** Das Ticket seiner Familie steht in **47 von 51 Fragen** in den Top 5. Graphkandidaten kommen in V3 vor dem Auffüllen, und nach den Ausschlüssen bleiben pro Familie nur wenige zulässige Graphdokumente; das Ticket verdrängt meist ein Dokument aus dem Auffüllen. Daher weniger ungültige Dokumente, aber für Fragen ausserhalb von W ist es fachlich unpassend (im Testkatalog nicht als „darf nicht“ markiert).
- **Antworten praktisch gleich** (eine erwartete Angabe weniger, ein ungültiger Wert mehr). In zwei Preisfragen (Z2-GPU-NFC-04, Z3-GPU-NFC-03) nennt die Antwort zusätzlich einen weiteren Wert aus einem „anderen Dokument“; das passt zum Ticket, ist aber nicht einzeln geprüft.
- **Vorschlag für V3 (Bruno):** Tickets nur bei Widerspruchsfragen (`intent = contradiction`) als Graphkandidaten zulassen, sonst wie Dokumente ohne Kante behandeln.

Laufordner auf dem Server: `~/wipro-runs/w-tickets/eval-20261201-1123/` (ohne Antworten, W-Fragen mit Antworten) und `~/wipro-runs/w-tickets/antworten-20261201-1159/` (51 Fragen mit Antworten).

### Ausführen (auf dem Server)

Ausgeführt am 01.12.2026 nach Backup (`backups/wipro_v3-before-e49-20261201-1114.dump`): Probelauf und Lauf je `edges_inserted` 15, `edges_updated` 0, `edges_deleted` 0, `jsonb_updated` 8. Die Regel ergänzt nur Kanten; die übrigen Regeln bleiben wie im letzten Lauf.

```bash
PGOPTIONS='-c enable_seqscan=off -c enable_mergejoin=off -c enable_hashjoin=off' \
  uv run wipro sync-graph runs/full-e24-v2b/relations/merged/relations.jsonl \
  --rule version-edges-v2 --rule contract-family-v1 --rule ticket-references-v1 --dry-run
```

Erwartet: 15 neue Kanten (REFERENCES), keine geänderten oder gelöschten.

## Vorbehalte

- **Kein Gold:** Für Leistungszeitraum, Aussteller, DESCRIBES, HAS_PARTY und REFERENCES gibt es kein Gold. Die Precision stützt sich auf die vollständige Durchsicht aller 189 Rechnungen und aller 72 HAS_PARTY-Kanten, die Wirkung auf den Testkatalog.
- **Vorlagennähe:** Beide Regeln passen zu den Redwood-Vorlagen mit festem Kopf. In EnterpriseRAG wirken sie nicht.
- **Simulation:** Die Zahlen simulieren die Ausschlüsse und die Graphsuche nach dem Design. Sie sind keine Messung von V3 selbst.
- **Testkatalog:** Er dient nur zur Messung. Die Regeln lesen weder Gold noch Testkatalog.
