import importlib.util
import json
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location('bootstrap_retrieval', Path(__file__).parents[1] / 'scripts' / 'bootstrap_retrieval.py')
br = importlib.util.module_from_spec(spec)
spec.loader.exec_module(br)


def write_run(folder: Path, recalls: dict, muss=None):
    folder.mkdir(parents=True)
    rows = [{'query_id': q, 'metrics': {'recall_at_5': r, 'mrr_at_5': r, 'relevant_documents': 1 if r is not None else 0}}
            for q, r in recalls.items()]
    rows.append({'summary': {}})
    (folder / 'retrieval.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')
    if muss:
        per = [{'query_id': q, 'recall': m, 'zeitlich': z, 'fachlich': 0} for q, (m, z) in muss.items()]
        (folder / 'testkatalog.json').write_text(json.dumps({'per_query': per}), encoding='utf-8')
    return folder / 'retrieval.jsonl'


def test_family_clusters_and_paired_differences(tmp_path):
    qs = ['Z1-GPU-NFC-01', 'Z1-GPU-NFC-02', 'Z2-CUS-HALV-01', 'F-SLA-MARI-03']
    a = br.load_run(write_run(tmp_path / 'a', dict.fromkeys(qs, 0.5), {q: (0.5, 1) for q in qs}))
    b = br.load_run(write_run(tmp_path / 'b', dict.fromkeys(qs, 1.0), {q: (1.0, 0) for q in qs}))
    result = br.bootstrap({'a': a, 'b': b}, 'family', 'a', resamples=200)
    assert result['clusters'] == 3 and result['questions'] == 4
    d = result['metrics']['recall_at_5']['differences']['b - a']
    assert d['difference'] == pytest.approx(0.5) and d['interval'] == [pytest.approx(0.5)] * 2 and d['share_le_0'] == 0
    inv = result['metrics']['invalid_doc']['differences']['b - a']
    assert inv['difference'] == pytest.approx(-1.0)


def test_questions_without_labels_are_left_out(tmp_path):
    a = br.load_run(write_run(tmp_path / 'a', {'qst_0001': 1.0, 'qst_0002': None}))
    result = br.bootstrap({'a': a}, 'question', 'a', resamples=50)
    assert result['metrics']['recall_at_5']['runs']['a']['mean'] == 1.0
    assert 'muss_recall' not in result['metrics']


def test_unpaired_runs_and_unknown_family_are_rejected(tmp_path):
    a = br.load_run(write_run(tmp_path / 'a', {'Z1-GPU-NFC-01': 1.0}))
    b = br.load_run(write_run(tmp_path / 'b', {'Z1-GPU-NFC-02': 1.0}))
    with pytest.raises(ValueError, match='not paired'):
        br.bootstrap({'a': a, 'b': b}, 'family', 'a', resamples=10)
    with pytest.raises(ValueError, match='no Redwood family'):
        br.bootstrap({'q': br.load_run(write_run(tmp_path / 'q', {'qst_0001': 1.0}))}, 'family', 'q', resamples=10)
