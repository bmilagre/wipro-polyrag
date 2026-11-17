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

Das Profil `slm-v3-v1` enthält 13 Attribute. Die App erkennt die angefragten Felder aus der Run-Datei und zeigt auch neue Felder ohne Fund an. Alte Runs werden dadurch nicht erweitert.

**Kein Fund** bedeutet nicht, dass das Attribut im Dokument fehlt.

Fehlende oder nicht annotierte Gold-Referenzen sind keine Lösungen. Korpus und Gold müssen zur Run-Version passen. Die App verändert keine Ergebnisse.

Run-Dateien im Format `extraction-candidates-v2` und Datensatzdateien werden separat benötigt. Ergebnisse und Datensätze werden nicht mit der App ausgeliefert. Vorhandene Downloads unter `runs/vm-extraction-comparisons/` werden ebenfalls erkannt.

## Tests

```sh
uv run --no-project --directory local-tools/extraction-viewer --with-requirements requirements.txt python -m unittest -q
```

Die Tests erzeugen eigene Beispieldaten und benötigen keine Run-Downloads.
