# Antwortbewertung der Hauptmessung (E27)

Stand 09.12.2026, von Bruno freigegeben. Umsetzung auf Branch `docs/antwortbewertung`. Abgeschlossen
am 09.12.2026 (E57). Ergebnisse: [Antwortbewertung der Hauptmessung](evaluation.md#antwortbewertung-der-hauptmessung-e27-e56-09122026).

## Zweck

Die Hauptmessung (E51) hat für V1, V2 und V3 Antworten erzeugt, aber noch niemand hat sie bewertet.
Kapitel 6.4 „Antwortqualität“ der Thesis braucht diese Bewertung. Die verglichenen Arbeiten
(HybridRAG, VersionRAG, TA-RAG, EnterpriseRAG-Bench) messen Antwortgenauigkeit. Die
Retrieval-Metriken der Hauptmessung verdecken einen Teil des V3-Nutzens (Einordnung 07.12.2026).

Rahmen: Bruno und Cyrill haben wenig Zeit (Bruno etwa 2 Stunden, Cyrill etwa 45 Minuten). Die
Thesis schliesst eine alleinige, unvalidierte LLM-Bewertung aus (`hslu_thesis.tex`, Zeile 1028).

## Ziele

- Alle Antworten der Hauptmessung nach der Rubrik aus E27 bewerten: Korrektheit 0–2,
  Quellenstützung 0–2, Enthaltung `berechtigt`/`unnoetig`, technische Ausfälle getrennt.
- Die automatische Bewertung an einer verblindeten, von Hand bewerteten Stichprobe prüfen und die
  Fehlerquoten wie bei VersionRAG berichten.
- Erfolgsquoten (2/2) je Variante und gepaarte Differenzen V3 − V1 und V3 − V2 mit Unsicherheit,
  Redwood nach Familien gezogen wie E51.

## Nicht-Ziele

- Keine neue Messung, keine neuen Antworten. Grundlage sind die eingefrorenen Läufe von E51.
- Keine Änderung an Fragen, Referenzen oder `answer_facts`.
- V3-T erzeugt keine Antworten (E52). Die Antworten von V3-G (E53) werden später mit demselben,
  dann eingefrorenen Verfahren bewertet, sind aber nicht Teil dieses Designs. Nachtrag: Die
  Antworten zu V3-T wurden mit E58 nachgerechnet; V3-T und V3-G sind mit E59 bewertet
  ([Ergebnisse](evaluation.md#antwortbewertung-der-ablationen-v3-t-und-v3-g-e59-11122026)).

## Anti-Ziele

- Regeln, Prompt oder Schwellen nach Einsicht in die Testergebnisse anpassen.
- Das Antwortmodell `gemma4:e4b` bewertet seine eigenen Antworten.
- Ein LLM-Urteil ohne Prüfung an menschlichem Konsens als Ergebnis berichten.
- Menschliche Bewertende sehen die Variante oder die automatische Bewertung.

## Datengrundlage

| Bestand | Fragen | Varianten | Antworten | Referenz |
|---|---:|---|---:|---|
| Redwood-Test (Split 0.5.0) | 196 | V1, V2, V3 | 588 | `expected_answer`, `answer_facts` mit „must state X“ / „must not state Y as the valid value“, Muss/Darf/Darf-nicht |
| EnterpriseRAG | 500 | V1, V2, V3 | 1'500 | `expected_answer` (gold_answer), `answer_facts` als freie Aussagen |
| Redwood-Entwicklung | 100 | nur V3 | 100 | wie Test, nur zur Kalibrierung |

Läufe auf dem Server unter `~/wipro-runs/haupt/test-antworten/gesamt`, `haupt/erag/gesamt` und
`haupt/entwicklung/gesamt`. Sie liegen lokal unter `results/hauptmessung/` (nicht im Repo,
`.gitignore`), geprüft gegen `~/wipro-runs/haupt-sha256-vor-ablation.txt`. Stand 08.12.2026: alle
Antworten mit Konfigurations-ID `c7389945…`, keine technischen Fehler. Abgeschnitten (512 Tokens)
sind 13 EnterpriseRAG-Antworten (V1 4, V2 5, V3 4). Sie werden normal bewertet und markiert. Ohne
Zitat sind 3/1/1 Redwood- und 32/22/32 EnterpriseRAG-Antworten. Sie erhalten bei der
Quellenstützung 0.

## Gewählter Ansatz: Regeln für Redwood, offizielle Bewertung für EnterpriseRAG, beide an Stichprobe geprüft (A)

Bewertet wurden drei Wege, gewählt hat Bruno am 08.12.2026 Weg A.

| Weg | Inhalt | Für | Gegen |
|---|---|---|---|
| **A (gewählt)** | Redwood regelbasiert über die Literale des Testkatalogs, unklare Fälle an LLM. EnterpriseRAG mit der offiziellen Bewertung des Benchmarks. Beide gegen Stichprobe geprüft | Redwood nachvollziehbar und deterministisch, EnterpriseRAG vergleichbar mit dem Paper, LLM nur wo nötig | zwei Verfahren zu beschreiben |
| B | LLM-Bewerter für alles, gegen Stichprobe geprüft | ein Verfahren, schnell gebaut | weniger nachvollziehbar, obwohl `answer_facts` für Regeln gemacht sind |
| C | nur Stichprobe von Hand, keine Automatik | methodisch am einfachsten | wenige Fragen je Datensatz, bei 8 Familien sehr breite Intervalle |

## Ablauf

1. **Läufe sichern.** Retrieval-Dateien vom Server kopieren, Konfigurations-ID `c7389945…` je
   Datensatz prüfen (`scripts/check_answer_config.py`), Hashes festhalten.
2. **Stichprobe ziehen, vor jeder automatischen Bewertung.** Fester Seed. Redwood 10 Testfragen,
   geschichtet nach Familie (8) und Klasse. EnterpriseRAG 15 Fragen, geschichtet nach
   `question_type`. Je Frage alle drei Varianten, zusammen 75 Antworten. EnterpriseRAG bekommt mehr
   Fragen, weil es ganz vom LLM abhängt, Redwood grösstenteils von Regeln. Zusätzlich 15
   EnterpriseRAG-Fragen ausserhalb der Stichprobe als Kalibrierungsmenge. Daraus vorab 30 Antworten
   für die Zweitbewertung ziehen. Fragen-IDs und Seed in `entscheidungen.md` festhalten (E56).
3. **Automatik kalibrieren und einfrieren, bevor jemand die Stichprobe bewertet.** Regeln und
   die eigenen LLM-Prompts werden nur auf den 100 Redwood-Entwicklungsantworten (V3), den fünf Aufwärmfragen und
   den 15 EnterpriseRAG-Kalibrierungsfragen eingestellt. Dafür braucht es keine menschlichen Labels:
   Claude liest die Fälle gegen die Referenzen und passt Regeln und Prompt an (Entscheid des
   Umsetzenden). Danach eingefroren: Commit, Prompt-Hash, Modell und Parameter in einer
   Konfigurations-ID wie bei E50. Die Testantworten der Stichprobe sieht beim Einstellen niemand.
4. **Menschliche Bewertung.** Verblindeter Bogen für die 75 Antworten (`answer_rating.py bogen` auf
   die Stichprobe gefiltert). Bruno bewertet alle 75, Cyrill unabhängig die 30 vorab gezogenen.
   Bei diesen 30 Abweichungen klären und Konsens bilden, Kappa je Dimension berichten. Referenz für
   die Validierung: Konsens bei den 30, Brunos Bewertung bei den übrigen 45. Bei 75 Antworten ist die
   Fehlerquote der Automatik auf etwa ±8 Prozentpunkte bestimmt.
5. **Automatik auf alle 2'088 Testantworten anwenden** (die 100 Entwicklungsantworten werden nicht
   berichtet). Ausgabe im Format von `bewertung.csv` plus
   Spalte `verfahren` (`regel`, `llm`) und Begründung.
6. **Validieren.** Automatik gegen die menschliche Referenz auf den 75 Stichprobenantworten, je Datensatz:
   Übereinstimmung und Kappa je Dimension, Fehlerquote bei als Erfolg (2/2) gewerteten und bei
   als Misserfolg gewerteten Antworten mit 95-%-Intervall (wie VersionRAG).
7. **Auswerten.** Erfolgsquote je Variante und Klasse aus der Automatik, Stichprobe zusätzlich
   aus der menschlichen Referenz. Gepaarter Bootstrap mit 2'000 Ziehungen, Redwood nach Familien, EnterpriseRAG
   nach Fragen (Logik von `scripts/bootstrap_retrieval.py`).

## Redwood-Regeln (Vorschlag, Feinheiten auf Entwicklung)

- **Werte lesen.** Muss-Werte und Sperrwerte kommen aus dem Testkatalog
  (`build/testkatalog/*.json`: `answer_literals`, `excluded_literals`), Dokumentrollen aus `muss`,
  `darf`, `darf_nicht`. Der Text der `answer_facts` muss nicht zerlegt werden.
- **Normalisieren.** Zahlen mit Einheit, Tausendertrennzeichen, Datumsformate, Gross- und
  Kleinschreibung. Regeln vor dem Test festhalten.
- **Korrektheit.** 2 alle Muss-Werte genannt und kein Sperrwert. 1 ein Teil der Muss-Werte und kein
  Sperrwert. 0 kein Muss-Wert. Kommt ein Sperrwert vor, ist der Fall „unklar“ (er kann als
  abgelöst erklärt sein, `evaluation.md`), dann LLM.
- **Quellenstützung.** Zitierte Quellen aus `answer.cited`. 2 jeder genannte Muss-Wert steht in
  einer zitierten Quelle, die Muss- oder Darf-Dokument ist. 1 nur ein Teil. 0 keiner oder nur
  Darf-nicht-Dokumente. Ungültige Zitate zählen nicht als Beleg.
- **Enthaltung.** Nach E27: `unanswerable: true` und die Antwort verweigert → `berechtigt`, getrennt
  gezählt, kein Erfolg. Beantwortbar und verweigert → `unnoetig`. Alle Redwood-Fragen sind
  beantwortbar. Bei W-Fragen ist „die Abweichung ist ungeklärt“ die Referenzantwort selbst und wird
  über die Literale bewertet, nicht als Enthaltung. Bei EnterpriseRAG betrifft `berechtigt` nur die
  20 Fragen `info_not_found`. Ob eine Antwort verweigert, erkennt eine feste Liste von Wendungen
  aus dem Antwortprompt, sonst LLM.

## EnterpriseRAG: offizielle Bewertung des Benchmarks

Hinweis von Cyrill im PR #34: Der Benchmark bringt eine eigene Antwortbewertung mit
(`src/scripts/answer_evaluation/metrics_based_eval.py`, Repository `onyx-dot-app/EnterpriseRAG-Bench`,
Commit `d36685e`). Sie wird unverändert verwendet.

- **Correctness:** LLM-Urteil richtig/falsch gegen die Referenzantwort, ohne Einsicht in die
  `answer_facts`. **Completeness:** Anteil der einzeln geprüften `answer_facts`, die die Antwort
  stützt. Berichtet wird zusätzlich der offizielle Gesamtwert (Completeness, wenn korrekt, sonst 0).
- **Immer mit `--no-correction`.** Sonst schreiben drei LLM-Urteile Gold-Dokumente, Referenzantwort
  und Fakten um, und V1, V2 und V3 würden gegen verschiedene Referenzen bewertet.
- **Modelle wie im Paper:** `gpt-5.4` mit Reasoning „medium“, `gpt-5-mini` für Hilfsaufrufe wie das
  Entfernen der Zitate. Über die OpenAI-API (`LLM_PROVIDER=openai`, Schlüssel nur als
  Umgebungsvariable `LLM_API_KEY`, nie im Repository).
- **Eingabe:** je Variante eine Datei `{"question_id", "answer", "document_ids"}` aus `retrieval.jsonl`.
  `document_ids` sind die Dokumente im Kontext.
- **Umrechnung auf E27-Korrektheit, vorab festgelegt:** 2 korrekt und alle Fakten gestützt.
  1 korrekt mit fehlenden Fakten oder falsch mit mindestens der Hälfte der Fakten. 0 sonst.
- **Quellenstützung** deckt die offizielle Bewertung nicht ab, weil sie die Zitate entfernt. Sie
  ist ein eigenes LLM-Urteil über die zitierten Textstellen (siehe unten). Ob ein Gold-Dokument
  zitiert ist, wird nur als Hinweis (`gold_zitiert`) festgehalten, nicht als Bedingung (Kalibrierung).

## Eigene LLM-Urteile

Nur für unklare Redwood-Fälle (Sperrwert genannt, Enthaltung nicht eindeutig) und die
Quellenstützung bei EnterpriseRAG.

- Bekommt Frage, Stichtag, Referenzantwort, `answer_facts`, Antwort und die zitierten Quellentexte.
  Ausgabe als JSON mit festem Schema und Begründung.
- Ebenfalls `gpt-5.4` über die OpenAI-API, damit ein Schlüssel reicht.
- Nicht `gemma4:e4b`, weil es die Antworten selbst erzeugt hat.
- Festgehalten werden Modellname, Datum, Prompt-Hash und jede Rohantwort. Wiederholbar ist die
  Bewertung über die gespeicherten Ausgaben, nicht über einen neuen Aufruf.
- Redwood-Texte sind synthetisch, EnterpriseRAG-Texte öffentlich. Die Weitergabe an OpenAI ist
  damit unkritisch.
- Eine Gegenprüfung mit einem zweiten Modell entfällt. Die Prüfung leistet die menschliche
  Stichprobe.

## Kalibrierung (08.12.2026)

Auf den 100 Redwood-Entwicklungsantworten (V3) und den 45 Antworten der 15
EnterpriseRAG-Kalibrierungsfragen, ohne Einsicht in Testantworten. Die Regeln entscheiden 75 der 100
Entwicklungsfälle (alle 2/2), 25 gehen wegen eines genannten Sperrwerts ans LLM. Angepasst:

- **Normalisierung:** LaTeX aus den Antworten (`$\times$`, `\text{…}`), Datumsformate wie
  „March 31, 2027“ und „31.03.2027“, Tausendertrennzeichen, `.00`, Währungszeichen.
- **Unentschiedene Antwort (Redwood):** nennt die Antwort den gültigen Wert, lässt aber offen, ob
  er oder ein Sperrwert gilt, gibt das LLM 1 statt 0.
- **`info_not_found`:** beginnt die Antwort mit einer Verneinung, gilt sie als berechtigte
  Enthaltung, auch wenn danach allgemeiner Hintergrund folgt (vorher wertete die offizielle
  Bewertung solche Antworten als korrekt, also 2/2 bei einer unbeantwortbaren Frage).
- **Keine Gold-Bedingung bei EnterpriseRAG:** in 18 der 45 Antworten ist kein Gold-Dokument
  zitiert, obwohl die zitierten Stellen die Antwort oft vollständig stützen. Die Gold-Mengen sind
  unvollständig (der Benchmark hat dafür ein eigenes Korrekturverfahren) und enthalten
  Beinahe-Duplikate nicht. Bei Redwood bleibt die Bedingung Muss- oder Darf-Dokument, weil die
  Rollen dort zeitlich exakt sind.

Eingefroren mit `answer_rating.py auto` (Konfigurations-ID `699f78514169…`, im Protokoll
`auto.json` vollständig): Regeln, Prompts, `gpt-5.4` mit Reasoning „medium“, offizielle Bewertung
`d36685e` mit `--no-correction`. Für den Hauptlauf schätzt der Trockenlauf 223 Redwood-Urteile
(38 % der Testantworten, mehr als auf der Entwicklung wegen der vielen Sperrwerte der Klasse F)
und rund 1'330 Urteile zur Quellenstützung bei EnterpriseRAG, dazu die offizielle Bewertung der
1'500 Antworten.

## Werkzeug

Erweiterung von `scripts/answer_rating.py`, bestehende Befehle bleiben gleich.

- `stichprobe`: zieht die Fragen geschichtet mit Seed und schreibt die ID-Liste.
- `bogen --nur <ids>`: Bogen nur für diese Fragen.
- `auto`: Redwood-Regeln, eigene LLM-Urteile und Einlesen der offiziellen EnterpriseRAG-Ergebnisse.
  Schreibt `auto.csv` und ein Protokoll mit Konfigurations-ID.
- `erag-export`: wandelt `retrieval.jsonl` in das Antwortformat des Benchmarks.
- `validieren`: Automatik gegen die menschliche Referenz.
- `auswerten --auto auto.csv`: Validierung gegen die menschliche Referenz, Erfolgsquoten der
  Automatik je Variante und Klasse, gepaarter Bootstrap (Redwood nach Familien, EnterpriseRAG nach
  Fragen). Die zweite Bewertung darf nur einen Teil abdecken, der Konsens ersetzt genau diese Zeilen.

Tests für Literale, Normalisierung, Regelwerte und Validierungsmasse mit kleinen Beispielen.

## Entscheidung bei schwacher Automatik

Vor der Validierung festgelegt: Liegt die Fehlerquote bei als Erfolg gewerteten Antworten über
10 % oder das gewichtete Kappa der Korrektheit unter 0.6, wird für diesen Datensatz nur die
Stichprobe mit der menschlichen Referenz berichtet, die Automatik nur ergänzend.

## Bericht

- `docs/evaluation.md`: neuer Abschnitt „Antwortbewertung der Hauptmessung“.
- `docs/entscheidungen.md`: E56 mit Stichprobe, Konfigurations-ID und Schwellen, vor der Bewertung.
- Thesis 6.4: kurze Methode, Tabelle Erfolgsquoten, Validierung, Grenzen.

## Festlegungen vom 08.12.2026

- EnterpriseRAG mit der offiziellen Bewertung (`--no-correction`), Hinweis von Cyrill.
- LLM über die OpenAI-API (`gpt-5.4`, `gpt-5-mini`), ein Schlüssel von Bruno.
- Stichprobe 25 Fragen (75 Antworten), Bruno alle, Cyrill 30.
- Schwellen bei schwacher Automatik: 10 % und Kappa 0.6.
- Zweitbewertung durch Cyrill erledigt (09.12.2026), Konsens in E57.

## Dem Umsetzenden überlassen

Genaue Normalisierungsregeln, Wortliste für Enthaltungen, Prompttext, Struktur der Ausgabedateien.
Alles davon wird auf der Entwicklung eingestellt und vor dem Test eingefroren.
