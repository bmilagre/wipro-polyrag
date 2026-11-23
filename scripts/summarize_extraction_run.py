"""Evaluate a sharded E24 extraction run: throughput per device, Modal cost, completeness, content.

    uv run python scripts/summarize_extraction_run.py runs/full-e24-v2 --out runs/full-e24-v2/report

Reads every shard folder of runs/<run>/{attributes,relations}/ (local devices and Modal results
copied into the same run folder) and writes report.md + report.json:

- Laufzeit: per device class (laptop, server, modal-l4, ...) documents, windows, recorded hours,
  seconds per window and documents per hour, for attributes and relations separately. Recorded
  time is the extraction time inside the runner; Modal also bills container start and model
  loading, so check the Modal dashboard for the exact invoice.
- Kosten: GPU hours on Modal times the list price (default L4 $0.000222/s plus 2 cores and 16 GiB).
- Vollständigkeit: finished shards, missing shards, incomplete relation documents.
- Inhalt: candidates per field / relation type and status, documents with at least one value,
  per source type (slack, gmail, ... and redwood) when the corpus is given.

Quality against gold (Redwood documents inside the run) is scored separately with
scripts/score_extraction.py on the merged + post-processed file (see docs/extraktion-modal.md).
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import sys

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'src'))

from wipro.sharding import read_jsonl_tolerant  # noqa: E402

JOBS = {'attributes': 'candidates.jsonl', 'relations': 'relations.jsonl'}
# Modal list prices per second (modal.com/pricing, 18.11.2026)
GPU_PRICE = {'l4': 0.000222, 'a10': 0.000306, 'l40s': 0.000542, 'a100': 0.000583, 'h100': 0.001097, 't4': 0.000164}
CPU_CORE_PRICE, MEMORY_GIB_PRICE = 0.0000131, 0.00000222


def device_class(host: str) -> str:
    match = re.match(r'(modal-[a-z0-9]+)-', host or '')
    return match.group(1) if match else (host or 'unbekannt')


def windows_per_doc(folder: Path, job: str, rows: list[dict]) -> dict[str, int]:
    if job == 'relations':
        return {r['doc_id']: r.get('windows_expected', 0) for r in rows}
    raws = read_jsonl_tolerant(folder / 'candidates.raw.jsonl')
    return {r['doc_id']: len(r.get('windows') or []) for r in raws}


def source_types(corpus: Path | None) -> dict[str, str]:
    if not corpus:
        return {}
    out = {}
    with corpus.open(encoding='utf-8') as stream:
        for line in stream:
            row = json.loads(line)
            meta = row.get('source_metadata') or {}
            # Every document carries wipro_provenance; Redwood's source_type mimics EnterpriseRAG systems.
            redwood = (meta.get('wipro_provenance') or {}).get('dataset') == 'redwood-contracts-ext'
            out[row['doc_id']] = 'redwood' if redwood else meta.get('source_type') or 'unbekannt'
    return out


def summarize(run: Path, corpus: Path | None, gpu_cores: float, gpu_memory: float) -> dict:
    plan = json.loads((run / 'plan.json').read_text(encoding='utf-8'))
    count, sizes = plan['shards'], plan['shard_sizes']
    sources = source_types(corpus)
    report = {'run': str(run), 'shards': count, 'documents': sum(sizes.values()), 'jobs': {}}
    for job, name in JOBS.items():
        speed = defaultdict(lambda: {'documents': 0, 'windows': 0.0, 'seconds': 0.0, 'sessions': 0,
                                     'workers': set(), 'shards': set()})
        finished, missing, partial, incomplete_docs = [], [], [], 0
        values, statuses, docs_with_values, docs_done = Counter(), Counter(), 0, 0
        by_source = defaultdict(lambda: {'documents': 0, 'with_values': 0, 'candidates': 0})
        for index in range(1, count + 1):
            folder = run / job / f'shard-{index:02d}-of-{count:02d}'
            output = folder / name
            rows = read_jsonl_tolerant(output)
            expected = sizes[str(index)]
            manifest = output.with_suffix('.manifest.json')
            done = manifest.exists() and len(rows) == expected
            if done and job == 'relations':
                done = json.loads(manifest.read_text(encoding='utf-8')).get('complete') is True
            (finished if done else partial if rows else missing).append(index)
            if not rows:
                continue
            windows = windows_per_doc(folder, job, rows)
            mean_windows = sum(windows.values()) / max(len(windows), 1)
            for segment in read_jsonl_tolerant(output.with_suffix('.segments.jsonl')):
                cls = speed[device_class(segment.get('host'))]
                cls['documents'] += segment.get('documents', 0)
                cls['windows'] += segment.get('documents', 0) * mean_windows
                cls['seconds'] += segment.get('seconds', 0)
                cls['sessions'] += 1
                cls['workers'].add(segment.get('workers'))
                cls['shards'].add(index)
            for row in rows:
                docs_done += 1
                candidates = row.get('candidates') or []
                incomplete_docs += job == 'relations' and not row.get('complete')
                key = 'field' if job == 'attributes' else 'type'
                values.update(c.get(key) for c in candidates)
                statuses.update(c.get('status') for c in candidates)
                docs_with_values += bool(candidates)
                src = by_source[sources.get(row['doc_id'], 'unbekannt') if sources else 'alle']
                src['documents'] += 1
                src['with_values'] += bool(candidates)
                src['candidates'] += len(candidates)
        devices = {}
        for cls, s in sorted(speed.items()):
            hours = s['seconds'] / 3600
            entry = {'documents': s['documents'], 'windows': round(s['windows']), 'hours': round(hours, 2),
                     'seconds_per_window': round(s['seconds'] / s['windows'], 2) if s['windows'] else None,
                     'documents_per_hour': round(s['documents'] / hours) if hours else None,
                     'sessions': s['sessions'], 'shards': len(s['shards']),
                     'workers': sorted(w for w in s['workers'] if w is not None)}
            gpu = cls.removeprefix('modal-') if cls.startswith('modal-') else None
            if gpu in GPU_PRICE:
                per_second = GPU_PRICE[gpu] + gpu_cores * CPU_CORE_PRICE + gpu_memory * MEMORY_GIB_PRICE
                entry['modal_cost_usd'] = round(s['seconds'] * per_second, 2)
            devices[cls] = entry
        report['jobs'][job] = {
            'finished_shards': len(finished), 'partial_shards': partial, 'missing_shards': len(missing),
            'documents_done': docs_done, 'incomplete_documents': incomplete_docs,
            'documents_with_candidates': docs_with_values, 'candidates': sum(values.values()),
            'by_value': dict(values.most_common()), 'by_status': dict(statuses.most_common()),
            'by_source': {k: v for k, v in sorted(by_source.items(), key=lambda kv: -kv[1]['documents'])},
            'devices': devices}
    report['modal_cost_usd'] = round(sum(d.get('modal_cost_usd', 0) for j in report['jobs'].values()
                                         for d in j['devices'].values()), 2)
    return report


def markdown(report: dict) -> str:
    lines = [f"# Auswertung {report['run']}", '',
             f"{report['documents']} Dokumente in {report['shards']} Teilen. "
             f"Geschätzte Modal-Kosten (aufgezeichnete Rechenzeit × Listenpreis): **${report['modal_cost_usd']}**.", '']
    for job, data in report['jobs'].items():
        lines += [f'## {job}', '',
                  f"Fertige Teile {data['finished_shards']}/{report['shards']}, teilweise {len(data['partial_shards'])}"
                  f"{' ' + str(data['partial_shards'][:20]) if data['partial_shards'] else ''}, offen {data['missing_shards']}. "
                  f"Dokumente {data['documents_done']}/{report['documents']}, davon mit Kandidaten "
                  f"{data['documents_with_candidates']}" + (f", unvollständig {data['incomplete_documents']}" if job == 'relations' else '')
                  + '.', '',
                  '| Gerät | Teile | Dokumente | Fenster | Stunden | s/Fenster | Dok./h | Worker | Kosten |',
                  '|---|---|---|---|---|---|---|---|---|']
        for cls, d in data['devices'].items():
            cost = f"${d['modal_cost_usd']}" if 'modal_cost_usd' in d else '–'
            lines.append(f"| {cls} | {d['shards']} | {d['documents']} | {d['windows']} | {d['hours']} | "
                         f"{d['seconds_per_window']} | {d['documents_per_hour']} | {d['workers']} | {cost} |")
        lines += ['', '| ' + ('Feld' if job == 'attributes' else 'Typ') + ' | Kandidaten |', '|---|---|']
        lines += [f'| {k} | {v} |' for k, v in data['by_value'].items()]
        lines += ['', '| Status | Kandidaten |', '|---|---|'] + [f'| {k} | {v} |' for k, v in data['by_status'].items()]
        lines += ['', '| Quelle | Dokumente | mit Kandidaten | Kandidaten/Dok. |', '|---|---|---|---|']
        lines += [f"| {k} | {v['documents']} | {v['with_values']} | {v['candidates'] / max(v['documents'], 1):.2f} |"
                  for k, v in data['by_source'].items()]
        lines.append('')
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('run', type=Path)
    parser.add_argument('--corpus', type=Path, help='corpus.jsonl for the breakdown by source type')
    parser.add_argument('--out', type=Path, help='writes <out>.md and <out>.json (default: print markdown)')
    parser.add_argument('--modal-cores', type=float, default=2, help='CPU cores billed per Modal container')
    parser.add_argument('--modal-memory', type=float, default=16, help='GiB billed per Modal container')
    args = parser.parse_args()
    report = summarize(args.run, args.corpus, args.modal_cores, args.modal_memory)
    text = markdown(report)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.with_suffix('.md').write_text(text + '\n', encoding='utf-8')
        args.out.with_suffix('.json').write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n',
                                                 encoding='utf-8')
        print(f'Wrote {args.out.with_suffix(".md")} and {args.out.with_suffix(".json")}')
    else:
        print(text)


if __name__ == '__main__':
    main()
