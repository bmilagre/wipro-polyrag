"""Run shards of the E24 SLM extraction on Modal GPUs, with the same code, model and runner as locally.

Prerequisites (once): `pip install modal` (or `uv tool install modal`), `modal setup`, then upload
the inputs to a Modal Volume (see docs/extraktion-modal.md):

    modal volume create wipro-e24
    modal volume put wipro-e24 data/search-corpus-e24-v2/corpus.jsonl /data/corpus.jsonl
    modal volume put wipro-e24 runs/full-e24-v2 /runs/full-e24-v2

Then, from the repository root:

    modal run scripts/modal_extract.py::prepare                                  # model into the volume
    modal run scripts/modal_extract.py::main --job attributes --shards 5-6       # pilot
    modal run --detach scripts/modal_extract.py::main --job attributes --shards 5-256
    modal run --detach scripts/modal_extract.py::main --job relations --shards 4-256
    modal run scripts/modal_extract.py::status
    modal volume get wipro-e24 /runs/full-e24-v2 ./modal-results

Every shard is one function call. Progress is committed to the volume every few minutes, so a
preempted or failed container continues where it stopped (Modal retries it). Calling `main`
again skips finished shards. The model digest is checked against the one used locally.
"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import threading
import time

import modal

GPU = os.environ.get('WIPRO_MODAL_GPU', 'L4')
OLLAMA_VERSION = '0.40.16'
MODEL = 'gemma4:e4b'
MODEL_DIGEST = 'dc35e8d9c6061baa6f0fa870975ab6932e2542b579b13ea0f199fa4bb7300c9c'
RUN = '/vol/runs/full-e24-v2'
CORPUS = '/vol/data/corpus.jsonl'
MAX_CONTAINERS = int(os.environ.get('WIPRO_MODAL_MAX_CONTAINERS', '10'))   # Starter plan: 10 GPUs at once
REPO = Path(__file__).resolve().parents[1]

app = modal.App('wipro-e24-extraction')
volume = modal.Volume.from_name('wipro-e24', create_if_missing=True)
image = (
    modal.Image.debian_slim(python_version='3.12')
    .apt_install('curl', 'ca-certificates', 'zstd')
    .run_commands(f'curl -fsSL https://ollama.com/install.sh | OLLAMA_VERSION={OLLAMA_VERSION} sh')
    .pip_install('uv')
    .add_local_dir(REPO, '/repo', copy=True,
                   ignore=['.venv', '.git', 'runs', 'data', 'results', 'models', '**/__pycache__', '*.gz', 'modal-results'])
    .run_commands('cd /repo && uv sync --frozen --no-dev')
)
PYTHON = '/repo/.venv/bin/python'


def _start_ollama(parallel: int) -> subprocess.Popen:
    env = {**os.environ, 'OLLAMA_MODELS': '/vol/ollama/models', 'OLLAMA_NUM_PARALLEL': str(parallel),
           'OLLAMA_MAX_LOADED_MODELS': '1', 'OLLAMA_KEEP_ALIVE': '-1', 'OLLAMA_HOST': '127.0.0.1:11434'}
    server = subprocess.Popen(['ollama', 'serve'], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    import urllib.request
    for _ in range(120):
        try:
            urllib.request.urlopen('http://127.0.0.1:11434/api/version', timeout=2)
            return server
        except OSError:
            time.sleep(1)
    raise RuntimeError('Ollama did not start.')


def _model_digest() -> str | None:
    import json
    import urllib.request
    tags = json.load(urllib.request.urlopen('http://127.0.0.1:11434/api/tags', timeout=10))
    return next((m['digest'] for m in tags.get('models', []) if m['name'] == MODEL), None)


def _committer(stop: threading.Event, every: int = 300):
    while not stop.wait(every):
        try:
            volume.commit()
        except Exception as exc:  # noqa: BLE001 - keep extracting; next commit retries
            print(f'volume commit failed: {exc}', flush=True)


@app.function(image=image, volumes={'/vol': volume}, timeout=3600)
def prepare() -> str:
    """Pull the model into the volume once and check that it is the same revision as locally."""
    server = _start_ollama(1)
    try:
        if _model_digest() != MODEL_DIGEST:
            subprocess.run(['ollama', 'pull', MODEL], check=True,
                           env={**os.environ, 'OLLAMA_HOST': '127.0.0.1:11434'})
        digest = _model_digest()
        if digest != MODEL_DIGEST:
            raise RuntimeError(f'{MODEL} digest {digest} differs from the local runs ({MODEL_DIGEST}).')
        for path in (CORPUS, f'{RUN}/plan.json'):
            if not Path(path).is_file():
                raise RuntimeError(f'{path} missing in the volume; upload it first (modal volume put ...).')
        volume.commit()
        return f'ready: {MODEL} {digest[:12]}, corpus and plan present'
    finally:
        server.terminate()


@app.function(image=image, gpu=GPU, volumes={'/vol': volume}, timeout=8 * 3600, max_containers=MAX_CONTAINERS,
              retries=modal.Retries(max_retries=3, initial_delay=30.0))
def run_shard(job: str, index: int, workers: int = 1) -> dict:
    volume.reload()
    server = _start_ollama(workers)
    stop = threading.Event()
    threading.Thread(target=_committer, args=(stop,), daemon=True).start()
    started = time.time()
    try:
        if _model_digest() != MODEL_DIGEST:
            raise RuntimeError('Model missing or different in the volume; run `modal run scripts/modal_extract.py::prepare`.')
        # A container restart gets a new name, so --takeover may continue the shard of the lost container.
        env = {**os.environ, 'WIPRO_HOST': f"modal-{GPU.lower()}-{os.environ.get('MODAL_TASK_ID', 'x')[-8:]}"}
        command = [PYTHON, '/repo/scripts/run_shards.py', 'run', RUN, '--shards', str(index), '--job', job,
                   '--corpus', CORPUS, '--workers', str(workers), '--takeover']
        attempts = 3 if job == 'relations' else 1          # relations: retry documents with truncated answers
        code = None
        for attempt in range(1, attempts + 1):
            code = subprocess.call(command, cwd='/repo', env=env)
            volume.commit()
            if code == 0:
                break
            print(f'{job} shard {index}: attempt {attempt} ended with {code}', flush=True)
        return {'job': job, 'shard': index, 'exit_code': code, 'finished': code == 0,
                'seconds': round(time.time() - started, 1), 'gpu': GPU, 'workers': workers}
    finally:
        stop.set()
        volume.commit()
        server.terminate()


@app.function(image=image, volumes={'/vol': volume}, timeout=600)
def remote_status() -> str:
    volume.reload()
    return subprocess.run([PYTHON, '/repo/scripts/run_shards.py', 'status', RUN], cwd='/repo',
                          capture_output=True, text=True).stdout


@app.local_entrypoint()
def main(job: str = 'attributes', shards: str = '5-256', workers: int = 1):
    import sys
    sys.path.insert(0, str(REPO / 'scripts'))
    from run_shards import parse_ranges
    if job not in ('attributes', 'relations'):
        raise SystemExit('--job must be attributes or relations')
    indices = parse_ranges(shards, 256)
    print(f'{len(indices)} {job} shards on {GPU}, at most {MAX_CONTAINERS} at once, {workers} worker(s) each.')
    results = list(run_shard.starmap([(job, i, workers) for i in indices], order_outputs=False,
                                     return_exceptions=True))
    failed = [r for r in results if not isinstance(r, dict) or not r.get('finished')]
    for r in failed:
        print('NOT FINISHED:', r)
    print(f'{len(results) - len(failed)}/{len(results)} shards finished. Run the same command again for the rest.')


@app.local_entrypoint()
def status():
    print(remote_status.remote())
