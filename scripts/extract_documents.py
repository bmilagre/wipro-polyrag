"""Run the GLiNER extraction (TF1) through the shared processor; no database or graph writes.

    HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 uv run --extra extraction python scripts/extract_documents.py \
        <corpus.jsonl> --checkpoint <snapshot-dir> --model-id fastino/gliner2.5-multi-v1 \
        --gold ../wipro-rag-datasets/datasets/redwood-contracts-ext/build/extraktion --split development \
        --threshold 0.5 --output runs/gliner-<lauf>/candidates.jsonl

Use a pinned local checkpoint directory. Documents: --doc-id (repeatable) and/or all gold
documents of --split in --gold. Field descriptions come from --labels-pack (default tf1-v2;
tf1-v1 reproduces the schema 1.0.0 texts). document_type gets one label per document from
--labels (one per line) or, by default, from all labels used in --gold; use the same frozen
list as the SLM run. Writes candidates.jsonl, <output>.raw.jsonl (classification per document)
and <output>.manifest.json.
"""
import argparse
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import time

from wipro.corpus import read_jsonl
from wipro.extraction import extract_document
from wipro.extraction_schema import DEFAULT_LABELS_PACK, LABELS_PACKS, labels_pack_sha256
from wipro.extraction_validation import RULE_VERSION
from wipro.gliner_extraction import GlinerLabelExtractor


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('corpus', type=Path)
    parser.add_argument('--checkpoint', type=Path, required=True, help='Local immutable snapshot directory')
    parser.add_argument('--model-id', help='Hugging Face repository of the checkpoint (provenance only)')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--doc-id', action='append', default=[])
    parser.add_argument('--gold', type=Path, help='gold folder for --split and the default label list')
    parser.add_argument('--split', help='take all gold documents of this split')
    parser.add_argument('--labels', type=Path, help='document_type labels, one per line')
    parser.add_argument('--labels-pack', default=DEFAULT_LABELS_PACK, choices=LABELS_PACKS,
                        help=f'field descriptions for GLiNER and SLM (default: {DEFAULT_LABELS_PACK})')
    parser.add_argument('--threshold', type=float, default=0.5, help='entity threshold; choose on development, then freeze')
    parser.add_argument('--threads', type=int, help='torch CPU threads (default: torch default)')
    args = parser.parse_args()
    checkpoint = args.checkpoint.resolve()
    if not (checkpoint / 'config.json').is_file():
        parser.error('Checkpoint must be an existing local directory.')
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

    # Import lazily: base retrieval keeps its existing dependency set.
    from gliner2 import AutoExtractor
    import torch
    if args.threads:
        torch.set_num_threads(args.threads)
    started = time.perf_counter()
    model = AutoExtractor.from_pretrained(str(checkpoint), local_files_only=True)
    model.eval()
    load_seconds = time.perf_counter() - started
    extractor = GlinerLabelExtractor(model, label_vocab=vocab)
    results, raw = [], []
    started_all = time.perf_counter()
    for i, document in enumerate(documents, 1):
        started = time.perf_counter()
        before = len(extractor.log)
        with torch.inference_mode():
            result = extract_document(document, extractor, threshold=args.threshold,
                                      labels_pack=args.labels_pack)
        result['seconds'] = time.perf_counter() - started
        results.append(result)
        raw.append({'doc_id': document.doc_id, 'classification': extractor.log[before:]})
        print(f'{i}/{len(documents)} {document.doc_id} {len(result["candidates"])} Kandidaten '
              f'{result["seconds"]:.1f}s', flush=True)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation only after all requested documents complete successfully.
    with args.output.open('x', encoding='utf-8') as stream:
        for result in results:
            stream.write(json.dumps(result, ensure_ascii=False, allow_nan=False) + '\n')
    args.output.with_suffix('.raw.jsonl').write_text(
        ''.join(json.dumps(r, ensure_ascii=False, default=str) + '\n' for r in raw), encoding='utf-8')
    root = Path(__file__).resolve().parents[1] / 'src/wipro'
    manifest = {
        'method': 'gliner', 'model_id': args.model_id, 'checkpoint_directory': str(checkpoint),
        'checkpoint_revision': checkpoint.name,
        'checkpoint_config_sha256': sha256((checkpoint / 'config.json').read_bytes()).hexdigest(),
        'runtime': {p: version(p) for p in ('gliner2', 'torch', 'transformers')},
        'torch_threads': torch.get_num_threads(),
        'threshold': args.threshold, 'word_window': 384, 'word_overlap': 64, 'batch_size': 1,
        'labels_pack': args.labels_pack, 'labels_pack_sha256': labels_pack_sha256(args.labels_pack),
        'document_type_labels': extractor.label_vocab, 'document_type_method': 'classify_text_long, single label',
        'device': str(next(model.parameters()).device), 'model_load_seconds': load_seconds,
        'validation_rules': RULE_VERSION,
        'processor_sha256': {n: sha256((root / n).read_bytes()).hexdigest()
                             for n in ('extraction.py', 'extraction_validation.py', 'gliner_extraction.py')},
        'documents': len(results), 'split': args.split, 'stats': extractor.stats,
        'seconds_total': time.perf_counter() - started_all,
        'output_sha256': sha256(args.output.read_bytes()).hexdigest(),
        'input_documents': {r['doc_id']: r['text_sha256'] for r in results},
        'status': 'TF1 GLiNER extraction; same processor and field rules as the SLM; no database writes',
    }
    args.output.with_suffix('.manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: manifest[k] for k in ('model_id', 'threshold', 'documents', 'stats', 'seconds_total')}, indent=2))


if __name__ == '__main__':
    main()
