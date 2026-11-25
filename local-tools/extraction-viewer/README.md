# Extraktionsvergleich

## Start

Im Projektverzeichnis:

```sh
uv run --no-project --directory local-tools/extraction-viewer --with-requirements requirements.txt streamlit run app.py
```

Öffnen: http://127.0.0.1:8502. `uv` stellt die benötigten Abhängigkeiten bereit; Projektabhängigkeiten bleiben unverändert.

## Pfade auswählen

In der App absolute Pfade eintragen. Fundorte relativ zum Projektverzeichnis:

| Eingabe | Fundort |
|---|---|
| Quellkorpus (Datei) | `../wipro-rag-datasets/datasets/redwood-contracts-ext/build/corpus.jsonl` |
| Gold-Referenzen (Ordner, optional) | `../wipro-rag-datasets/datasets/redwood-contracts-ext/build/extraktion/` |
| GLiNER-Run (einzelner Run-Ordner) | Beliebiger lokaler Ordner mit GLiNER-Ergebnissen, z. B. unter `runs/gliner/` |
| SLM-Run (einzelner Run-Ordner) | Beliebiger lokaler Ordner mit SLM-Ergebnissen, z. B. unter `runs/slm/` |

Auf der VM liegen Runs getrennt unter `/home/projectadmin/wipro-runs/gliner/` und `/home/projectadmin/wipro-runs/slm/`. Korpus und Gold liegen separat im Datensatzprojekt. `GLINER_RUN` im SLM-Run verweist, falls vorhanden, auf den zugehörigen GLiNER-Run.

## Bedienung

1. Je Verfahren Run-Ordner und Ergebnisvariante wählen.
2. Dokument suchen und auswählen.
3. Attribute mit Gold-Sollwerten vergleichen; unter **Textbelege** die markierten Stellen prüfen. Hover zeigt den Attributnamen.
4. **Originaltext** zeigt das ganze Dokument, wahlweise mit den Markierungen eines Runs oder der Gold-Referenz.
5. **Graph (AGE)** zeigt, was aus dem Dokument in die Graphdatenbank geht: Relationskandidaten aus einem Relations-Run (`relation-candidates-v1`, in der Seitenleiste unter „Relationen“, Standard `runs/full-e24-v2b/relations/merged/relations.jsonl`; der Schalter „Nur Dokumente mit Relationen“ beschränkt die Dokumentauswahl, die Auswahl zeigt die Anzahl Relationen) werden mit `wipro.relation_resolution.Resolver` aufgelöst wie bei `wipro sync-graph`. Diagramm (bestätigt = Kante in AGE, Kandidat = nur JSONB, abgelehnt), Tabelle mit Prüfgründen, Knoten und Kanten mit ihren AGE-Eigenschaften, Cypher-Vorschau und das Dokument-JSONB `relation_candidates`. Offline-Abweichungen: Andere Dokumente werden nur über doc_id und Titel erkannt, Belege auf eine Textstelle über das ganze Dokument abgebildet.
6. **Methodik** zeigt den Weg vom Dokument zum Attribut: Ablauf (Fenster → Modellaufruf → Belegprüfung → Feldregeln → Ergebnis) mit den Zahlen dieses Dokuments, die Run-Konfiguration aus dem Manifest, die Feldbeschreibungen an das Modell, beim SLM System-Prompt, User-Prompt je Fenster, Antwortschema und protokollierte Rohantwort (`<run>.raw.jsonl`), bei GLiNER den Modellaufruf und die Klassifikation, sowie Status und Begründung jedes Funds. Prompt und Fensterbildung kommen direkt aus `src/wipro/slm_extraction.py`; der System-Prompt wird gegen den Hash im Manifest geprüft, der User-Prompt ist aus dem aktuellen Code rekonstruiert.
6. Unter **Laufzeit & Qualität** beide Runs über alle gemeinsamen Dokumente abwägen: Sekunden pro Dokument (Feld `seconds`), Modell und Hardware aus `<run>.manifest.json`, Geschwindigkeitsfaktor und Makro-F1 Stufe A über die 9 Kernfelder (Projekt-Scorer aus `src/wipro/extraction_scoring.py`, nur Dokumente mit Gold). Die Methode (GLiNER/SLM) kommt aus dem Manifest, sonst aus dem Ordnernamen.

Das Profil `slm-v3-v1` enthält 13 Attribute. Die App erkennt die angefragten Felder aus der Run-Datei und zeigt auch neue Felder ohne Fund an. Alte Runs werden dadurch nicht erweitert.

**Kein Fund** bedeutet nicht, dass das Attribut im Dokument fehlt.

Fehlende oder nicht annotierte Gold-Referenzen sind keine Lösungen. Korpus und Gold müssen zur Run-Version passen. Die App verändert keine Ergebnisse.

Run-Dateien im Format `extraction-candidates-v2` und Datensatzdateien werden separat benötigt. Ergebnisse und Datensätze werden nicht mit der App ausgeliefert. Vorhandene Downloads unter `runs/vm-extraction-comparisons/` werden ebenfalls erkannt.

## Tests

```sh
uv run --no-project --directory local-tools/extraction-viewer --with-requirements requirements.txt python -m unittest -q
```

Die Tests erzeugen eigene Beispieldaten und benötigen keine Run-Downloads.
