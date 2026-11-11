"""Run the SLM extraction (TF1) through the same processor as GLiNER; no database writes.

    uv run python scripts/extract_documents_slm.py <corpus.jsonl> --model gemma3:4b \
        --gold ../wipro-rag-datasets/datasets/redwood-contracts-ext/build/extraktion --split development \
        --output runs/slm-<modell>-<datum>/candidates.jsonl

Documents: --doc-id (repeatable) and/or all gold documents of --split in --gold.
The document_type labels come from --labels (one label per line) or, by default, from all
labels used in --gold; freeze the list before the test run.
Writes candidates.jsonl (extraction-candidates-v2), <output>.raw.jsonl (raw model answers
per window) and <output>.manifest.json.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import time

import httpx

from wipro.corpus import read_jsonl
from wipro.extraction import extract_document
from wipro.extraction_validation import RULE_VERSION
from wipro.slm_extraction import SYSTEM_PROMPT, OllamaSlmExtractor


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('corpus', type=Path)
    parser.add_argument('--model', required=True, help='Ollama model tag, e.g. gemma3:4b')
    parser.add_argument('--ollama-url', default='http://localhost:11434')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--doc-id', action='append', default=[])
    parser.add_argument('--gold', type=Path, help='gold folder for --split and the default label list')
    parser.add_argument('--split', help='take all gold documents of this split')
    parser.add_argument('--labels', type=Path, help='document_type labels, one per line')
    parser.add_argument('--seed', type=int, default=0)
    parser.add_argument('--num-ctx', type=int, default=4096)
    parser.add_argument('--num-predict', type=int, default=512)
    parser.add_argument('--no-think', action='store_true', help='disable a thinking mode (e.g. Gemma 4)')
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Output exists; choose a new path.')

    gold = {}
    if args.gold:
        for path in sorted(args.gold.glob('*.json')):
            doc = json.loads(path.read_text(encoding='utf-8'))
            gold[doc['doc_id']] = doc
    wanted = set(args.doc_id)
    if args.split:
        if not gold:
            parser.error('--split needs --gold')
        wanted |= {d for d, g in gold.items() if g.get('split') == args.split}
    if not wanted:
        parser.error('No documents selected (use --doc-id or --gold with --split).')
    if args.labels:
        vocab = [l.strip() for l in args.labels.read_text(encoding='utf-8').splitlines() if l.strip()]
    else:
        vocab = sorted({v['raw_value'] for g in gold.values() for v in g['fields']['document_type']['values']})
    if not vocab:
        parser.error('No document_type labels (use --labels or --gold).')

    documents = [d for d in read_jsonl(args.corpus) if d.doc_id in wanted]
    if {d.doc_id for d in documents} != wanted:
        parser.error(f'{len(wanted - {d.doc_id for d in documents})} requested IDs are missing from the corpus.')

    client = httpx.Client(base_url=args.ollama_url, timeout=600, trust_env=False)
    tags = {m['name']: m for m in client.get('/api/tags').json().get('models', [])}
    if args.model not in tags:
        parser.error(f'Model {args.model} not available in Ollama; run: ollama pull {args.model}')
    extractor = OllamaSlmExtractor(args.ollama_url, args.model, label_vocab=vocab, seed=args.seed,
                                   num_ctx=args.num_ctx, num_predict=args.num_predict,
                                   think=False if args.no_think else None, client=client)
    results, raw = [], []
    started_all = time.perf_counter()
    for i, document in enumerate(documents, 1):
        started = time.perf_counter()
        before = len(extractor.log)
        result = extract_document(document, extractor)
        result['seconds'] = time.perf_counter() - started
        results.append(result)
        raw.append({'doc_id': document.doc_id, 'windows': extractor.log[before:]})
        print(f'{i}/{len(documents)} {document.doc_id} {len(result["candidates"])} Kandidaten '
              f'{result["seconds"]:.1f}s', flush=True)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as stream:
        for result in results:
            stream.write(json.dumps(result, ensure_ascii=False, allow_nan=False) + '\n')
    raw_path = args.output.with_suffix('.raw.jsonl')
    raw_path.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in raw), encoding='utf-8')
    root = Path(__file__).resolve().parents[1] / 'src/wipro'
    manifest = {
        'method': 'slm', 'model': args.model, 'model_digest': tags[args.model].get('digest'),
        'ollama_version': client.get('/api/version').json().get('version'),
        'options': extractor.options, 'think': extractor.think, 'word_window': 384, 'word_overlap': 64,
        'system_prompt_sha256': sha256(SYSTEM_PROMPT.encode()).hexdigest(),
        'document_type_labels': extractor.label_vocab, 'validation_rules': RULE_VERSION,
        'processor_sha256': {n: sha256((root / n).read_bytes()).hexdigest()
                             for n in ('extraction.py', 'extraction_validation.py', 'slm_extraction.py')},
        'documents': len(results), 'split': args.split, 'stats': extractor.stats,
        'seconds_total': time.perf_counter() - started_all,
        'output_sha256': sha256(args.output.read_bytes()).hexdigest(),
        'input_documents': {r['doc_id']: r['text_sha256'] for r in results},
        'status': 'TF1 SLM extraction; same processor and field rules as GLiNER; no database writes',
    }
    args.output.with_suffix('.manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: manifest[k] for k in ('model', 'documents', 'stats', 'seconds_total')}, indent=2))


if __name__ == '__main__':
    main()
