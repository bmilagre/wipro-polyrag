"""Apply versioned, method-neutral post-processing to an extraction-candidates-v2 file.

    uv run python scripts/postprocess_candidates.py runs/<lauf>/candidates.jsonl <corpus.jsonl> \
        --rule role-context-v1 --rule supersedes-trigger-v1 \
        --thresholds runs/<dev-lauf>/field-thresholds.json \
        --output runs/<lauf>-pp/candidates.jsonl

`--rule field-context-v2` confirms document-level attributes for the typed filter columns (E41);
it reads `source_metadata.source_type` from the corpus.

Works for GLiNER and SLM candidates alike (same rules for both in a comparison). Thresholds are
chosen on development with scripts/sweep_field_thresholds.py and then frozen. Writes the new
candidates and <output>.manifest.json; the input file is not changed.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from wipro.candidate_postprocess import RULES, apply
from wipro.corpus import read_jsonl


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('candidates', type=Path)
    parser.add_argument('corpus', type=Path)
    parser.add_argument('--rule', action='append', default=[], choices=RULES)
    parser.add_argument('--thresholds', type=Path, help='JSON {"thresholds": {field: value}} from the sweep')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Output exists; choose a new path.')
    thresholds = None
    if args.thresholds:
        data = json.loads(args.thresholds.read_text(encoding='utf-8'))
        thresholds = {k: float(v) for k, v in data.get('thresholds', data).items()}
    documents = {d.doc_id: d for d in read_jsonl(args.corpus)}
    rows = [json.loads(l) for l in args.candidates.read_text(encoding='utf-8').splitlines() if l.strip()]
    out = [apply(r, documents[r['doc_id']].text, rules=tuple(args.rule), thresholds=thresholds,
                 source_type=documents[r['doc_id']].source_metadata.get('source_type')) for r in rows]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as stream:
        for r in out:
            stream.write(json.dumps(r, ensure_ascii=False, allow_nan=False) + '\n')
    totals = {}
    for r in out:
        for rule, stats in r['postprocess']['stats'].items():
            flat = stats.get('dropped', {}) if rule == 'field_thresholds' else stats
            for k, v in flat.items():
                for sub, n in (v.items() if isinstance(v, dict) else [(None, v)]):
                    key = f'{rule}.{k}' + (f'.{sub}' if sub else '')
                    totals[key] = totals.get(key, 0) + n
    manifest = {
        'input': str(args.candidates), 'input_sha256': sha256(args.candidates.read_bytes()).hexdigest(),
        'rules': args.rule, 'thresholds': thresholds or {},
        'thresholds_file': str(args.thresholds) if args.thresholds else None,
        'module_sha256': sha256((Path(__file__).resolve().parents[1] / 'src/wipro/candidate_postprocess.py').read_bytes()).hexdigest(),
        'documents': len(out), 'totals': totals,
        'output_sha256': sha256(args.output.read_bytes()).hexdigest(),
    }
    args.output.with_suffix('.manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: manifest[k] for k in ('rules', 'thresholds', 'documents', 'totals')}, indent=2))


if __name__ == '__main__':
    main()
