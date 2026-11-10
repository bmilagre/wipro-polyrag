# Entscheidungen und offene Punkte

Stand: 21. Oktober 2026. Quellenlage und Einschränkung zum fehlenden PDF v1: [Projektkontext](projekt.md#quellenstatus).

## Festlegungen aus Nutzerauftrag und lesbarem Gespräch

| ID | Entscheidung | Konsequenz |
|---|---|---|
| E01 | `embeddinggemma` lokal | Einheitlicher Embedding-Raum für alle Vektorkomponenten; Modellidentität protokollieren |
| E02 | 500 Tokens, 100 Überlappung, `cl100k_base` | Einheitlicher Startwert für alle Dokumenttypen; deterministische Chunkfolge |
| E03 | Eingabelimit mit Modelltokenizer prüfen | Chunking-Tokenzahl ersetzt keine Modell-Limitprüfung; keine stille Trunkierung |
| E04 | PostgreSQL/pgvector, Cosine, top-k 5 | Top-k meint fünf Chunks; Distanz aufsteigend sortieren |
| E05 | V1 reine Vektorsuche, Hauptbaseline | Keine extrahierten Attribute, Zeitfilter, Graphbeziehungen oder Reranker |
| E06 | V2 Vektor + BM25, RRF | Ergänzende starke Baseline; Ranglistenfusion über dieselben Chunk-IDs |
| E07 | V3 JSONB + Apache AGE + Vektorsuche | Kandidatenauswahl durch Attribute/Graph, danach Vektorsuche; primär V1 vs V3 |
| E08 | Originaltext unverändert speichern | Keine Bereinigung, Metadatenpräfixe oder Extraktionsresultate im gespeicherten Quelltext |
| E09 | `doc_id` = ursprüngliche Benchmark-ID | Dauerhaft stabil; Referenz für Ground Truth und Quellen |
| E10 | `logical_doc_id` zunächst = `doc_id` | Nur belegte Versionsbeziehungen rechtfertigen spätere Gruppierung |
| E11 | GLiNER v2.5 beziehungsweise GLiNER2 für Entitäten/Dokumentattribute; GLiREL für Relationen | Ergebnisse sind prüfpflichtige Kandidaten; Modellrevisionen und Schwellen dokumentieren |
| E12 | SLM als TF1-Vergleich | Geeignete manuell annotierte Stichprobe mit denselben Feldern, Relationen und Eingaben |
| E13 | Apache AGE als physischer KG-Speicher | Keine parallelen relationalen Graphtabellen; stabile Belegverweise auf `doc_id`/`chunk_id` |
| E14 | BM25 für V2 mit ParadeDB `pg_search` 0.26.3 (28.10.2026) | Eigenes Image auf Basis `pgvector/pgvector:0.8.2-pg18`, bestehendes Volume bleibt nutzbar; englische Analyse, k1 1.2, b 0.75; Index und Manifest über `wipro init-bm25`; siehe [V2 starten](v2-start.md) |
| E15 | Gemeinsame Datenbankumgebung (08.11.2026) | Ein Container mit PostgreSQL 18.4, pgvector 0.8.2, pg_search 0.26.3 und AGE 1.7.0. `wipro` enthält den bisherigen Bestand, `wipro_v3` den Entwicklungsbestand. Alle Retrieval-Varianten werden innerhalb eines Vergleichs auf derselben Datenbank gemessen. Infrastrukturtest bestanden; V3-Retrieval noch offen. Siehe [V3-Anleitung](v3-start.md). |
| E16 | Unsicherheit und Rückfallverhalten (08.11.2026) | Unbekannt rechtfertigt keinen harten Ausschluss. Rückfall auf Vektorsuche erhält belegte, fragebezogene Ausschlüsse. Widersprüche benötigen belegte Auflösung; sonst Unsicherheit oder Enthaltung. Antwortvorgaben bleiben für alle Varianten gleich; technische Ausfälle separat erfassen. Siehe [Retrieval-Konzept](baseline.md#unsicherheit-widersprüche-und-rückfallverhalten). |
| E17 | SLM-basierte Anfrageinterpretation (08.11.2026) | Ein lokaler Aufruf mit festem strukturiertem Ausgabeformat; dasselbe Modell wie für Antworten, eigener Prompt. Anschliessend regelbasierte Prüfung und Entitätsauflösung. Beurteilungs- und Gültigkeitszeitpunkt unterscheiden; keine Goldreferenzen oder generierten Datenbankabfragen. Nur V3 nutzt die Interpretation; Laufzeit zählt vollständig zu V3. Siehe [Anfrageinterpretation](baseline.md#anfrageinterpretation). |
| E18 | Bestätigung extrahierter Attribute (08.11.2026) | `confirmed` benötigt Beleg, passende Bedeutung, richtige Zuordnung und Konsistenz. Modellkonfidenz allein genügt nicht. Feldregeln für Kennungen/Versionen, Datumsangaben, Entitäten/Rollen und Dokumentverweise sind festgelegt. Ungeklärte Werte lösen keine harten Filter aus; bestätigte Graphkanten benötigen eindeutige Ziele, belegte Richtung und Geltungsbereich. Unterzeichnung und Wirksamkeit der betroffenen Regelung bleiben getrennt. Siehe [Attributprüfung](ingestion.md#bestätigung-extrahierter-attribute). |
| E19 | Additives Datenmodell (08.11.2026) | Dokumente/Chunks bleiben Quellen; JSONB speichert Angaben mit Bezug, Geltungsbereich, Zeit und Prüfung. AGE verbindet Dokumente und Business Entities; Verträge sind von ihren Dokumenten getrennt. Rollen und Teiländerungen gehören zum Beziehungskontext. Dokumentdatumsfelder gelten nur dokumentweit; genaue Belegspannen bleiben erhalten. Siehe [Datenmodell](ingestion.md#datenmodell). |
| E20 | Graphbeziehungen (08.11.2026) | `DESCRIBES`, `HAS_PARTY`, `REFERENCES`, `AMENDS`, `SUPERSEDES` mit festgelegter Richtung. Bestätigte Kanten benötigen eindeutige Ziele, stabile Kennung und Beleg-/Prüfnachweis; Rolle, Geltungsbereich und Zeitbezug sind typabhängig. Teilablösung erhält unveränderte Bestimmungen. Siehe [Graphbeziehungen](ingestion.md#beziehungstypen-und-pflichtangaben). |
| E21 | Begrenzte Graphsuche (08.11.2026) | Start beim konkretesten bestätigten Gegenstand; gezielte Verwendung der E20-Beziehungen unter Erhalt ihrer fachlichen Richtung. Entwicklungskonfiguration: maximal drei Kanten je Weg, zunächst kein zusätzliches Dokumentlimit. Suchgrenzen protokollieren; finale Rangfolge über dieselbe Cosine-Suche wie V1, höchstens fünf Chunks. Auf Entwicklungsfällen prüfen und vor Hauptmessung einfrieren. Siehe [Graphsuche](baseline.md#graphsuche-und-kandidatenauswahl). |
| E22 | Gemischte Chunks und Teiländerungen (08.11.2026) | Originalchunks bleiben unverändert; Zulässigkeit und Belegstützung beziehen sich auf den gefragten Sachverhalt. Ursprünglicher Vertrag und Nachtrag können gemeinsam nötig sein. Finale Auswahl bleibt Cosine/top-k 5; fehlende Textbelege werden nicht durch interne Graphfakten ersetzt. Projektspezifische Bewertung berücksichtigt den Geltungsbereich, Original-Benchmarklabels bleiben unverändert. Siehe [Gemischte Chunks](baseline.md#gemischte-chunks-und-teiländerungen). |
| E23 | Datengrundlage und Entwicklung/Test (08.11.2026) | Originalbenchmark, zusätzliche F-/Z-Bewertung derselben Fragen und Redwood getrennt auswerten. Redwood: GPU-Szenario zur Entwicklung (33 Fragen), Halvorsen/Zürich zum Test (46 Fragen, zwei Szenarien). Gleicher Suchkorpus je Vergleich; ursprünglicher V1-Lauf bereits ausgewertet. TF1-Testzuordnung der 39 Dokumente auf Entwicklungsüberschneidungen prüfen; Korpusgrösse nachfolgend in E24 festgelegt. Siehe [Versuchsbestände](evaluation.md#datengrundlage-und-entwicklungtest-e23). |
| E24 | Gemeinsamer Suchkorpus (08.11.2026) | 50'000 EnterpriseRAG-Dokumente einschliesslich aller 794 benötigten Referenzquellen, übrige 49'206 deterministisch per Hash ausgewählt; dazu alle 75 Redwood-Dokumente. Identischer Bestand für alle Varianten, V1 neu messen, Vollkorpuslauf separat. Auswahl/Hashes vor Messung einfrieren; Teilmengencharakter offenlegen. Siehe [Suchkorpus](evaluation.md#gemeinsamer-suchkorpus-e24). |
| E25 | CUAD für TF1 (08.11.2026) | Separater externer Extraktionstest mit Zielumfang 50 echten Verträgen für GLiNER/SLM. Vorgesehen: Parties, Effective Date, Expiration Date, jeweils mit geprüfter Feldbedeutung. Kein Bestandteil des Suchkorpus von 50'075 Dokumenten. Konkrete Auswahl, Revision, Entwicklungs-/Testverwendung und Bewertungszuordnung noch offen. Siehe [CUAD-Test](evaluation.md#cuad-als-externer-extraktionstest-e25). |
| E26 | Gemeinsame Vergleichsbedingungen (08.11.2026) | Identischer Korpus, Chunks, Embeddings, Fragen, Referenzdatum, Antwortmodell/-prompt und Messumgebung. Entwicklungskonfiguration: Kontextbudget 4'000 Antwortmodell-Tokens, höchstens fünf vollständige Chunks in Rangfolge, maximal 512 neue Tokens, Temperatur 0 und fester Seed soweit unterstützt. Auf Entwicklungsfällen prüfen und vor Hauptmessung einfrieren; Antwort-SLM noch offen. Vollständige zusätzliche V3-Latenz erfassen, Dokumentaufbereitung separat. Siehe [Vergleichsbedingungen](evaluation.md#gleiche-bedingungen). |
| E27 | Messregeln (08.11.2026) | Original-Retrieval: Recall@5/MRR@5. F/Z und Redwood: Beleggruppen, bekannte Ausschlussquellen und korrekte Quellenwahl auf tatsächlichem Kontext. Korrektheit/Quellenstützung getrennt 0–2; vollständiger Erfolg nur 2/2, Enthaltung und technische Ausfälle separat. TF1 P/R/F1 je Feld; drei Zeitmessläufe nach fünf Aufwärmfragen, Variantenreihenfolge wechseln. Pflegeaufwand für Dokumentaufnahme und neue Version; Attributkorrektur zusätzlich V3. H2-/H3-Grenzen noch offen. Siehe [Messregeln](evaluation.md#metriken). |
| E28 | Einfache Faktenfragen als Kontrollgruppe (09.11.2026) | Gemeinsam bestätigt: Die bisherige H2 entfällt als formale Nichtunterlegenheitshypothese. Recall@5 und gepaarte Unterschiede V3 minus V1 werden beschreibend ausgewertet. Keine feste Verlustgrenze, kein statistischer Nichtunterlegenheits- oder Gleichwertigkeitsnachweis. Der eigenständige Vorschlag von 5 Prozentpunkten wird verworfen. H3 und Messumgebung bleiben gesondert zu klären. Siehe [Hauptvergleich](evaluation.md#hypothesen-und-hauptvergleich). |
| E29 | Latenzvergleich und zurückgestellte H3-Grenze (09.11.2026) | Gemeinsam bestätigt: Zunächst Median und p95 von Retrieval und Gesamtablauf zwischen V1 und V3 vergleichen; zusätzliche V3-Verarbeitung vollständig mitzählen. Eine konkrete Akzeptanzgrenze wird später gemeinsam mit der Messumgebung besprochen. Die vorgeschlagenen 5 Sekunden sind nicht übernommen. Ohne begründete Grenze keine bestätigte interaktive Akzeptabilität behaupten. Siehe [Latenzmessung](evaluation.md#latenz-und-technische-zuverlässigkeit). |
| E30 | Vorläufige Modellfamilie Gemma 4 (09.11.2026) | Vom Nutzer als voraussichtliche Modellfamilie genannt: generatives lokales Gemma-4-Modell für V3-Anfrageinterpretation und gemeinsame Antwortgenerierung. Konkrete Variante, Revision, Quantisierung und Runtime erst später gemeinsam mit der Messumgebung festlegen. Keine endgültige Auswahl von E4B oder einer anderen Variante. GLiNER/GLiREL bleiben für die Dokumentaufbereitung vorgesehen. |
| E31 | Konkretes Hash-Auswahlverfahren für E24 (09.11.2026) | Gemeinsam bestätigt: Alle 794 gesetzten EnterpriseRAG-Referenzquellen beibehalten; weitere 49'206 IDs über die kleinsten SHA-256-Werte von `UTF-8("wipro-e24-v1") + NUL + UTF-8(doc_id)` auswählen, bei Gleichstand lexikographische ID. Dazu alle 75 Redwood-Dokumente. Gleicher Suchbestand für alle Varianten, vollständige ID-Liste und Dateihashes im Manifest, referenzgestützte Teilmengenauswahl offenlegen. Siehe [Suchkorpus](evaluation.md#gemeinsamer-suchkorpus-e24). |
| E32 | Corvina als viertes Redwood-Szenario einplanen (09.11.2026) | Gemeinsam bestätigt: `FAM-CUS-CORV` mit parallel gültigen Order Forms für verschiedene Pools ergänzen, als Test neben Halvorsen/Zürich; Nimbusforge bleibt Entwicklung. Vorerst vier Szenarien. Generatorerweiterung, Spezifikation, Build und Goldprüfung noch ausstehend; neue Dokument-/Fragenzahlen offen. Danach neuen gemeinsamen Korpus mit denselben 50'000 EnterpriseRAG-IDs und allen erweiterten Redwood-Dokumenten erzeugen, Manifest versionieren und V1/V3 auf demselben Bestand messen. Der bisherige Stand 50'075 bleibt historisch erhalten. Siehe [Datengrundlage](evaluation.md#datengrundlage-und-entwicklungtest-e23). |
| E33 | Gemeinsame Prüfung der Kapitelergänzungen (09.11.2026) | Datenmodell, Bestätigungsregeln, Anfrageablauf, gemeinsame Vergleichsbedingungen, Quellen-/Antwortbewertung, Messdurchführung, TF1-Abgrenzung sowie Auswertung und Qualitätssicherung einzeln durchgesprochen und bestätigt. TF1 vergleicht die Extraktionsverfahren eigenständig bei gleichen Eingaben und gemeinsamen Prüfregeln; der V1-/V3-Gesamtvergleich bleibt davon getrennt. Offene Punkte (konkrete Gemma-Variante/Messumgebung, H3-Akzeptanzgrenze, Corvina-Build, CUAD-Auswahl und Normalisierungsdetails) bleiben offen. Arbeitskopie: `Arbeit-2026-11-09.tex`; keine Behauptung eines abgeschlossenen Gesamtversuchs. |
| E34 | CUAD-Auswahl und Bewertung über Textstellen (10.11.2026) | Konkretisiert E25: 60 Verträge per kleinstem SHA-256 (Domäne `wipro-cuad-e25-v1`), 10 Entwicklung, 50 Test; Felder Parties, Effective Date, Expiration Date. CUAD wird nur über Textstellen bewertet (Treffer bei mindestens 50 % Überlappung der Vorhersage mit einer Goldspanne); keine manuelle Normalisierung. Für Parties zusätzlich Namensvergleich je verschiedenem Namen. CUAD misst damit Lokalisierung, nicht Normalisierung; der Wertvergleich erfolgt auf Redwood und den eigenen Annotationen. Mit Bruno abzustimmen. Siehe [CUAD-Test](evaluation.md#cuad-als-externer-extraktionstest-e25). |

## Ergänzungen aus dem bisherigen Kontext

Als Embedding-Modell ist ausschliesslich embeddinggemma vorgesehen. Embeddings früherer Modelle sind neu zu berechnen; auch gleiche Dimensionen machen unterschiedliche Modelle nicht kompatibel.

PostgreSQL 18 mit JSONB, pgvector und Apache AGE ist die geplante Zielarchitektur. Das ist keine Zusage, dass beliebige Erweiterungsversionen zusammen funktionieren. Der frühere Abgleich berichtete einen PostgreSQL-16-Prototyp. Für den Infrastrukturtest ist die konkrete Kombination aus E15 nun geprüft; die vollständige V3-Pipeline bleibt umzusetzen und zu evaluieren.

Titel werden aus vorhandenen Benchmarkdaten übernommen. Die erste Extraktion konzentriert sich auf Dokumentkennung, Version, Gültigkeitsbeginn/-ende und Vorgängerverweise. Eine im Text genannte fremde Kennung identifiziert nicht automatisch das aktuelle Dokument. Personen, Organisationen, Produkte und Systeme folgen bei der fachlichen KG-Modellierung.

Ein vorhandener Loader mit internen UUIDs darf diese behalten, sofern eine explizite Zuordnung zur Benchmark-ID erhalten bleibt. Das vorgeschlagene neue Schema verwendet direkt die Benchmark-ID und setzt einen eingefrorenen, innerhalb dieses Imports eindeutig identifizierten Korpus voraus.

## Neue technische Konkretisierungen dieses Pakets

Diese Punkte machen die Dateien umsetzbar, sind aber keine behaupteten historischen Beschlüsse:

- Ein Korpusstand und eine Embedding-/Chunking-Konfiguration pro Datenbankinstanz beziehungsweise isoliertem Experimentbestand.
- Exakte Vektorsuche als erster Referenzlauf; ein ANN-Index wird später separat evaluiert.
- Primär wird V1 vs V3 verglichen; V2 wird ergänzend ausgewertet. V3-Ablationen ohne Zeitfilter beziehungsweise ohne Graph isolieren die Komponenten bei gleichbleibender Vektorsuche.
- Zeichenpositionen sind nullbasiert, das Ende ist exklusiv; sie zählen Unicode-Codepoints.
- Gültigkeitsintervalle sind nach Normalisierung halboffen `[valid_from, valid_to)`. Ein im Original einschliessliches Enddatum wird nachvollziehbar auf den Folgetag umgerechnet.
- `NULL` bedeutet zunächst unbekannt, nicht automatisch unbegrenzt gültig. Ein gesonderter Status unterscheidet geprüfte offene Intervalle von ungeklärten Angaben.
- RRF: je 50 Kandidaten aus Vektor und BM25, gleiche Gewichte, Konstante 60, finale fünf Chunks. Am 28.10.2026 ohne Tuning auf Testfragen festgelegt und implementiert.
- Das Schema schützt Quelltext und Quellenidentität gegen Updates und prüft, dass Chunktext exakt zur gespeicherten Quelltextspanne passt.

## Offene technische Punkte

| Punkt | Nötige Prüfung / Entscheidung | Vor |
|---|---|---|
| Embedding-Dimension | Tatsächliche lokale Ausgabe für Dokument und Query messen; gewählte Dimension festschreiben | Schema/Import |
| Modellidentität | Revision/Digest, Quantisierung, Laufzeit und Formatierung ermitteln | Embedding |
| Modelltokenizer und Limit | Dokument- und Queryeingaben inkl. Spezialtokens/Präfixe validieren; Trunkierung ausschliessen | Vollimport |
| Unicode-Fenstergrenzen | Exakte Rückabbildung von Tokenbytes zu Originalzeichen testen | Chunking |
| PostgreSQL/Erweiterungen | Technische Koexistenz mit AGE 1.7.0 im V3-Entwicklungssetup geprüft (E15); Stabilität und Laufzeiten der vollständigen Pipeline bleiben zu messen | V3-Hauptmessung |
| ~~BM25-Indexsyntax~~ | Erledigt mit E14: `database/bm25.sql`, Top-K-Scan mit `chunk_id::pdb.literal` geprüft | – |
| ~~BM25-Analyse~~ | Erledigt mit E14: `unicode_words`, Kleinschreibung, englische Stoppwörter und Stemmer, k1 1.2, b 0.75 | – |
| AGE/Graphschema | Knoten, gerichtete Kanten, Provenienz, Synchronisierung und Abfrageform festlegen | V3 |
| Gültigkeitssemantik | Datumspräzision, offene Intervalle, Widersprüche, Referenzdatum und Fallback prüfen | V3 |
| Extraktionskonfiguration | Checkpoints/Revisionen für GLiNER v2.5 beziehungsweise GLiNER2 und GLiREL sowie Labels und Schwellen festlegen; SLM und Stichprobe für TF1 wählen | Extraktion |
| Antwortmodell | Lokales Modell, Version, Prompt, Decoderparameter und Tokenbudget festlegen | Evaluation |
| Benchmark | EnterpriseRAG-Bench: geprüften Export und Revision gemäss benchmark.md festschreiben, Gold-ID-Konflikt prüfen und belegbare Versions-/Gültigkeitsfälle annotieren | Goldstandard |
| Aufgabenstellung v1 | Fehlende Datei beschaffen und Unterschiede zu v2 abgleichen | Abschluss der Quellenprüfung |
| Zeitplan nachführen | Überholtes „optional“ für KG entfernen; Apache AGE ist für V3 festgelegt | Planabgleich |

Änderungen an Parametern erzeugen eine neue Konfigurationskennung und einen neuen Experimentstand. Testergebnisse dürfen keine nachträgliche Parameterauswahl steuern.
