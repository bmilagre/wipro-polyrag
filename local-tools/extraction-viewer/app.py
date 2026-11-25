from __future__ import annotations

import html
import json
from pathlib import Path
import sys

import streamlit as st

from core import (attribute_title, discover, endpoint_text, field_summary, gold_display, gold_evidence, graph_dot, graph_preview,
                  highlighted, load_prompting, load_resolver, read_relations, macro_f1, pipeline_counts, prompt_matches, raw_values,
                  read_gold, read_raw, read_rows, reason_de, run_manifest, run_setup, seconds,
                  source_matches, speed_ratio, timing, STATUS_DE)

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent.parent
try:  # project scorer (stdlib only); without it the quality column stays empty
    sys.path.insert(0, str(PROJECT / "src"))
    from wipro.extraction_scoring import CORE_FIELDS, score
except ImportError:
    CORE_FIELDS, score = (), None
try:  # versioned field descriptions the models receive
    from wipro.extraction_schema import LABELS_PACKS, load_labels_pack
except ImportError:
    LABELS_PACKS, load_labels_pack = (), None
PROMPTING = load_prompting(PROJECT / "src/wipro/slm_extraction.py")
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
         "amends_reference": "Änderungsverweis", "references_document": "Dokumentverweis"}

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
.source.full {max-height:none}
.flow {display:flex;flex-wrap:wrap;gap:6px;align-items:stretch;margin:4px 0 16px}
.flow .step {flex:1 1 170px;padding:10px 12px;border:1px solid #9ca3af;border-radius:6px;background:#f9fafb;color:#111827;font-size:14px;line-height:1.45}
.flow .step b {display:block;font-size:15px;margin-bottom:4px}
.flow .arrow {align-self:center;color:#6b7280;font-size:20px}
</style>""", unsafe_allow_html=True)


@st.cache_data(show_spinner=False)
def rows_cached(path, modified, size):
    return read_rows(path)


def read(path):
    stat = Path(path).stat()
    return rows_cached(str(path), stat.st_mtime_ns, stat.st_size)


@st.cache_data(show_spinner=False)
def gold_cached(folder, doc_ids):
    found = {}
    for doc_id in doc_ids:
        try:
            gold = read_gold(folder, doc_id)
        except (ValueError, OSError):
            gold = None
        if gold is not None:
            found[doc_id] = gold
    return found


def fmt_seconds(value):
    return "—" if value is None else (f"{value:.2f} s" if value < 100 else f"{value:,.0f} s".replace(",", "'"))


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
        recorded = str(run_manifest(selected_path).get("method", "")).lower() if Path(selected_path).is_file() else ""
        method_name = {"slm": "SLM", "gliner": "GLiNER"}.get(recorded) or ("SLM" if "slm" in str(selected_path).lower() else "GLiNER")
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
    st.subheader("Relationen")
    default_relations = PROJECT / "runs/full-e24-v2b/relations/merged/relations.jsonl"
    relations_path = Path(st.text_input("Relations-Run (optional, JSONL)", str(default_relations) if default_relations.is_file() else "")).expanduser()
    only_relations = st.toggle("Nur Dokumente mit Relationen", value=False,
                               help="Zeigt in der Dokumentauswahl nur Dokumente, in denen das SLM Relationskandidaten gefunden hat.")


@st.cache_data(show_spinner="Relationen werden gelesen …")
def relations_cached(path, modified, doc_ids):
    return read_relations(path, doc_ids)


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
run_ids = list(ids)
relation_rows, relation_error = {}, None
if relations_path.is_file():
    try:
        relation_rows = relations_cached(str(relations_path), relations_path.stat().st_mtime_ns, tuple(run_ids))
    except (OSError, ValueError) as exc:
        relation_error = str(exc)
relation_counts = {d: len(r.get("candidates") or []) for d, r in relation_rows.items()}
search =st.text_input("Dokument suchen", placeholder="Titel oder Dokument-ID …")
ids = [doc_id for doc_id in ids if search.casefold() in (doc_id + " " + corpus.get(doc_id, {}).get("title", "")).casefold()]
if only_relations:
    if not relation_rows:
        st.warning("„Nur Dokumente mit Relationen“ braucht einen Relations-Run in der Seitenleiste; der Filter ist ausgesetzt.")
    else:
        ids = [doc_id for doc_id in ids if relation_counts.get(doc_id)]
if not ids:
    st.info("Keine Dokumente für diese Auswahl.")
    st.stop()


def document_label(value):
    label = f"{corpus.get(value, {}).get('title') or value}  ·  {value}"
    return label + (f"  ·  {relation_counts[value]} Relationen" if relation_counts.get(value) else "")


doc_id = st.selectbox("Dokument", ids, format_func=document_label)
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
            st.caption(f"{populated} von {len(all_fields)} Attributen mit Funden · {len(row.get('candidates', []))} einzelne Funde"
                       f" · Laufzeit für dieses Dokument: {fmt_seconds(seconds(row))}")

original, overview, inspect, reference, graph_tab, method_tab, tradeoff, raw = st.tabs(
    ["Originaltext", "Attributübersicht", "Textbelege", "Gold-Referenz", "Graph (AGE)", "Methodik", "Laufzeit & Qualität", "Originaldaten"])


RESOLVER = load_resolver(PROJECT / "src")
RELATION_TYPES_DE = {"DESCRIBES": "beschreibt", "HAS_PARTY": "hat Vertragspartei", "REFERENCES": "verweist auf",
                     "AMENDS": "ändert", "SUPERSEDES": "ersetzt", "MENTIONS": "erwähnt", "HAS_PRODUCT": "hat Produkt",
                     "APPLIES_TO": "gilt für"}
ISSUES_DE = {"Evidence does not match the source": "Beleg steht nicht so im Text",
             "Evidence has no stored chunk reference": "Beleg ohne Textstelle",
             "Affected scope is not explicit": "Betroffener Bereich nicht explizit",
             "target mention is not supported by the relation evidence": "Ziel steht nicht im Beleg",
             "source mention is not supported by the relation evidence": "Quelle steht nicht im Beleg",
             "Missing explicit relationship cue before target": "Kein expliziter Beziehungshinweis vor dem Ziel",
             "Applicability needs an explicit current-document or provision subject": "Geltung braucht explizites Subjekt",
             "Contract identity lacks explicit contract context": "Vertrag nicht eindeutig benannt",
             "Document endpoint is missing or ambiguous": "Verwiesenes Dokument fehlt oder ist mehrdeutig",
             "Endpoint needs an explicit named identity": "Endpunkt ohne eindeutigen Namen",
             "Contract endpoint needs an explicit stable identifier": "Vertrag ohne stabile Kennung",
             "Co-occurrence does not establish a contractual product assignment": "Gemeinsames Vorkommen belegt keine Produktzuordnung",
             "Negated, proposed or draft statement needs review": "Verneinte, vorgeschlagene oder Entwurfsaussage",
             "Self-relation is not supported": "Relation auf sich selbst",
             "Several contracts in the evidence need explicit disambiguation": "Mehrere Verträge im Beleg"}

with graph_tab:
    st.caption("Was aus diesem Dokument in die Graphdatenbank (Apache AGE, Graph `wipro_knowledge`) geht. Relationen extrahiert das SLM "
               "(E20/E37), aufgelöst werden sie mit dem Resolver des Projekts (`relation_resolution.Resolver`) wie bei `wipro sync-graph`. "
               "Nur bestätigte Relationen werden Kanten in AGE; alle Kandidaten bleiben mit Begründung im Dokument (JSONB `relation_candidates`).")
    if not relations_path.is_file():
        st.info("Kein Relations-Run gewählt. In der Seitenleiste unter „Relationen“ eine Datei im Format `relation-candidates-v1` angeben, "
                "z. B. `runs/full-e24-v2b/relations/merged/relations.jsonl`.")
    elif not source:
        st.info("Quelltext nicht verfügbar; ohne Text können Relationen nicht aufgelöst werden.")
    elif RESOLVER is None:
        st.warning("Resolver aus `src/wipro` konnte nicht geladen werden.")
    else:
        if relation_error:
            st.error(f"Relations-Run konnte nicht gelesen werden: {relation_error}")
        relation_row = relation_rows.get(doc_id)
        with_relations = sum(1 for count in relation_counts.values() if count)
        st.caption(f"{with_relations} von {len(run_ids)} Dokumenten der Auswahl haben Relationskandidaten.")
        if relation_row is None:
            st.info("Dieses Dokument ist im Relations-Run nicht enthalten.")
        elif not relation_row.get("candidates"):
            st.info("Keine Relationen in diesem Dokument. Passende Dokumente zeigt der Schalter „Nur Dokumente mit Relationen“ in der Seitenleiste.")
        else:
            try:
                payload, nodes, edges = graph_preview(RESOLVER, relation_row, source, corpus)
            except (ValueError, KeyError, TypeError) as exc:  # e.g. text hash differs or malformed run
                payload = None
                st.error(f"Auflösung nicht möglich: {exc}")
            if payload:
                counts = {key: sum(1 for c in payload["candidates"] if c["status"] == key) for key in STATUS_DE}
                cols = st.columns(4)
                cols[0].metric("Relationskandidaten", len(payload["candidates"]))
                cols[1].metric("Kanten in AGE", len(edges), help="Bestätigte Relationen; gleiche Relationen werden zu einer Kante zusammengefasst")
                cols[2].metric("Offen (nur JSONB)", counts["candidate"])
                cols[3].metric("Abgelehnt", counts["rejected"])
                st.graphviz_chart(graph_dot(payload), width="stretch")
                st.caption("Grün durchgezogen: Kante in AGE · grau gestrichelt: Kandidat, bleibt nur im Dokument · rot gepunktet: abgelehnt. "
                           "Gestrichelte Knoten: Endpunkt nicht eindeutig aufgelöst, wird nicht angelegt.")

                st.markdown("**Relationen und Prüfung**")
                st.dataframe([{"Status": STATUS_DE.get(c["status"], c["status"]),
                               "Quelle": f"{c['source']['kind']}: {endpoint_text(c['source'])}",
                               "Relation": f"{c['type']} ({RELATION_TYPES_DE.get(c['type'], c['type'])})",
                               "Ziel": f"{c['target']['kind']}: {endpoint_text(c['target'])}",
                               "Rolle": c.get("role") or "—", "Gültig ab": c.get("valid_from") or "—", "Gültig bis": c.get("valid_to") or "—",
                               "Beleg im Text": c["evidence"].get("text"),
                               "Gründe": " · ".join(ISSUES_DE.get(i, i) for i in c["validation"]["issues"] if i != "Evidence has no stored chunk reference"
                                                    or c["status"] != "rejected") or "—"}
                              for c in payload["candidates"]], hide_index=True, width="stretch")

                left_col, right_col = st.columns(2, gap="large")
                with left_col:
                    st.markdown("**Knoten in AGE**")
                    if nodes:
                        st.dataframe([{"Label": n["label"], "name": n["name"], "doc_id": n["doc_id"] or "—",
                                       "Gültigkeit der ID": "global" if n["label"] == "Document" or ":" not in (n["namespace"] or "") else "nur dieses Dokument",
                                       "entity_id": n["entity_id"][:20] + "…"} for n in nodes], hide_index=True, width="stretch")
                    else:
                        st.info("Keine Knoten: keine Relation bestätigt.")
                with right_col:
                    st.markdown("**Kanten in AGE**")
                    if edges:
                        names = {n["entity_id"]: n["name"] for n in nodes}
                        st.dataframe([{"Typ": e["type"], "Von": names[e["source"]], "Nach": names[e["target"]], "role": e["role"] or "—",
                                       "valid_from": e["valid_from"] or "—", "valid_to": e["valid_to"] or "—"} for e in edges],
                                     hide_index=True, width="stretch")
                    else:
                        st.info("Keine Kanten: keine Relation bestätigt.")
                with st.expander("Cypher, wie `wipro sync-graph` die Kanten anlegt"):
                    names = {n["entity_id"]: n for n in nodes}
                    statements = [f"MERGE (s:{names[e['source']]['label']} {{entity_id: '{e['source'][:16]}…', name: {json.dumps(names[e['source']]['name'], ensure_ascii=False)}}})\n"
                                  f"MERGE (t:{names[e['target']]['label']} {{entity_id: '{e['target'][:16]}…', name: {json.dumps(names[e['target']]['name'], ensure_ascii=False)}}})\n"
                                  f"MERGE (s)-[r:{e['type']} {{edge_id: '{e['edge_id'][:20]}…'}}]->(t)\n"
                                  f"SET r.role = {json.dumps(e['role'])}, r.valid_from = {json.dumps(e['valid_from'])}, "
                                  f"r.valid_to = {json.dumps(e['valid_to'])}, r.owner_doc_id = '{doc_id}'" for e in edges]
                    st.code("\n\n".join(statements) or "-- keine bestätigten Relationen, keine Cypher-Anweisungen", language="sql")
                    st.json({"nodes": nodes, "edges": edges}, expanded=False)
                with st.expander("Dokument-JSONB `relation_candidates` (alle Kandidaten mit Prüfung)"):
                    st.json(payload, expanded=False)
                st.caption("Vorschau ohne Datenbank: Andere Dokumente erkennt der Resolver hier nur über doc_id und Titel aus dem Korpus "
                           "(in der Datenbank zusätzlich über bestätigte Dokumentkennungen), Belege werden auf eine Textstelle über das ganze "
                           "Dokument statt auf die gespeicherten Chunks abgebildet. Personen und Firmen ohne Rechtsform gelten nur innerhalb "
                           "ihres Dokuments als dieselbe Entität.")
side_names = [f"{item['method']} · {item['run_name']}" for item in picks]

with original:
    if not source:
        st.info("Quelltext nicht verfügbar. In der Seitenleiste den passenden Quellkorpus wählen.")
    else:
        text = source["text"]
        st.markdown(f"**{html.escape(source.get('title') or doc_id)}**")
        st.caption(f"{doc_id} · {len(text.split()):,} Wörter · {len(text):,} Zeichen".replace(",", "'"))
        marks = st.radio("Markierungen im Text", ["Keine"] + side_names + (["Gold-Referenz"] if gold else []), horizontal=True)
        if marks == "Keine":
            body = html.escape(text)
        elif marks == "Gold-Referenz":
            body = highlighted(text, gold_evidence(gold, all_fields), NAMES) if source_matches(gold, source) else None
        else:
            row = rows[side_names.index(marks)]
            body = highlighted(text, row.get("candidates", []), NAMES) if row and source_matches(row, source) else None
        if body is None:
            st.warning("Textversion passt nicht zu dieser Auswahl; Markierungen deaktiviert.")
            body = html.escape(text)
        elif marks != "Keine":
            st.caption("Mit der Maus über eine Markierung fahren, um das Attribut zu sehen.")
        st.markdown('<div class="source full">' + body + '</div>', unsafe_allow_html=True)
        st.download_button("Originaltext herunterladen", text, file_name=f"{doc_id}.txt", mime="text/plain")


@st.cache_data(show_spinner=False)
def raw_cached(path, modified):
    return read_raw(path)


def raw_for(item):
    raw_path = Path(item["path"]).with_suffix(".raw.jsonl")
    return raw_cached(item["path"], raw_path.stat().st_mtime_ns if raw_path.is_file() else 0)


with method_tab:
    manifests = [run_manifest(item["path"]) for item in picks]
    kinds = [str(m.get("method") or item["method"]).lower() for m, item in zip(manifests, picks)]
    raws = [raw_for(item).get(doc_id) for item in picks]
    st.caption("Wie aus einem unstrukturierten Dokument strukturierte Attribute werden. Beide Verfahren laufen durch denselben "
               "Prozessor (E36): gleiche Fenster, gleiche Feldbeschreibungen, gleiche Belegprüfung und Feldregeln. "
               "Nur der Modellaufruf unterscheidet sich.")
    st.markdown("""<div class="flow">
<div class="step"><b>1 · Fenster</b>Text in Abschnitte von 384 Wörtern mit 64 Wörtern Überlappung teilen.</div><div class="arrow">→</div>
<div class="step"><b>2 · Modellaufruf</b>GLiNER: Textstellen mit Konfidenz je Feldbeschreibung, Dokumenttyp per Klassifikation.<br>SLM: Prompt mit Feldbeschreibungen, Antwort als JSON nach Schema, Werte wörtlich kopiert.</div><div class="arrow">→</div>
<div class="step"><b>3 · Belegprüfung</b>Jeder Wert muss exakt im Originaltext stehen (Zeichenposition). SLM-Werte werden im Fenster gesucht; nicht gefunden = abgelehnt.</div><div class="arrow">→</div>
<div class="step"><b>4 · Feldregeln</b><code>field-context-v1</code>: Kontext prüfen, z.&nbsp;B. Unterschriftsdatum ≠ Gültigkeitsbeginn, Name allein ≠ Kundenrolle, Verweis ≠ eigene Kennung. Nur eindeutige Kopfangaben werden bestätigt.</div><div class="arrow">→</div>
<div class="step"><b>5 · Ergebnis</b>JSON je Dokument (<code>extraction-candidates-v2</code>): Wert, Beleg mit Position, Status und Begründung.</div>
</div>""", unsafe_allow_html=True)

    st.markdown("**Dieses Dokument Schritt für Schritt**")
    steps = []
    for item, row, raw_row, manifest, kind in zip(picks, rows, raws, manifests, kinds):
        counts = pipeline_counts(row)
        size, overlap = manifest.get("word_window", 384), manifest.get("word_overlap", 64)
        windows = len(PROMPTING["word_windows"](source["text"], size, overlap)) if PROMPTING and source else None
        if kind == "slm":
            n_windows, n_values, n_invalid = raw_values(raw_row)
            model = f"{n_values} Werte aus {n_windows} Antworten" + (f", {n_invalid} ungültiges JSON" if n_invalid else "") if raw_row else "Rohausgabe nicht vorhanden"
        else:
            classification = ((raw_row or {}).get("classification") or [{}])[0]
            model = ("Dokumenttyp " + str(classification.get("label")) + (f" (Konfidenz {classification['confidence']:.2f})" if isinstance(classification.get("confidence"), (int, float)) else "")
                     if classification.get("label") else "Rohausgabe nicht vorhanden") + "; Textstellen nicht separat protokolliert"
        steps.append([f"{windows if windows is not None else '—'} Fenster ({size}/{overlap} Wörter)", model,
                      f"{counts['valid_evidence']} mit gültigem Beleg, {counts['invalid_evidence']} ohne",
                      f"{counts['field_rule']} durch Regel bewertet",
                      f"{counts['findings']} Funde: {counts['confirmed']} bestätigt, {counts['candidate']} Kandidaten, {counts['rejected']} abgelehnt"])
    labels_steps = ["1 · Fenster", "2 · Modellaufruf", "3 · Belegprüfung", "4 · Feldregeln", "5 · Ergebnis"]
    st.dataframe([{"Schritt": label, **{name: s[i] for name, s in zip(side_names, steps)}} for i, label in enumerate(labels_steps)],
                 hide_index=True, width="stretch")

    st.markdown("**Konfiguration der Runs**")
    for column, item, manifest, row, kind in zip(st.columns(2, gap="large"), picks, manifests, rows, kinds):
        with column:
            st.subheader(item["method"])
            options = manifest.get("options") or {}
            pack = (row or {}).get("labels_pack") or manifest.get("labels_pack")
            config = [("Modell", manifest.get("model") or manifest.get("model_id")),
                      ("Fenster / Überlappung", f"{manifest.get('word_window', '—')} / {manifest.get('word_overlap', '—')} Wörter"),
                      ("Feldbeschreibungen", pack or "im Run nicht protokolliert"),
                      ("Feldregeln", manifest.get("validation_rules")),
                      ("Dokumenttyp", manifest.get("document_type_method") or (f"Label aus Liste im Prompt ({len(manifest.get('document_type_labels') or [])} Labels)" if kind == "slm" else None))]
            if kind == "slm":
                match = prompt_matches(PROMPTING, manifest)
                config += [("Temperatur / Seed", f"{options.get('temperature', '—')} / {options.get('seed', '—')}"),
                           ("Kontext / max. Antworttokens", f"{options.get('num_ctx', '—')} / {options.get('num_predict', '—')}"),
                           ("Thinking", "aus" if manifest.get("think") is False else manifest.get("think")),
                           ("System-Prompt", {True: "entspricht aktuellem Code", False: "weicht vom aktuellen Code ab", None: "nicht prüfbar"}[match])]
            else:
                config += [("Schwellwert Konfidenz", manifest.get("threshold")), ("Hardware", run_setup(manifest)["device"])]
            st.dataframe([{"Einstellung": k, "Wert": "—" if v is None else str(v)} for k, v in config], hide_index=True, width="stretch")

    st.markdown("**Was das Modell bekommt**")
    recorded = [(row or {}).get("labels_pack") or m.get("labels_pack") for row, m in zip(rows, manifests)]
    default_pack = next((p for p in recorded if p in LABELS_PACKS), LABELS_PACKS[-1] if LABELS_PACKS else None)
    if load_labels_pack and default_pack:
        pack = st.selectbox("Feldbeschreibungen (Paket)", LABELS_PACKS, index=LABELS_PACKS.index(default_pack),
                            help="Vorausgewählt ist das im Run protokollierte Paket. Runs ohne Angabe: " +
                                 (", ".join(n for n, p in zip(side_names, recorded) if not p) or "keine"))
        labels = load_labels_pack(pack)
        with st.expander(f"Feldbeschreibungen · {pack} · {len(labels)} Felder", expanded=True):
            st.dataframe([{"Attribut": NAMES.get(f, f), "Feld": f, "Beschreibung an das Modell": d} for f, d in labels.items()],
                         hide_index=True, width="stretch")
    else:
        labels = {}
        st.info("Feldbeschreibungen nicht verfügbar (Projektcode unter src/ nicht gefunden).")

    for item, manifest, raw_row, kind in zip(picks, manifests, raws, kinds):
        vocab = sorted(set(manifest.get("document_type_labels") or []))
        if kind == "slm":
            with st.expander(f"{item['method']} · Prompt und Antwort für dieses Dokument"):
                if not PROMPTING:
                    st.info("Prompt-Code nicht gefunden.")
                    continue
                st.markdown("**System-Prompt**")
                st.code(PROMPTING["SYSTEM_PROMPT"], language=None, wrap_lines=True)
                windows = PROMPTING["word_windows"](source["text"], manifest.get("word_window", 384), manifest.get("word_overlap", 64)) if source else []
                answers = (raw_row or {}).get("windows") or []
                if windows and labels:
                    number = st.number_input("Fenster", 1, len(windows), 1, key=f"window-{item['path']}") if len(windows) > 1 else 1
                    start, end = windows[number - 1]
                    st.markdown(f"**User-Prompt für Fenster {number} von {len(windows)}** (aus dem aktuellen Code rekonstruiert)")
                    st.code(PROMPTING["user_prompt"](source["text"][start:end], labels, vocab), language=None, wrap_lines=True)
                    with st.popover("Antwortschema (JSON Schema)"):
                        st.json(PROMPTING["response_schema"](list(labels), vocab))
                    if number <= len(answers):
                        answer = answers[number - 1]
                        st.markdown("**Rohantwort des Modells** (protokolliert im Run)")
                        st.code(answer.get("content", ""), language="json", wrap_lines=True)
                        duration = answer.get("total_duration_ns")
                        st.caption(f"{answer.get('eval_count', '—')} Antworttokens · " + (f"{duration / 1e9:.2f} s" if isinstance(duration, (int, float)) else "Dauer unbekannt"))
                    else:
                        st.info("Für dieses Fenster ist keine Rohantwort protokolliert.")
        else:
            with st.expander(f"{item['method']} · Modellaufruf für dieses Dokument"):
                st.code(f"""model.extract_entities_long(
    text, labels=<Feldbeschreibungen>,   # je Feld eine Beschreibung, siehe Tabelle oben
    threshold={manifest.get('threshold', 0.5)}, chunk_size={manifest.get('word_window', 384)}, chunk_overlap={manifest.get('word_overlap', 64)},
    include_spans=True, include_confidence=True)   # -> Textstellen mit Position und Konfidenz

model.classify_text_long(
    text, {{"document_type": [{len(vocab)} Labels]}},
    chunk_size={manifest.get('word_window', 384)}, chunk_overlap={manifest.get('word_overlap', 64)})   # -> ein Dokumenttyp""", language="python")
                if vocab:
                    st.caption("Dokumenttyp-Labels: " + ", ".join(vocab))
                if raw_row:
                    st.markdown("**Rohausgabe der Klassifikation** (protokolliert im Run)")
                    st.json(raw_row.get("classification"), expanded=False)

    st.markdown("**Prüfschritte je Fund**")
    for column, item, row in zip(st.columns(2, gap="large"), picks, rows):
        with column:
            st.subheader(item["method"])
            if not row:
                st.info("Dokument in diesem Run nicht vorhanden.")
                continue
            st.dataframe([{"Attribut": NAMES.get(c.get("field"), c.get("field")),
                           "Wert": c.get("label") or c.get("raw_value"),
                           "Beleg im Text": (c.get("evidence") or {}).get("text"),
                           "Status":STATUS_DE.get(c.get("status"), c.get("status")),
                           "Regel": (c.get("validation") or {}).get("rule"),
                           "Begründung": reason_de((c.get("validation") or {}).get("reason"))}
                          for c in row.get("candidates", [])], hide_index=True, width="stretch")

with tradeoff:
    st.caption(f"Über alle {len(run_ids)} Dokumente der Auswahl (Suchfeld ignoriert). Laufzeit aus dem Feld `seconds` je Dokument, "
               "ohne Laden des Modells. Qualität mit dem Projekt-Scorer (Stufe A, Makro-F1 über die 9 Kernfelder wie E36/E37), "
               "nur auf Dokumenten mit Gold-Referenz.")
    left_rows, right_rows = left, right
    gold_docs = gold_cached(str(gold_folder), tuple(run_ids)) if gold_folder.is_dir() else {}
    table, quality = [], []
    for item, rows_of_run in zip(picks, (left_rows, right_rows)):
        setup = run_setup(run_manifest(item["path"]))
        t = timing(rows_of_run, run_ids)
        try:
            macro, per_field, scored = macro_f1(score, CORE_FIELDS, rows_of_run, gold_docs, run_ids) if score else (None, {}, 0)
        except (ValueError, KeyError, TypeError) as exc:  # text hash of run and gold differ, or incomplete rows
            macro, per_field, scored = None, {}, 0
            st.warning(f"{item['method']}: Qualität nicht berechenbar ({type(exc).__name__}: {exc}).")
        quality.append(per_field)
        table.append({"Verfahren": f"{item['method']} · {item['run_name']}", "Modell": setup["model"], "Hardware": setup["device"],
                      "Dokumente mit Zeit": t["documents"], "Gesamt": fmt_seconds(t["total"]),
                      "Ø pro Dokument": fmt_seconds(t["mean"]), "Median pro Dokument": fmt_seconds(t["median"]),
                      "Modell laden": fmt_seconds(setup["model_load_seconds"]),
                      "Makro-F1 (Stufe A)": "—" if macro is None else f"{macro:.3f}",
                      "Dokumente mit Gold": scored})
    st.dataframe(table, hide_index=True, width="stretch")

    ratio, timed = speed_ratio(left_rows, right_rows, run_ids)
    f1s = [row["Makro-F1 (Stufe A)"] for row in table]
    names = [item["method"] for item in picks]
    cols = st.columns(2)
    if ratio:
        faster, factor = (names[0], ratio) if ratio >= 1 else (names[1], 1 / ratio)
        cols[0].metric("Geschwindigkeit", f"{faster} {factor:.1f}× schneller", help=f"Mittlere Sekunden pro Dokument auf {timed} gemeinsamen Dokumenten")
    else:
        cols[0].metric("Geschwindigkeit", "—", help="Keine Laufzeiten in den Run-Dateien")
    if "—" not in f1s:
        diff = float(f1s[1]) - float(f1s[0])
        cols[1].metric("Qualität (Makro-F1)", f"{names[1]} {float(f1s[1]):.3f} · {names[0]} {float(f1s[0]):.3f}", f"{diff:+.3f} rechts gegen links")
    else:
        cols[1].metric("Qualität (Makro-F1)", "—", help="Keine Gold-Referenzen oder kein Scorer verfügbar")

    if any(quality):
        st.markdown("**F1 je Kernfeld**")
        st.dataframe([{"Attribut": NAMES.get(f, f), **{f"{n} · {item['run_name']}": ("—" if q.get(f) is None else f"{q[f]:.3f}")
                                                        for n, item, q in zip(names, picks, quality)}} for f in CORE_FIELDS],
                     hide_index=True, width="stretch")
    st.caption("Viewer-Berechnung auf der aktuellen Auswahl, nicht die eingefrorene Testmessung (E37: SLM 0.818 gegen GLiNER 0.730 auf Redwood-Test).")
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
