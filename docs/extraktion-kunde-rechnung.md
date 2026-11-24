# Kunde aus eigenen Rechnungen bestätigen

Stand: 24.11.2026. Entscheidung [E43](entscheidungen.md). Baut auf [Dokumentform und Fachtyp](extraktion-dokumentform-fachtyp.md) (E42) auf.

## Ausgangslage

Nach E41/E42 sind in `wipro_v3` nur 30 Kunden bestätigt, alle aus der Parteidefinition `Name ("Customer")` in Verträgen. Das Redwood-Gold nennt bei 171 von 281 Dokumenten einen Kunden. `Bill to:` bleibt bei `field-context-v2` bewusst Kandidat, weil der Rechnungsempfänger bei Miet- und Lizenzrechnungen nicht der Kunde ist.

Seit E42 ist der Fachtyp bekannt. Damit lässt sich `Bill to:` gezielt verwenden. Redwood-Rechnungen nennen den Aussteller auf einer eigenen Zeile:

```
INVOICE
Invoice no.: RWI-2025-00311
Issued by: Redwood Inference, Inc.
Bill to: Corvina Bank
```

Abgleich mit dem Gold (alle 281 Redwood-Dokumente):

| Rechnung | Dokumente | Gold-Kunde |
|---|---:|---|
| Aussteller Redwood | 65 | immer der `Bill to`-Empfänger |
| Aussteller Lieferant (Infrastruktur, z. B. Cobaltline, Northgate) | 71 | Redwood (= `Bill to`) |
| Aussteller Lieferant (Miete, Lizenz, z. B. Limmatblick, Orrery) | 53 | kein Kunde |

## Regel `customer-bill-to-v1`

Code: `src/wipro/customer_confirmation.py`; Regel in `scripts/postprocess_candidates.py`. Sie läuft nach `document-category-v1` und braucht diese Regel im selben Lauf. Gold wird nicht gelesen.

Ein Kundenkandidat wird bestätigt, wenn:
1. der bestätigte Fachtyp des Dokuments `invoice` ist (`document-category-v1`);
2. der Kopf genau einen Aussteller auf eigener Zeile nennt (`Issued by:`, `Invoice from:`, `From:`, `Aussteller:` …) und dieser Aussteller die eigene Organisation ist (`OWN_ORGANISATIONS`: Redwood Inference, auch mit Rechtsform oder als Tochtergesellschaft);
3. der Kandidat der einzige Wert einer `Bill to:`-Zeile im Kopf ist und einen gültigen Textbeleg hat.

Bestätigt wird mit `role: customer`, Subjekt Dokument und Geltung für das ganze Dokument. Nicht bestätigt wird:
- wenn der Empfänger selbst die eigene Organisation ist (`billed_own`);
- wenn im Dokument schon ein anderer Kunde bestätigt ist (`other_customer`).

**Bewusst ausgelassen sind die Lieferantenrechnungen.** Ob Redwood dort Kunde ist, hängt vom Vertragstyp ab: bei Infrastruktur ja, bei Miete und Lizenz nein. Das könnte eine spätere Regel über den referenzierten Vertrag (`Contract: …` → Fachtyp des Vertrags) entscheiden; sie brächte bis zu 71 weitere Kunden. Diese Regel entscheidet das nicht.

## Messung (Redwood, Stufe B_confirmed)

Gemessen mit `scripts/score_extraction.py` auf `final/` plus `field-context-v2`, `document-category-v1` und `customer-bill-to-v1`. Zahlen: [manifeste/customer-bill-to-v1-redwood.json](manifeste/customer-bill-to-v1-redwood.json).

| `customer_name` | vorher (v2) | **mit `customer-bill-to-v1`** |
|---|---|---|
| Entwicklung | 12 bestätigt, P 1.00, R 0.19 | **33 bestätigt, P 1.00, R 0.51** |
| Test (einmalig) | 18 bestätigt, P 1.00, R 0.17 | **62 bestätigt, P 1.00, R 0.58** |

Alle anderen Felder bleiben unverändert.

In `wipro_v3` erwartet: 65 neue Kunden (alle Redwood), zusammen 95. EnterpriseRAG ist nicht betroffen, weil dort keine Rechnung einen bestätigten Fachtyp hat.

## Speicherung

Der Kunde hat keine typisierte Spalte. Er steht als bestätigter Wert in `documents.attributes.values` und in `extraction_candidates`. Die Projektion (`project-attributes`) ändert sich nicht.

## Ausführen (nach dem Merge, auf dem Server)

Wie bei [E42](extraktion-dokumentform-fachtyp.md#ausführen-nach-dem-merge-auf-dem-server), mit der zusätzlichen Regel und einem neuen Ausgabeordner. Die Migration aus E42 ist bereits angewendet.

```bash
C=data/search-corpus-e24-v2/corpus.jsonl; R=runs/full-e24-v2b/attributes
uv run python scripts/postprocess_candidates.py $R/final/candidates.jsonl $C \
  --rule field-context-v2 --rule document-category-v1 --rule customer-bill-to-v1 \
  --output $R/confirmed-v4/candidates.jsonl
uv run wipro import-extractions $R/confirmed-v4/candidates.jsonl --dry-run --replace
uv run wipro import-extractions $R/confirmed-v4/candidates.jsonl --replace
uv run wipro project-attributes --dry-run   # erwartet: keine Änderung der Spalten
```

Vorher ein Backup anlegen. Rückweg: `import-extractions --replace` mit `confirmed-v3/` oder das Backup zurückspielen.

## Vorbehalte

- **Redwood-Test** wurde für `customer_name` schon bei E41 ausgewertet und hier ein zweites Mal. Die Regel wurde vorher auf Entwicklung festgelegt.
- **Die eigene Organisation ist fest hinterlegt** (Redwood Inference). Für einen anderen Korpus muss `OWN_ORGANISATIONS` angepasst werden.
- **Die Regel hängt am Rechnungsformat** mit `Issued by:` und `Bill to:` auf eigenen Zeilen, wie in den Redwood-Vorlagen.
