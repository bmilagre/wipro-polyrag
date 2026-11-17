"""Audit a finished SLM extraction run (TF1): full manifest and context-length check.

    uv run python scripts/audit_slm_run.py manifest runs/<lauf>/candidates.jsonl <corpus.jsonl>
    uv run python scripts/audit_slm_run.py prompt-tokens runs/<lauf>/candidates.jsonl <corpus.jsonl> --top 25

manifest: a resumed run (several segments) leaves a manifest that covers only the last segment.
This rebuilds documents, windows, invalid JSON, values, unlocated values, seconds and hashes from
candidates.jsonl and candidates.raw.jsonl over the whole file and writes
<output>.manifest.full.json next to the original manifest (which stays unchanged).

prompt-tokens: sends the longest windows of the run once more to Ollama with a large context
(num_ctx 8192, num_predict 1) and reads prompt_eval_count. A short unique prefix defeats prompt
caching, so the counts are slightly conservative. Together with the logged eval_count per window
this shows whether prompt plus answer fitted into the num_ctx of the run.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path

import httpx

from wipro.corpus import read_jsonl
from wipro.extraction_schema import labels_pack_sha256, load_labels_pack
from wipro.slm_extraction import SYSTEM_PROMPT, locate, response_schema, user_prompt, word_windows

WINDOW, OVERLAP = 384, 64


def read_rows(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text(encoding='utf-8').splitlines() if l.strip()]


def field_labels(manifest: dict | None = None) -> dict[str, str]:
    manifest = manifest or {}
    pack = manifest.get('labels_pack', 'tf1-v1')
    if manifest.get('labels_pack_sha256', labels_pack_sha256(pack)) != labels_pack_sha256(pack):
        raise ValueError('Label-pack hash differs from the run; audit with its frozen code version.')
    return load_labels_pack(pack)


def window_stats(text: str, answers: list[dict], fields) -> dict:
    """Recount the extractor statistics for one document from its raw answers."""
    spans = word_windows(text, WINDOW, OVERLAP)
    s = {'windows': len(answers), 'invalid_json': 0, 'values': 0, 'unlocated': 0,
         'window_mismatch': len(spans) != len(answers)}
    for (w_start, w_end), answer in zip(spans, answers):
        try:
            parsed = json.loads(answer.get('content') or '')
        except json.JSONDecodeError:
            parsed = None
        if not isinstance(parsed, dict):
            s['invalid_json'] += 1
            continue
        for field in fields:
            for item in parsed.get(field) or []:
                if not isinstance(item, dict) or not isinstance(item.get('text'), str):
                    continue
                s['values'] += 1
                if locate(text[w_start:w_end], item['text']) is None:
                    s['unlocated'] += 1
    return s


def cmd_manifest(args):
    rows = read_rows(args.candidates)
    raw = {r['doc_id']: r['windows'] for r in read_rows(args.candidates.with_suffix('.raw.jsonl'))}
    ids = [r['doc_id'] for r in rows]
    if len(set(ids)) != len(ids):
        raise SystemExit('Duplicate doc_id in candidates.jsonl')
    texts = {d.doc_id: d.text for d in read_jsonl(args.corpus) if d.doc_id in set(ids)}
    old_path = args.candidates.with_suffix('.manifest.json')
    manifest = json.loads(old_path.read_text(encoding='utf-8')) if old_path.exists() else {}
    fields = list(field_labels(manifest))
    totals = {'windows': 0, 'invalid_json': 0, 'values': 0, 'unlocated': 0}
    mismatches, missing_raw = [], []
    for row in rows:
        if row['doc_id'] not in raw:
            missing_raw.append(row['doc_id'])
            continue
        if sha256(texts[row['doc_id']].encode()).hexdigest() != row['text_sha256']:
            raise SystemExit(f"{row['doc_id']}: corpus text differs from the run")
        s = window_stats(texts[row['doc_id']], raw[row['doc_id']], fields)
        if s.pop('window_mismatch'):
            mismatches.append(row['doc_id'])
        for k in totals:
            totals[k] += s[k]
    seconds = [r.get('seconds') or 0.0 for r in rows]
    manifest.update({
        'documents': len(rows), 'stats': totals,
        'seconds_total': sum(seconds), 'seconds_per_document_max': max(seconds, default=0.0),
        'output_sha256': sha256(args.candidates.read_bytes()).hexdigest(),
        'raw_sha256': sha256(args.candidates.with_suffix('.raw.jsonl').read_bytes()).hexdigest(),
        'input_documents': {r['doc_id']: r['text_sha256'] for r in rows},
        'audit': {'source': 'rebuilt over the whole output by scripts/audit_slm_run.py',
                  'original_manifest_sha256': sha256(old_path.read_bytes()).hexdigest() if old_path.exists() else None,
                  'window_mismatch_documents': mismatches, 'documents_without_raw': missing_raw,
                  'note': 'seconds_total is the sum of per-document seconds over all segments'},
    })
    out = args.candidates.with_suffix('.manifest.full.json')
    out.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: manifest[k] for k in ('documents', 'stats', 'seconds_total')} | {'audit': manifest['audit']}
                     | {'written': str(out)}, indent=2))


def cmd_prompt_tokens(args):
    manifest = json.loads(args.candidates.with_suffix('.manifest.json').read_text(encoding='utf-8'))
    run_ctx = manifest['options']['num_ctx']
    vocab = manifest['document_type_labels']
    labels = field_labels(manifest)
    raw = {r['doc_id']: r['windows'] for r in read_rows(args.candidates.with_suffix('.raw.jsonl'))}
    texts = {d.doc_id: d.text for d in read_jsonl(args.corpus) if d.doc_id in raw}
    windows = []
    for doc_id, answers in raw.items():
        for i, (s, e) in enumerate(word_windows(texts[doc_id], WINDOW, OVERLAP)):
            prompt = user_prompt(texts[doc_id][s:e], labels, vocab)
            eval_count = answers[i].get('eval_count') if i < len(answers) else None
            windows.append((len(SYSTEM_PROMPT) + len(prompt), doc_id, i, prompt, eval_count))
    windows.sort(reverse=True)
    max_eval = max((w[4] or 0) for w in windows)
    client = httpx.Client(base_url=args.ollama_url, timeout=args.timeout, trust_env=False)
    results = []
    for n, (chars, doc_id, i, prompt, eval_count) in enumerate(windows[:args.top], 1):
        body = {'model': manifest['model'], 'stream': False, 'think': manifest.get('think'),
                'options': {'temperature': 0, 'seed': 0, 'num_ctx': 8192, 'num_predict': 1},
                'format': response_schema(list(labels), vocab),
                'messages': [{'role': 'system', 'content': f'[audit {n}]\n' + SYSTEM_PROMPT},
                             {'role': 'user', 'content': prompt}]}
        if body['think'] is None:
            del body['think']
        data = client.post('/api/chat', json=body).json()
        tokens = data.get('prompt_eval_count')
        total = (tokens or 0) + (eval_count or 0)
        results.append({'doc_id': doc_id, 'window': i, 'chars': chars, 'prompt_tokens': tokens,
                        'eval_count': eval_count, 'total': total, 'fits': total <= run_ctx})
        print(f"{n}/{args.top} {doc_id} w{i} {chars} Zeichen: {tokens} Prompt + {eval_count} Antwort "
              f"= {total} {'ok' if total <= run_ctx else 'ZU LANG'} (num_ctx {run_ctx})", flush=True)
    ratio = max(r['prompt_tokens'] / r['chars'] for r in results if r['prompt_tokens'])
    report = {'run_num_ctx': run_ctx, 'windows_total': len(windows), 'measured': len(results),
              'max_prompt_tokens': max(r['prompt_tokens'] or 0 for r in results),
              'max_eval_count_run': max_eval,
              'over_limit_measured': sum(not r['fits'] for r in results),
              'tokens_per_char_max': ratio,
              'estimated_max_total_all_windows': round(windows[0][0] * ratio) + max_eval,
              'results': results}
    out = args.candidates.with_name('context-audit.json')
    out.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k != 'results'} | {'written': str(out)}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('manifest', 'prompt-tokens'):
        p = sub.add_parser(name)
        p.add_argument('candidates', type=Path)
        p.add_argument('corpus', type=Path)
        if name == 'prompt-tokens':
            p.add_argument('--top', type=int, default=25)
            p.add_argument('--ollama-url', default='http://localhost:11434')
            p.add_argument('--timeout', type=float, default=3600)
    args = parser.parse_args()
    (cmd_manifest if args.command == 'manifest' else cmd_prompt_tokens)(args)


if __name__ == '__main__':
    main()
