import importlib.util
import json
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location('check_answer_config',
                                              Path(__file__).parents[1] / 'scripts' / 'check_answer_config.py')
cac = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cac)

FROZEN = cac.FROZEN_CONFIG_ID


def answer(config=FROZEN, **extra):
    return {'answer': 'A [S1].', 'answer_config_id': config, 'done_reason': 'stop', 'chunks_used': cac.MAX_CHUNKS,
            'without_citation': False, 'invalid_citations': [], **extra}


def run(tmp_path, answers, name='retrieval.jsonl'):
    path = tmp_path / name
    rows = [{'query_id': f'Q{i}', 'answer': a} for i, a in enumerate(answers)] + [{'summary': {'variant': 'v3'}}]
    path.write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')
    return str(path)


def test_frozen_config_passes(tmp_path):
    assert cac.check_run(run(tmp_path, [answer(), answer()]))


def test_other_config_fails_without_own_config(tmp_path):
    assert not cac.check_run(run(tmp_path, [answer(), answer('own')]))
    assert not cac.check_run(run(tmp_path, [answer('own'), answer('own')]))


def test_uniform_own_config_passes(tmp_path):                           # V3-G with --version-context (E53)
    assert cac.check_run(run(tmp_path, [answer('own'), answer('own')]), own_config=True)


@pytest.mark.parametrize('configs', [('own', 'other'), ('own', FROZEN), (FROZEN, FROZEN), (None, None)])
def test_own_config_must_be_uniform_and_differ_from_e50(tmp_path, configs):
    assert not cac.check_run(run(tmp_path, [answer(c) for c in configs]), own_config=True)


@pytest.mark.parametrize('own', [False, True])
def test_missing_answers_fail(tmp_path, own):
    config = 'own' if own else FROZEN
    assert not cac.check_run(run(tmp_path, [answer(config), None]), own_config=own)
    assert not cac.check_run(run(tmp_path, [None, None], name='leer.jsonl'), own_config=own)


def test_technical_failures_are_counted_but_do_not_fail(tmp_path, capsys):
    assert cac.check_run(run(tmp_path, [answer(), answer(answer=None, done_reason='length', chunks_used=3)]))
    out = capsys.readouterr().out
    assert 'technischer_fehler 1' in out and 'abgeschnitten 1' in out and 'weniger_als_5_chunks 1' in out


def test_main_exit_code(tmp_path):
    ok, bad = run(tmp_path, [answer('own')], 'a.jsonl'), run(tmp_path, [answer('own'), answer('x')], 'b.jsonl')
    assert cac.main(['--own-config', ok]) == 0
    assert cac.main(['--own-config', ok, bad]) == 1
    assert cac.main([ok]) == 1
