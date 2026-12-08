"""Sharding across machines, parallel Ollama calls, resume and merge, without Ollama."""
import importlib.util
import json
from pathlib import Path
import sys
import threading
import time

import httpx
import pytest

from wipro.extraction_import import ExtractionRun
from wipro.relation_extraction import extract_to_file
from wipro.relation_resolution import RelationRun
from wipro.sharding import in_shard, merge_runs, parse_shard, run_parallel, shard_of

RealClient = httpx.Client   # tests patch httpx.Client for the script; fake servers use the real one
DOC_IDS = [f'doc-{i:03d}' for i in range(40)]


def script(name):
    path = Path(__file__).parents[1] / 'scripts' / f'{name}.py'
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_corpus(path, doc_ids=DOC_IDS):
    path.write_text(''.join(json.dumps({'doc_id': d, 'text': f'AGREEMENT {d}\nSupplier: Acme Ltd'}) + '\n'
                            for d in doc_ids), encoding='utf-8')
    return path


def ollama(content_for, digest='test-revision'):
    """Fake Ollama; content_for(user_message) -> answer string. Tracks concurrent requests."""
    state = {'calls': 0, 'active': 0, 'max_active': 0}
    lock = threading.Lock()

    def handler(request):
        if request.url.path == '/api/tags':
            return httpx.Response(200, json={'models': [{'name': 'test-model', 'digest': digest}]})
        if request.url.path == '/api/version':
            return httpx.Response(200, json={'version': 'test-runtime'})
        body = json.loads(request.content)
        with lock:
            state['calls'] += 1
            state['active'] += 1
            state['max_active'] = max(state['max_active'], state['active'])
        time.sleep(0.01)
        with lock:
            state['active'] -= 1
        return httpx.Response(200, json={'message': {'content': content_for(body['messages'][-1]['content'])},
                                         'done_reason': 'stop'})
    return RealClient(base_url='http://test', transport=httpx.MockTransport(handler)), state


# --- shard assignment and parallel helper ---------------------------------------------------

def test_every_document_lands_in_exactly_one_of_four_shards():
    shards = [(i, 4) for i in range(1, 5)]
    for doc_id in DOC_IDS:
        assert sum(in_shard(doc_id, s) for s in shards) == 1
    sizes = [sum(in_shard(d, s) for d in DOC_IDS) for s in shards]
    assert all(sizes) and sum(sizes) == len(DOC_IDS)


def test_shard_assignment_is_fixed_across_machines():
    # Pinned values: changing the hash would silently re-split a running 4-machine job.
    assert [shard_of(d, 4) for d in ('d1', 'doc-000', 'EnterpriseRAG-123')] == [3, 4, 1]


@pytest.mark.parametrize('value', ['0/4', '5/4', '1-4', 'x', '1/0'])
def test_invalid_shard_is_rejected(value):
    with pytest.raises(ValueError):
        parse_shard(value)


def test_parallel_limits_calls_in_flight_and_returns_everything():
    lock, state = threading.Lock(), {'active': 0, 'max': 0}

    def work(n):
        with lock:
            state['active'] += 1
            state['max'] = max(state['max'], state['active'])
        time.sleep(0.01)
        with lock:
            state['active'] -= 1
        return n * n
    results = dict(run_parallel(range(20), work, 4))
    assert results == {n: n * n for n in range(20)}
    assert 1 < state['max'] <= 4


def test_parallel_error_keeps_finished_results_and_stops():
    started = []

    def work(n):
        started.append(n)
        if n == 2:
            raise RuntimeError('boom')
        time.sleep(0.02)
        return n
    seen = []
    with pytest.raises(RuntimeError, match='boom'):
        for item, _ in run_parallel(range(100), work, 3):
            seen.append(item)
    assert 2 not in seen and len(started) < 100


# --- attribute extraction on four machines -----------------------------------------------

def attribute_answer(_):
    return json.dumps({'document_type': [{'label': 'agreement', 'text': 'AGREEMENT'}],
                       'supplier_name': [{'text': 'Acme Ltd'}]})


def run_attributes(module, monkeypatch, client, corpus, labels, output, *extra):
    monkeypatch.setattr(module.httpx, 'Client', lambda **kwargs: client)
    monkeypatch.setattr(sys, 'argv', ['extract_documents_slm.py', str(corpus), '--model', 'test-model',
                                      '--all-documents', '--labels', str(labels),
                                      '--labels-pack', 'slm-v3-v1', '--output', str(output), *extra])
    module.main()


def test_four_attribute_shards_run_in_parallel_and_merge_into_one_importable_run(tmp_path, monkeypatch):
    module = script('extract_documents_slm')
    corpus = write_corpus(tmp_path / 'corpus.jsonl')
    labels = tmp_path / 'labels.txt'
    labels.write_text('agreement\n', encoding='utf-8', newline='')
    outputs = []
    for index in range(1, 5):
        client, state = ollama(attribute_answer)
        output = tmp_path / f's{index}' / 'candidates.jsonl'
        run_attributes(module, monkeypatch, client, corpus, labels, output,
                       '--shard', f'{index}/4', '--workers', '3')
        manifest = json.loads(output.with_suffix('.manifest.json').read_text(encoding='utf-8'))
        ids = [json.loads(line)['doc_id'] for line in output.read_text(encoding='utf-8').splitlines()]
        assert manifest['shard'] == f'{index}/4' and manifest['workers'] == 3
        assert manifest['documents'] == len(ids) == state['calls']
        assert all(in_shard(d, (index, 4)) for d in ids)
        assert manifest['stats']['windows'] == len(ids)
        assert state['max_active'] > 1
        outputs.append(output)

    merged = tmp_path / 'full' / 'candidates.jsonl'
    summary = merge_runs(outputs, merged)
    assert summary == {'documents': 40, 'shards': 4, 'output': str(merged), 'ollama_versions': ['test-runtime']}
    run = ExtractionRun.load(merged)
    assert sorted(run.rows) == DOC_IDS
    manifest = json.loads(merged.with_suffix('.manifest.json').read_text(encoding='utf-8'))
    assert manifest['shard'] is None and len(manifest['merged_from']) == 4
    assert manifest['stats']['windows'] == 40
    assert len(merged.with_suffix('.raw.jsonl').read_text(encoding='utf-8').splitlines()) == 40


def test_attribute_resume_refuses_a_different_shard(tmp_path, monkeypatch):
    module = script('extract_documents_slm')
    corpus = write_corpus(tmp_path / 'corpus.jsonl')
    labels = tmp_path / 'labels.txt'
    labels.write_text('agreement\n', encoding='utf-8', newline='')
    output = tmp_path / 'candidates.jsonl'
    client, _ = ollama(attribute_answer)
    run_attributes(module, monkeypatch, client, corpus, labels, output, '--shard', '1/4')
    with pytest.raises(SystemExit):
        run_attributes(module, monkeypatch, client, corpus, labels, output, '--shard', '2/4')


# --- relation extraction: resume, shards, merge --------------------------------------------

def relation_answer(_):
    return json.dumps({'relations': []})


def test_relation_resume_retries_only_incomplete_documents(tmp_path):
    corpus = write_corpus(tmp_path / 'corpus.jsonl', DOC_IDS[:6])
    output = tmp_path / 'run' / 'relations.jsonl'
    broken, _ = ollama(lambda text: 'not JSON' if 'doc-002' in text else relation_answer(text))
    with pytest.raises(ValueError, match='--resume'):
        extract_to_file(corpus, output, model='test-model', client=broken, workers=3)
    with pytest.raises(ValueError, match='Incomplete'):
        RelationRun.load(output)
    with pytest.raises(ValueError, match='already exists'):
        extract_to_file(corpus, output, model='test-model', client=broken)

    fixed, state = ollama(relation_answer)
    assert extract_to_file(corpus, output, model='test-model', client=fixed, resume=True)['complete']
    assert state['calls'] == 1                       # only doc-002 again
    run = RelationRun.load(output)
    assert sorted(run.rows) == DOC_IDS[:6]
    assert len(output.with_suffix('.raw.jsonl').read_text(encoding='utf-8').splitlines()) == 6


def test_relation_resume_refuses_a_changed_configuration(tmp_path):
    corpus = write_corpus(tmp_path / 'corpus.jsonl', DOC_IDS[:4])
    output = tmp_path / 'run' / 'relations.jsonl'
    client, _ = ollama(relation_answer)
    extract_to_file(corpus, output, model='test-model', client=client)
    with pytest.raises(ValueError, match='num_predict|options'):
        extract_to_file(corpus, output, model='test-model', client=client, resume=True, num_predict=99)
    other_model, _ = ollama(relation_answer, digest='other-revision')
    with pytest.raises(ValueError, match='model_digest'):
        extract_to_file(corpus, output, model='test-model', client=other_model, resume=True)


def test_relation_resume_drops_a_truncated_last_line(tmp_path):
    corpus = write_corpus(tmp_path / 'corpus.jsonl', DOC_IDS[:4])
    output = tmp_path / 'run' / 'relations.jsonl'
    client, _ = ollama(relation_answer)
    extract_to_file(corpus, output, model='test-model', client=client)
    lines = output.read_text(encoding='utf-8').splitlines()
    output.write_text('\n'.join(lines[:3]) + '\n' + lines[3][:20], encoding='utf-8', newline='')   # crash mid-write
    again, state = ollama(relation_answer)
    extract_to_file(corpus, output, model='test-model', client=again, resume=True)
    assert state['calls'] == 1 and sorted(RelationRun.load(output).rows) == DOC_IDS[:4]


def test_four_relation_shards_merge_into_one_syncable_run(tmp_path):
    corpus = write_corpus(tmp_path / 'corpus.jsonl')
    outputs = []
    for index in range(1, 5):
        client, _ = ollama(relation_answer)
        output = tmp_path / f's{index}' / 'relations.jsonl'
        extract_to_file(corpus, output, model='test-model', client=client, shard=(index, 4), workers=4)
        outputs.append(output)
    merged = tmp_path / 'full' / 'relations.jsonl'
    merge_runs(outputs, merged)
    run = RelationRun.load(merged)
    assert sorted(run.rows) == DOC_IDS


def test_merge_refuses_missing_shards_and_mismatching_models(tmp_path):
    corpus = write_corpus(tmp_path / 'corpus.jsonl')
    outputs = []
    for index in range(1, 5):
        client, _ = ollama(relation_answer, digest='other-revision' if index == 4 else 'test-revision')
        output = tmp_path / f's{index}' / 'relations.jsonl'
        extract_to_file(corpus, output, model='test-model', client=client, shard=(index, 4))
        outputs.append(output)
    with pytest.raises(ValueError, match='exactly once'):
        merge_runs(outputs[:3] + [outputs[0]], tmp_path / 'a' / 'relations.jsonl')
    with pytest.raises(ValueError, match='model_digest'):
        merge_runs(outputs, tmp_path / 'b' / 'relations.jsonl')


# --- interrupt, resume and moving shards between devices ------------------------------------

def interrupt_after(calls, answer):
    count = {'n': 0}

    def content_for(text):
        count['n'] += 1
        if count['n'] > calls:
            raise KeyboardInterrupt
        return answer(text)
    return content_for


def labels_file(tmp_path):
    labels = tmp_path / 'labels.txt'
    labels.write_text('agreement\n', encoding='utf-8', newline='')
    return labels


def segments(output):
    return [json.loads(l) for l in output.with_suffix('.segments.jsonl').read_text(encoding='utf-8').splitlines()]


def test_attribute_run_can_be_interrupted_and_continued(tmp_path, monkeypatch):
    module = script('extract_documents_slm')
    corpus = write_corpus(tmp_path / 'corpus.jsonl', DOC_IDS[:10])
    labels, output = labels_file(tmp_path), tmp_path / 'run' / 'candidates.jsonl'
    client, _ = ollama(interrupt_after(4, attribute_answer))
    with pytest.raises(SystemExit) as stop:
        run_attributes(module, monkeypatch, client, corpus, labels, output)
    assert stop.value.code == 130
    assert len(output.read_text(encoding='utf-8').splitlines()) == 4
    assert not output.with_suffix('.manifest.json').exists()       # not finished, merge refuses it
    assert not output.with_suffix('.lock.json').exists()
    assert segments(output)[0]['status'] == 'interrupted'

    client, state = ollama(attribute_answer)
    run_attributes(module, monkeypatch, client, corpus, labels, output)
    assert state['calls'] == 6
    manifest = json.loads(output.with_suffix('.manifest.json').read_text(encoding='utf-8'))
    assert [s['status'] for s in manifest['segments']] == ['interrupted', 'finished']
    assert [s['documents'] for s in manifest['segments']] == [4, 6]
    assert manifest['stats']['windows'] == 10 and manifest['documents'] == 10
    assert sorted(ExtractionRun.load(output).rows) == DOC_IDS[:10]


def test_attribute_resume_repairs_a_crash_during_a_write(tmp_path, monkeypatch):
    module = script('extract_documents_slm')
    corpus = write_corpus(tmp_path / 'corpus.jsonl', DOC_IDS[:5])
    labels, output = labels_file(tmp_path), tmp_path / 'run' / 'candidates.jsonl'
    client, _ = ollama(attribute_answer)
    run_attributes(module, monkeypatch, client, corpus, labels, output)
    output.with_suffix('.manifest.json').unlink()
    lines = output.read_text(encoding='utf-8').splitlines()
    raw = output.with_suffix('.raw.jsonl').read_text(encoding='utf-8').splitlines()
    output.write_text('\n'.join(lines[:4]) + '\n' + lines[4][:30], encoding='utf-8', newline='')          # power loss mid-line
    output.with_suffix('.raw.jsonl').write_text('\n'.join(raw[:3]) + '\n', encoding='utf-8', newline='')   # 4th row has no raw answer
    client, state = ollama(attribute_answer)
    run_attributes(module, monkeypatch, client, corpus, labels, output)
    assert state['calls'] == 2
    assert sorted(ExtractionRun.load(output).rows) == DOC_IDS[:5]


def test_shard_moves_to_another_device_only_with_takeover(tmp_path, monkeypatch):
    module = script('extract_documents_slm')
    corpus = write_corpus(tmp_path / 'corpus.jsonl', DOC_IDS[:8])
    labels, output = labels_file(tmp_path), tmp_path / 'shard' / 'candidates.jsonl'
    monkeypatch.setenv('WIPRO_HOST', 'laptop')
    client, _ = ollama(interrupt_after(3, attribute_answer))
    with pytest.raises(SystemExit):
        run_attributes(module, monkeypatch, client, corpus, labels, output)
    # The laptop crashed hard: its lock stays behind with a process that no longer exists.
    output.with_suffix('.lock.json').write_text(json.dumps({'host': 'laptop', 'pid': 999999999}), encoding='utf-8', newline='')

    monkeypatch.setenv('WIPRO_HOST', 'desktop')
    client, state = ollama(attribute_answer)
    with pytest.raises(SystemExit):
        run_attributes(module, monkeypatch, client, corpus, labels, output)
    assert state['calls'] == 0
    run_attributes(module, monkeypatch, client, corpus, labels, output, '--takeover')
    manifest = json.loads(output.with_suffix('.manifest.json').read_text(encoding='utf-8'))
    assert manifest['hosts'] == ['desktop', 'laptop'] and state['calls'] == 5


def test_same_device_refuses_a_second_process_on_one_shard(tmp_path, monkeypatch):
    import os
    module = script('extract_documents_slm')
    corpus = write_corpus(tmp_path / 'corpus.jsonl', DOC_IDS[:3])
    labels, output = labels_file(tmp_path), tmp_path / 'shard' / 'candidates.jsonl'
    monkeypatch.setenv('WIPRO_HOST', 'laptop')
    output.parent.mkdir()
    output.with_suffix('.lock.json').write_text(json.dumps({'host': 'laptop', 'pid': os.getppid()}), encoding='utf-8', newline='')
    client, state = ollama(attribute_answer)
    with pytest.raises(SystemExit):
        run_attributes(module, monkeypatch, client, corpus, labels, output, '--takeover')
    assert state['calls'] == 0


def test_resume_on_a_device_with_another_model_revision_is_refused(tmp_path, monkeypatch):
    module = script('extract_documents_slm')
    corpus = write_corpus(tmp_path / 'corpus.jsonl', DOC_IDS[:6])
    labels, output = labels_file(tmp_path), tmp_path / 'shard' / 'candidates.jsonl'
    client, _ = ollama(interrupt_after(2, attribute_answer))
    with pytest.raises(SystemExit):
        run_attributes(module, monkeypatch, client, corpus, labels, output)
    other, state = ollama(attribute_answer, digest='other-revision')
    with pytest.raises(SystemExit):
        run_attributes(module, monkeypatch, other, corpus, labels, output)
    assert state['calls'] == 0


def test_relation_run_can_be_interrupted_and_taken_over(tmp_path, monkeypatch):
    corpus = write_corpus(tmp_path / 'corpus.jsonl', DOC_IDS[:6])
    output = tmp_path / 'shard' / 'relations.jsonl'
    monkeypatch.setenv('WIPRO_HOST', 'laptop')
    client, _ = ollama(interrupt_after(2, relation_answer))
    with pytest.raises(KeyboardInterrupt):
        extract_to_file(corpus, output, model='test-model', client=client)
    assert segments(output)[0]['status'] == 'interrupted'
    output.with_suffix('.lock.json').write_text(json.dumps({'host': 'laptop', 'pid': 999999999}), encoding='utf-8', newline='')
    monkeypatch.setenv('WIPRO_HOST', 'desktop')
    client, state = ollama(relation_answer)
    with pytest.raises(ValueError, match='takeover'):
        extract_to_file(corpus, output, model='test-model', client=client, resume=True)
    extract_to_file(corpus, output, model='test-model', client=client, resume=True, takeover=True)
    assert state['calls'] == 4
    run = RelationRun.load(output)
    assert sorted(run.rows) == DOC_IDS[:6]
    assert json.loads(output.with_suffix('.manifest.json').read_text(encoding='utf-8'))['hosts'] == ['desktop', 'laptop']


# --- the shard runner end to end, with a fake Ollama HTTP server -----------------------------

@pytest.fixture
def fake_ollama_server():
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, payload):
            body = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == '/api/tags':
                self._send({'models': [{'name': 'test-model', 'digest': 'test-revision'}]})
            else:
                self._send({'version': 'test-runtime'})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            content = (relation_answer(None) if 'relations' in body['format'].get('properties', {})
                       else attribute_answer(None))
            self._send({'message': {'content': content}, 'done_reason': 'stop', 'done': True})

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f'http://127.0.0.1:{server.server_address[1]}'
    server.shutdown()


def test_runner_splits_work_across_devices_and_merges(tmp_path, fake_ollama_server):
    import os
    import subprocess
    runner = Path(__file__).parents[1] / 'scripts' / 'run_shards.py'
    corpus = write_corpus(tmp_path / 'corpus.jsonl', DOC_IDS[:12])
    labels = labels_file(tmp_path)
    run = tmp_path / 'full'

    def call(*args, host='laptop'):
        env = {**os.environ, 'WIPRO_HOST': host}
        return subprocess.run([sys.executable, str(runner), *args], capture_output=True, text=True, env=env,
                              timeout=300)

    init = call('init', str(run), '--corpus', str(corpus), '--labels', str(labels), '--shards', '3',
                '--model', 'test-model', '--device', 'gpu=1-2', '--device', 'cpu=3')
    assert init.returncode == 0, init.stderr
    first = call('run', str(run), '--device', 'gpu', '--ollama-url', fake_ollama_server)
    assert first.returncode == 0, first.stderr + first.stdout
    # Device "cpu" is not available: its shard runs on another device instead.
    moved = call('run', str(run), '--shards', '3', '--ollama-url', fake_ollama_server, host='desktop')
    assert moved.returncode == 0, moved.stderr + moved.stdout
    again = call('run', str(run), '--device', 'gpu', '--ollama-url', fake_ollama_server)
    assert again.stdout.count('finished, skipped') == 4
    status = call('status', str(run))
    assert status.stdout.count('fertig') == 6, status.stdout
    for job, name in (('attributes', 'candidates.jsonl'), ('relations', 'relations.jsonl')):
        merged = call('merge', str(run), '--job', job)
        assert merged.returncode == 0, merged.stderr
        output = run / job / 'merged' / name
        loaded = ExtractionRun.load(output) if job == 'attributes' else RelationRun.load(output)
        assert sorted(loaded.rows) == DOC_IDS[:12]

    summary = subprocess.run([sys.executable, str(runner.with_name('summarize_extraction_run.py')), str(run),
                              '--corpus', str(corpus), '--out', str(run / 'report')],
                             capture_output=True, text=True, timeout=120)
    assert summary.returncode == 0, summary.stderr
    report = json.loads((run / 'report.json').read_text(encoding='utf-8'))
    for job in ('attributes', 'relations'):
        data = report['jobs'][job]
        assert data['finished_shards'] == 3 and data['documents_done'] == 12
        assert set(data['devices']) == {'laptop', 'desktop'}
        assert sum(d['documents'] for d in data['devices'].values()) == 12
    assert report['jobs']['attributes']['by_value'] == {'document_type': 12, 'supplier_name': 12}
    assert '| laptop |' in (run / 'report.md').read_text(encoding='utf-8')


def test_code_hash_ignores_windows_line_endings(tmp_path):
    from wipro.sharding import code_sha256
    unix, windows = tmp_path / 'unix.py', tmp_path / 'windows.py'
    unix.write_bytes(b'x = 1\nprint(x)\n')
    windows.write_bytes(b'x = 1\r\nprint(x)\r\n')
    assert code_sha256(unix) == code_sha256(windows)
    windows.write_bytes(b'x = 2\r\nprint(x)\r\n')
    assert code_sha256(unix) != code_sha256(windows)


def test_runner_resumes_automatically_after_a_failed_request(tmp_path):
    import os
    import subprocess
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    calls = {'chat': 0}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, payload, status=200):
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == '/api/tags':
                self._send({'models': [{'name': 'test-model', 'digest': 'test-revision'}]})
            else:
                self._send({'version': 'test-runtime'})

        def do_POST(self):
            self.rfile.read(int(self.headers['Content-Length']))
            calls['chat'] += 1
            if calls['chat'] == 3:            # one failing model request in the middle of the shard
                self._send({'error': 'model runner crashed'}, status=500)
                return
            self._send({'message': {'content': attribute_answer(None)}, 'done_reason': 'stop', 'done': True})

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f'http://127.0.0.1:{server.server_address[1]}'
    runner = Path(__file__).parents[1] / 'scripts' / 'run_shards.py'
    corpus = write_corpus(tmp_path / 'corpus.jsonl', DOC_IDS[:6])
    labels = labels_file(tmp_path)
    run = tmp_path / 'run'
    env = {**os.environ, 'WIPRO_HOST': 'laptop'}
    try:
        init = subprocess.run([sys.executable, str(runner), 'init', str(run), '--corpus', str(corpus), '--labels',
                               str(labels), '--shards', '1', '--model', 'test-model', '--jobs', 'attributes'],
                              capture_output=True, text=True, env=env, timeout=120)
        assert init.returncode == 0, init.stderr
        result = subprocess.run([sys.executable, str(runner), 'run', str(run), '--shards', '1', '--ollama-url', url,
                                 '--retries', '2', '--retry-wait', '0', '--timeout', '30'],
                                capture_output=True, text=True, env=env, timeout=300)
        assert result.returncode == 0, result.stdout + result.stderr
        assert 'attempt 1 ended' in result.stdout
        output = run / 'attributes' / 'shard-01-of-01' / 'candidates.jsonl'
        assert sorted(ExtractionRun.load(output).rows) == DOC_IDS[:6]
        statuses = [s['status'] for s in segments(output)]
        assert statuses[0].startswith('error') and statuses[-1] == 'finished'
    finally:
        server.shutdown()
