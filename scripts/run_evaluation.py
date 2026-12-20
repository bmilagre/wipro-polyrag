"""Run retrieval evaluations with provenance into runs/<variant>-<timestamp>/ (Windows, macOS, Linux).

Per variant: environment.txt, git.txt, preflight.json, retrieval.jsonl, evaluation.log, time.txt, summary/,
and testkatalog.json with --testkatalog. V3 ablations run as their own variants: v3-a1 (no interval
filter), v3-a2 (no graph), v3t (contract family in the type filter, E52), v3g (V3-T plus filling only from
the graph, E53) and v3gv (v3g with version context in the answer prompt, E53; needs --answer), with the
same flags as scripts/hauptmessung/haupt.sh. --answer adds the shared answer generation to every variant
(E26). --vector-index is passed through to `wipro evaluate` (default there: exact).

    uv run python scripts/run_evaluation.py questions.jsonl --db wipro_v3 --variants v1 v2 v3 v3-a1 v3-a2 \\
        --answer --testkatalog annotations/testkatalog <datasets>/redwood-contracts-ext/build/testkatalog
"""
import argparse
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from wipro.cli import VARIANTS
from wipro.store import VECTOR_INDEX_MODES

ROOT = Path(__file__).resolve().parent.parent
ABLATIONS = {'v3-a1': ['--variant', 'v3', '--no-interval-filter'], 'v3-a2': ['--variant', 'v3', '--no-graph'],
             'v3t': ['--variant', 'v3', '--type-family'],
             'v3g': ['--variant', 'v3', '--type-family', '--fill-graph-only'],
             'v3gv': ['--variant', 'v3', '--type-family', '--fill-graph-only', '--version-context']}
VERSIONS_SQL = ("SELECT version(), (SELECT string_agg(extname || ' ' || extversion, ', ') "
                "FROM pg_extension)")


def database_url(name='wipro'):
    if os.environ.get('DATABASE_URL'):
        return os.environ['DATABASE_URL']
    for line in (ROOT / '.env').read_text(encoding='utf-8').splitlines():
        if line.startswith('POSTGRES_PASSWORD='):
            password = line.split('=', 1)[1].strip()
            return f'postgresql://wipro:{quote(password, safe="")}@127.0.0.1:55432/{name}'
    raise ValueError('Set DATABASE_URL or POSTGRES_PASSWORD in .env.')


def capture(cmd, env):
    """Command output for provenance; a missing tool is recorded, not fatal (e.g. no NVIDIA GPU)."""
    try:
        result = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, encoding='utf-8')
        return (result.stdout + result.stderr).strip()
    except FileNotFoundError:
        return f'{cmd[0]}: not available'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('questions', type=Path)
    parser.add_argument('--variants', nargs='+', choices=list(VARIANTS) + list(ABLATIONS), default=['v2', 'bm25'])
    parser.add_argument('--runs', type=Path, default=ROOT / 'runs')
    parser.add_argument('--db', default='wipro', help='Database name if DATABASE_URL is not set (V3: wipro_v3)')
    parser.add_argument('--answer', action='store_true', help='Generate answers with the shared prompt')
    parser.add_argument('--testkatalog', type=Path, nargs='+', help='Testkatalog folders for Muss/Darf-nicht')
    parser.add_argument('--vector-index', choices=VECTOR_INDEX_MODES,
                        help='passed to `wipro evaluate` (default there: exact)')
    args = parser.parse_args()
    if 'v3gv' in args.variants and not args.answer:
        parser.error('v3gv (--version-context) only changes the answer prompt; use it with --answer.')
    questions = args.questions.resolve()
    env = {**os.environ, 'DATABASE_URL': database_url(args.db), 'PYTHONUTF8': '1'}

    for variant in args.variants:
        run = args.runs / f'{variant}-{datetime.now():%Y%m%d-%H%M%S}'
        run.mkdir(parents=True)
        (run / 'environment.txt').write_text('\n'.join([
            capture(['ollama', '--version'], env),
            'PYTHONUTF8=1',
            capture(['docker', 'compose', 'exec', '-T', 'db', 'psql', '-U', 'wipro', '-d', args.db,
                     '-Atc', VERSIONS_SQL], env),
            capture(['nvidia-smi', '--query-gpu=name,driver_version', '--format=csv'], env),
        ]) + '\n', encoding='utf-8')
        (run / 'git.txt').write_text(capture(['git', 'rev-parse', 'HEAD'], env) + '\n'
                                     + capture(['git', 'status', '--short'], env) + '\n', encoding='utf-8')
        with (run / 'preflight.json').open('w', encoding='utf-8') as out:
            subprocess.run(['uv', 'run', 'wipro', 'preflight'], cwd=ROOT, env=env, stdout=out, check=True)

        start = time.perf_counter()
        with (run / 'retrieval.jsonl').open('w', encoding='utf-8') as out, \
                (run / 'evaluation.log').open('w', encoding='utf-8') as log:
            flags = ABLATIONS.get(variant, ['--variant', variant]) + (['--answer'] if args.answer else []) \
                + (['--vector-index', args.vector_index] if args.vector_index else [])
            code = subprocess.run(['uv', 'run', 'wipro', 'evaluate', *flags, str(questions)],
                                  cwd=ROOT, env=env, stdout=out, stderr=log).returncode
        (run / 'time.txt').write_text(f'exit={code} duration_seconds={time.perf_counter() - start:.1f}\n',
                                      encoding='utf-8')
        if code:
            sys.exit(f'{variant}: evaluate failed (exit {code}), see {run / "evaluation.log"}')

        subprocess.run([sys.executable, str(ROOT / 'scripts' / 'summarize_retrieval.py'),
                        str(run / 'retrieval.jsonl'), str(questions), '--out', str(run / 'summary')],
                       cwd=ROOT, env=env, check=True)
        if args.testkatalog:
            subprocess.run([sys.executable, str(ROOT / 'scripts' / 'evaluate_testkatalog.py'),
                            str(run / 'retrieval.jsonl'), *map(str, args.testkatalog),
                            '--out', str(run / 'testkatalog.json')], cwd=ROOT, env=env, check=True,
                           stdout=subprocess.DEVNULL)
        lines = (run / 'retrieval.jsonl').read_text(encoding='utf-8').splitlines()
        print(lines[-1] if lines else f'{variant}: no output')


if __name__ == '__main__':
    main()
