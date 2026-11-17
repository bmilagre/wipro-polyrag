from __future__ import annotations

import html
import json
from pathlib import Path

import streamlit as st

from core import (attribute_title, discover, field_summary, gold_display, gold_evidence,
                  highlighted, read_gold, read_rows, source_matches)

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent.parent
DEFAULT_ROOT = PROJECT / "runs/vm-extraction-comparisons"


def default_run(method):
    for parent in (DEFAULT_ROOT / method, PROJECT / "runs" / method):
        if parent.is_dir():
            folders = [path for path in parent.iterdir() if path.is_dir()]
            official = [path for path in folders if path.name.startswith("official-")]
            return max(official or folders, key=lambda path: path.stat().st_mtime) if folders else parent
    return PROJECT / "runs" / method


DEFAULT_LEFT = default_run("gliner")
DEFAULT_RIGHT = default_run("slm")
DEFAULT_CORPUS = PROJECT.parent / "wipro-rag-datasets/datasets/redwood-contracts-ext/build/corpus.jsonl"
NAMES = {"document_type": "Dokumenttyp", "document_identifier": "Dokumentkennung",
         "document_version": "Version", "effective_date": "Gültigkeitsbeginn",
         "expiration_date": "Gültigkeitsende", "organization_name": "Organisation",
         "customer_name": "Kunde", "product_name": "Produkt", "supersedes_reference": "Ersetzungsverweis",
         "supplier_name": "Anbieter / Lieferant", "contract_identifier": "Vertragskennung",
         "amends_reference": "Änderungsverweis", "references_document": "Dokumentverweis",
         "email_address": "E-Mail-Adresse"}

st.set_page_config(page_title="Extraktionsvergleich", layout="wide")
st.markdown("""<style>
.block-container {max-width:1600px;padding-top:2rem}
h1 {font-size:1.8rem!important}
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {color:#374151;font-size:.95rem}
.source {font:15px/1.7 ui-monospace,Menlo,monospace;white-space:pre-wrap;overflow-wrap:anywhere;
max-height:580px;overflow:auto;padding:16px;background:#fff;color:#111827;border:1px solid #9ca3af;border-radius:4px}
.source mark {background:#fff0a3;color:#111827;cursor:help}
.source mark:hover,.source mark:focus {background:#ffe16a;outline:2px solid #6b5100;outline-offset:1px}
.value {font-size:17px;font-weight:600;line-height:1.5;color:#111827;overflow-wrap:anywhere;margin-bottom:8px}
.evidence {padding:12px;background:#f3f4f6;color:#111827;border:1px solid #9ca3af;
font:15px/1.6 ui-monospace,Menlo,monospace;white-space:pre-wrap;overflow-wrap:anywhere}
</style>""", unsafe_allow_html=True)


@st.cache_data(show_spinner=False)
def rows_cached(path, modified, size):
    return read_rows(path)


def read(path):
    stat = Path(path).stat()
    return rows_cached(str(path), stat.st_mtime_ns, stat.st_size)


def preferred(items):
    def rank(item):
        label = item["label"]
        return ("official" in label, "date-cue" in label, "v1-en" in label, "final.jsonl" in label, Path(item["path"]).stat().st_mtime)
    return max(range(len(items)), key=lambda i: rank(items[i])) if items else 0


with st.sidebar:
    st.header("Run-Auswahl")
    corpus_path = Path(st.text_input("Quellkorpus (JSONL)", str(DEFAULT_CORPUS))).expanduser()
    gold_folder = Path(st.text_input("Gold-Referenzen (optional)", str(corpus_path.parent / "extraktion"))).expanduser()
    if st.button("Dateien neu einlesen", width="stretch"):
        st.cache_data.clear()
        st.rerun()
    st.caption("Zwei unabhängige Run-Ordner wählen, danach jeweils eine Ergebnisvariante. Die Ordner dürfen an beliebigen lokalen Orten liegen.")

with st.sidebar:
    picks = []
    for side, default_root in (("Links", DEFAULT_LEFT), ("Rechts", DEFAULT_RIGHT)):
        selected_path = st.session_state.get(f"run-{side}") or st.session_state.get(f"root-{side}", str(default_root))
        method_name = "SLM" if "slm" in str(selected_path).lower() else "GLiNER"
        st.subheader(method_name)
        root = Path(st.text_input(f"{method_name} · Run-Verzeichnis", str(default_root), key=f"root-{side}")).expanduser().resolve()
        if not root.is_dir():
            st.warning(f"{method_name}: Run-Verzeichnis existiert nicht.")
            picks.append(None)
            continue
        options, issues = discover(root)
        if issues:
            with st.expander(f"{method_name} · Nicht lesbare Dateien"):
                st.write(issues)
        if not options:
            st.warning(f"{method_name}: Keine Extraktionen im Format extraction-candidates-v2 gefunden.")
            picks.append(None)
            continue
        labels = {item["path"]: item["label"] for item in options}
        path = st.selectbox(f"{method_name} · Variante", list(labels), index=preferred(options), format_func=labels.get, key=f"run-{side}")
        picks.append({**next(item for item in options if item["path"] == path), "run_name": root.name})
    intersection = st.toggle("Nur gemeinsame Dokumente", value=True)

if any(item is None for item in picks):
    st.info("Bitte für beide Seiten einen gültigen Run-Ordner und eine Variante auswählen.")
    st.stop()

try:
    left, right = [read(item["path"]) for item in picks]
except (ValueError, OSError) as exc:
    st.error(f"Ergebnisdatei konnte nicht geladen werden: {exc}")
    st.stop()
source_error = None
try:
    corpus = read(corpus_path) if corpus_path.is_file() else {}
except (ValueError, OSError) as exc:
    corpus, source_error = {}, str(exc)

st.title("Extraktionsvergleich")
st.caption("Extrahierte Attribute vergleichen und Textbelege im Originaldokument betrachten.")
ids = sorted(set(left) & set(right) if intersection else set(left) | set(right))
if not ids:
    st.warning("Diese Varianten enthalten keine gemeinsamen Dokumente. Deaktiviere den Filter in der Seitenleiste.")
    st.stop()
search = st.text_input("Dokument suchen", placeholder="Titel oder Dokument-ID …")
ids = [doc_id for doc_id in ids if search.casefold() in (doc_id + " " + corpus.get(doc_id, {}).get("title", "")).casefold()]
if not ids:
    st.info("Keine Dokumente für diese Suche.")
    st.stop()
doc_id = st.selectbox("Dokument", ids, format_func=lambda value: f"{corpus.get(value, {}).get('title') or value}  ·  {value}")
source = corpus.get(doc_id)
st.caption(f"{len(ids)} Dokumente in der Auswahl · {doc_id}")
if not source:
    st.warning("Kein passender Quelltext geladen. Die gespeicherten Extraktionsbelege sind weiterhin sichtbar. Wähle den passenden Korpus in der Seitenleiste.")
    if source_error:
        st.caption(source_error)
rows = [left.get(doc_id), right.get(doc_id)]
try:
    gold = read_gold(gold_folder, doc_id)
except (ValueError, OSError) as exc:
    gold = None
    st.warning(f"Gold-Referenz konnte nicht gelesen werden: {exc}")
if gold is None:
    st.caption("Für dieses Dokument wurde im gewählten Ordner keine Gold-Referenz gefunden.")
else:
    st.caption(f"Gold-Referenz vorhanden · Split: {gold.get('split', '—')} · Herkunft: {gold.get('gold_origin', 'nicht angegeben')}")
    for item, row in zip(picks, rows):
        if row and (not gold.get("text_sha256") or gold["text_sha256"] != row.get("text_sha256")):
            st.warning(f"Gold-Referenz und {item['method']} verwenden unterschiedliche oder unbekannte Textversionen. Die Sollwerte sind zur Einsicht sichtbar, aber kein verlässlicher direkter Vergleich für diese Variante.")
if all(rows) and rows[0].get("text_sha256") != rows[1].get("text_sha256"):
    st.error("Die Runs verwenden unterschiedliche Textversionen dieses Dokuments. Der Vergleich zeigt ihre jeweiligen Ergebnisse; Textmarkierungen werden nur bei passendem Hash angezeigt.")

all_fields, summary = field_summary(rows, NAMES, base_fields=tuple(NAMES)[:9])
if gold:
    for field_name, annotation in gold.get("fields", {}).items():
        if field_name not in all_fields and annotation.get("review_status") != "unreviewed":
            all_fields.append(field_name)
            _, extra = field_summary(rows, {field_name: NAMES.get(field_name, field_name)})
            summary.extend(entry for entry in extra if entry["_field"] == field_name)
for entry in summary:
    entry["Gold-Referenz"] = gold_display(gold, entry["_field"])
for index, column in enumerate(st.columns(2, gap="large")):
    with column:
        item, row = picks[index], rows[index]
        st.subheader(item["method"])
        st.caption(item["run_name"])
        st.markdown("**Variante:** " + item["label"])
        if row is not None:
            populated = len({c.get("field") for c in row.get("candidates", [])})
            st.caption(f"{populated} von {len(all_fields)} Attributen mit Funden · {len(row.get('candidates', []))} einzelne Funde")

overview, inspect, reference, raw = st.tabs(["Attributübersicht", "Textbelege", "Gold-Referenz", "Originaldaten"])
with overview:
    st.caption("Alle Attribute sind sichtbar, auch ohne Treffer. Kein Fund bedeutet nicht, dass das Attribut im Dokument fehlt. Verglichen werden eindeutige Labels bzw. normalisierte Werte, sonst Rohwerte. Gleiche Werte bedeuten keine bestätigte Richtigkeit.")
    headings = {side: f"{item['method']} · {item['run_name']} · {item['label']}" for side, item in zip(("Links", "Rechts"), picks)}
    if headings["Links"] == headings["Rechts"]:
        headings = {side: f"{heading} ({index + 1})" for index, (side, heading) in enumerate(headings.items())}
    st.dataframe([{headings.get(k, k): v for k, v in row.items() if k != "_field"} for row in summary], hide_index=True, width="stretch")

with inspect:
    controls = st.columns([2, 1])
    with controls[0]:
        field = st.selectbox("Attribut für Textmarkierung und Detailprüfung", ["Alle"] + all_fields, format_func=lambda value: NAMES.get(value, value))
    with controls[1]:
        only_diff = st.checkbox("Nur unterschiedliche Attribute")
    diff_fields = {r["_field"] for r in summary if r["Vergleich"] == "Unterschied"}
    if gold:
        selected_fields = all_fields if field == "Alle" else [field]
        with st.expander("Gold-Sollwerte für die gewählten Attribute", expanded=field != "Alle"):
            st.dataframe([{"Attribut": NAMES.get(f, f), "Gold-Referenz": gold_display(gold, f)} for f in selected_fields], hide_index=True, width="stretch")
    for index, column in enumerate(st.columns(2, gap="large")):
        with column:
            item, row = picks[index], rows[index]
            st.subheader(item["method"] + " · " + item["label"])
            if row is None:
                st.info("Dieses Dokument ist in dieser Variante nicht vorhanden.")
                continue
            candidates = [c for c in row.get("candidates", []) if (field == "Alle" or c.get("field") == field) and (not only_diff or c.get("field") in diff_fields)]
            st.caption(f"{len(candidates)} sichtbare Funde")
            if field == "Alle" and not only_diff:
                empty = [NAMES.get(f, f) for f in all_fields if not any(c.get("field") == f for c in candidates)]
                if empty:
                    st.info("Ohne Fund: " + ", ".join(empty))
            with st.expander("Quelltext mit markierten Belegen", expanded=field != "Alle"):
                if source_matches(row, source):
                    st.caption("Mit der Maus über eine Markierung fahren, um das zugehörige Attribut zu sehen.")
                    st.markdown('<div class="source">' + highlighted(source["text"], candidates, NAMES) + '</div>', unsafe_allow_html=True)
                elif source:
                    st.warning("Text-Hash passt nicht zur Extraktion. Markierungen wurden deaktiviert.")
                    st.text(source["text"])
                else:
                    st.info("Quelltext nicht verfügbar.")
            if not candidates:
                st.info("Keine Funde für diesen Filter. Dies bedeutet nicht, dass das Attribut im Dokument fehlt.")
                continue
            for candidate in candidates:
                with st.expander(f"{NAMES.get(candidate.get('field'), candidate.get('field'))} · {candidate.get('raw_value', '—')}", expanded=True):
                    st.markdown('<div class="value">' + html.escape(str(candidate.get("label") or candidate.get("normalized_value") or candidate.get("raw_value", "—"))) + '</div>', unsafe_allow_html=True)
                    score = candidate.get("score")
                    st.caption(f"Modellscore: {score:.4f}" if isinstance(score, (int, float)) else "Kein Modellscore")
                    evidence = candidate.get("evidence") or {}
                    st.markdown('<div class="evidence">' + html.escape(str(evidence.get("text", "Kein Textbeleg"))) + '</div>', unsafe_allow_html=True)
                    st.caption(f"Zeichen {evidence.get('start', '?')}–{evidence.get('end', '?')} · Ende exklusiv")
                    if source_matches(row, source):
                        start, end = evidence.get("start"), evidence.get("end")
                        text = source["text"]
                        if type(start) is int and type(end) is int and 0 <= start < end <= len(text) and text[start:end] == evidence.get("text"):
                            before, after = max(0, start - 120), min(len(text), end + 120)
                            title = html.escape(attribute_title(candidate, NAMES), quote=True)
                            snippet = html.escape(text[before:start]) + f'<mark title="{title}" aria-label="{title}" tabindex="0">' + html.escape(text[start:end]) + "</mark>" + html.escape(text[end:after])
                            st.markdown('<div class="source">' + snippet + '</div>', unsafe_allow_html=True)
                    validation = candidate.get("validation") or {}
                    if validation.get("context_evidence"):
                        st.text(validation["context_evidence"].get("text", ""))
                    if validation.get("reason"):
                        st.caption(validation["reason"])
    st.caption("SLM-Scores können konstante Platzhalter sein und sind nicht mit GLiNER-Konfidenzen kalibriert.")

with reference:
    if gold is None:
        st.info("Keine Gold-Referenz für dieses Dokument vorhanden. Ein anderer Referenzordner kann in der Seitenleiste gewählt werden.")
    else:
        st.caption("Die Referenz zeigt hinterlegte Sollwerte. Nicht annotierte und uneindeutige Felder sind keine verlässlichen Lösungen. Die Ansicht berechnet keine offiziellen F1-Werte und ersetzt nicht die versionierte Run-Auswertung.")
        gold_field = st.selectbox("Gold-Attribut", ["Alle"] + all_fields, format_func=lambda value: NAMES.get(value, value))
        gold_fields = all_fields if gold_field == "Alle" else [gold_field]
        if source_matches(gold, source):
            with st.expander("Quelltext mit Gold-Belegen", expanded=gold_field != "Alle"):
                st.markdown('<div class="source">' + highlighted(source["text"], gold_evidence(gold, gold_fields), NAMES) + '</div>', unsafe_allow_html=True)
        else:
            st.warning("Kein Quelltext mit passendem Hash für diese Gold-Referenz. Gespeicherte Belege stehen unten; Markierungen im Korpus wurden deaktiviert.")
        for f in gold_fields:
            with st.expander(NAMES.get(f, f) + " · " + gold_display(gold, f), expanded=gold_field != "Alle"):
                annotation = gold.get("fields", {}).get(f, {})
                st.write(gold_display(gold, f))
                st.caption(f"Annotationsstatus: {annotation.get('review_status', 'nicht annotiert')}")
                if annotation.get("note"):
                    st.write(annotation["note"])
                for value in annotation.get("values", []):
                    st.write("Sollwert:", value.get("raw_value", "—"))
                    for evidence in value.get("evidence", []):
                        st.markdown('<div class="evidence">' + html.escape(str(evidence.get("text", ""))) + '</div>', unsafe_allow_html=True)
                        st.caption(f"Zeichen {evidence.get('start', '?')}–{evidence.get('end', '?')}")
        st.download_button("Gold-Referenz als JSON", json.dumps(gold, ensure_ascii=False, indent=2), file_name=f"gold-{doc_id}.json", mime="application/json")

with raw:
    for index, (column, item, row) in enumerate(zip(st.columns(2), picks, rows)):
        with column:
            st.subheader(item["method"])
            st.caption(item["run_name"] + " / " + item["label"])
            st.code(item["path"], language=None)
            if row:
                st.download_button("Dokument-Extraktion als JSON", json.dumps(row, ensure_ascii=False, indent=2), file_name=f"{item['method']}-{doc_id}.json", mime="application/json", key=f"download-{index}-" + item["path"])
                st.json(row, expanded=False)
