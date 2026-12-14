# Versionskanten (AMENDS/SUPERSEDES) im Graph

Stand: 25.11.2026. Entscheidung [E44](entscheidungen.md). Vorgänger: [Graph-Erstellung](graph-erstellung.md), [Zusammenführung E24](extraktion-zusammenfuehrung.md#importergebnis-wipro_v3-21112026).

## Ausgangslage

`wipro_v3` hatte nach dem E24-Import 150'184 Kanten, davon 150'173 `MENTIONS`. Bestätigte `AMENDS`- oder `SUPERSEDES`-Kanten gab es keine einzige. Die Kandidaten wurden extrahiert, scheiterten aber an den Prüfungen von `relation-checks-v1`.

Ohne Versionskanten filtert V3 zeitlich nur über `valid_from`/`valid_to`, und die Kernhypothese „der Graph erkennt Nachtrag und Ablösung“ hat keine Daten. Diese Lücke ist Variante B aus der V3-Besprechung: die Endpunktauflösung für AMENDS/SUPERSEDES.

## Gold und Messaufbau

Relationsgold 1.0.0 (Dataset 0.6.0, `wipro-rag-datasets` PR #7, Commit `53c9105`). Laut dem README des Golds hat ein Agent alle Fälle einzeln geprüft; eine menschliche Zweitprüfung gibt es nicht.

| Split | Gold-Kanten | davon auf Dokumenten in `wipro_v3` | bewertete Dokumente (positiv/negativ) |
|---|---:|---:|---:|
| Entwicklung | 16 (6 AMENDS, 10 SUPERSEDES) | 4 | 22 |
| Test | 12 (6 AMENDS, 6 SUPERSEDES) | 0 | 18 |

277 der 281 bestehenden Redwood-Dokumente sind im Gold `unreviewed`, also weder positiv noch negativ. Das geprüfte Gold steckt in 36 neuen Dokumenten (Familien Vale und Sable für Entwicklung, Ibis und Moss für Test). Diese Dokumente gehören nicht zum Benchmark-Bestand.

**Entscheid: separate Messung, keine Aufnahme in `wipro_v3`.** Würde man die 36 Dokumente aufnehmen, änderte sich der Benchmark-Korpus, und die V1/V2-Baselines müssten neu laufen.

### Extraktion der 36 Dokumente (`rel36-e24`, 25.11.2026)

- **Konfiguration wie im Hauptlauf:** Modal, vLLM 0.33.0, H100, `google/gemma-4-E4B-it@4ecc2ba6`, Prompt `relation-output-v3`, Attribut-Labels und Profil `slm-v3-v1`. Ein Teil mit 36 Dokumenten, Volume `wipro-e24`, Lauf `/runs/rel36-e24`. Kosten unter 2 USD.
- **Abweichung von der Laufumgebung:** Beim Neubau des Images hat `pip` neuere Unterpakete aufgelöst als am 19.11. Die neue FlashInfer-Version kompiliert ihren Sampler beim Start und scheiterte am fehlenden `nvcc`. Deshalb startet vLLM jetzt mit `VLLM_USE_FLASHINFER_SAMPLER=0`. Alle Anfragen nutzen `temperature 0`, der Sampler ändert die Ausgabe also nicht. Die übrigen Unterschiede der Unterpakete können die Ausgabe aber leicht verändern.
- **Nachverarbeitung wie im Hauptlauf:** `role-context-v1`, `supersedes-trigger-v1`, `date-cue-v1`, dann `field-context-v2`, `document-category-v1` und `customer-bill-to-v1`. Für die Auflösung der Ziele zählen die bestätigten Dokumentkennungen.
- `scripts/modal_extract.py` nimmt Lauf und Korpus neu als Argumente (`--run`, `--corpus`). Der Hauptlauf verhält sich unverändert.

### Messskript

`scripts/score_relations.py` prüft jedes Dokument genau wie `sync-graph` (`Resolver`) und vergleicht gerichtete Kanten „Quelle → Typ → Ziel-Dokument“ mit dem Gold:

- **Kandidat:** Typ und Ziel stimmen.
- **Bestätigt:** Die Kante besteht zusätzlich alle Prüfungen.

Fehltreffer zählen aus positiven und negativen Dokumenten (Entwurf, reiner Verweis). Für jedes Dokument wird ein einzelner Chunk über den ganzen Text angenommen.

## Ursachen (Entwicklung, ohne neue Regel)

| Fall | Kanten | Ursache |
|---|---:|---|
| bestätigt | 2 | – |
| `supersedes Order Form OF-…-01` | 1 | Ziel wird nur aufgelöst, wenn der ganze Text der Kennung entspricht |
| `This Amendment No. 1 supersedes Clause 4.1` | 3 | Ziel ist die Klausel; den betroffenen Vertrag nennt nur der Titel |
| `The parties supplement …`, `… is deleted and replaced in full`, `The parties substitute a new Annex T for the whole of Annex T in …` | 6 | Quelle implizit, Stichwort hinter dem Ziel, Ersetzung als AMENDS erfasst |
| kein Kandidat | 4 | Das Modell hat die Aussage nicht als Relation geliefert |

## Regel `version-edges-v1`

Code: `src/wipro/version_edges.py`. Sie war opt-in im `Resolver` und wurde mit `wipro sync-graph --rule version-edges-v1` aktiviert; ohne `--rule` bleibt alles wie bisher. Seit E48 ersetzt `version-edges-v2` die Regel (siehe [unten](#regel-version-edges-v2-e48-26112026)); `version-edges-v1` ist in der CLI nicht mehr wählbar. Sie gilt nur für AMENDS/SUPERSEDES mit dem aktuellen Dokument als Quelle.

1. **Kennung im Zieltext:** `Order Form OF-RWC-MSA-2025-0731-01` wird aufgelöst, wenn darin genau eine bestätigte Dokumentkennung als ganzes Token vorkommt.
2. **Teilablösung oder -änderung einer Bestimmung:** Ist das Ziel eine Klausel, ein Anhang oder ein Schedule, oder steht der Zieltext nicht im Beleg, dann nennt der Titel den betroffenen Vertrag (`to the Model License Agreement ORL-LIC-2025-04`, genau eine solche Zeile in den ersten 400 Zeichen). Die Bestimmung wird zum Geltungsbereich, und die Titelzeile wird als zweiter Beleg an die Kante gehängt.
3. **Ausgeführte Aussage ohne „this …“ als Subjekt:** `The parties supplement/substitute/amend …` oder `… is amended / is deleted and replaced …`. Das aktuelle Dokument ist dann das ändernde Instrument.
4. **Typ:** Ein AMENDS mit Ersetzungsformulierung (`deleted and replaced`, `replaced in full`, `substitute a new … for the whole of`, `in its entirety`) wird zu SUPERSEDES. Das entspricht der Gold-Semantik: SUPERSEDES ist eine Ersetzung, auch wenn sie auf eine Klausel beschränkt ist.

**Aufgehoben werden nur diese Prüfungen:** Endpunkt nicht aufgelöst, Ziel nicht im Beleg, Quelle implizit, Stichwort fehlt vor dem Ziel, Geltungsbereich fehlt.

**Nie bestätigt wird eine Kante:**
- mit Verneinung, Vorschlag oder Entwurf;
- mit einer Bedingung oder einem ungültigen Datum;
- mit falschen Arten oder einem Beleg, der nicht aus der Quelle stammt;
- aus einem Dokument, dessen Titel einen Entwurf oder Vorschlag anzeigt;
- mit Modalverb (`would`, `may`).

Die Kandidaten erhalten `version_repair` mit der ursprünglichen Fassung und `validation.rule = relation-checks-v1+version-edges-v1`.

**Geltungsbereich (E45):** Mit der Regel erhalten AMENDS/SUPERSEDES-Kanten zusätzlich `scope_kind`. Der Wert ist `document` bei „in its entirety“, „entire document“ oder „the whole agreement“, sonst `part`; ohne Scope bleibt er leer. Er wird in der Relationsprüfung bestimmt. `scope_kind` gehört nicht zur Kantenidentität, die `edge_id` bleibt also gleich.

**Nutzung in V3:** Massgebend ist [V3-Retrieval](v3-retrieval.md) in der Fassung von PR #19 (`feat/v3-retrieval`, Absprache 25.11.2026). V3 erkennt „ganzes Dokument“ über die Wortliste `entire|whole|full|vollständig|gesamt…` im `scope`-Text und nimmt als Datum nur `valid_from` der Kante. Für die 12 Kanten in `wipro_v3` heisst das:

- Die 2 ganzen Ablösungen haben den `scope` „in its entirety“. Die Wortliste trifft ihn nicht, beide gelten in V3 als Teiländerung (`scope_kind` ist dagegen `document`).
- Keine der 12 Kanten hat ein eigenes `valid_from`, alle erhalten die Rolle `date_unconfirmed`. Die Quelldokumente haben ein bestätigtes `valid_from`, V3 verwendet es aber nicht.
- Die Versionskanten bewirken in V3 deshalb derzeit keinen Ausschluss. Sie erschliessen in der Graphsuche aber Nachtrag und Grundvertrag. Soll V3 die ganzen Ablösungen nutzen, genügt es, `scope_kind` statt der Wortliste zu lesen und auf das bestätigte `valid_from` der Quelle zurückzufallen. Das wäre bei 12 von 296 Redwood-Fragen wirksam (Order Form 01 von Halvorsen ab 2026-03-01, von Tessellate ab 2026-07-01).

## Ergebnis

Zahlen: [manifeste/version-edges-v1-redwood.json](manifeste/version-edges-v1-redwood.json).

| bestätigte Kanten | ohne Regel | **mit `version-edges-v1`** |
|---|---|---|
| Entwicklung (16) | 2, P 1.00, R 0.12 | **12, P 1.00, R 0.75** |
| Test (12, einmalig) | 1, P 1.00, R 0.08 | **7, P 1.00, R 0.58** |

| Test pro Typ | mit Regel |
|---|---|
| SUPERSEDES (6) | 5 bestätigt, P 1.00, R 0.83 |
| AMENDS (6) | 2 bestätigt, P 1.00, R 0.33 |

Es gibt keine einzige falsche bestätigte Kante. Entwürfe („if approved, this proposal would amend …“) und reine Verweise bleiben unbestätigt. Die verbleibenden Lücken sind fast nur AMENDS-Aussagen, die das Modell gar nicht als Kandidaten liefert (`the parties add to Annex D of …`, `an additional reporting duty applicable to the entire document …`), sowie ein externes Ziel ohne Dokument im Korpus.

### Wirkung auf `wipro_v3` (Simulation ohne DB)

Simuliert wurde mit dem Hauptlauf (`relations/merged`) und dem aktuellen Attributstand (`confirmed-v4`). Ergebnis: **12 neue SUPERSEDES-Kanten statt 0**, alle bei Redwood, alle von Hand durchgesehen und plausibel:
- Nachträge auf ihren Grundvertrag (z. B. Orrery, Marigold, Kaldera, Nimbusforge, Northgate, Fjordhall, Limmatblick), mit der abgelösten Klausel oder dem Anhang als Geltungsbereich;
- Order Form 02 auf Order Form 01 (Halvorsen, Tessellate);
- Renewal Orders auf ihren Rahmenvertrag (Brindlewood, Nimbusforge).

In EnterpriseRAG wird keine Versionskante bestätigt, obwohl es dort 184 AMENDS/SUPERSEDES-Kandidaten gibt.

## Übernahme in `wipro_v3` (nach dem Merge)

Vorher Backup. `sync-graph` schreibt den ganzen Lauf in einer Transaktion. Mit den Indizes aus E40 dauerte der letzte vollständige Lauf 2 h 29 min. Unveränderte Kanten werden nicht neu geschrieben.

Historisch (E44) mit `--rule version-edges-v1` ausgeführt; diese Regel ist durch v2 ersetzt (E48) und in der CLI nicht mehr wählbar. Heute mit den Regeln des Messstands (ohne `--dry-run` wie in der [Reproduktion](reproduktion.md), Schritt 4):

```bash
PGOPTIONS='-c enable_seqscan=off -c enable_mergejoin=off -c enable_hashjoin=off' \
  uv run wipro sync-graph runs/full-e24-v2b/relations/merged/relations.jsonl \
  --rule version-edges-v2 --rule contract-family-v1 --rule ticket-references-v1 --dry-run
```

Erwartet beim damaligen Lauf mit v1: 12 neue Kanten (`edges_inserted`), übrige Kanten unverändert, `jsonb_updated` bei den Dokumenten mit geänderten Kandidaten. Mit v2 kommt die Kante der Kaldera-Mitteilung hinzu (13 Versionskanten, siehe unten).

Nach E45 (`scope_kind`) wird derselbe Befehl nochmals ausgeführt. Erwartet: `edges_updated` 12 (neue Eigenschaft), sonst keine Änderung.

## Regel `version-edges-v2` (E48, 26.11.2026)

Anlass ist die Ursachenanalyse des V3-Durchlaufs A' ([V3-Entwicklung](v3-entwicklung.md), Ursachen C und D). Mit Cyrill abgesprochen am 26.11.2026. `version-edges-v2` ersetzt v1 (`sync-graph --rule version-edges-v2`) und ändert vier Dinge:

1. **Modalwort nur, wenn es die Änderung regiert.** v1 sperrte jede Aussage mit *would, could, may, might, intend…, plan…*. Die Kaldera-Mitteilung KLD-TRM-2026-01 („based on clause 7 … and the **planned** closure of the H100 SXM pool at KLD-HEL-1, we adjust the contractual terms as follows, effective 2026-01-28“) blieb deshalb unbestätigt, obwohl die Änderung verbindlich ist. v2 sperrt nur, wenn das Modal- oder Absichtswort vor dem Änderungsverb steht (`would amend`, `may supplement`, `plans to adjust`, bis drei Wörter dazwischen), und weiterhin bei *proposed, proposal, propose, shall be proposed* überall.
2. **Vertragszeile als Ziel.** Steht das Ziel nicht im Beleg, nennt neben „to the … Agreement X“ auch eine Kopfzeile `Contract: X` den betroffenen Vertrag. Nennen beide Zeilen etwas, muss es dieselbe Kennung sein.
3. **Datum aus der eigenen Aussage.** Hat der Kandidat kein `valid_from`, übernimmt die Kante genau ein ISO-Datum nach `effective` (`effective 2026-01-28`, `effective from …`) aus ihrem Beleg.
4. **Neu festgelegte Begriffe (`changed_terms`).** Jede AMENDS/SUPERSEDES-Kante listet die Begriffe, die ihr Dokument mit neuem Wert nennt: die Tabellenzeilen bzw. Zeilen `- <Begriff>: from X to Y` direkt nach der ersten Zeile „the following terms apply“ / „as follows“ (Kopfzeile einer Tabelle ausgenommen). Wie `scope_kind` nicht Teil der Kantenidentität. V3 nutzt sie für den Ausschluss `superseded_term` ([V3-Retrieval](v3-retrieval.md), Schritt 4).

**Verworfen: Enddatum für Nachträge aus „The term is not affected and ends on X“.** Das Gold führt dort kein `expiration_date` (`not_stated`), und die Regel ist falsch, sobald eine Verlängerung den Vertrag weiterführt: Brindlewood A1 (Datenresidenz EU ab 2025-06-01) nennt das Ende 2026-01-31, die Renewal R1 verlängert bis 2027-01-31 und lässt die Datenresidenz unverändert. Ein Enddatum hätte A1 ab Februar 2026 ausgeschlossen. Ursache C löst stattdessen die Regel „späteste Änderung desselben Begriffs“ in V3.

**Messung.** Relationsgold Entwicklung (36 Dokumente plus Redwood-Hauptlauf, `scripts/score_relations.py`): v1 und v2 gleich, bestätigt 12 von 16, Precision 1.00, keine neuen Fehltreffer. Die Kaldera-Mitteilung ist im Relationsgold nicht geprüft (`unreviewed`) und zählt dort nicht. Simulation auf den 281 Redwood-Dokumenten von `wipro_v3` (lesend): eine neue Kante `AMENDS` KLD-TRM-2026-01 → KLD-RSV-2025-03 mit `valid_from` 2026-01-28, Scope „end of the reservation term: from 2027-03-31 to 2026-04-30“, `scope_kind` `part`; die 12 SUPERSEDES-Kanten unverändert bis auf `changed_terms`. Alle 13 Begriffslisten mit den Änderungstabellen der Dokumente verglichen: alle stimmen.

**Übernahme in `wipro_v3`:** Vorher Backup. Danach erwartet: `edges_inserted` 1, `edges_updated` 12 (neue Eigenschaft), sonst keine Änderung. Ausgeführt am 30.11.2026 nach Backup (`backups/wipro_v3-before-e48-20261127-1334.dump`): Probelauf und Lauf wie erwartet (`edges_inserted` 1, `edges_updated` 12, `edges_deleted` 0, `jsonb_updated` 13; [sync.json](../results/v3-dev-20261127/sync.json)). Messung danach unter [V3-Entwicklung](v3-entwicklung.md).

```bash
PGOPTIONS='-c enable_seqscan=off -c enable_mergejoin=off -c enable_hashjoin=off' \
  uv run wipro sync-graph runs/full-e24-v2b/relations/merged/relations.jsonl \
  --rule version-edges-v2 --rule contract-family-v1 --dry-run
PGOPTIONS='-c enable_seqscan=off -c enable_mergejoin=off -c enable_hashjoin=off' \
  uv run wipro sync-graph runs/full-e24-v2b/relations/merged/relations.jsonl \
  --rule version-edges-v2 --rule contract-family-v1
```

## Vorbehalte

- **Kleines Gold:** Entwicklung 16 und Test 12 Kanten. Bei Recall und Precision ist die Unsicherheit entsprechend gross. Das Gold hat ein Agent geprüft, nicht ein Mensch.
- **Vorlagennahe Regeln:** Die Muster für Titel und ausgeführte Aussagen passen zu den Redwood-Vorlagen. In EnterpriseRAG wirken sie nicht.
- **Leicht andere Laufumgebung für die 36 Dokumente** (siehe oben). Die 12 Kanten in `wipro_v3` stammen dagegen aus dem unveränderten Hauptlauf.
- **AMENDS bleibt schwach** (Recall 0.33 im Test). Mehr ginge nur mit einem anderen Prompt oder Textregeln ohne Modellkandidat, beides nicht in diesem Schritt.
