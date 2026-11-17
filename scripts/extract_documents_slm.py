"""Run the SLM extraction (TF1) through the same processor as GLiNER; no database writes.

    uv run python scripts/extract_documents_slm.py <corpus.jsonl> --model gemma3:4b \
        --gold ../wipro-rag-datasets/datasets/redwood-contracts-ext/build/extraktion --split development \
        --output runs/slm-<modell>-<datum>/candidates.jsonl

Documents: --doc-id (repeatable) and/or all gold documents of --split in --gold.
The document_type labels come from --labels (one label per line) or, by default, from all
labels used in --gold; freeze the list before the test run.
Writes candidates.jsonl (extraction-candidates-v2), <output>.raw.jsonl (raw model answers
per window) and <output>.manifest.json.

Resume: if --output already exists, already-processed doc_ids are skipped automatically.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import time

import httpx

from wipro.corpus import read_jsonl
from wipro.extraction import extract_document
from wipro.extraction_schema import (DEFAULT_LABELS_PACK, LABELS_PACKS, SLM_V3_LABELS_PACK,
                                     labels_pack_sha256, load_labels_pack)
from wipro.extraction_validation import RULE_VERSION
from wipro.slm_extraction import SYSTEM_PROMPT, OllamaSlmExtractor


def resume_ids(output: Path, labels_pack: str) -> set[str]:
    """Do not mix profiles when resuming an extraction file."""
    if not output.exists():
        return set()
    fields = list(load_labels_pack(labels_pack))
    pack_hash = labels_pack_sha256(labels_pack)
    manifest_path = output.with_suffix('.manifest.json')
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        if manifest.get('labels_pack', labels_pack) != labels_pack or manifest.get('labels_pack_sha256', pack_hash) != pack_hash:
            raise ValueError('Existing output uses different labels; choose a new output path.')
    done = set()
    for line in output.read_text(encoding='utf-8').splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row['doc_id'] in done:
            raise ValueError(f"Duplicate doc_id in existing output: {row['doc_id']}")
        if row.get('labels_pack', labels_pack) != labels_pack or row.get('labels_pack_sha256', pack_hash) != pack_hash:
            raise ValueError('Existing output uses different labels; choose a new output path.')
        if row.get('requested_fields', fields) != fields:
            raise ValueError('Existing output uses different fields; choose a new output path.')
        if labels_pack == SLM_V3_LABELS_PACK and not all(key in row for key in ('labels_pack', 'labels_pack_sha256', 'requested_fields')):
            raise ValueError('Cannot resume a 13-field run from unversioned rows; choose a new output path.')
        done.add(row['doc_id'])
    return done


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
    parser.add_argument('--labels-pack', default=DEFAULT_LABELS_PACK, choices=LABELS_PACKS,
                        help=f'field profile (default: {DEFAULT_LABELS_PACK}, 9 fields; {SLM_V3_LABELS_PACK}: 13 fields)')
    parser.add_argument('--seed', type=int, default=0)
    parser.add_argument('--num-ctx', type=int, help='context tokens (default: 4096 for TF1, 8192 for the 13-field profile)')
    parser.add_argument('--num-predict', type=int, help='answer tokens (default: 512 for TF1, 1024 for the 13-field profile)')
    parser.add_argument('--no-think', action='store_true', help='disable a thinking mode (e.g. Gemma 4)')
    parser.add_argument('--timeout', type=float, default=3600, help='HTTP timeout in seconds for Ollama requests (default: 3600)')
    args = parser.parse_args()

    fields = list(load_labels_pack(args.labels_pack))
    pack_hash = labels_pack_sha256(args.labels_pack)
    extended = args.labels_pack == SLM_V3_LABELS_PACK
    num_ctx = args.num_ctx if args.num_ctx is not None else (8192 if extended else 4096)
    num_predict = args.num_predict if args.num_predict is not None else (1024 if extended else 512)
    if num_ctx <= 0 or num_predict <= 0:
        parser.error('Token budgets must be positive.')
    try:
        done_ids = resume_ids(args.output, args.labels_pack)
    except (ValueError, KeyError) as exc:
        parser.error(str(exc))
    if done_ids:
        print(f'Resuming: {len(done_ids)} already done, skipping them.', flush=True)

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

    documents = [d for d in read_jsonl(args.corpus) if d.doc_id in wanted and d.doc_id not in done_ids]
    all_wanted = wanted - done_ids
    if {d.doc_id for d in documents} != all_wanted:
        parser.error(f'{len(all_wanted - {d.doc_id for d in documents})} requested IDs are missing from the corpus.')
    if not documents:
        print('All requested documents are already present; output and manifest unchanged.')
        return

    total = len(wanted)
    offset = len(done_ids)

    client = httpx.Client(base_url=args.ollama_url, timeout=args.timeout, trust_env=False)
    tags = {m['name']: m for m in client.get('/api/tags').json().get('models', [])}
    if args.model not in tags:
        parser.error(f'Model {args.model} not available in Ollama; run: ollama pull {args.model}')
    extractor = OllamaSlmExtractor(args.ollama_url, args.model, label_vocab=vocab, seed=args.seed,
                                   num_ctx=num_ctx, num_predict=num_predict,
                                   think=False if args.no_think else None, client=client)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    raw_path = args.output.with_suffix('.raw.jsonl')

    started_all = time.perf_counter()
    results = []
    with args.output.open('a', encoding='utf-8') as out_f, raw_path.open('a', encoding='utf-8') as raw_f:
        for i, document in enumerate(documents, 1):
            started = time.perf_counter()
            before = len(extractor.log)
            result = extract_document(document, extractor, labels_pack=args.labels_pack)
            result['labels_pack_sha256'] = pack_hash
            result['seconds'] = time.perf_counter() - started
            results.append(result)
            # Write immediately so progress survives a crash
            out_f.write(json.dumps(result, ensure_ascii=False, allow_nan=False) + '\n')
            out_f.flush()
            raw_entry = {'doc_id': document.doc_id, 'windows': extractor.log[before:]}
            raw_f.write(json.dumps(raw_entry, ensure_ascii=False) + '\n')
            raw_f.flush()
            print(f'{offset + i}/{total} {document.doc_id} {len(result["candidates"])} Kandidaten '
                  f'{result["seconds"]:.1f}s', flush=True)

    root = Path(__file__).resolve().parents[1] / 'src/wipro'
    manifest = {
        'method': 'slm', 'model': args.model, 'model_digest': tags[args.model].get('digest'),
        'ollama_version': client.get('/api/version').json().get('version'),
        'options': extractor.options, 'think': extractor.think, 'word_window': 384, 'word_overlap': 64,
        'labels_pack': args.labels_pack, 'labels_pack_sha256': labels_pack_sha256(args.labels_pack),
        'requested_fields': fields,
        'system_prompt_sha256': sha256(SYSTEM_PROMPT.encode()).hexdigest(),
        'document_type_labels': extractor.label_vocab, 'validation_rules': RULE_VERSION,
        'processor_sha256': {n: sha256((root / n).read_bytes()).hexdigest()
                             for n in ('extraction.py', 'extraction_validation.py', 'slm_extraction.py')},
        'documents': total, 'split': args.split, 'stats': extractor.stats,
        'seconds_total': time.perf_counter() - started_all,
        'output_sha256': sha256(args.output.read_bytes()).hexdigest(),
        'input_documents': {r['doc_id']: r['text_sha256'] for r in results},
        'status': 'SLM extraction; source evidence checks and conservative field rules; no database writes',
    }
    args.output.with_suffix('.manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: manifest[k] for k in ('model', 'documents', 'stats', 'seconds_total')}, indent=2))


if __name__ == '__main__':
    main()
