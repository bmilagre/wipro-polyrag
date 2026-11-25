"""Local-only data access for the extraction inspector (no model execution)."""
from __future__ import annotations

import hashlib
import html
import json
from pathlib import Path
import statistics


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
                recorded = str(run_manifest(path).get("method", "")).lower()
                method = {"slm": "SLM", "gliner": "GLiNER"}.get(recorded) or ("SLM" if "slm" in str(path).lower() else "GLiNER")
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


def run_manifest(path):
    """Manifest written next to a run file (`<name>.manifest.json`), else {}."""
    manifest = Path(path).with_suffix(".manifest.json")
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def run_setup(manifest):
    """Model and hardware of a run as far as the manifest records them."""
    model = manifest.get("model") or manifest.get("model_id") or "nicht protokolliert"
    if manifest.get("device"):
        device = str(manifest["device"]).upper()
        if manifest.get("torch_threads"):
            device += f", {manifest['torch_threads']} Threads"
    elif manifest.get("ollama_version"):
        device = f"Ollama {manifest['ollama_version']}, Gerät nicht protokolliert"
    else:
        device = "nicht protokolliert"
    return {"model": model, "device": device, "model_load_seconds": manifest.get("model_load_seconds")}


def seconds(row):
    value = (row or {}).get("seconds")
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0 else None


def timing(rows, ids):
    """Runtime over the given documents, from the per-document `seconds` of the run file."""
    values = [s for s in (seconds(rows.get(doc_id)) for doc_id in ids) if s is not None]
    if not values:
        return {"documents": 0, "total": None, "mean": None, "median": None}
    return {"documents": len(values), "total": sum(values), "mean": sum(values) / len(values),
            "median": statistics.median(values)}


def speed_ratio(left, right, ids):
    """Mean seconds right / left over documents timed in both runs (>1: left is faster)."""
    both = [doc_id for doc_id in ids if seconds(left.get(doc_id)) is not None and seconds(right.get(doc_id)) is not None]
    a, b = timing(left, both), timing(right, both)
    if not both or not a["mean"] or b["mean"] is None:
        return None, 0
    return b["mean"] / a["mean"], len(both)


def macro_f1(score, fields, rows, gold_docs, ids, stage="A"):
    """Macro-F1 over `fields` with the project scorer, pooled over the documents (as E36/E37).

    Only documents with gold and a prediction in this run count. Returns (macro, per-field F1, documents).
    """
    docs = [doc_id for doc_id in ids if doc_id in gold_docs and doc_id in rows]
    if not docs:
        return None, {}, 0
    report = score({d: rows[d] for d in docs}, {d: gold_docs[d] for d in docs}, fields=tuple(fields))
    pooled = {field: [0, 0, 0, 0] for field in fields}
    for block in report["stages"][stage].values():
        for field in fields:
            c = block.get(field)
            if c:
                for index, key in enumerate(("predictions", "pred_hits", "gold", "gold_hits")):
                    pooled[field][index] += c[key]
    per_field = {}
    for field, (predicted, predicted_hits, gold, gold_hits) in pooled.items():
        p = predicted_hits / predicted if predicted else None
        r = gold_hits / gold if gold else None
        per_field[field] = (2 * p * r / (p + r) if p + r else 0.0) if p is not None and r is not None else None
    return sum(f or 0.0 for f in per_field.values()) / len(fields), per_field, len(docs)


# ----------------------------------------------------------------------------- method view
REASONS_DE = {
    "Semantic checks pending": "Beleg stimmt mit dem Quelltext überein; inhaltliche Prüfung offen",
    "Invalid extraction evidence or score": "Beleg nicht im Quelltext gefunden oder Score ungültig (abgelehnt)",
    "Own-document attribution is not explicit": "Nicht eindeutig ein Attribut dieses Dokuments",
    "Explicit own-document attribute in header": "Eindeutiges Attribut im Dokumentkopf (bestätigt)",
    "Date needs explicit subject/scope and consistency checks": "Datum braucht eindeutigen Bezug und Konsistenzprüfung",
    "Name alone or a signature does not establish a customer/supplier role": "Name oder Unterschrift allein belegt keine Kunden-/Lieferantenrolle",
    "Explicit role mention; contract identity and scope remain unresolved": "Rolle explizit genannt; Vertrag und Geltungsbereich noch offen",
    "Reference to another document is not an own-document attribute": "Verweis auf ein anderes Dokument, kein eigenes Attribut",
}
STATUS_DE = {"candidate": "Kandidat", "confirmed": "Bestätigt", "rejected": "Abgelehnt"}


def reason_de(reason):
    reason = str(reason or "")
    if reason in REASONS_DE:
        return REASONS_DE[reason]
    if reason.endswith(" date is not a effective date") or reason.endswith(" date is not a expiration date"):
        return f"{reason.split()[0].capitalize()}-Datum ist kein Gültigkeitsdatum"
    return reason or "—"


def read_raw(path):
    """Raw model output logged next to a run file (`<name>.raw.jsonl`), by doc_id; {} if absent."""
    raw = Path(path).with_suffix(".raw.jsonl")
    out = {}
    try:
        with raw.open(encoding="utf-8") as stream:
            for line in stream:
                if line.strip():
                    row = json.loads(line)
                    if isinstance(row, dict) and row.get("doc_id"):
                        out[row["doc_id"]] = row
    except (OSError, ValueError):
        return {}
    return out


def load_prompting(slm_source):
    """SYSTEM_PROMPT, word_windows, user_prompt and response_schema from the project's SLM module.

    Taken from the source file itself (no copy in the viewer, no httpx import needed). None if missing.
    """
    import ast
    import re
    try:
        tree = ast.parse(Path(slm_source).read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return None
    wanted = {"SYSTEM_PROMPT", "word_windows", "user_prompt", "response_schema"}
    body = [node for node in tree.body
            if (isinstance(node, ast.FunctionDef) and node.name in wanted)
            or (isinstance(node, ast.Assign) and any(getattr(t, "id", None) in wanted for t in node.targets))]
    namespace = {"re": re, "__builtins__": __builtins__}
    try:
        exec(compile(ast.Module(body=body, type_ignores=[]), str(slm_source), "exec"), namespace)
    except Exception:  # noqa: BLE001 - the method view is optional
        return None
    return {name: namespace[name] for name in wanted} if all(name in namespace for name in wanted) else None


def prompt_matches(prompting, manifest):
    """True/False if the run's recorded prompt hash matches the current code, None if not recorded."""
    recorded = manifest.get("system_prompt_sha256")
    if not recorded or not prompting:
        return None
    # as written by scripts/extract_documents_slm.py
    return hashlib.sha256(prompting["SYSTEM_PROMPT"].encode()).hexdigest() == recorded


def raw_values(raw_row):
    """Values the SLM returned per window before any check: (windows, values, invalid JSON windows)."""
    windows = (raw_row or {}).get("windows") or []
    values = invalid = 0
    for window in windows:
        try:
            answer = json.loads(window.get("content") or "")
        except (TypeError, ValueError):
            invalid += 1
            continue
        if not isinstance(answer, dict):
            invalid += 1
            continue
        values += sum(len(v) for v in answer.values() if isinstance(v, list))
    return len(windows), values, invalid


def pipeline_counts(row):
    """Counts of one document after the evidence check and the field rules."""
    candidates = (row or {}).get("candidates", [])
    invalid = sum(1 for c in candidates if not (c.get("validation") or {}).get("evidence_matches_source", False))
    ruled = sum(1 for c in candidates if (c.get("validation") or {}).get("rule") == "field-context-v1")
    status = {key: sum(1 for c in candidates if c.get("status") == key) for key in STATUS_DE}
    return {"findings": len(candidates), "invalid_evidence": invalid, "valid_evidence": len(candidates) - invalid,
            "field_rule": ruled, **status}


# ----------------------------------------------------------------------------- graph view
_DOC_ID = __import__("re").compile(r'"doc_id"\s*:\s*"([^"]+)"')


def read_relations(path, doc_ids):
    """relation-candidates-v1 rows for the given documents only (streams large merged runs)."""
    wanted, out = set(doc_ids), {}
    with Path(path).open(encoding="utf-8") as stream:
        for line in stream:
            match = _DOC_ID.search(line, 0, 400)
            if not match or match.group(1) not in wanted:
                continue
            row = json.loads(line)
            if isinstance(row, dict) and row.get("schema_version") == "relation-candidates-v1":
                out[row["doc_id"]] = row
    return out


def load_resolver(src):
    """The project's relation Resolver and date normalisation, or None.

    `slm_extraction` imports httpx only for its HTTP client; the resolver needs just `word_windows`,
    so a placeholder module is registered when httpx is not installed in the viewer environment.
    """
    import sys
    import types
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))
    try:
        import httpx  # noqa: F401
    except ImportError:
        sys.modules.setdefault("httpx", types.ModuleType("httpx"))
    try:
        from wipro.extraction_scoring import norm_date
        from wipro.relation_resolution import Resolver
    except Exception:  # noqa: BLE001 - the graph view is optional
        return None
    return Resolver, norm_date


def graph_preview(resolver_parts, row, source, corpus, namespace="wipro_knowledge"):
    """Resolve one document's relation candidates exactly as `wipro sync-graph` would.

    Offline differences, shown in the app: other documents are known by doc_id and title from the
    corpus only (the database also uses confirmed document identifiers), and evidence is mapped to a
    single chunk spanning the text (in the database every span lies in stored chunks).
    Returns (jsonb_payload, nodes, edges) where nodes/edges carry the AGE properties.
    """
    import hashlib as _hashlib
    Resolver, norm_date = resolver_parts
    documents = [{"doc_id": d, "title": r.get("title"), "attributes": None,
                  "original_text_sha256": _hashlib.sha256(r["text"].encode()).hexdigest()}
                 for d, r in corpus.items() if isinstance(r.get("text"), str)]
    text = source["text"]
    document = {"doc_id": row["doc_id"], "original_text": text, "title": source.get("title"),
                "original_text_sha256": _hashlib.sha256(text.encode()).hexdigest()}
    chunks = [{"chunk_id": "gesamter-text", "char_start": 0, "char_end": len(text)}]
    payload, edges = Resolver(documents, namespace).resolve(row, document, chunks, {"run_id": "vorschau"})
    nodes = {}
    age_edges = []
    for edge in edges:
        for node in (edge["source_node"], edge["target_node"]):
            nodes[node["entity_id"]] = {"label": node["kind"], "entity_id": node["entity_id"], "name": node["name"],
                                        "doc_id": node.get("doc_id"), "namespace": node.get("namespace"),
                                        "managed_by": "wipro-relations-v1"}
        age_edges.append({"type": edge["type"], "edge_id": edge["edge_id"],
                          "source": edge["source_node"]["entity_id"], "target": edge["target_node"]["entity_id"],
                          "role": edge["role"], "scope": edge["scope"], "conditions": edge["conditions"],
                          "valid_from": norm_date(edge["valid_from"]) if edge["valid_from"] else None,
                          "valid_to": norm_date(edge["valid_to"]) if edge["valid_to"] else None,
                          "owner_doc_id": edge["owner_doc_id"], "managed_by": "wipro-relations-v1",
                          "evidence": [e.get("text") for e in edge["evidence"]]})
    return payload, list(nodes.values()), age_edges


def endpoint_text(endpoint):
    """Display text of a relation endpoint; the current document has no text of its own."""
    endpoint = endpoint or {}
    text = (endpoint.get("text") or "").strip()
    return text or ("(dieses Dokument)" if endpoint.get("current_document") else "(ohne Namen)")


def _dot(value):
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def graph_dot(payload, names=None):
    """Graphviz DOT of all candidates: solid = edge in AGE, dashed = only JSONB candidate, dotted = rejected."""
    lines = ["digraph G {", 'rankdir=LR; bgcolor="transparent";',
             'node [shape=box, style="rounded,filled", fillcolor="#f9fafb", color="#6b7280", fontname="Helvetica", fontsize=11];',
             'edge [fontname="Helvetica", fontsize=10];']
    seen = set()
    for index, candidate in enumerate(payload.get("candidates", [])):
        ends = []
        for side in ("source", "target"):
            resolved = candidate.get("resolved_" + side)
            raw = candidate.get(side) or {}
            if resolved:
                key, label, style = resolved["entity_id"], f"{resolved['kind']}\n{resolved['name']}", ""
            else:
                key, label = f"raw:{raw.get('kind')}:{raw.get('text')}", f"{raw.get('kind')}\n{endpoint_text(raw)}"
                style = ', style="rounded,dashed", fillcolor="#ffffff"'
            if key not in seen:
                seen.add(key)
                lines.append(f"{_dot(key)} [label={_dot(label)}{style}];")
            ends.append(key)
        status = candidate.get("status")
        look = {"confirmed": 'color="#15803d", penwidth=2', "candidate": 'color="#6b7280", style=dashed',
                "rejected": 'color="#b91c1c", style=dotted'}.get(status, "")
        label = candidate["type"] + (f" ({candidate['role']})" if candidate.get("role") else "")
        lines.append(f"{_dot(ends[0])} -> {_dot(ends[1])} [label={_dot(label)}, {look}];")
    lines.append("}")
    return "\n".join(lines)
