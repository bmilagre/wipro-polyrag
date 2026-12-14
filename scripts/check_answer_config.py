"""Check that a run uses the frozen answer configuration (E50), read-only.

    uv run python scripts/check_answer_config.py --ollama http://localhost:11434   # before the run
    uv run python scripts/check_answer_config.py results/<run>/*/retrieval.jsonl   # after the run

Before the run: the local Ollama must offer FROZEN_MODEL with FROZEN_MODEL_DIGEST.
After the run: every answer record must carry FROZEN_CONFIG_ID; technical failures, truncated
answers (done_reason 'length'), fewer than five chunks and answers without citation are counted.
Exit code 1 if the configuration differs or an answer is missing.
"""
import argparse
import collections
import json
import sys

import httpx

from wipro.answer_generation import FROZEN_CONFIG_ID, FROZEN_MODEL, FROZEN_MODEL_DIGEST, MAX_CHUNKS


def check_ollama(url: str) -> bool:
    models = {m['name']: m.get('digest') for m in httpx.get(url.rstrip('/') + '/api/tags', timeout=10).json()['models']}
    version = httpx.get(url.rstrip('/') + '/api/version', timeout=10).json().get('version')
    ok = models.get(FROZEN_MODEL) == FROZEN_MODEL_DIGEST
    print(f"Ollama {version}: {FROZEN_MODEL} digest {models.get(FROZEN_MODEL)} -> {'ok' if ok else 'ABWEICHUNG'}")
    return ok


def check_run(path: str, own_config: bool = False) -> bool:
    rows = [json.loads(line) for line in open(path, encoding='utf-8') if line.strip()]
    questions = [r for r in rows if 'query_id' in r]
    answers = [r['answer'] for r in questions if isinstance(r.get('answer'), dict)]
    count = collections.Counter()
    ids = {a.get('answer_config_id') for a in answers}
    for a in answers:
        if not own_config:
            count['andere_konfiguration'] += a.get('answer_config_id') != FROZEN_CONFIG_ID
        count['technischer_fehler'] += a.get('answer') is None
        count['abgeschnitten'] += a.get('done_reason') == 'length'
        count['weniger_als_5_chunks'] += a.get('chunks_used', 0) < MAX_CHUNKS
        count['ohne_zitat'] += bool(a.get('without_citation'))
        count['ungueltige_zitate'] += bool(a.get('invalid_citations'))
    if own_config:   # V3-G (E53): own, uniform configuration that differs from E50
        uniform = len(ids) == 1 and not ids & {FROZEN_CONFIG_ID, None}
        count['andere_konfiguration'] += 0 if uniform else max(len(answers), 1)
    missing = len(questions) - len(answers)
    ok = missing == 0 and count['andere_konfiguration'] == 0
    print(f"{path}: Fragen {len(questions)}, ohne Antwort {missing}, "
          + ', '.join(f'{k} {count[k]}' for k in ('andere_konfiguration', 'technischer_fehler', 'abgeschnitten',
                                                   'weniger_als_5_chunks', 'ohne_zitat', 'ungueltige_zitate'))
          + f" -> {'ok' if ok else 'ABWEICHUNG'}")
    return ok


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('runs', nargs='*', help='retrieval.jsonl files written with --answer')
    parser.add_argument('--own-config', action='store_true',
                        help='V3-G (--version-context): one uniform answer config that differs from E50')
    parser.add_argument('--ollama', help='Ollama URL to check the model digest')
    args = parser.parse_args(argv)
    if not args.runs and not args.ollama:
        parser.error('give --ollama and/or retrieval.jsonl files')
    results = ([check_ollama(args.ollama)] if args.ollama else []) + [check_run(p, args.own_config) for p in args.runs]
    return 0 if all(results) else 1


if __name__ == '__main__':
    sys.exit(main())
