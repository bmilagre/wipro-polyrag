"""Run the full SLM extraction (attributes + relations) in shards on several devices.

    # once, then copy the run folder (only plan.json is needed) to every device
    uv run python scripts/run_shards.py init runs/full-e24 --corpus <corpus.jsonl> \
        --labels <document_type-labels.txt> --shards 24 --device gpu-5060ti=1-14 \
        --device laptop-3060=15-22 --device cpu16=23 --device cpu8=24

    # on each device; interrupt any time (Ctrl+C), run the same command again to continue
    uv run python scripts/run_shards.py run runs/full-e24 --device laptop-3060
    uv run python scripts/run_shards.py run runs/full-e24 --shards 7,9-10 --takeover   # moved shards
    uv run python scripts/run_shards.py status runs/full-e24
    uv run python scripts/run_shards.py merge runs/full-e24 --job attributes

Every shard has its own folder <run>/<job>/shard-07-of-24/. Any shard can run on any device: the
configuration lock (.run.json) refuses a resume with a different corpus, model digest, options
or code, and the device lock (.lock.json) refuses a second device on the same shard unless
--takeover is given after deliberately moving the folder. `run` does all attribute shards
first (priority 1), then the relation shards; finished shards are skipped.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import time

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'src'))

from wipro.sharding import (file_sha256, in_shard, merge_runs, read_jsonl_tolerant,  # noqa: E402
                            shard_of)

JOBS = ('attributes', 'relations')
INTERRUPTED = {130, -2, 3221225786, -1073741510}   # Ctrl+C exit codes (POSIX, Windows)
OUTPUT_NAME = {'attributes': 'candidates.jsonl', 'relations': 'relations.jsonl'}


def parse_ranges(text: str, count: int) -> list[int]:
    out = []
    for part in text.split(','):
        part = part.strip()
        if not part:
            continue
        low, _, high = part.partition('-')
        low, high = int(low), int(high or low)
        if not 1 <= low <= high <= count:
            raise ValueError(f'Shard range {part!r} outside 1..{count}.')
        out.extend(range(low, high + 1))
    return sorted(set(out))


def shard_dir(run: Path, job: str, index: int, count: int) -> Path:
    return run / job / f'shard-{index:02d}-of-{count:02d}'


def load_plan(run: Path) -> dict:
    path = run / 'plan.json'
    if not path.is_file():
        raise SystemExit(f'{path} missing; create it with `init` or copy it from the first device.')
    return json.loads(path.read_text(encoding='utf-8'))


def resolve(plan_value: str, run: Path) -> Path:
    path = Path(plan_value)
    return path if path.is_absolute() else (run / path).resolve()


def corpus_path(args, plan, run) -> Path:
    path = Path(args.corpus) if getattr(args, 'corpus', None) else resolve(plan['corpus'], run)
    if not path.is_file():
        raise SystemExit(f'Corpus not found: {path} (pass --corpus for this device).')
    return path


def check_inputs(plan, corpus: Path, labels: Path) -> None:
    if file_sha256(corpus) != plan['corpus_sha256']:
        raise SystemExit(f'{corpus} differs from the corpus in plan.json (sha256); use the same file on every device.')
    if file_sha256(labels) != plan['labels_sha256']:
        raise SystemExit(f'{labels} differs from the label list in plan.json; use the same file on every device.')


def shard_state(run: Path, job: str, index: int, count: int, expected: int) -> dict:
    folder = shard_dir(run, job, index, count)
    output = folder / OUTPUT_NAME[job]
    manifest_path = output.with_suffix('.manifest.json')
    rows = read_jsonl_tolerant(output)
    lock = output.with_suffix('.lock.json')
    state = {'done': len(rows), 'expected': expected, 'lock': None, 'hosts': [], 'seconds': 0.0}
    if lock.exists():
        try:
            state['lock'] = json.loads(lock.read_text(encoding='utf-8')).get('host')
        except json.JSONDecodeError:
            state['lock'] = '?'
    for segment in read_jsonl_tolerant(output.with_suffix('.segments.jsonl')):
        state['seconds'] += segment.get('seconds', 0)
        if segment.get('host') and segment['host'] not in state['hosts']:
            state['hosts'].append(segment['host'])
    if job == 'relations':
        state['incomplete'] = sum(not r.get('complete') for r in rows)
    finished = manifest_path.exists() and len(rows) == expected
    if finished and job == 'relations':
        finished = json.loads(manifest_path.read_text(encoding='utf-8')).get('complete') is True
    state['finished'] = finished
    return state


def shard_sizes(corpus: Path, count: int) -> dict[int, int]:
    sizes = {i: 0 for i in range(1, count + 1)}
    for row in read_jsonl_tolerant(corpus):
        sizes[shard_of(row['doc_id'], count)] += 1
    return sizes


def cmd_init(args):
    run = Path(args.run)
    plan_path = run / 'plan.json'
    if plan_path.exists():
        raise SystemExit(f'{plan_path} exists; a running plan must not change. Choose a new run folder.')
    corpus, labels = Path(args.corpus).resolve(), Path(args.labels).resolve()
    if not corpus.is_file():
        raise SystemExit(f'Corpus not found: {corpus} (build it with scripts/prepare_search_corpus.py).')
    if not labels.is_file() or not labels.read_text(encoding='utf-8').strip():
        raise SystemExit(f'Label list not found or empty: {labels} (see docs/extraktion-verteilt.md, step 1.4).')
    devices = {}
    for item in args.device:
        name, _, ranges = item.partition('=')
        devices[name] = parse_ranges(ranges, args.shards)
    assigned = sorted(i for shards in devices.values() for i in shards)
    if devices and assigned != list(range(1, args.shards + 1)):
        raise SystemExit(f'--device assignments must cover 1..{args.shards} exactly once, got {assigned}.')
    run.mkdir(parents=True, exist_ok=True)
    labels_copy = run / 'document-type-labels.txt'
    labels_copy.write_bytes(labels.read_bytes())
    plan = {'format': 'wipro-shard-plan-v1', 'shards': args.shards, 'model': args.model,
            'labels_pack': args.labels_pack, 'corpus': str(corpus), 'corpus_sha256': file_sha256(corpus),
            'labels': labels_copy.name, 'labels_sha256': file_sha256(labels_copy),
            'jobs': list(args.jobs), 'devices': {k: v for k, v in devices.items()},
            'shard_sizes': shard_sizes(corpus, args.shards)}
    plan_path.write_text(json.dumps(plan, indent=2) + '\n', encoding='utf-8')
    print(f'Wrote {plan_path}. Copy the folder {run} (plan.json + labels) to every device.')
    for name, shards in devices.items():
        print(f'  {name}: shards {shards} ({sum(plan["shard_sizes"][i] for i in shards)} documents)')


def job_command(job, plan, corpus: Path, labels: Path, output: Path, index: int, args) -> list[str]:
    shard = f'{index}/{plan["shards"]}'
    common = ['--model', plan['model'], '--no-think', '--shard', shard, '--workers', str(args.workers),
              '--output', str(output), '--ollama-url', args.ollama_url, '--timeout', str(args.timeout)]
    if args.takeover:
        common.append('--takeover')
    if job == 'attributes':
        return [sys.executable, str(REPO / 'scripts' / 'extract_documents_slm.py'), str(corpus),
                '--labels-pack', plan['labels_pack'], '--all-documents', '--labels', str(labels), *common]
    return [sys.executable, '-m', 'wipro.cli', 'extract-relations', str(corpus), '--resume', *common]


def cmd_run(args):
    run = Path(args.run)
    plan = load_plan(run)
    count = plan['shards']
    if args.shards:
        shards = parse_ranges(args.shards, count)
    elif args.device:
        if args.device not in plan['devices']:
            raise SystemExit(f'Unknown device {args.device!r}; plan has {sorted(plan["devices"])}.')
        shards = plan['devices'][args.device]
    else:
        raise SystemExit('Give --device <name> from plan.json or --shards 1-3,7.')
    corpus, labels = corpus_path(args, plan, run), resolve(plan['labels'], run)
    check_inputs(plan, corpus, labels)
    jobs = [j for j in (args.job,) if j] or plan['jobs']
    for job in jobs:
        for index in shards:
            expected = plan['shard_sizes'][str(index)]
            state = shard_state(run, job, index, count, expected)
            label = f'{job} shard {index}/{count}'
            if state['finished']:
                print(f'== {label}: finished, skipped')
                continue
            folder = shard_dir(run, job, index, count)
            folder.mkdir(parents=True, exist_ok=True)
            print(f"== {label}: {state['done']}/{expected} done, starting", flush=True)
            command = job_command(job, plan, corpus, labels, folder / OUTPUT_NAME[job], index, args)
            for attempt in range(1, args.retries + 2):
                child = subprocess.Popen(command, cwd=REPO)
                try:
                    code = child.wait()
                except KeyboardInterrupt:
                    # Ctrl+C reaches the child too: let it record its session and exit cleanly.
                    try:
                        code = child.wait(timeout=120)
                    except (KeyboardInterrupt, subprocess.TimeoutExpired):
                        child.kill()
                    code = 130
                if code in INTERRUPTED:
                    print('\nInterrupted. Run the same command again to continue.', file=sys.stderr)
                    sys.exit(130)
                state = shard_state(run, job, index, count, expected)
                if state['finished'] or attempt > args.retries:
                    break
                # A hung or refused model request (timeout, Ollama restart): resume after a pause.
                print(f'== {label}: attempt {attempt} ended with exit code {code}, '
                      f"{state['done']}/{expected} done; retrying in {args.retry_wait}s", flush=True)
                time.sleep(args.retry_wait)
            if not state['finished']:
                hint = (f" ({state.get('incomplete')} incomplete documents; run again to retry them)"
                        if job == 'relations' else '')
                raise SystemExit(f'{label} stopped with exit code {code}{hint}. Fix the cause (e.g. Ollama) '
                                 'and run the same command again.')
    print('All selected shards finished.')


def cmd_status(args):
    run = Path(args.run)
    plan = load_plan(run)
    count = plan['shards']
    owner = {i: name for name, shards in plan['devices'].items() for i in shards}
    for job in plan['jobs']:
        total_done = total_expected = 0
        seconds = 0.0
        print(f'\n{job}')
        for index in range(1, count + 1):
            expected = plan['shard_sizes'][str(index)]
            state = shard_state(run, job, index, count, expected)
            total_done += state['done']
            total_expected += expected
            seconds += state['seconds']
            flag = ('fertig' if state['finished'] else f"läuft/gesperrt: {state['lock']}" if state['lock']
                    else 'offen' if state['done'] == 0 else 'unterbrochen')
            extra = f", {state['incomplete']} unvollständig" if state.get('incomplete') else ''
            print(f"  {index:2d}/{count} {state['done']:6d}/{expected:<6d} {flag:24s} geplant: {owner.get(index, '-'):12s}"
                  f" bearbeitet von: {', '.join(state['hosts']) or '-'}{extra}")
        rate = total_done / seconds if seconds else 0
        print(f'  total {total_done}/{total_expected} documents (this device sees only local shard folders)'
              + (f', {rate * 3600:.0f} documents/h of recorded session time' if rate else ''))


def cmd_merge(args):
    run = Path(args.run)
    plan = load_plan(run)
    count = plan['shards']
    job = args.job
    inputs = []
    for index in range(1, count + 1):
        folder = shard_dir(run, job, index, count)
        expected = plan['shard_sizes'][str(index)]
        if not shard_state(run, job, index, count, expected)['finished']:
            raise SystemExit(f'{job} shard {index}/{count} is not finished ({folder}); copy its folder here '
                             'from the device that ran it, or finish it.')
        inputs.append(folder / OUTPUT_NAME[job])
    output = run / job / 'merged' / OUTPUT_NAME[job]
    summary = merge_runs(inputs, output)
    print(json.dumps(summary, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    init = sub.add_parser('init', help='create plan.json for a new run folder')
    init.add_argument('run')
    init.add_argument('--corpus', required=True)
    init.add_argument('--labels', required=True, help='frozen document_type labels, one per line')
    init.add_argument('--shards', type=int, required=True)
    init.add_argument('--device', action='append', default=[], help='name=ranges, e.g. laptop=1-8 (repeatable)')
    init.add_argument('--model', default='gemma4:e4b')
    init.add_argument('--labels-pack', default='slm-v3-v1')
    init.add_argument('--jobs', nargs='+', default=list(JOBS), choices=JOBS)
    run = sub.add_parser('run', help='work through shards; interrupt and rerun to continue')
    run.add_argument('run')
    run.add_argument('--device', help='device name from plan.json')
    run.add_argument('--shards', help='explicit shards, e.g. 3,7-9 (overrides --device)')
    run.add_argument('--job', choices=JOBS, help='only this job (default: all jobs of the plan)')
    run.add_argument('--workers', type=int, default=1, help='parallel documents (needs OLLAMA_NUM_PARALLEL)')
    run.add_argument('--corpus', help='corpus path on this device (default: path in plan.json)')
    run.add_argument('--ollama-url', default='http://localhost:11434')
    run.add_argument('--takeover', action='store_true', help='continue shard folders locked by another device')
    run.add_argument('--timeout', type=float, default=900,
                     help='seconds per model request before it counts as hung (default: 900)')
    run.add_argument('--retries', type=int, default=3,
                     help='automatic resumes per shard after a failed attempt, e.g. a hung request (default: 3)')
    run.add_argument('--retry-wait', type=int, default=30, help='seconds to wait before a retry (default: 30)')
    status = sub.add_parser('status', help='progress of the shard folders on this device')
    status.add_argument('run')
    merge = sub.add_parser('merge', help='join all finished shards of one job')
    merge.add_argument('run')
    merge.add_argument('--job', choices=JOBS, required=True)
    args = parser.parse_args()
    {'init': cmd_init, 'run': cmd_run, 'status': cmd_status, 'merge': cmd_merge}[args.command](args)


if __name__ == '__main__':
    main()
