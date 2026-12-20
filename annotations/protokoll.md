# Annotationsprotokoll

Ein Eintrag pro Sitzung: Datum, Person, bearbeitete Dateien, Unklarheiten (siehe [ANLEITUNG.md](ANLEITUNG.md#protokoll)).

## 2026-11-04 – CE

### Bearbeitete Dateien

- Testfälle: Z1-09, Z1-10, F-01 bis F-15 (neu annotiert, `review_status`/`reviewer`/`review_datum` gesetzt)
- Z1-02: `review_status` auf `present` nachgetragen
- Extraktion: `dsid_981f4a0281054f9aaaec7887156eebc4`, `dsid_b837e1140d1a4c3d8efd2f42d9b6a799`, `dsid_db1c1f64721b468dafb35c2e0080a8f8`, `dsid_113f5cc6931640c3b82adcc07142d829`
- Reviewer-Kürzel in allen Testfällen vereinheitlicht („Cyrill Ettlin“ → `CE`)

### Entscheidungen

- `document_type`: neue Labels `guideline` (SLO-Dokumente 981f, b837) und `product_requirements` (PRDs db1c, 113f).
- `product_name`: Bundle-Kurzformen (z. B. „Starter“, „Standard“) werden als eigene Werte mit Note „Short form of …“ erfasst.
- `darf_nicht` bei F-Fällen: Retrieval-Fehltreffer (V1/BM25/V2) plus Korpus-Nachschlag der Dokumente hinter den „must not“-Fakten. Allgemeine Playbooks ohne konkreten anderen Incident werden nicht aufgenommen.
- `supersedes_reference` bei 113f: Ablösung gilt nur für die geänderten Werte, nicht für das ganze PRD.

### Unklarheiten / Abweichungen

- F-13: Beide LexicoHealth-Dokumente stehen in `muss`, obwohl jedes allein die Frage beantwortet.
- F-14: `darf_nicht` enthält neben `fachlich` (39c4) auch zweimal `zeitlich` (33b6, 2274), obwohl F-Fälle laut Anleitung nur `fachlich` vorsehen.
- F-05: Ausgeschlossene Ursache „AMI drift“ im Korpus nicht wörtlich gefunden.
- F-11: Dokument zum „watch digest“-Szenario nicht gefunden.
- F-15: Allgemeiner Webhook-Vertrag nicht eindeutig einem ausgeschlossenen Szenario zuordenbar, daher nicht in `darf_nicht`.
- Z1-05: kein `referenzdatum`, da keines der beiden Dokumente ein explizites Datum nennt (in `begruendung` erläutert).

### Nicht mehr bearbeitet (Arbeit abgeschlossen am 20.12.2026)

- 23 Extraktionsdateien blieben komplett `unreviewed` und gingen nicht in die Auswertung ein (Z1-03: 6df5; Z1-10: 4e65, 7b2f; Z1-11 bis Z1-20 je zwei Dokumente).
