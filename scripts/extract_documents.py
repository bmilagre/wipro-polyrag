"""Run the GLiNER extraction (TF1) through the shared processor; no database or graph writes.

    HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 uv run --extra extraction python scripts/extract_documents.py \
        <corpus.jsonl> --checkpoint <snapshot-dir> --model-id fastino/gliner2.5-multi-v1 \
        --gold ../wipro-rag-datasets/datasets/redwood-contracts-ext/build/extraktion --split development \
        --threshold 0.5 --output runs/gliner-<lauf>/candidates.jsonl

Use a pinned local checkpoint directory. Documents: --doc-id (repeatable) and/or all gold
documents of --split in --gold. Field descriptions come from --labels-pack (default tf1-v2 for
--strategy original; tf1-v1 reproduces schema 1.0.0 texts). Opt-in --strategy optimized-twopass
freezes experiment-6 two-pass GLiNER with tf1-v1 core descriptions (rejects tf1-v2). That method
is not the same input scheme as SLM with shared tf1-v2. document_type labels: --labels (one per
line) or, by default, from all labels used in --gold; use the same frozen list as the SLM run.
Writes candidates.jsonl, <output>.raw.jsonl and <output>.manifest.json.
"""
import argparse
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import time

from wipro.corpus import read_jsonl
from wipro.extraction import extract_document
from wipro.extraction_schema import TF1_LABELS_PACKS
from wipro.extraction_validation import RULE_VERSION
from wipro.gliner_extraction import GlinerLabelExtractor
from wipro.gliner_strategy import (
    DEFAULT_GLINER_STRATEGY,
    GLINER_STRATEGIES,
    OPTIMIZED_TWOPASS,
    extract_document_optimized_twopass,
    resolve_gliner_labels_pack,
    strategy_manifest_fields,
)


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
    parser.add_argument('--strategy', default=DEFAULT_GLINER_STRATEGY, choices=GLINER_STRATEGIES,
                        help=f'GLiNER method (default: {DEFAULT_GLINER_STRATEGY}; '
                             f'{OPTIMIZED_TWOPASS} is opt-in experiment-6 two-pass)')
    parser.add_argument('--labels-pack', default=None, choices=TF1_LABELS_PACKS,
                        help='field descriptions; default tf1-v2 for original, frozen tf1-v1 for '
                             f'{OPTIMIZED_TWOPASS} (incompatible with tf1-v2)')
    parser.add_argument('--threshold', type=float, default=0.5, help='entity threshold; choose on development, then freeze')
    parser.add_argument('--threads', type=int, help='torch CPU threads (default: torch default)')
    args = parser.parse_args()
    try:
        labels_pack = resolve_gliner_labels_pack(args.strategy, args.labels_pack)
    except ValueError as e:
        parser.error(str(e))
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
            if args.strategy == OPTIMIZED_TWOPASS:
                t1 = time.perf_counter()
                # Timing split is approximate: both passes run inside one call; use wall clock
                # around the whole document and record strategy-level totals in raw.
                result, raw_row = extract_document_optimized_twopass(
                    document, extractor, threshold=args.threshold, labels_pack=labels_pack)
                doc_seconds = time.perf_counter() - t1
                raw_row['seconds'] = doc_seconds
                raw_row['classification'] = extractor.log[before:]
                raw.append(raw_row)
            else:
                result = extract_document(document, extractor, threshold=args.threshold,
                                          labels_pack=labels_pack)
                raw.append({'doc_id': document.doc_id, 'strategy': 'original',
                            'classification': extractor.log[before:]})
        result['seconds'] = time.perf_counter() - started
        results.append(result)
        n_cand = len(result['candidates'])
        extra = ''
        if args.strategy == OPTIMIZED_TWOPASS:
            tw = result.get('twopass') or {}
            extra = (f" pass1_dt={tw.get('pass1_n_document_type')} "
                     f"pass2_eight={tw.get('pass2_n_eight_candidates')} "
                     f"dist={tw.get('pass2_n_distractor_hits')}")
        print(f'{i}/{len(documents)} {document.doc_id} {n_cand} Kandidaten '
              f'{result["seconds"]:.1f}s{extra}', flush=True)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation only after all requested documents complete successfully.
    # Scoring consumes candidates; strip distractor provenance from the scored file.
    with args.output.open('x', encoding='utf-8') as stream:
        for result in results:
            row = {k: v for k, v in result.items()
                   if k not in ('distractor_hits', 'twopass', 'strategy')}
            stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + '\n')
    args.output.with_suffix('.raw.jsonl').write_text(
        ''.join(json.dumps(r, ensure_ascii=False, default=str) + '\n' for r in raw), encoding='utf-8')
    # Full processed rows (incl. distractor_hits / twopass) for optimized provenance.
    if args.strategy == OPTIMIZED_TWOPASS:
        full_path = args.output.with_name(args.output.stem + '.full.jsonl')
        with full_path.open('x', encoding='utf-8') as stream:
            for result in results:
                stream.write(json.dumps(result, ensure_ascii=False, allow_nan=False, default=str) + '\n')
    root = Path(__file__).resolve().parents[1] / 'src/wipro'
    strategy_fields = strategy_manifest_fields(args.strategy, labels_pack)
    manifest = {
        'method': 'gliner', 'model_id': args.model_id, 'checkpoint_directory': str(checkpoint),
        'checkpoint_revision': checkpoint.name,
        'checkpoint_config_sha256': sha256((checkpoint / 'config.json').read_bytes()).hexdigest(),
        'runtime': {p: version(p) for p in ('gliner2', 'torch', 'transformers')},
        'torch_threads': torch.get_num_threads(),
        'threshold': args.threshold,
        **strategy_fields,
        'document_type_labels': extractor.label_vocab,
        'document_type_method': (
            'pass1 classify_text_long single label; pass2 none'
            if args.strategy == OPTIMIZED_TWOPASS
            else 'classify_text_long, single label'),
        'device': str(next(model.parameters()).device), 'model_load_seconds': load_seconds,
        'validation_rules': RULE_VERSION,
        'processor_sha256': {n: sha256((root / n).read_bytes()).hexdigest()
                             for n in ('extraction.py', 'extraction_validation.py',
                                       'gliner_extraction.py', 'gliner_strategy.py')},
        'documents': len(results), 'split': args.split, 'stats': extractor.stats,
        'seconds_total': time.perf_counter() - started_all,
        'output_sha256': sha256(args.output.read_bytes()).hexdigest(),
        'input_documents': {r['doc_id']: r['text_sha256'] for r in results},
        'status': strategy_fields.get('note') or (
            'TF1 GLiNER extraction; same processor and field rules as the SLM; no database writes'),
    }
    if args.strategy == OPTIMIZED_TWOPASS:
        manifest['pass_timings_note'] = (
            'Per-document wall times in candidates/raw; pass1+pass2 both run per doc '
            '(full baseline9 cost + eight+distractors).')
        manifest['raw_output'] = str(args.output.with_suffix('.raw.jsonl'))
        manifest['full_output'] = str(args.output.with_name(args.output.stem + '.full.jsonl'))
    args.output.with_suffix('.manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    summary = {k: manifest[k] for k in ('model_id', 'strategy', 'labels_pack', 'threshold',
                                        'documents', 'stats', 'seconds_total') if k in manifest}
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
