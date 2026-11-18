# Durchsicht: 40 Dokumente ohne Kandidaten (Teile 1–3, Attribute)

Stand 18.11.2026. Stichprobe: 40 der 242 leeren Dokumente (von 593), geschichtet nach Quelle. Reihenfolge per SHA-256 der `doc_id`, die Liste der IDs liegt in `empty_sample_ids.json`. Manuelle Durchsicht durch Claude, ohne zweite Annotation. Profil `slm-v3-v1`, `gemma4:e4b`, Commit `c49ba35`.

Befund zum Modell: In allen leeren Dokumenten sind alle Fenster gültiges JSON mit **allen 13 Feldern leer** (Teil 1: 149 von 149 Fenstern). Nirgends ist nur ein einzelnes Feld leer.

Einstufung ohne Dokumenttyp:

- **klar:** benannte externe Organisation, Kunde oder benanntes Redwood-Modell/Produkt fehlt.
- **mittel:** benannte Fremdprodukte oder ausdrückliche Dokument-/Ticketverweise fehlen.
- **gering:** nur Nebensächliches (Hotelnamen, Spiele, interne Tickets).
- **zu Recht leer:** keine Werte für die 13 Felder.

| # | Quelle | Thema | Übersehen (Auswahl) | Einstufung | Passender Typ |
|---|---|---|---|---|---|
| 1 | slack | Incident 5xx | Tickets RDW-2345…, Dedicated pool | mittel | chat_thread |
| 2 | slack | Kunde Meridian Market | Meridian Market (Kunde), rdwr-rerank-v2/v1, embeds-3.2, PR #8421 | klar | chat_thread |
| 3 | slack | Marketing-Launch | „Redwood“ | gering | chat_thread |
| 4 | slack | Versicherung | – | zu Recht leer | chat_thread |
| 5 | slack | Incident Agent-Runtime | – | zu Recht leer | chat_thread |
| 6 | slack | Schema-Migration | Runbook-Link, DB-SLOT-8942 | gering | chat_thread |
| 7 | slack | UX-Diskussion | Figma | gering | chat_thread |
| 8 | slack | Sales Acme Retail | Acme Retail (Kunde), Dedicated EU pool, PRESALES-8427 | klar | chat_thread |
| 9 | slack | Sales MediStream | MediStream (Kunde), SOC2-Bericht | klar | chat_thread |
| 10 | slack | Reisetipps | Hotelnamen | gering | chat_thread |
| 11 | slack | Lead-Routing | HubSpot, BigQuery | mittel | chat_thread |
| 12 | slack | AWS-Quoten | AWS, p4d, Dedicated pool | mittel | chat_thread |
| 13 | slack | Release-Bot | PR #4123, #5678 | gering | chat_thread |
| 14 | slack | Design-Tokens | – | zu Recht leer | chat_thread |
| 15 | slack | Humor | – | zu Recht leer | chat_thread |
| 16 | slack | Architektur-Idee | – | zu Recht leer | chat_thread |
| 17 | slack | Spieleabend | Spiele, Konsolen | gering | chat_thread |
| 18 | slack | Postmortem-Plan | INF-842 | gering | chat_thread |
| 19 | slack | Release-Hold | – | zu Recht leer | chat_thread |
| 20 | slack | Support-Fall | CustomerCorp, redwood-v1-toolcall-std, ENG-rt-1347 | klar | chat_thread |
| 21 | slack | Vuln-Scan | libfast, SBOM-Links | gering | chat_thread |
| 22 | slack | Autoscale-RFC | – | zu Recht leer | chat_thread |
| 23 | slack | CI-Rerun | – | zu Recht leer | chat_thread |
| 24 | slack | Lease-Handshake | – | zu Recht leer | chat_thread |
| 25 | slack | P1-Incident | Kunden acme_inc, finlytics, Modell rdw-bert | klar | chat_thread |
| 26 | slack | Docs-Bug | Docusaurus, PR 5233 | gering | chat_thread |
| 27 | slack | Childcare-Vendor | Family Benefits v3.2, HR-4872 | gering | chat_thread |
| 28 | slack | Commit-Angebot | Priority Lane | gering | chat_thread |
| 29 | slack | Embedding-Drift | Hugging Face, sentence-transformers/model-x | mittel | chat_thread |
| 30 | slack | CI-Speicher | INFRA-2026, ci-config#801 | gering | chat_thread |
| 31 | jira | Log-Retention | QuantaGov (Kunde), Confluence-Policy-Verweise | klar | – |
| 32 | fireflies | POC-Meeting | Coriant (Kunde), Harness-Repo, SOC2 | klar | – |
| 33 | google_drive | Scratchpad | quant-opt-1.2, Dedicated pool | mittel | – |
| 34 | google_drive | Compass Week | ACME, Nimbus, Dedicated/Private, PR 1284 | klar | – |
| 35 | linear | Trace-Sampling | PR-Link | gering | – |
| 36 | linear | Hop-Stream | Kafka | gering | – |
| 37 | linear | Kunden-Incident | Dedicated deployment, INC-207531, PR 1842 | mittel | – |
| 38 | confluence | GPU-Credits | Terraform, Prometheus, Grafana, DynamoDB, Runbook-Verweise | mittel | wiki_page |
| 39 | hubspot | Arcadiant Systems | Anthropic, INF-4128, SOW | klar | crm_record |
| 40 | github | KMS-PR | SUP-19377, PR #18421, ENG-4828 | mittel | – |

## Zusammenfassung

| Einstufung | Dokumente | Anteil |
|---|---|---|
| klar übersehen | 9 | 23 % |
| mittel | 8 | 20 % |
| gering | 14 | 35 % |
| zu Recht leer | 9 | 23 % |

Dokumenttyp: Für 32 der 40 Dokumente gäbe es ein passendes Label (30 × `chat_thread`, 1 × `wiki_page`, 1 × `crm_record`). Gesetzt ist keines. Für Jira, Fireflies, Linear, GitHub und Drive-Notizen fehlt ein passendes Label.
