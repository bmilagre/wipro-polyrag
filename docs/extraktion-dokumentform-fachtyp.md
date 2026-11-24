# Dokumentform und Fachtyp trennen

Stand: 24.11.2026. Entscheidung [E42](entscheidungen.md). Vorgänger: [Bestätigung und Projektion](extraktion-bestaetigung.md) (E41).

## Ausgangslage

Nach E41 hatten 28'730 von 50'281 Dokumenten (57 %) einen `document_type`. Eine Prüfung in `wipro_v3` zeigte, dass die Lücke nicht an der Extraktion lag. 50'274 Dokumente haben einen `document_type`-Kandidaten. Es gab drei Ursachen:

| Ursache | Dokumente | Beispiel |
|---|---:|---|
| nur verworfene Kandidaten | 9'687 | Das Modell gibt als Text das Label selbst zurück (`chat_thread`). Das steht nicht im Text, und `source-span-v1` verwirft es. Betroffen sind 26'632 Kandidaten, fast nur Slack |
| mehrere Labels | 6'015 | Jedes Fenster klassifiziert für sich, z. B. `issue_ticket` + `wiki_page` bei Linear |
| Label passt nicht zur Quelle | 5'842 | `wiki_page` bei Linear, `issue_ticket` bei Slack |

Das eigentliche Problem ist die Bedeutung des Felds. Laut [Labeldefinition](extraktion-labels-tf1-v2.md) ist `document_type` der „inhaltliche Dokumenttyp; Quellsystem ist kein Typ“. Die Labelliste mischt aber zwei Dinge:

- **Form:** was für ein Artefakt das Dokument ist: `chat_thread`, `email_thread`, `issue_ticket`, `finance_ticket`, `pull_request`, `meeting_transcript`, `crm_record`, `wiki_page`.
- **Fachtyp:** was das Dokument geschäftlich ist: Vertragsarten, `amendment`, `draft_amendment`, `renewal_order`, `order_form`, `invoice`, `invoice_correction`, `adjustment_notice`.

Ein Slack-Thread mit dem Label `issue_ticket` ist weder Form noch Thema. Er ist ein Chat, der ein Ticket erwähnt.

**Faustregel:** Bleibt das Dokument dasselbe, wenn man es in ein anderes System verschiebt? Ein Vertrag bleibt ein Vertrag, also ist das ein Fachtyp. Ein Ticket, das in Slack kopiert wird, ist danach eine Chatnachricht, also ist das eine Form.

## Entscheidung

Zwei Felder statt einem, ohne neuen Modelllauf.

### Form (`documents.document_form`)

Die Form folgt aus dem Quellsystem (`source_metadata.source_type`). Sie ist Metadaten, keine Aussage des Modells.

| `source_type` | Form | Dokumente in `wipro_v3` |
|---|---|---:|
| slack | `chat_thread` | 27'692 |
| gmail | `email_thread` | 11'722 |
| jira, linear | `issue_ticket` | 4'116 |
| google_drive | `file` | 2'777 |
| hubspot | `crm_record` | 1'455 |
| fireflies | `meeting_transcript` | 993 |
| github | `pull_request` | 829 |
| confluence | `wiki_page` | 697 |

- `finance_ticket` ist keine eigene Form: Ein Ticket ist ein `issue_ticket`. Das Fachgebiet „Finanzen“ ist Thema, nicht Form.
- Drive-Dateien erhalten die Form `file`. Eine feinere Unterscheidung (Protokoll, Notiz, Vertrag) braucht V3 nicht. Was eine Datei geschäftlich ist, sagt der Fachtyp.

### Fachtyp (`documents.document_type`)

`document_type` enthält nur noch einen bestätigten Fachtyp, sonst `NULL`. **`NULL` heisst „kein Fachtyp“** und ist bei Chats, Tickets, PRs, Transkripten, CRM-Einträgen und Wiki-Seiten der Normalfall, keine Lücke.

Einen Fachtyp tragen können nur die Formen `email_thread` und `file`. Eine Mail kann selbst die Rechnungskorrektur sein, wie bei Redwood. Ein Chat oder eine Wiki-Seite spricht nur über einen Vertrag.

- **Confluence:** ausgeschlossen. Das Redwood-Gold hat für alle 10 Confluence-Dokumente `wiki_page`, also keinen Fachtyp.
- **Themen** (Incident, Billing, Onboarding …): bewusst kein Feld. Themen sind unscharf und oft mehrfach. Als harter Filter würden sie den Recall senken, und die Vektor- und BM25-Suche bildet sie bereits ab.

## Regel `document-category-v1`

Code: `src/wipro/document_category.py`; Regel in `scripts/postprocess_candidates.py`. Sie arbeitet auf den vorhandenen Kandidaten und dem Originaltext und liest kein Gold.

1. Es zählen nur Labels aus der Fachtyp-Liste. Formlabels sind keine Fachtyp-Stimme.
2. Die Form muss einen Fachtyp zulassen (`email_thread`, `file`).
3. **Selbstbezeichnung:** Der stützende Beleg ist eine Überschriftszeile im Kopf des Dokuments, die den Fachtyp selbst nennt (`INVOICE`, `AMENDMENT No. 1`, `Addendum to Master Services Agreement`). Eine Überschriftszeile:
   - beginnt eine Zeile, davor nur Leerraum oder Markup;
   - ist höchstens 80 Zeichen lang;
   - beginnt innerhalb der ersten 600 Zeichen;
   - enthält keinen Doppelpunkt. Damit sind Mail-Kopfzeilen (`Subject: Order form …`) und Feldzeilen (`Invoice no.: RWI-1`) ausgeschlossen.

   Zeilenumbrüche sind echte Umbrüche oder die beiden Zeichen `\n`, die in exportierten EnterpriseRAG-Texten vorkommen. Welche Wörter einen Fachtyp nennen, steht in `CATEGORY_TERMS`: Vertragsarten nennen `agreement`/`contract`, ein Nachtrag `amendment`/`addendum`, eine Rechnung `invoice`, jeweils mit deutschen Entsprechungen. Das Wort muss als Wort beginnen: `lease` trifft nicht „Please“, `correct` nicht „Incorrect“.
4. Genau ein so genannter Fachtyp → der früheste stützende Kandidat wird `confirmed`. Zwei verschiedene Fachtypen in Überschriften → keine Bestätigung (`ambiguous`).

Zusammen mit `field-context-v2` ersetzt die Regel deren `document_type`-Teil. Die übrigen fünf v2-Felder bleiben unverändert. Allein angewendet verhält sich `field-context-v2` wie bisher.

**Warum die Selbstbezeichnung nötig ist:** Ohne Schritt 3 erhielten 176 EnterpriseRAG-Dokumente einen Fachtyp, 168 davon falsch. Die Modell-Labels unterscheiden „ist eine Order Form“ nicht von „handelt von einer Order Form“. Typische Fehler:

- Verhandlungsmails zu einem Vertragsentwurf als `order_form` oder `master_services_agreement`;
- Rückfragen zu Bestellung oder Rechnung als `invoice`;
- eine Bitte um Korrektur als `invoice_correction`;
- interne Playbooks und Kalkulationsblätter als Vertrag.

Bei Redwood fällt das nicht auf, weil die Dokumente dort tatsächlich Verträge und Rechnungen sind und ihren Typ im Titel tragen. Mit Schritt 3 bleibt in EnterpriseRAG genau ein Fachtyp, ein echtes MSA-Addendum. Liste und Urteile: [manifeste/document-category-v1-erag-review.jsonl](manifeste/document-category-v1-erag-review.jsonl).

## Datenhaltung und Projektion

- **Neue Spalte `documents.document_form`** mit `CHECK` auf die acht Formen. In neuen Datenbanken über `database/schema.sql`, in bestehenden über die additive Migration `database/document-form.sql`.
- **`documents.document_type`** bedeutet Fachtyp (Kommentar in der DDL).
- **`attribute-projection-v2`** (`wipro project-attributes`):
  - `document_form` kommt aus `source_metadata.source_type`.
  - `document_type` kommt nur aus einem Fachtyp, den `document-category-v1` bestätigt hat. Ein von einer anderen Regel bestätigter Dokumenttyp (z. B. ein Formlabel `chat_thread` aus `field-context-v2`) ergibt `NULL`.
  - Ohne die Spalte `document_form` bricht der Befehl mit einem Hinweis auf die Migration ab.
- **Import:** keine Änderung. Bestätigt wird ein vorhandener Kandidat mit gültigem Textbeleg; `validation` enthält `rule`, `reason`, `heading`, `category_votes` und `document_form`.

## Messung

Auswertung mit `scripts/score_document_category.py`. Das Gold bleibt unverändert und wird nur in der Auswertung umgerechnet:
- ein Fachtyp-Label im Gold ist das Fachtyp-Gold;
- ein Formlabel bedeutet „kein Fachtyp“, und seine Form ist das Form-Gold (`finance_ticket` → `issue_ticket`).

Vorhergesagt wird, was die Projektion schreiben würde. Grundlage ist `final/` (`role-context-v1`, `supersedes-trigger-v1`, `date-cue-v1`) mit `field-context-v2` und `document-category-v1`. Zahlen: [manifeste/document-category-v1-redwood-erag.json](manifeste/document-category-v1-redwood-erag.json).

| Redwood | Entwicklung (99) | Test (182, einmalig) |
|---|---:|---:|
| Fachtyp Precision | **1.00** (80/80) | **1.00** (152/152) |
| Fachtyp Recall | 0.95 (80/84) | 0.97 (152/157) |
| „kein Fachtyp“ korrekt | 1.00 (15/15) | 1.00 (25/25) |
| Form korrekt | 1.00 (15/15) | 1.00 (25/25) |

Alle 9 verpassten Fachtypen sind Redwood-Mails (`invoice_correction` 7, `adjustment_notice` 2). Für diese Mails hat das Modell in keinem Fenster ein Fachtyp-Label geliefert. Mit den vorhandenen Kandidaten ist dieser Recall nicht erreichbar.

Zum Vergleich `field-context-v2` auf Test: Precision 0.97 (179 Vorhersagen), dabei auch Formlabels wie `email_thread`, wo das Gold einen Fachtyp verlangt.

## Wirkung auf `wipro_v3`

| Spalte | E41 (`field-context-v2`) | E42 |
|---|---:|---:|
| `document_form` | – | 50'281 (100 %) |
| `document_type` | 28'730, überwiegend Formlabels | 233 Fachtypen (Redwood 232, EnterpriseRAG 1) |
| `document_identifier`, `document_version`, Gültigkeit | 240 / 22 / 37 | unverändert |

Ausgänge der Regel über alle 50'281 Dokumente:

| Ausgang | Dokumente |
|---|---:|
| kein Fachtyp-Label | 49'793 |
| keine Überschrift, die den Fachtyp nennt | 189 |
| Form ohne Fachtyp | 66 |
| bestätigt | 233 |

Die „57 %“ von E41 sind kein Vergleichswert, weil sich die Bedeutung des Felds geändert hat.

Probelauf `import-extractions --dry-run --replace` gegen `wipro_v3` (24.11.2026): Alle 50'281 Dokumente bestehen die Prüfungen (Belege, Chunk-Zuordnung, bestätigte Werte). Geschrieben wurde nichts.

## Nutzung in V3

- **Form als harter Filter**, wenn die Frage die Quelle oder Artefaktart nennt („im Slack-Thread“, „im Ticket“).
- **Fachtyp als Filter nur, wo er gesetzt ist.** `NULL` heisst „kein oder unbekannter Fachtyp“ und darf ein Dokument nicht ausschliessen. Bei Fragen nach Vertrag, Nachtrag oder Rechnung werden Dokumente mit passendem Fachtyp bevorzugt, die übrigen nicht entfernt.
- Kombination mit Gültigkeit, z. B. Fachtyp `amendment` und gültig am Stichtag.

## Ausführen (nach dem Merge, auf dem Server)

Vorher Backup von `wipro_v3` und Absprache: Schritt 4 ersetzt die JSONB-Attribute, Schritt 5 sperrt `documents` kurz für Schreiber. V1 und V2 sind nicht betroffen.

```bash
C=data/search-corpus-e24-v2/corpus.jsonl; R=runs/full-e24-v2b/attributes
# 1. Spalte document_form anlegen (additiv, wiederholbar)
docker exec -i wipro-polyrag-db-1 psql -U wipro -d wipro_v3 -v ON_ERROR_STOP=1 < database/document-form.sql
# 2. Regeln auf final/ anwenden (nicht auf confirmed-v2/: die Regel lehnt bereits entschiedene Typen ab)
uv run python scripts/postprocess_candidates.py $R/final/candidates.jsonl $C \
  --rule field-context-v2 --rule document-category-v1 --output $R/confirmed-v3/candidates.jsonl
# 3. Prüfen ohne Schreiben, dann JSONB ersetzen
uv run wipro import-extractions $R/confirmed-v3/candidates.jsonl --dry-run --replace
uv run wipro import-extractions $R/confirmed-v3/candidates.jsonl --replace
# 4. Projektion prüfen und schreiben
uv run wipro project-attributes --dry-run
uv run wipro project-attributes
```

Erwartet bei Schritt 4: `document_form` 50'281, `document_type` 233, die übrigen Spalten wie nach E41.

**Rückweg:** Backup zurückspielen. `import-extractions --replace` mit `confirmed-v2/` setzt nur das JSONB zurück. Die Projektion v2 schreibt dann in `document_type` überall `NULL`, weil kein Wert von `document-category-v1` stammt; `document_form` bleibt gefüllt.

## Vorbehalte

- **Testsatz mehrfach verwendet.** Redwood-Test wurde für `document_type` schon bei E41 einmal ausgewertet. E42 definiert das Feld neu und wertet denselben Test erneut aus. Die Regel wurde auf Entwicklung und auf der EnterpriseRAG-Durchsicht festgelegt.
- **Nach dem Test wurde zweimal gehärtet, ausgelöst durch einen Code-Review, nicht durch Testfehler:** Eine Zeile mit Doppelpunkt ist keine Überschrift, und die Suchbegriffe brauchen eine Wortgrenze. Entwicklung und Test wurden danach neu ausgewertet. Alle Zahlen sind identisch geblieben, und es wurde kein korrekter Fall verloren.
- **Die EnterpriseRAG-Durchsicht ist kein Gold.** Die 176 Urteile stammen von einem Sprachmodell (Claude-Subagent, erste 1200 Zeichen je Dokument); 5 Fälle wurden von Hand nachgeprüft. Sie dienen als Plausibilitätsprüfung der Regel, nicht als Messung.
- **Die Überschriftenregel passt zu Redwood-Vorlagen**, deren Titel den Typ nennen. Geschäftsdokumente ohne solchen Titel erhalten keinen Fachtyp: Recall vor Precision.
- **Mails mit Fachtyp:** 9 Redwood-Mails fehlen, weil das Modell kein Fachtyp-Label geliefert hat. Abhilfe wäre ein gezielter Klassifikationslauf nur für Mails und Dateien, mit der Option „kein Fachtyp“ und der Frage „Ist dieses Dokument selbst ein … oder spricht es nur darüber?“. Er ist nicht umgesetzt; der Nutzen (9 Dokumente) rechtfertigt ihn vor dem Feature Freeze nicht.
- **Die Labelliste der Extraktion bleibt unverändert** (`document-type-labels-e24-v2.txt`). Die Trennung geschieht nach dem Modell. Ein künftiger Lauf sollte Form nicht mehr vom Modell erfragen und für den Fachtyp „keiner“ zulassen.
