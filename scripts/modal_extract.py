"""Run shards of the E24 SLM extraction on Modal, with the same code, prompts and runner as locally.

Backend (WIPRO_MODAL_BACKEND):
- vllm (default): vLLM on H100, model google/gemma-4-E4B-it (BF16) at a pinned revision, many
  parallel requests per container. Different numerics than Ollama's quantized gemma4:e4b, so
  validate on Redwood development first (`validate`) and never merge with Ollama shards.
- ollama: Ollama gemma4:e4b on L4, identical to the local runs (slower, more expensive).

Prerequisites (once): `uv tool install modal`, `modal setup`, then upload the inputs (see
docs/extraktion-modal.md):

    modal volume create wipro-e24
    modal volume put wipro-e24 data/search-corpus-e24-v2/corpus.jsonl /data/corpus.jsonl
    modal volume put wipro-e24 <redwood build>/extraktion /data/extraktion
    modal volume put wipro-e24 runs/<run>/plan.json /runs/<run>/plan.json
    modal volume put wipro-e24 runs/<run>/document-type-labels.txt /runs/<run>/document-type-labels.txt

Then, from the repository root:

    modal run scripts/modal_extract.py::prepare                     # model into the volume, checks
    modal run scripts/modal_extract.py::validate                    # Redwood development, both jobs
    modal run --detach scripts/modal_extract.py::main --shards 1-256 --containers 4
    modal run scripts/modal_extract.py::status
    modal volume get wipro-e24 /runs/<run> ./modal-results

Another run on another corpus (e.g. the 36 relation-gold documents, E44): upload its plan,
labels and corpus to the volume and pass `--run <name> --corpus /vol/data/<file>`; `prepare`
is not needed again. Environment variables do not reach the containers, so run and corpus are
arguments.

Each container serves the model once and works through its share of shards (attributes, then
relations). Progress is committed to the volume every few minutes; a preempted container is
retried and continues. Calling `main` again skips finished shards.
"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import threading
import time

import modal

BACKEND = os.environ.get('WIPRO_MODAL_BACKEND', 'vllm')
RUN_NAME = os.environ.get('WIPRO_RUN', 'full-e24-v2b')
RUN = f'/vol/runs/{RUN_NAME}'
CORPUS = '/vol/data/corpus.jsonl'
GOLD = '/vol/data/extraktion'
REPO = Path(__file__).resolve().parents[1]
MAX_CONTAINERS = int(os.environ.get('WIPRO_MODAL_MAX_CONTAINERS', '10'))

# Ollama (identical to the local runs)
OLLAMA_VERSION = '0.40.16'
MODEL = 'gemma4:e4b'
OLLAMA_DIGEST = 'dc35e8d9c6061baa6f0fa870975ab6932e2542b579b13ea0f199fa4bb7300c9c'
# vLLM (faster, BF16 checkpoint)
VLLM_VERSION = '0.33.0'
HF_MODEL = 'google/gemma-4-E4B-it'
HF_REVISION = '4ecc2ba63bcac23ba4a767fc87025b1450f84c9c'
MAX_MODEL_LEN = 8192

GPU = os.environ.get('WIPRO_MODAL_GPU', 'H100' if BACKEND == 'vllm' else 'L4')
WORKERS = int(os.environ.get('WIPRO_MODAL_WORKERS', '48' if BACKEND == 'vllm' else '1'))

app = modal.App('wipro-e24-extraction')
volume = modal.Volume.from_name('wipro-e24', create_if_missing=True)
base = modal.Image.debian_slim(python_version='3.12').apt_install('curl', 'ca-certificates', 'zstd')
if BACKEND == 'vllm':
    base = base.pip_install(f'vllm=={VLLM_VERSION}', 'huggingface_hub[hf_transfer]')
else:
    base = base.run_commands(f'curl -fsSL https://ollama.com/install.sh | OLLAMA_VERSION={OLLAMA_VERSION} sh')
image = (
    base.pip_install('uv')
    .add_local_dir(REPO, '/repo', copy=True,
                   ignore=['.venv', '.git', 'runs', 'data', 'results', 'models', '**/__pycache__', '*.gz', 'modal-results'])
    .run_commands('cd /repo && uv sync --frozen --no-dev')
)
PYTHON = '/repo/.venv/bin/python'
HF_ENV = {'HF_HOME': '/vol/hf', 'HF_HUB_ENABLE_HF_TRANSFER': '1'}


def _wait(url: str, seconds: int) -> None:
    import urllib.request
    for _ in range(seconds):
        try:
            urllib.request.urlopen(url, timeout=2)
            return
        except OSError:
            time.sleep(1)
    raise RuntimeError(f'Model server did not answer at {url}.')


def _start_server() -> tuple[subprocess.Popen, dict]:
    """Start the model server; return it and the environment for the extractors."""
    if BACKEND == 'vllm':
        command = ['vllm', 'serve', HF_MODEL, '--revision', HF_REVISION, '--served-model-name', MODEL,
                   '--max-model-len', str(MAX_MODEL_LEN), '--gpu-memory-utilization', '0.92', '--seed', '0',
                   '--host', '127.0.0.1', '--port', '8000']
        # A rebuilt image may resolve a newer FlashInfer that compiles its sampler at start and needs
        # nvcc, which the image lacks (seen on 2026-11-25). All requests use temperature 0 (greedy),
        # so the sampler implementation does not change the output; use vLLM's PyTorch sampler.
        server = subprocess.Popen(command, env={**os.environ, **HF_ENV, 'HF_HUB_OFFLINE': '1',
                                                'VLLM_USE_FLASHINFER_SAMPLER': '0'})
        _wait('http://127.0.0.1:8000/v1/models', 900)
        return server, {'WIPRO_LLM_BACKEND': 'openai', 'WIPRO_LLM_URL': 'http://127.0.0.1:8000',
                        'WIPRO_HF_MODEL': HF_MODEL, 'WIPRO_MODEL_REVISION': HF_REVISION}
    env = {**os.environ, 'OLLAMA_MODELS': '/vol/ollama/models', 'OLLAMA_NUM_PARALLEL': str(WORKERS),
           'OLLAMA_MAX_LOADED_MODELS': '1', 'OLLAMA_KEEP_ALIVE': '-1', 'OLLAMA_HOST': '127.0.0.1:11434'}
    server = subprocess.Popen(['ollama', 'serve'], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    _wait('http://127.0.0.1:11434/api/version', 120)
    return server, {'WIPRO_LLM_BACKEND': 'ollama'}


def _ollama_digest() -> str | None:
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


@app.function(image=image, volumes={'/vol': volume}, timeout=3600, secrets=[])
def prepare() -> str:
    """Put the model into the volume once and check the inputs."""
    for path in (CORPUS, f'{RUN}/plan.json', f'{RUN}/document-type-labels.txt'):
        if not Path(path).is_file():
            raise RuntimeError(f'{path} missing in the volume; upload it first (modal volume put ...).')
    if BACKEND == 'vllm':
        from huggingface_hub import snapshot_download
        os.environ.update(HF_ENV)
        path = snapshot_download(HF_MODEL, revision=HF_REVISION)
        volume.commit()
        return f'ready: {HF_MODEL}@{HF_REVISION[:12]} in {path}; corpus and plan present'
    server, _ = _start_server()
    try:
        if _ollama_digest() != OLLAMA_DIGEST:
            subprocess.run(['ollama', 'pull', MODEL], check=True, env={**os.environ, 'OLLAMA_HOST': '127.0.0.1:11434'})
        if _ollama_digest() != OLLAMA_DIGEST:
            raise RuntimeError(f'{MODEL} digest differs from the local runs ({OLLAMA_DIGEST}).')
        volume.commit()
        return f'ready: {MODEL} {OLLAMA_DIGEST[:12]}; corpus and plan present'
    finally:
        server.terminate()


def _run(command: list[str], env: dict, attempts: int = 1) -> int:
    code = None
    for attempt in range(1, attempts + 1):
        code = subprocess.call(command, cwd='/repo', env=env)
        volume.commit()
        if code == 0:
            break
        print(f'attempt {attempt} ended with {code}: {" ".join(command[2:6])}', flush=True)
    return code


@app.function(image=image, gpu=GPU, volumes={'/vol': volume}, timeout=12 * 3600, max_containers=MAX_CONTAINERS,
              retries=modal.Retries(max_retries=3, initial_delay=30.0))
def run_shards(shards: str, jobs: list[str], workers: int = WORKERS, run: str = RUN, corpus: str = CORPUS) -> dict:
    """Serve the model once and run the given shards (e.g. '1-64') for each job."""
    volume.reload()
    for path in (corpus, f'{run}/plan.json'):
        if not Path(path).is_file():
            raise RuntimeError(f'{path} missing in the volume; upload it first (modal volume put ...).')
    server, backend_env = _start_server()
    stop = threading.Event()
    threading.Thread(target=_committer, args=(stop,), daemon=True).start()
    started = time.time()
    try:
        if BACKEND == 'ollama' and _ollama_digest() != OLLAMA_DIGEST:
            raise RuntimeError('Model missing or different in the volume; run ::prepare first.')
        env = {**os.environ, **backend_env,
               # A restarted container gets a new name, so --takeover may continue its unfinished shards.
               'WIPRO_HOST': f"modal-{GPU.lower()}-{os.environ.get('MODAL_TASK_ID', 'x')[-8:]}"}
        codes = {}
        for job in jobs:
            command = [PYTHON, '/repo/scripts/run_shards.py', 'run', run, '--shards', shards, '--job', job,
                       '--corpus', corpus, '--workers', str(workers), '--takeover']
            # relations: retry documents whose answer was truncated or invalid
            codes[job] = _run(command, env, attempts=3 if job == 'relations' else 1)
        return {'run': run, 'shards': shards, 'codes': codes, 'finished': all(c == 0 for c in codes.values()),
                'seconds': round(time.time() - started, 1), 'gpu': GPU, 'backend': BACKEND, 'workers': workers}
    finally:
        stop.set()
        volume.commit()
        server.terminate()


@app.function(image=image, gpu=GPU, volumes={'/vol': volume}, timeout=4 * 3600)
def validate(workers: int = WORKERS) -> str:
    """Redwood development (gold) for attributes and relations with this backend."""
    volume.reload()
    server, backend_env = _start_server()
    env = {**os.environ, **backend_env, 'WIPRO_HOST': f'modal-{GPU.lower()}-validate'}
    out = f'/vol/validation/{BACKEND}'
    try:
        labels = f'{RUN}/document-type-labels.txt'
        attr = [PYTHON, '/repo/scripts/extract_documents_slm.py', CORPUS, '--model', MODEL, '--no-think',
                '--labels-pack', 'slm-v3-v1', '--gold', GOLD, '--split', 'development', '--labels', labels,
                '--workers', str(workers), '--output', f'{out}/dev/candidates.jsonl']
        codes = {'attributes': _run(attr, env)}
        import json
        ids = sorted(json.loads(p.read_text())['doc_id'] for p in Path(GOLD).glob('*.json')
                     if json.loads(p.read_text()).get('split') == 'development')
        rel = [PYTHON, '-m', 'wipro.cli', 'extract-relations', CORPUS, '--model', MODEL, '--no-think', '--resume',
               '--workers', str(workers), '--output', f'{out}/dev/relations.jsonl']
        for doc_id in ids:
            rel += ['--doc-id', doc_id]
        codes['relations'] = _run(rel, env, attempts=2)
        score = subprocess.run([PYTHON, '/repo/scripts/score_extraction.py', f'{out}/dev/candidates.jsonl', GOLD,
                                '--split', 'development', '--out', f'{out}/dev/score.json'],
                               cwd='/repo', capture_output=True, text=True)
        volume.commit()
        return f'{codes}\n{score.stdout[-3000:]}'
    finally:
        server.terminate()


@app.function(image=image, volumes={'/vol': volume}, timeout=600)
def remote_status(run: str = RUN) -> str:
    volume.reload()
    return subprocess.run([PYTHON, '/repo/scripts/run_shards.py', 'status', run], cwd='/repo',
                          capture_output=True, text=True).stdout


def _split(indices: list[int], parts: int) -> list[str]:
    size = -(-len(indices) // parts)
    groups = [indices[i:i + size] for i in range(0, len(indices), size)]
    return [','.join(str(i) for i in g) for g in groups]


@app.local_entrypoint()
def main(shards: str = '1-256', containers: int = 4, jobs: str = 'attributes,relations', workers: int = WORKERS,
         run: str = RUN_NAME, corpus: str = CORPUS):
    import sys
    sys.path.insert(0, str(REPO / 'scripts'))
    from run_shards import parse_ranges
    indices = parse_ranges(shards, 256)
    job_list = [j for j in jobs.split(',') if j]
    groups = _split(indices, min(containers, MAX_CONTAINERS))
    print(f'{len(indices)} shards, jobs {job_list}, {len(groups)} {GPU} container(s) ({BACKEND}), '
          f'{workers} parallel requests each, run {run}, corpus {corpus}.')
    results = list(run_shards.starmap([(g, job_list, workers, f'/vol/runs/{run}', corpus) for g in groups],
                                      order_outputs=False,
                                      return_exceptions=True))
    failed = [r for r in results if not isinstance(r, dict) or not r.get('finished')]
    for r in failed:
        print('NOT FINISHED:', r)
    print(f'{len(results) - len(failed)}/{len(results)} containers finished. Run the same command again for the rest.')


@app.local_entrypoint()
def status(run: str = RUN_NAME):
    print(remote_status.remote(f'/vol/runs/{run}'))
