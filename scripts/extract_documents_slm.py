"""Run the SLM extraction (TF1) through the same processor as GLiNER; no database writes.

    uv run python scripts/extract_documents_slm.py <corpus.jsonl> --model gemma3:4b \
        --gold ../wipro-rag-datasets/datasets/redwood-contracts-ext/build/extraktion --split development \
        --output runs/slm-<modell>-<datum>/candidates.jsonl

Documents: --doc-id (repeatable) and/or all gold documents of --split in --gold, or
--all-documents for the whole corpus.
The document_type labels come from --labels (one label per line) or, by default, from all
labels used in --gold; freeze the list before the test run.
Writes candidates.jsonl (extraction-candidates-v2), <output>.raw.jsonl (raw model answers
per window) and <output>.manifest.json.

Interrupt any time (Ctrl+C, crash, power loss) and run the same command again: finished
documents are kept, a half-written last line is dropped. <output>.run.json pins the
configuration (model digest, options, corpus, shard, code), so a resume on another device
with a different setup is refused; <output>.lock.json stops two devices on one shard
(--takeover after moving a shard folder deliberately); <output>.segments.jsonl records every
session. The manifest is written once all documents of the selection are present.

Several machines: --shard i/N keeps only the doc_ids of shard i (SHA-256 of the doc_id), so
every machine runs the same command with its own i and its own --output; join the finished
shards with scripts/merge_shards.py. --workers K sends K documents to Ollama at once; start
Ollama with OLLAMA_NUM_PARALLEL >= K, otherwise the requests only queue.
"""
from collections import Counter
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
import time

import httpx

from wipro.corpus import read_jsonl
from wipro.extraction import extract_document
from wipro.extraction_schema import (DEFAULT_LABELS_PACK, LABELS_PACKS, SLM_V3_LABELS_PACK,
                                     labels_pack_sha256, load_labels_pack)
from wipro.extraction_validation import RULE_VERSION
from wipro.llm_backend import make_client
from wipro.sharding import (DeviceLock, append_segment, check_run_config, file_sha256, host_name,
                            in_shard, now_iso, parse_shard, prepare_resume, read_jsonl_tolerant,
                            run_parallel, session_status, shard_label, summarize_segments)
from wipro.slm_extraction import SYSTEM_PROMPT, OllamaSlmExtractor


def resume_ids(output: Path, labels_pack: str, shard: tuple[int, int] | None = None) -> set[str]:
    """Do not mix profiles or shards when resuming an extraction file."""
    if not output.exists():
        return set()
    fields = list(load_labels_pack(labels_pack))
    pack_hash = labels_pack_sha256(labels_pack)
    manifest_path = output.with_suffix('.manifest.json')
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        if manifest.get('labels_pack', labels_pack) != labels_pack or manifest.get('labels_pack_sha256', pack_hash) != pack_hash:
            raise ValueError('Existing output uses different labels; choose a new output path.')
        if manifest.get('shard') != shard_label(shard):
            raise ValueError(f"Existing output belongs to shard {manifest.get('shard')}; choose a new output path.")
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
        if not in_shard(row['doc_id'], shard):
            raise ValueError(f"{row['doc_id']} in existing output is not in shard {shard_label(shard)}; "
                             'choose a new output path.')
        done.add(row['doc_id'])
    return done


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('corpus', type=Path)
    parser.add_argument('--model', required=True, help='Ollama model tag, e.g. gemma3:4b')
    parser.add_argument('--ollama-url', default='http://localhost:11434')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--doc-id', action='append', default=[])
    parser.add_argument('--all-documents', action='store_true', help='take every document of the corpus')
    parser.add_argument('--shard', help='process only shard i of N, e.g. 1/4 (same command on every machine)')
    parser.add_argument('--workers', type=int, default=1,
                        help='documents sent to Ollama at once (default: 1; needs OLLAMA_NUM_PARALLEL >= workers)')
    parser.add_argument('--takeover', action='store_true',
                        help='continue a shard folder that another device locked (moved deliberately)')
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
    if args.workers < 1:
        parser.error('--workers must be at least 1.')
    try:
        shard = parse_shard(args.shard)
    except ValueError as exc:
        parser.error(str(exc))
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
    if args.all_documents:
        wanted |= {d.doc_id for d in read_jsonl(args.corpus)}
    if not wanted:
        parser.error('No documents selected (use --doc-id, --gold with --split, or --all-documents).')
    wanted = {d for d in wanted if in_shard(d, shard)}
    if not wanted:
        parser.error(f'Shard {args.shard} contains none of the selected documents.')
    if args.labels:
        vocab = [l.strip() for l in args.labels.read_text(encoding='utf-8').splitlines() if l.strip()]
    else:
        vocab = sorted({v['raw_value'] for g in gold.values() for v in g['fields']['document_type']['values']})
    if not vocab:
        parser.error('No document_type labels (use --labels or --gold).')

    raw_path = args.output.with_suffix('.raw.jsonl')
    manifest_path = args.output.with_suffix('.manifest.json')
    existed = args.output.exists() or raw_path.exists()
    try:
        if existed:
            # Drops a truncated last line and rows without raw answers (crash between writes).
            _, dropped = prepare_resume(args.output, raw_path, wanted)
            if dropped:
                print(f'Resume: {dropped} incomplete row(s) dropped and redone.', flush=True)
        done_ids = resume_ids(args.output, args.labels_pack, shard)
    except (ValueError, KeyError) as exc:
        parser.error(str(exc))
    if done_ids:
        print(f'Resuming: {len(done_ids)} already done, skipping them.', flush=True)

    documents = [d for d in read_jsonl(args.corpus) if d.doc_id in wanted and d.doc_id not in done_ids]
    all_wanted = wanted - done_ids
    if {d.doc_id for d in documents} != all_wanted:
        parser.error(f'{len(all_wanted - {d.doc_id for d in documents})} requested IDs are missing from the corpus.')
    if not documents and manifest_path.exists():
        print('All requested documents are already present; output and manifest unchanged.')
        return

    total = len(wanted)
    offset = len(done_ids)
    if shard:
        print(f'Shard {shard_label(shard)}: {total} documents, {total - offset} to do, '
              f'{args.workers} parallel.', flush=True)

    client = make_client(args.ollama_url, timeout=args.timeout)   # Ollama, or vLLM via WIPRO_LLM_BACKEND
    tags = {m['name']: m for m in client.get('/api/tags').json().get('models', [])}
    if args.model not in tags:
        parser.error(f'Model {args.model} not available in Ollama; run: ollama pull {args.model}')
    ollama_version = client.get('/api/version').json().get('version')

    def new_extractor():
        # One extractor per document: log and stats stay per document under parallel calls;
        # the httpx client (connection pool) is shared and thread-safe.
        return OllamaSlmExtractor(args.ollama_url, args.model, label_vocab=vocab, seed=args.seed,
                                  num_ctx=num_ctx, num_predict=num_predict,
                                  think=False if args.no_think else None, client=client)

    extractor = new_extractor()   # reference for the manifest (options, think, labels)

    def process(document):
        started = time.perf_counter()
        local = new_extractor()
        result = extract_document(document, local, labels_pack=args.labels_pack)
        result['labels_pack_sha256'] = pack_hash
        result['seconds'] = time.perf_counter() - started
        return result, local.log, local.stats

    root = Path(__file__).resolve().parents[1] / 'src/wipro'
    # Everything every session on every device must share (checked on resume and on merge).
    config = {
        'method': 'slm', 'model': args.model, 'model_digest': tags[args.model].get('digest'),
        'options': extractor.options, 'think': extractor.think, 'word_window': 384, 'word_overlap': 64,
        'labels_pack': args.labels_pack, 'labels_pack_sha256': pack_hash,
        'requested_fields': fields,
        'system_prompt_sha256': sha256(SYSTEM_PROMPT.encode()).hexdigest(),
        'document_type_labels': extractor.label_vocab, 'validation_rules': RULE_VERSION,
        'processor_sha256': {n: sha256((root / n).read_bytes()).hexdigest()
                             for n in ('extraction.py', 'extraction_validation.py', 'slm_extraction.py')},
        'split': args.split, 'all_documents': args.all_documents,
        'corpus_sha256': file_sha256(args.corpus), 'shard': shard_label(shard),
        'selection_sha256': sha256('\n'.join(sorted(wanted)).encode()).hexdigest(),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    try:
        check_run_config(args.output.with_suffix('.run.json'), config, exists=existed)
    except ValueError as exc:
        parser.error(str(exc))

    segments_path = args.output.with_suffix('.segments.jsonl')
    try:
        with DeviceLock(args.output.with_suffix('.lock.json'), takeover=args.takeover):
            session = {'host': host_name(), 'started_at': now_iso(), 'workers': args.workers,
                       'ollama_version': ollama_version}
            started = time.perf_counter()
            stats = Counter({key: 0 for key in extractor.stats})
            written, error = 0, None
            try:
                with args.output.open('a', encoding='utf-8') as out_f, raw_path.open('a', encoding='utf-8') as raw_f:
                    for i, (document, (result, log, doc_stats)) in enumerate(
                            run_parallel(documents, process, args.workers), 1):
                        stats.update(doc_stats)
                        # Written by this thread only, immediately, so progress survives a crash
                        out_f.write(json.dumps(result, ensure_ascii=False, allow_nan=False) + '\n')
                        out_f.flush()
                        raw_f.write(json.dumps({'doc_id': document.doc_id, 'windows': log}, ensure_ascii=False) + '\n')
                        raw_f.flush()
                        written += 1
                        print(f'{offset + i}/{total} {document.doc_id} {len(result["candidates"])} Kandidaten '
                              f'{result["seconds"]:.1f}s', flush=True)
            except BaseException as exc:
                error = exc
                raise
            finally:
                append_segment(segments_path, {**session, 'ended_at': now_iso(),
                                               'seconds': round(time.perf_counter() - started, 3),
                                               'documents': written, 'stats': dict(stats),
                                               'status': session_status(error)})
    except KeyboardInterrupt:
        print(f'\nInterrupted after {offset + written}/{total} documents. Run the same command again to '
              'continue (on this or another device).', file=sys.stderr, flush=True)
        sys.exit(130)
    except ValueError as exc:          # device lock
        parser.error(str(exc))

    rows = read_jsonl_tolerant(args.output)
    summary = summarize_segments(segments_path)
    manifest = {
        **config,
        'ollama_version': ollama_version, 'workers': args.workers,
        'documents': total, 'stats': summary['stats'], 'seconds_total': summary['seconds_total'],
        'hosts': summary['hosts'], 'segments': summary['segments'],
        'output_sha256': sha256(args.output.read_bytes()).hexdigest(),
        'input_documents': {r['doc_id']: r['text_sha256'] for r in rows},
        'status': 'SLM extraction; source evidence checks and conservative field rules; no database writes',
    }
    if len(rows) != total:
        parser.error(f'Output has {len(rows)} of {total} documents; run again to complete it.')
    manifest_path.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: manifest[k] for k in ('model', 'documents', 'stats', 'seconds_total')}, indent=2))

if __name__ == '__main__':
    main()
