from dataclasses import dataclass, field
import json
from pathlib import Path


@dataclass(frozen=True)
class Document:
    doc_id: str
    text: str
    title: str | None = None
    source_uri: str | None = None
    source_metadata: dict = field(default_factory=dict)

    def __post_init__(self):
        if not isinstance(self.doc_id, str) or not self.doc_id:
            raise ValueError("doc_id must be the original non-empty benchmark string ID.")
        if not isinstance(self.text, str) or "\0" in self.text:
            raise ValueError("text must be a string without NUL; no normalization is performed.")
        self.text.encode("utf-8", errors="strict")
        if not isinstance(self.source_metadata, dict):
            raise ValueError("source_metadata must be a JSON object.")
        metadata_json = json.dumps(self.source_metadata, ensure_ascii=False, allow_nan=False)
        metadata_json.encode("utf-8", errors="strict")
        if "\\u0000" in metadata_json:
            raise ValueError("source_metadata cannot contain NUL.")
        for value in (self.title, self.source_uri):
            if value is not None and (not isinstance(value, str) or "\0" in value):
                raise ValueError("title and source_uri must be strings without NUL or null.")


def read_jsonl(path: Path):
    # Validate the entire source before any writes, including duplicate IDs.
    seen = set()
    with path.open(encoding="utf-8") as stream:
        for line_no, line in enumerate(stream, 1):
            if not line.strip():
                continue
            data = json.loads(line)
            doc = Document(**data)
            if doc.doc_id in seen:
                raise ValueError(f"Duplicate doc_id on line {line_no}: {doc.doc_id}")
            seen.add(doc.doc_id)
            yield doc
