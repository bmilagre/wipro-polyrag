import csv
import importlib.util
import json
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location('answer_rating', Path(__file__).parents[1] / 'scripts' / 'answer_rating.py')
ar = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ar)

QUESTIONS = [
    {'query_id': 'Z1-01', 'query': 'When does it end?', 'expected_answer': '2026-04-30', 'klasse': 'Z1',
     'answer_facts': ['The answer must state 2026-04-30.']},
    {'query_id': 'W-01', 'query': 'Does the invoice match?', 'expected_answer': 'No', 'klasse': 'W', 'answer_facts': []},
]


def record(qid, text, failure=None):
    answer = ({'answer': None, 'technical_failure': failure} if failure else
              {'answer': text, 'sources': [{'label': 'S1', 'doc_id': 'd', 'chunk_id': 'c1'}], 'cited': ['S1'],
               'invalid_citations': [], 'without_citation': False})
    return {'query_id': qid, 'hits': [{'chunk_id': 'c1', 'doc_id': 'd', 'chunk_text': 'Term ends 2026-04-30.'}],
            'answer': answer}


@pytest.fixture
def sheet(tmp_path):
    q = tmp_path / 'fragen.jsonl'
    q.write_text('\n'.join(json.dumps(x) for x in QUESTIONS), encoding='utf-8')
    v1 = tmp_path / 'v1.jsonl'
    v1.write_text('\n'.join(json.dumps(r) for r in [record('Z1-01', 'It ends 2026-12-31 [S1].'),
                                                     record('W-01', '', failure='ReadTimeout: x'),
                                                     {'summary': {'recall_at_5': 0.5}}]), encoding='utf-8')
    v3 = tmp_path / 'v3.jsonl'
    v3.write_text('\n'.join(json.dumps(r) for r in [record('Z1-01', 'It ends 2026-04-30 [S1].'),
                                                     record('W-01', 'The sources do not say.')]), encoding='utf-8')
    out = tmp_path / 'bewertung'
    meta = ar.make_sheet(ar._questions(q), [('v1', v1), ('v3', v3)], out, seed=0)
    return tmp_path, q, out, meta


def fill(path, rows):
    with open(path, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f, delimiter=';')
        w.writerow(ar.FIELDS)
        w.writerows(rows)


def ratings_for(meta, by_answer):
    """Rows keyed by (run, query_id) -> (korrektheit, quellenstuetzung, enthaltung)."""
    return [[b, *by_answer[(i['run'], i['query_id'])], ''] for b, i in meta['items'].items()]


def test_sheet_is_blind_and_counts_technical_failures(sheet):
    _, _, out, meta = sheet
    assert len(meta['items']) == 3 and len(meta['technical_failures']) == 1
    assert meta['technical_failures'][0]['run'] == 'v1' and meta['technical_failures'][0]['query_id'] == 'W-01'
    text = (out / 'bogen.md').read_text(encoding='utf-8')
    assert 'v1' not in text and 'v3' not in text            # no variant label in the sheet
    assert 'Term ends 2026-04-30.' in text and '(zitiert)' in text
    with open(out / 'bewertung.csv', encoding='utf-8-sig') as f:
        assert [r[0] for r in csv.reader(f, delimiter=';')][1:] == list(meta['items'])


def test_shuffle_is_deterministic(sheet, tmp_path):
    root, q, _, meta = sheet
    again = ar.make_sheet(ar._questions(q), [('v1', root / 'v1.jsonl'), ('v3', root / 'v3.jsonl')], tmp_path / 'x', seed=0)
    assert again['items'] == meta['items']


def test_evaluation_rates_against_all_intended_questions(sheet):
    root, q, out, meta = sheet
    fill(root / 'a.csv', ratings_for(meta, {('v1', 'Z1-01'): ('0', '2', ''), ('v3', 'Z1-01'): ('2', '2', ''),
                                            ('v3', 'W-01'): ('', '', 'unnoetig')}))
    assert ar.main(['auswerten', str(out / 'schluessel.json'), '--questions', str(q), '--bewertung', str(root / 'a.csv'),
                    '--out', str(root / 'e.json')]) == 0
    result = json.loads((root / 'e.json').read_text(encoding='utf-8'))['ergebnis']
    assert result['v3']['alle']['erfolg'] == 1 and result['v3']['alle']['erfolgsquote'] == 0.5
    assert result['v3']['alle']['enthaltung_unnoetig'] == 1
    assert result['v1']['alle']['technischer_ausfall'] == 1 and result['v1']['alle']['erfolgsquote'] == 0


def test_invalid_or_missing_ratings_are_rejected(sheet):
    root, _, _, meta = sheet
    blind = list(meta['items'])
    fill(root / 'bad.csv', [[blind[0], '3', '2', '', ''], [blind[1], '1', '1', 'berechtigt', '']])
    with pytest.raises(ValueError) as err:
        ar.read_ratings(root / 'bad.csv', meta['items'])
    message = str(err.value)
    assert 'müssen 0, 1 oder 2' in message and 'keine Punkte' in message and f'{blind[2]}: fehlt' in message


def test_two_raters_need_a_consensus(sheet):
    root, q, out, meta = sheet
    base = {('v1', 'Z1-01'): ('0', '2', ''), ('v3', 'Z1-01'): ('2', '2', ''), ('v3', 'W-01'): ('', '', 'unnoetig')}
    other = {**base, ('v1', 'Z1-01'): ('1', '2', '')}
    fill(root / 'a.csv', ratings_for(meta, base))
    fill(root / 'b.csv', ratings_for(meta, other))
    args = ['auswerten', str(out / 'schluessel.json'), '--questions', str(q),
            '--bewertung', str(root / 'a.csv'), '--bewertung', str(root / 'b.csv')]
    assert ar.main(args) == 1
    first, second = (ar.read_ratings(root / n, meta['items']) for n in ('a.csv', 'b.csv'))
    report = ar.agreement(first, second)
    assert len(report['abweichungen']) == 1 and report['korrektheit']['gleich'] == 0.5
    assert ar.main(args + ['--konsens', str(root / 'a.csv')]) == 0


def test_weighted_kappa():
    assert ar.weighted_kappa([(0, 0), (1, 1), (2, 2)]) == 1
    assert ar.weighted_kappa([(0, 2), (2, 0)]) < 0
    assert ar.weighted_kappa([]) is None


# --- Stichprobe (E56) ---------------------------------------------------------------------------

def test_allocate_gives_every_stratum_one_and_the_rest_by_largest_remainder():
    sizes = {'Z2': 100, 'Z3': 28, 'Z1': 25, 'F': 19, 'K': 18, 'W': 6}
    assert ar.allocate(sizes, 10) == {'Z2': 3, 'Z3': 2, 'Z1': 2, 'F': 1, 'K': 1, 'W': 1}
    erag = {'basic': 175, 'semantic': 125, 'intra_document_reasoning': 40, 'project_related': 40,
            'constrained': 30, 'conflicting_info': 20, 'completeness': 20, 'miscellaneous': 20,
            'info_not_found': 20, 'high_level': 10}
    alloc = ar.allocate(erag, 15)
    assert sum(alloc.values()) == 15 and min(alloc.values()) == 1
    assert alloc['basic'] == 3 and alloc['semantic'] == 2
    with pytest.raises(ValueError):
        ar.allocate(sizes, 5)                                # fewer slots than strata


def _redwood_pool():
    pool = []
    for fam in ('COL-FJH', 'COL-PDX', 'CUS-BRIN', 'GPU-ARC'):
        for n, klasse in enumerate(('Z1', 'Z2', 'Z2', 'F'), 1):
            pool.append({'query_id': f'{klasse}-{fam}-{n:02d}', 'klasse': klasse})
    return pool


def test_redwood_draw_meets_class_quota_and_covers_every_family():
    import random
    picked = ar.draw_redwood(_redwood_pool(), 6, random.Random(1))
    assert len(picked) == len(set(picked)) == 6
    fams = {ar.family(q) for q in picked}
    assert fams == {'COL-FJH', 'COL-PDX', 'CUS-BRIN', 'GPU-ARC'}
    klassen = sorted(q.split('-')[0] for q in picked)
    assert klassen == sorted(['Z1', 'Z1', 'Z2', 'Z2', 'F', 'F'])   # allocate({Z1:4,Z2:8,F:4}, 6)


def test_sample_is_deterministic_disjoint_and_second_rater_takes_whole_questions():
    redwood = _redwood_pool()
    erag = [{'query_id': f'q{i:03d}', 'question_type': t} for i, t in
            enumerate(['basic'] * 12 + ['semantic'] * 8 + ['info_not_found'] * 4)]
    kwargs = dict(redwood_n=6, erag_n=5, calibration_n=5, second_redwood=2, second_erag=3, seed=7)
    a = ar.draw_sample(redwood, erag, **kwargs)
    assert a == ar.draw_sample(redwood, erag, **kwargs)
    assert a != ar.draw_sample(redwood, erag, **{**kwargs, 'seed': 8})
    assert not set(a['enterpriserag']) & set(a['kalibrierung'])
    assert set(a['zweitbewertung']['redwood']) <= set(a['redwood'])
    assert set(a['zweitbewertung']['enterpriserag']) <= set(a['enterpriserag'])
    assert len(a['zweitbewertung']['redwood']) == 2 and len(a['zweitbewertung']['enterpriserag']) == 3
    assert {t for t in a['schichten']['enterpriserag']} == {'basic', 'semantic', 'info_not_found'}
