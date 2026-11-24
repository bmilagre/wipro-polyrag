# Attribute bestätigen und in Filterspalten übernehmen

Stand: 24.11.2026. Entscheidung [E41](entscheidungen.md).

> **Abgelöst für `document_type` durch [E42](extraktion-dokumentform-fachtyp.md):** Die v2-Regel für den Dokumenttyp bestätigte vor allem Formlabels aus dem Quellsystem (`chat_thread`, `email_thread` …). Seit E42 steht die Form in `document_form`, und `document_type` enthält nur Fachtypen (`document-category-v1`). Die übrigen fünf Felder dieser Seite gelten unverändert. Für `customer_name` ergänzt [E43](extraktion-kunde-rechnung.md) die `Bill to:`-Empfänger eigener Rechnungen. Vorgänger: [JSONB-Import](extraktion-jsonb-import.md), [Zusammenführung E24](extraktion-zusammenfuehrung.md).

## Ausgangslage

Nach dem Import des E24-Hauptlaufs in `wipro_v3` (21.11.2026) sind die typisierten Spalten von `documents` leer:

| Spalte | gefüllt |
|---|---:|
| `document_type`, `document_identifier`, `document_version`, `valid_from`, `valid_to` | 0 von 50'281 |
| Kandidaten in `extraction_candidates` | 398'533 `candidate`, 29'996 `rejected`, **28 `confirmed`** |

Zwei Ursachen:

1. **Es gab keine Projektion.** Der Attributimport schreibt nur JSONB. Das Befüllen der Spalten war offen ([JSONB-Import](extraktion-jsonb-import.md), [Ingestion](ingestion.md)).
2. **Fast nichts ist bestätigt.** Das Schema erlaubt in den Spalten nur geprüfte Werte. `field-context-v1` bestätigt Kennung und Version nur im Kopf von Vertragsdokumenten und Datumswerte nur mit „Document effective date:“. Für Dokumenttyp und Kunde gibt es keine Bestätigungsregel.

V3 nutzt bestätigte Attribute als harte Filter. Ohne Änderung hätte V3 kaum etwas zum Filtern.

## Umsetzung

Kein neuer Modelllauf. Beide Schritte arbeiten auf den vorhandenen Kandidaten und dem Originaltext.

| Schritt | Code | Wirkung |
|---|---|---|
| Bestätigung `field-context-v2` | `src/wipro/field_confirmation.py`, Regel in `scripts/postprocess_candidates.py` | setzt `candidate` → `confirmed` oder `conflict`; Werte, Belege und `rejected` bleiben unverändert; v1-Bestätigungen bleiben erhalten |
| Projektion `attribute-projection-v1` | `src/wipro/attribute_projection.py`, `wipro project-attributes` | schreibt bestätigte Werte in die typisierten Spalten |

### Regeln `field-context-v2`

Sechs Felder mit eigener Spalte oder V3-Bedarf. Alle Regeln prüfen dieselbe Zeile wie der Beleg.

| Feld | bestätigt, wenn | bleibt Kandidat |
|---|---|---|
| `document_type` | genau ein Label im Dokument und das Label passt zum Quellsystem (`source_metadata.source_type`, z. B. Slack → `chat_thread`, HubSpot → `crm_record`, Google Drive → jedes Dokumentlabel ausser Gesprächsexporten) | zwei verschiedene Labels; Label passt nicht zur Quelle; unbekannte Quelle |
| `document_identifier` | eigenes Label am Zeilenanfang im Kopf (`Invoice no.:`, `Contract no.:`, `Amendment no.:`, `Order Form no.:`, `Renewal Order no.:`, `Draft no.:`, `Our ref.:`); Ticketschlüssel am Anfang von Jira/Linear | `Contract no.:` in einem Nachtrag, Order Form oder Renewal (nennt den Grundvertrag); Kennungen im Fliesstext |
| `document_version` | `Version` / `Document version` im Kopf | Versionen im Fliesstext, Software- und Dateiversionen |
| `effective_date` | ISO-Tagesdatum mit Gültigkeitsbezug auf das Dokument selbst: „This agreement takes effect on“, „With effect from“ als Klauselbeginn, „Effective date:“ im Kopf | Vorschläge, Entwürfe, Datumsangaben in Mails und Chats |
| `expiration_date` | „This agreement … ends on“, „The term is extended and now ends on“, „Expiration date:“ im Kopf | „The term is not affected and ends on“ (Laufzeit des Grundvertrags) |
| `customer_name` | Parteidefinition `Name ("Customer")` | `Bill to:` (bei Leasing und Lizenzen ist der Rechnungsempfänger kein Kunde); `Customer:` (in CRM-Notizen folgt eine Beschreibung); Sprecherkennung `maya (customer):` |

Zwei verschiedene bestätigte Werte desselben Felds werden zu `conflict`.

Nicht bestätigt werden `supplier_name` und `contract_identifier`: Das Redwood-Gold enthält dafür keine Annotation, das Precision-Ziel ist nicht prüfbar. `organization_name`, `product_name` und die drei Verweisfelder sind Erwähnungen beziehungsweise Beziehungen und gehören in den Graph.

### Projektion

- Nur `confirmed`; `candidate`, `conflict` und `rejected` werden nie zu Filterwerten.
- Pro Feld genau ein Wert, sonst `NULL`.
- Gültigkeit halboffen `[valid_from, valid_to)`: Das Ablaufdatum nennt den letzten gültigen Tag und wird um einen Tag verschoben.
- `validity_status`: `confirmed` bei mindestens einem Datum, `conflict` bei Widerspruch oder `valid_from ≥ valid_to` (dann beide Daten `NULL`), sonst `unknown`.
- Eine Transaktion; Leser laufen weiter, schreibende Verbindungen warten bis zum Commit. Unveränderte Zeilen werden nicht geschrieben. `--dry-run` zeigt die Zahlen ohne Schreiben.

## Messung (Redwood-Entwicklung)

Vorgehen nach E36: Regeln nur auf Entwicklung abgestimmt, Ziel Precision der bestätigten Werte ≥ 0.95 (B_confirmed, Wertvergleich). Grundlage sind die 99 Entwicklungsdokumente von Redwood im E24-Bestand. Kandidaten aus den Modal-Shards, nachverarbeitet wie beim Import (`role-context-v1`, `supersedes-trigger-v1`, `date-cue-v1`). Zahlen: [manifeste/field-context-v2-redwood-dev.json](manifeste/field-context-v2-redwood-dev.json).

| Feld | v1: bestätigt | v1: Recall | **v2: Precision** | **v2: Recall** |
|---|---:|---:|---:|---:|
| `document_type` | 0 | 0.00 | **0.96** (93/97) | 0.94 |
| `document_identifier` | 8 | 0.10 | **1.00** (83/83) | 1.00 |
| `document_version` | 2 | 0.22 | **1.00** (9/9) | 1.00 |
| `effective_date` | 0 | 0.00 | **1.00** (13/13) | 0.87 |
| `expiration_date` | 0 | 0.00 | **1.00** (6/6) | 1.00 |
| `customer_name` | 0 | 0.00 | **1.00** (12/12) | 0.19 |
| **gesamt** | 10 | | **0.98** (216/220) | |

Die vier Fehler beim Dokumenttyp sind Redwood-Mails, die als `email_thread` bestätigt werden, während das Gold den fachlichen Typ verlangt (dreimal `invoice_correction`, einmal `adjustment_notice`). Bei Gmail bleibt `email_thread` trotzdem zulässig, weil es für die 11'707 EnterpriseRAG-Mails der zutreffende Typ ist. Der Kunde bleibt bewusst unvollständig: `Bill to:` wird nicht bestätigt.

**Vorbehalte**

- Die Regeln wurden mit Blick auf die Entwicklungsdokumente formuliert. Die Werte sind deshalb optimistisch; massgeblich ist der einmalige Testlauf nach dem Merge.
- Redwood nutzt wenige Vorlagen. Die Muster für Kennung, Version und Datum sind darauf zugeschnitten.
- Für EnterpriseRAG gibt es kein Gold. Eine Durchsicht der Bestätigungen über alle 50'000 Dokumente (Stichproben pro Feld) ergab: Kennung, Version und Kunde werden dort nicht bestätigt, Datum einmal („Effective Date:“ im Kopf eines Drive-Dokuments). Eine erste Fassung der Kundenregel bestätigte Sprecherkennungen wie `maya (customer):` aus Slack; sie wurde vor dieser Messung verschärft.
- Der Dokumenttyp bei EnterpriseRAG folgt im Wesentlichen dem Quellsystem (`email_thread` für Gmail, `chat_thread` für Slack). Das ist korrekt, trägt aber wenig fachliche Information.

## Erwartete Wirkung auf `wipro_v3`

Simulation über die 50'281 Dokumente aus den Modal-Shards (ohne die 761 Nacharbeitsdokumente, daher leichte Abweichungen möglich):

| Spalte | heute | nach v2 + Projektion | davon Redwood |
|---|---:|---:|---:|
| `document_type` | 0 | 28'701 | 276 |
| `document_identifier` | 0 | 240 | 240 |
| `document_version` | 0 | 22 | 22 |
| `valid_from` | 0 | 37 | 36 |
| `valid_to` | 0 | 18 | 18 |
| `validity_status = confirmed` | 0 | 37 | |

Kennung, Version und Gültigkeit betreffen fast nur die Redwood-Verträge. Das entspricht dem Zweck von V3: Gültigkeitsfragen beziehen sich auf diese Dokumente.

## Ausführen (nach dem Merge, auf dem Server)

Vorher Backup von `wipro_v3` und Absprache, weil Schritt 4 die JSONB-Attribute ersetzt und Schritt 6 alle Zeilen von `documents` kurz für Schreiber sperrt. V1 und V2 sind nicht betroffen: Sie filtern nicht über diese Spalten.

```bash
C=data/search-corpus-e24-v2/corpus.jsonl; R=runs/full-e24-v2b/attributes
# 1. Regeln anwenden (neue Datei, final/ bleibt unverändert)
uv run python scripts/postprocess_candidates.py $R/final/candidates.jsonl $C \
  --rule field-context-v2 --output $R/confirmed-v2/candidates.jsonl
# 2. Einmaliger Test auf Redwood-Test (Regeln danach nicht mehr ändern)
G=../wipro-rag-datasets/datasets/redwood-contracts-ext/build/extraktion
uv run python scripts/score_extraction.py $R/confirmed-v2/candidates.jsonl $G --split test \
  --out runs/full-e24-v2b/score-test-field-context-v2.json
# 3. Prüfen ohne Schreiben
uv run wipro import-extractions $R/confirmed-v2/candidates.jsonl --dry-run
# 4. JSONB ersetzen
uv run wipro import-extractions $R/confirmed-v2/candidates.jsonl --replace
# 5. Projektion prüfen
uv run wipro project-attributes --dry-run
# 6. Projektion schreiben
uv run wipro project-attributes
```

Rückweg: `import-extractions --replace` mit `$R/final/candidates.jsonl` setzt das JSONB auf den Stand vor v2 zurück; ein anschliessendes `project-attributes` lässt dann nur die 28 v1-Bestätigungen in den Spalten (23 Kennungen, 5 Versionen). Für den exakten Ausgangszustand das Backup zurückspielen.
