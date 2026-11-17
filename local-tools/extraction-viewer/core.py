"""Local-only data access for the extraction inspector (no model execution)."""
from __future__ import annotations

import hashlib
import html
import json
from pathlib import Path


def read_rows(path):
    rows = {}
    with Path(path).open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict) or not row.get("doc_id"):
                raise ValueError(f"Zeile {number}: doc_id fehlt")
            if row["doc_id"] in rows:
                raise ValueError(f"Zeile {number}: doppelte doc_id {row['doc_id']}")
            rows[row["doc_id"]] = row
    return rows


def discover(root):
    root = Path(root).expanduser().resolve()
    found, errors = [], []
    for path in sorted(root.rglob("*.jsonl")):
        if any(tag in path.name for tag in (".raw.", ".full.", ".incremental.")):
            continue
        try:
            with path.open(encoding="utf-8") as stream:
                first = next((json.loads(line) for line in stream if line.strip()), {})
            if isinstance(first, dict) and first.get("schema_version") == "extraction-candidates-v2" and isinstance(first.get("candidates"), list):
                rel = str(path.relative_to(root))
                method = "SLM" if "slm" in str(path).lower() else "GLiNER"
                found.append({"path": str(path.resolve()), "label": rel, "method": method})
        except (ValueError, OSError) as exc:
            errors.append(f"{path}: {exc}")
    return found, errors


def source_matches(row, source):
    return bool(source and isinstance(source.get("text"), str) and row.get("text_sha256") == hashlib.sha256(source["text"].encode()).hexdigest())


def value_key(candidate):
    return str(candidate.get("label") or candidate.get("normalized_value") or candidate.get("raw_value") or "").strip()


def field_values(row, field):
    return {value_key(c) for c in row.get("candidates", []) if c.get("field") == field}


def read_gold(folder, doc_id):
    folder = Path(folder)
    if not folder.is_dir():
        return None
    expected = folder / f"{doc_id}.json"
    paths = [expected] if expected.is_file() and expected.parent == folder else sorted(folder.glob("*.json"))
    for path in paths:
        row = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(row, dict) and row.get("doc_id") == doc_id and isinstance(row.get("fields"), dict):
            return row
    return None


def gold_display(gold, field):
    if gold is None:
        return "Keine Referenz vorhanden"
    annotation = gold.get("fields", {}).get(field)
    if annotation is None:
        return "Nicht annotiert"
    status = annotation.get("review_status")
    if status == "not_stated":
        return "Nicht im Dokument angegeben"
    if status == "unreviewed":
        return "Nicht annotiert"
    values = " · ".join(str(v.get("raw_value", "")) for v in annotation.get("values", []))
    if status == "present":
        return values or "Als vorhanden annotiert, ohne Sollwert"
    if status == "ambiguous":
        return "Uneindeutig" + (f": {values}" if values else "")
    return f"{status or 'Unbekannter Status'}" + (f": {values}" if values else "")


def gold_evidence(gold, fields):
    return [{"field": field, "evidence": evidence}
            for field in fields
            for value in gold.get("fields", {}).get(field, {}).get("values", [])
            for evidence in value.get("evidence", [])]


def field_summary(rows, names, base_fields=None):
    fields = list(dict.fromkeys(list(base_fields if base_fields is not None else names) + [field for row in rows if row
        for field in row.get("requested_fields", [])] + sorted({c.get("field", "")
        for row in rows if row for c in row.get("candidates", [])})))
    summary = []
    for field in fields:
        a, b = [field_values(row or {}, field) for row in rows]
        def display(row, values):
            if row is None:
                return "Dokument fehlt"
            if "requested_fields" in row and field not in row["requested_fields"] and not values:
                return "Nicht angefragt"
            return " · ".join(sorted(values)) or "Kein Fund"
        comparison = ("Dokument fehlt" if any(row is None for row in rows) else
            "Beidseits kein Fund" if not a and not b else
            "Gleiche Werte" if a == b else "Unterschied")
        summary.append({"Attribut": names.get(field, field), "Links": display(rows[0], a),
                        "Rechts": display(rows[1], b), "Vergleich": comparison, "_field": field})
    return fields, summary


def attribute_title(candidate, names=None):
    field = candidate.get("field") or "Attribut"
    name = (names or {}).get(field, field)
    return f"{name} ({field})" if name != field else field


def highlighted(text, candidates, names=None):
    """Mark valid spans with exact attribute tooltips, splitting at overlaps."""
    spans = []
    for candidate in candidates:
        evidence = candidate.get("evidence") or {}
        start, end = evidence.get("start"), evidence.get("end")
        if type(start) is int and type(end) is int and 0 <= start < end <= len(text) and text[start:end] == evidence.get("text"):
            spans.append((start, end, attribute_title(candidate, names)))
    boundaries = sorted({0, len(text)} | {position for start, end, _ in spans for position in (start, end)})
    parts = []
    for start, end in zip(boundaries, boundaries[1:]):
        labels = sorted({label for left, right, label in spans if left <= start and end <= right})
        content = html.escape(text[start:end])
        if labels:
            title = html.escape(" · ".join(labels), quote=True)
            content = f'<mark title="{title}" aria-label="{title}" tabindex="0">{content}</mark>'
        parts.append(content)
    return "".join(parts)
