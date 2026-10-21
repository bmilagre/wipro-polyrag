# Herkunft und Nutzung

Teile dieser Implementierung basieren auf `public_arm` von Samuel Paul,
Copyright (c) 2026, bereitgestellt als `public_arm.zip`.

SHA-256 des erhaltenen Archivs:
`1589d9cac76f500272043888a141838703761aa3002d9f7acebbd8aa9b00a6a9`

- `src/wipro/tokens.py`: aus `backend/app/rag/tokens.py` übernommen.
- `src/wipro/chunking.py`: Fensterverfahren aus `backend/app/rag/chunker.py`
  angepasst; exakte Quelltextspannen, Unicode-Grenzen und stabile IDs ergänzt.
- `src/wipro/embedding.py`: Ollama-Client aus `backend/app/rag/embedder.py`
  als Grundlage; Einzel- und Batchaufrufe mit lokaler Tokenlimitprüfung,
  Runtime-Tokenabgleich, Modellbindung und strikter Validierung ergänzt.
- `src/wipro/benchmark.py`: Dataset-Mapping und Hash-Stichprobe aus
  `backend/eval/public/fetch_enterpriserag.py` adaptiert. Originaltexte und IDs
  bleiben erhalten; Export als JSONL mit Revision und Dateihashes ergänzt.

Die Original-Lizenz liegt unverändert in
[licenses/public_arm-LICENSE.txt](licenses/public_arm-LICENSE.txt).
Sie erlaubt Nutzung, Kopie und Änderungen für Lehre, Studium und Forschung
innerhalb der HSLU. Dieses abgeleitete Projekt wird nicht als Open Source
freigegeben. Die Beschränkungen der ursprünglichen Lizenz sind zu beachten.

Vespa, Reranker und die Agentenlogik wurden für V1 nicht übernommen.
Abhängigkeiten und Modelle unterliegen ihren jeweiligen eigenen Lizenzen.
