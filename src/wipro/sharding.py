"""Split long SLM extraction runs across machines (shards) and parallel model calls.

- `--shard i/N` assigns every doc_id to exactly one of N shards via SHA-256 of the doc_id, so
  every machine computes the same split from the same corpus without coordination.
- `run_parallel` keeps at most `workers` documents in flight against one Ollama server; results
  arrive in completion order, so outputs are keyed by doc_id and never by line order.
- `merge_runs` joins the finished shard outputs (attributes or relations) into one file with
  one manifest that the existing importers accept; it refuses shards that disagree on model,
  prompt, schema, corpus or field profile, overlap, or do not cover all N shards.
"""
from __future__ import annotations

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from hashlib import sha256
import itertools
import json
import os
from pathlib import Path
import re
import socket
import sys

# Manifest keys that may differ between shards of one run; every other key must be identical.
PER_SHARD_KEYS = {'shard', 'workers', 'seconds_total', 'stats', 'output_sha256', 'input_documents',
                  'documents', 'ollama_version', 'complete', 'segments', 'hosts', 'selection_sha256'}


# --- interruptible runs: resume, configuration lock, device lock, session segments ----------

def now_iso() -> str:
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def host_name() -> str:
    return os.environ.get('WIPRO_HOST') or socket.gethostname()


def read_jsonl_tolerant(path: Path) -> list[dict]:
    """Rows of a JSONL file; a truncated last line (crash or power loss during a write) is dropped."""
    path = Path(path)
    if not path.exists():
        return []
    lines = [line for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]
    rows = []
    for number, line in enumerate(lines, 1):
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            if number == len(lines):
                break
            raise ValueError(f'{path}: line {number} is not valid JSON.') from None
    return rows


def write_jsonl_atomic(path: Path, rows) -> None:
    path = Path(path)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(''.join(json.dumps(row, ensure_ascii=False, allow_nan=False) + '\n' for row in rows),
                   encoding='utf-8', newline='')
    tmp.replace(path)


def prepare_resume(output: Path, raw_path: Path, wanted_ids: set[str], keep=lambda row: True):
    """Make an interrupted output consistent before appending to it.

    Keeps rows that are wanted, pass `keep` and have raw answers (a crash between the two writes
    leaves a row without raw answers: it is redone). Rewrites both files with exactly those rows.
    Returns (kept_rows, number_of_dropped_rows).
    """
    rows, raws = read_jsonl_tolerant(output), read_jsonl_tolerant(raw_path)
    raw_by_id = {raw.get('doc_id'): raw for raw in raws}
    kept, seen = [], set()
    for row in rows:
        doc_id = row.get('doc_id')
        if doc_id in seen:
            raise ValueError(f'{doc_id}: duplicate document in existing output {output}.')
        seen.add(doc_id)
        if doc_id not in wanted_ids:
            raise ValueError(f'{doc_id}: existing output contains a document outside this selection/shard.')
        if keep(row) and doc_id in raw_by_id:
            kept.append(row)
    if output.exists() or raw_path.exists():
        write_jsonl_atomic(output, kept)
        write_jsonl_atomic(raw_path, [raw_by_id[row['doc_id']] for row in kept])
    return kept, len(rows) - len(kept)


def check_run_config(path: Path, config: dict, *, exists: bool) -> None:
    """First session writes the configuration; later sessions (any device) must match it exactly."""
    path = Path(path)
    if not path.exists():
        if exists:
            print(f'Note: {path.name} missing for an existing output; recording the current configuration.',
                  file=sys.stderr)
        path.write_text(json.dumps(config, indent=2, ensure_ascii=False) + '\n', encoding='utf-8', newline='')
        return
    previous = json.loads(path.read_text(encoding='utf-8'))
    differing = sorted(k for k in config.keys() | previous.keys() if config.get(k) != previous.get(k))
    if differing:
        raise ValueError(f"Cannot resume {path.parent}: configuration differs in {', '.join(differing)} "
                         '(same commit, corpus, model digest and options on every device).')


def _pid_alive(pid: int) -> bool:
    if pid == os.getpid():
        return True
    if sys.platform == 'win32':
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)   # QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(handle)
        return code.value == 259                                          # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class DeviceLock:
    """`<output>.lock.json`: which device works on a shard. Prevents two devices on one shard.

    Same device: a lock of a finished/crashed process is taken over silently; a running process
    blocks. Other device: blocks unless `takeover=True` (shard folder was moved deliberately).
    """

    def __init__(self, path: Path, *, takeover: bool = False):
        self.path, self.takeover = Path(path), takeover

    def __enter__(self):
        me = host_name()
        if self.path.exists():
            try:
                held = json.loads(self.path.read_text(encoding='utf-8'))
            except json.JSONDecodeError:
                held = {}
            if held.get('host') == me and held.get('pid') and _pid_alive(int(held['pid'])):
                raise ValueError(f"{self.path.parent} is already running on this device (pid {held['pid']}).")
            if held.get('host') not in (None, me) and not self.takeover:
                raise ValueError(f"{self.path.parent} is locked by device {held.get('host')!r} "
                                 f"(since {held.get('started_at')}). If that device no longer works on it, "
                                 'run again with --takeover.')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({'host': me, 'pid': os.getpid(), 'started_at': now_iso()}) + '\n',
                             encoding='utf-8', newline='')
        return self

    def __exit__(self, *exc):
        try:
            held = json.loads(self.path.read_text(encoding='utf-8'))
            if held.get('host') == host_name() and held.get('pid') == os.getpid():
                self.path.unlink()
        except (OSError, json.JSONDecodeError):
            pass
        return False


def append_segment(path: Path, record: dict) -> None:
    """One line per session (also interrupted ones): device, duration, documents, stats."""
    with Path(path).open('a', encoding='utf-8', newline='') as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + '\n')


def summarize_segments(path: Path) -> dict:
    segments = read_jsonl_tolerant(path)
    stats = {}
    for segment in segments:
        for key, value in (segment.get('stats') or {}).items():
            if isinstance(value, (int, float)):
                stats[key] = stats.get(key, 0) + value
    return {'seconds_total': sum(s.get('seconds', 0) for s in segments), 'stats': stats,
            'hosts': sorted({s['host'] for s in segments if s.get('host')}), 'segments': segments}


def session_status(exc: BaseException | None) -> str:
    if exc is None:
        return 'finished'
    if isinstance(exc, KeyboardInterrupt):
        return 'interrupted'
    return f'error: {type(exc).__name__}: {exc}'[:300]


def parse_shard(value: str | None) -> tuple[int, int] | None:
    """'2/4' -> (2, 4); None stays None (no sharding)."""
    if value is None:
        return None
    match = re.fullmatch(r'\s*(\d+)\s*/\s*(\d+)\s*', value)
    if not match:
        raise ValueError(f'Shard must look like 1/4, got {value!r}.')
    index, count = int(match[1]), int(match[2])
    if not 1 <= index <= count:
        raise ValueError(f'Shard index must be between 1 and {count}, got {index}.')
    return index, count


def shard_label(shard: tuple[int, int] | None) -> str | None:
    return None if shard is None else f'{shard[0]}/{shard[1]}'


def shard_of(doc_id: str, count: int) -> int:
    """1-based shard of a doc_id; stable across machines and Python versions (no hash())."""
    return int.from_bytes(sha256(doc_id.encode('utf-8')).digest()[:8], 'big') % count + 1


def in_shard(doc_id: str, shard: tuple[int, int] | None) -> bool:
    return shard is None or shard_of(doc_id, shard[1]) == shard[0]


def file_sha256(path: Path) -> str:
    h = sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def code_sha256(path: Path) -> str:
    """Hash of a source file independent of line endings (Windows checkouts use CRLF, Linux LF)."""
    return sha256(Path(path).read_bytes().replace(b'\r\n', b'\n')).hexdigest()


def run_parallel(items, work, workers: int):
    """Yield (item, work(item)) in completion order with at most `workers` calls in flight.

    An exception in one call stops new submissions; results that already finished are still
    yielded (so they can be written), running calls are awaited, then the first error is raised.
    """
    if workers < 1:
        raise ValueError('workers must be at least 1.')
    items = iter(items)
    if workers == 1:
        for item in items:
            yield item, work(item)
        return
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending = {pool.submit(work, item): item for item in itertools.islice(items, workers)}
        error = None
        try:
            while pending:
                done, _ = wait(pending, return_when=FIRST_COMPLETED)
                for future in done:
                    item = pending.pop(future)
                    try:
                        result = future.result()
                    except Exception as exc:          # noqa: BLE001 - re-raised below
                        error = error or exc
                        continue
                    yield item, result
                    if error is None:
                        for following in itertools.islice(items, 1):
                            pending[pool.submit(work, following)] = following
                if error is not None:   # drop queued calls; running ones are awaited above
                    pending = {f: i for f, i in pending.items() if not f.cancel()}
            if error is not None:
                raise error
        finally:
            for future in pending:
                future.cancel()


def _read_rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def merge_runs(inputs: list[Path], output: Path) -> dict:
    """Merge finished shard runs (same kind) into `output` plus raw file and manifest."""
    output = Path(output)
    targets = [output, output.with_suffix('.raw.jsonl'), output.with_suffix('.manifest.json')]
    if any(path.exists() for path in targets):
        raise ValueError('Merge output already exists; choose a new path.')
    if len(inputs) < 2:
        raise ValueError('Give at least two shard outputs.')
    shards = []
    for path in map(Path, inputs):
        manifest_path = path.with_suffix('.manifest.json')
        if not manifest_path.is_file():
            raise ValueError(f'{path}: missing manifest; the shard run has not finished.')
        manifest_bytes = manifest_path.read_bytes()
        manifest = json.loads(manifest_bytes)
        if manifest.get('output_sha256') != file_sha256(path):
            raise ValueError(f'{path}: file does not match its manifest (changed after the run?).')
        shard = parse_shard(manifest.get('shard'))
        if shard is None:
            raise ValueError(f'{path}: run was not sharded (no --shard).')
        if manifest.get('schema_version') == 'relation-run-v1' and manifest.get('complete') is not True:
            raise ValueError(f'{path}: relation shard is incomplete; finish it with --resume first.')
        shards.append({'path': path, 'manifest': manifest, 'shard': shard,
                       'manifest_sha256': sha256(manifest_bytes).hexdigest()})

    counts = {s['shard'][1] for s in shards}
    if len(counts) != 1:
        raise ValueError(f'Shards use different shard counts: {sorted(counts)}.')
    count = counts.pop()
    indices = sorted(s['shard'][0] for s in shards)
    if indices != list(range(1, count + 1)):
        raise ValueError(f'Need each shard 1..{count} exactly once, got {indices}.')

    shared = {k: v for k, v in shards[0]['manifest'].items() if k not in PER_SHARD_KEYS}
    for s in shards[1:]:
        other = {k: v for k, v in s['manifest'].items() if k not in PER_SHARD_KEYS}
        differing = sorted(k for k in shared.keys() | other.keys() if shared.get(k) != other.get(k))
        if differing:
            raise ValueError(f"{s['path']}: differs from {shards[0]['path']} in {', '.join(differing)}.")

    rows, raws = {}, {}
    for s in sorted(shards, key=lambda s: s['shard'][0]):
        for row in _read_rows(s['path']):
            doc_id = row['doc_id']
            if doc_id in rows:
                raise ValueError(f'{doc_id}: present in more than one shard.')
            if not in_shard(doc_id, s['shard']):
                raise ValueError(f"{doc_id}: does not belong to shard {shard_label(s['shard'])}.")
            rows[doc_id] = row
        raw_path = s['path'].with_suffix('.raw.jsonl')
        if raw_path.is_file():
            for raw in _read_rows(raw_path):
                raws[raw['doc_id']] = raw
    expected = sum(s['manifest'].get('documents', 0) for s in shards)
    if len(rows) != expected:
        raise ValueError(f'Shard files contain {len(rows)} documents, manifests announce {expected}.')

    output.parent.mkdir(parents=True, exist_ok=True)
    order = sorted(rows)
    with output.open('x', encoding='utf-8', newline='') as stream:
        for doc_id in order:
            stream.write(json.dumps(rows[doc_id], ensure_ascii=False, allow_nan=False) + '\n')
    with targets[1].open('x', encoding='utf-8', newline='') as stream:
        for doc_id in order:
            if doc_id in raws:
                stream.write(json.dumps(raws[doc_id], ensure_ascii=False) + '\n')

    manifest = dict(shared)
    manifest['documents'] = len(rows)
    manifest['shard'] = None
    stats = {}
    for s in shards:
        for key, value in (s['manifest'].get('stats') or {}).items():
            if isinstance(value, (int, float)):
                stats[key] = stats.get(key, 0) + value
    if stats:
        manifest['stats'] = stats
    if any('seconds_total' in s['manifest'] for s in shards):
        manifest['seconds_total'] = max(s['manifest'].get('seconds_total', 0) for s in shards)
    if any('input_documents' in s['manifest'] for s in shards):
        manifest['input_documents'] = {d: rows[d].get('text_sha256') for d in order}
    if shared.get('schema_version') == 'relation-run-v1':
        manifest['complete'] = True
    versions = sorted({str(s['manifest'].get('ollama_version')) for s in shards})
    manifest['ollama_version'] = versions[0] if len(versions) == 1 else versions
    manifest['hosts'] = sorted({h for s in shards for h in (s['manifest'].get('hosts') or [])})
    manifest['merged_from'] = [{'path': str(s['path']), 'shard': shard_label(s['shard']),
                                'manifest_sha256': s['manifest_sha256'],
                                'output_sha256': s['manifest']['output_sha256'],
                                'documents': s['manifest'].get('documents'),
                                'workers': s['manifest'].get('workers'),
                                'hosts': s['manifest'].get('hosts'),
                                'ollama_version': s['manifest'].get('ollama_version'),
                                'seconds_total': s['manifest'].get('seconds_total')}
                               for s in sorted(shards, key=lambda s: s['shard'][0])]
    manifest['output_sha256'] = file_sha256(output)
    targets[2].write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + '\n', encoding='utf-8', newline='')
    return {'documents': len(rows), 'shards': count, 'output': str(output),
            'ollama_versions': versions}
