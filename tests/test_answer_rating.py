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


# --- Redwood-Regeln (Automatik, kalibriert auf der Entwicklung) ---------------------------------

@pytest.mark.parametrize('literal,text,expected', [
    ('CHF 58,344.00', 'The total is CHF 58,344.00 [S1].', True),
    ('CHF 58,344.00', 'The total is CHF 58344 [S1].', True),
    ('CHF 58,344.00', "The total is 58'344.00 CHF.", True),
    ('CHF 58,344.00', 'The total is CHF 58,434.00.', False),
    ('USD 0.42', 'The rate is $0.42 per hour.', True),
    ('USD 0.42', 'The rate is USD 0.425.', False),
    ('USD 2.31', 'The rate is USD 2.18.', False),
    ('NOK 1,460 per kW', 'Power costs NOK 1,460 per kW per month.', True),
    ('180 kW', 'Committed power is 180kW.', True),
    ('180 kW', 'Committed power is 1180 kW.', False),
    ('1,240 m²', 'The area is 1240 m2.', True),
    ('99.9%', 'Availability is 99.95%.', False),
    ('99.95%', 'Availability is 99.95 %.', True),
    ('256 × B200', 'It is 256 $\\times$ B200 [S1].', True),
    ('96 × H100 SXM', 'listed as $96 \\times \\text{H100 SXM}$ in', True),
    ('96 × H100 SXM', 'listed as 96 x H100 SXM in', True),
    ('2027-03-31', 'The term ends on March 31, 2027.', True),
    ('2027-03-31', 'The term ends on 31 March 2027.', True),
    ('2027-03-31', 'The term ends on 31.03.2027.', True),
    ('2027-03-31', 'The term ends on 2027-03-30.', False),
    ('Switzerland (eu-central)', 'Data stays in Switzerland (EU-Central).', True),
    ('United States only', 'Data stays in the United States only.', True),
    ('6 racks', 'It covers 16 racks.', False),
])
def test_find_literal(literal, text, expected):
    assert ar.find_literal(literal, text) is expected


@pytest.mark.parametrize('text,expected', [
    ('The sources do not contain information about the queue token format.', 'ja'),
    ('The provided sources do not specify the exact limit.', 'ja'),
    ('The sources do not mention a concern. However, one source mentions that p99 jumped [S1].', 'unklar'),
    ('The limit is 10 GB [S1]. The sources do not mention the retention period.', 'nein'),
    ('The limit is 10 GB [S1].', 'nein'),
])
def test_refusal(text, expected):
    assert ar.refusal(text) == expected


CASE = {'id': 'Z1-COL-FJH-02', 'klasse': 'Z1', 'muss': ['dm'], 'darf': ['dd'],
        'darf_nicht': [{'doc_id': 'dn', 'grund': 'zeitlich'}],
        'erwartete_antwort': {'answer_literals': ['180 kW'], 'excluded_literals': ['240 kW', '300 kW']}}


def rw_record(text, cited, chunks):
    """chunks: label -> (doc_id, chunk_text)"""
    sources = [{'label': lab, 'doc_id': d, 'chunk_id': f'c-{lab}'} for lab, (d, _) in chunks.items()]
    hits = [{'chunk_id': f'c-{lab}', 'doc_id': d, 'chunk_text': t} for lab, (d, t) in chunks.items()]
    return {'query_id': CASE['id'], 'hits': hits,
            'answer': {'answer': text, 'sources': sources, 'cited': cited, 'invalid_citations': []}}


def test_redwood_rule_success_and_source_roles():
    chunks = {'S1': ('dm', 'Committed power 180 kW.'), 'S2': ('dn', 'Proposal: 300 kW.')}
    r = ar.redwood_auto(CASE, rw_record('It is 180 kW [S1].', ['S1'], chunks))
    assert (r['korrektheit'], r['quellenstuetzung'], r['status']) == (2, 2, 'regel')
    r = ar.redwood_auto(CASE, rw_record('It is 180 kW [S2].', ['S2'], chunks))
    assert (r['korrektheit'], r['quellenstuetzung']) == (2, 0)          # only a darf_nicht document cited
    r = ar.redwood_auto(CASE, rw_record('It is 180 kW.', [], chunks))
    assert r['quellenstuetzung'] == 0


def test_redwood_rule_wrong_value_and_excluded_value_is_unclear():
    chunks = {'S1': ('dm', 'Committed power 180 kW, previously 240 kW.')}
    r = ar.redwood_auto(CASE, rw_record('It is 200 kW [S1].', ['S1'], chunks))
    assert (r['korrektheit'], r['quellenstuetzung'], r['status']) == (0, 0, 'regel')
    r = ar.redwood_auto(CASE, rw_record('It is 180 kW, previously 240 kW [S1].', ['S1'], chunks))
    assert r['status'] == 'unklar' and r['korrektheit'] is None and r['quellenstuetzung'] == 2
    assert r['sperrwerte'] == ['240 kW']


def test_redwood_rule_partial_and_refusal():
    case = {**CASE, 'erwartete_antwort': {'answer_literals': ['10 Gbps', '20 Gbps'], 'excluded_literals': []}}
    chunks = {'S1': ('dm', 'Invoice: 10 Gbps.'), 'S2': ('dd', 'Contract: 20 Gbps.')}
    r = ar.redwood_auto(case, rw_record('Invoiced 10 Gbps [S1].', ['S1'], chunks))
    assert (r['korrektheit'], r['quellenstuetzung']) == (1, 2)
    r = ar.redwood_auto(case, rw_record('Invoiced 10 Gbps, contract 20 Gbps [S1].', ['S1'], chunks))
    assert (r['korrektheit'], r['quellenstuetzung']) == (2, 1)
    r = ar.redwood_auto(case, rw_record('The sources do not contain this information.', [], chunks))
    assert r['enthaltung'] == 'unnoetig' and r['korrektheit'] is None


# --- EnterpriseRAG: Export, offizielle Ergebnisse, eigene LLM-Urteile ---------------------------

def erag_record(qid, text, cited=('S1',), docs=('g1', 'x2')):
    sources = [{'label': f'S{i}', 'doc_id': d, 'chunk_id': f'c{i}'} for i, d in enumerate(docs, 1)]
    hits = [{'chunk_id': f'c{i}', 'doc_id': d, 'chunk_text': f'text of {d}'} for i, d in enumerate(docs, 1)]
    return {'query_id': qid, 'hits': hits,
            'answer': {'answer': text, 'sources': sources, 'cited': list(cited), 'invalid_citations': []}}


def test_erag_export_uses_context_documents_once(tmp_path):
    run = tmp_path / 'v1.jsonl'
    run.write_text('\n'.join(json.dumps(r) for r in [erag_record('qst_0001', 'A [S1].', docs=('g1', 'g1', 'x2')),
                                                     {'summary': {}}]), encoding='utf-8')
    out = tmp_path / 'answers.jsonl'
    assert ar.erag_export(run, out) == 1
    row = json.loads(out.read_text(encoding='utf-8'))
    assert row == {'question_id': 'qst_0001', 'answer': 'A [S1].', 'document_ids': ['g1', 'x2']}


@pytest.mark.parametrize('correct,completeness,expected', [
    (True, 100.0, 2), (True, 50.0, 1), (False, 50.0, 1), (False, 49.99, 0), (False, 0.0, 0)])
def test_official_to_e27(correct, completeness, expected):
    assert ar.official_to_e27(correct, completeness) == expected


def test_read_official_flags_silent_llm_failures(tmp_path):
    path = tmp_path / 'results.json'
    path.write_text(json.dumps({'questions': [
        {'question_id': 'qst_0001', 'answer_correct': True, 'correctness_reasoning': 'ok', 'completeness_pct': 100.0},
        {'question_id': 'qst_0002', 'answer_correct': False, 'correctness_reasoning': '', 'completeness_pct': 0.0}]}))
    res = ar.read_official(path)
    assert res['qst_0001']['korrektheit'] == 2 and not res['qst_0001']['fehler']
    assert res['qst_0002']['fehler']                     # empty reasoning = the official judge failed


class FakeLLM:
    def __init__(self, replies):
        self.replies, self.prompts = list(replies), []

    def __call__(self, prompt):
        self.prompts.append(prompt)
        return self.replies.pop(0)


def test_llm_cache_reuses_stored_raw_answers(tmp_path):
    fake = FakeLLM(['{"quellenstuetzung": 2, "begruendung": "x"}'])
    judge = ar.Judge(tmp_path / 'cache.jsonl', call=fake, model='m')
    assert judge.ask('p', ('quellenstuetzung',))['quellenstuetzung'] == 2
    again = ar.Judge(tmp_path / 'cache.jsonl', call=FakeLLM([]), model='m')
    assert again.ask('p', ('quellenstuetzung',))['quellenstuetzung'] == 2     # from the cache, no call
    with pytest.raises(ar.MissingJudgement):
        ar.Judge(tmp_path / 'cache.jsonl', call=None, model='m').ask('other', ('quellenstuetzung',))


def test_erag_auto_combines_official_refusal_and_source_judgement(tmp_path):
    q = {'query_id': 'qst_0001', 'query': 'Q?', 'expected_answer': 'A', 'answer_facts': ['f'],
         'question_type': 'basic', 'relevant_doc_ids': ['g1']}
    official = {'korrektheit': 2, 'fehler': False}
    judge = ar.Judge(tmp_path / 'c.jsonl', call=FakeLLM(['{"quellenstuetzung": 2, "begruendung": ""}']), model='m')
    r = ar.erag_auto(q, erag_record('qst_0001', 'A [S1].'), official, judge)
    assert (r['korrektheit'], r['quellenstuetzung']) == (2, 2)
    judge = ar.Judge(tmp_path / 'd.jsonl', call=FakeLLM(['{"quellenstuetzung": 2, "begruendung": ""}']), model='m')
    r = ar.erag_auto(q, erag_record('qst_0001', 'A [S2].', cited=('S2',)), official, judge)
    assert r['quellenstuetzung'] == 2 and r['gold_zitiert'] == 'nein'   # gold sets are incomplete: flag only
    r = ar.erag_auto(q, erag_record('qst_0001', 'A.', cited=()), official, judge)
    assert r['quellenstuetzung'] == 0
    nf = {**q, 'question_type': 'info_not_found'}
    r = ar.erag_auto(nf, erag_record('qst_0001', 'The sources do not contain this.', cited=()), official, judge)
    assert r['enthaltung'] == 'berechtigt'
    r = ar.erag_auto(nf, erag_record('qst_0001', 'The sources do not contain this. However, X is 5 [S1].'),
                     official, judge)
    assert r['enthaltung'] == 'berechtigt'                # info_not_found: declining first is enough
    r = ar.erag_auto(q, erag_record('qst_0001', 'The sources do not contain this.', cited=()), official, judge)
    assert r['enthaltung'] == 'unnoetig'


def test_redwood_unclear_case_goes_to_the_judge(tmp_path):
    chunks = {'S1': ('dm', 'Committed power 180 kW, previously 240 kW.')}
    fake = FakeLLM(['{"enthaltung": false, "korrektheit": 2, "begruendung": "240 kW as superseded"}'])
    judge = ar.Judge(tmp_path / 'c.jsonl', call=fake, model='m')
    case = {**CASE, 'frage': 'What is the committed power?', 'benchmark_antwort': '180 kW',
            'answer_facts': ['The answer must state 180 kW.'], 'referenzdatum': '2026-06-15'}
    r = ar.redwood_resolve(case, ar.redwood_auto(case, rw_record('180 kW, previously 240 kW [S1].', ['S1'], chunks)),
                           rw_record('180 kW, previously 240 kW [S1].', ['S1'], chunks), judge)
    assert (r['korrektheit'], r['quellenstuetzung'], r['status']) == (2, 2, 'llm')
    assert '240 kW' in fake.prompts[0] and '180 kW' in fake.prompts[0]


# --- auto, bogen --nur, validieren --------------------------------------------------------------

def test_config_id_is_stable_and_names_the_judge():
    a, b = ar.auto_config(), ar.auto_config()
    assert a == b and a['config_id'] and a['judge']['model'] == 'gpt-5.4'


def test_sheet_can_be_limited_to_the_sample(tmp_path):
    q = tmp_path / 'fragen.jsonl'
    q.write_text('\n'.join(json.dumps(x) for x in QUESTIONS), encoding='utf-8')
    v1 = tmp_path / 'v1.jsonl'
    v1.write_text('\n'.join(json.dumps(r) for r in [record('Z1-01', 'It ends 2026-04-30 [S1].'),
                                                     record('W-01', 'No [S1].')]), encoding='utf-8')
    meta = ar.make_sheet(ar._questions(q), [('v1', v1)], tmp_path / 'b', seed=0, only={'W-01'})
    assert [i['query_id'] for i in meta['items'].values()] == ['W-01'] and not meta['technical_failures']
    meta = ar.make_sheet(ar._questions(q), [('v1', v1)], tmp_path / 'c', seed=0, only={'W-01', 'qst_0001'})
    assert not meta['technical_failures']                 # other data set is not counted as missing


def test_wilson_interval():
    lo, hi = ar.wilson(0, 20)
    assert lo == 0 and 0.15 < hi < 0.17
    lo, hi = ar.wilson(5, 50)
    assert lo < 0.1 < hi


def test_validation_counts_false_successes(tmp_path):
    key = {'items': {'B1': {'run': 'rw-v1', 'query_id': 'Z1-01'}, 'B2': {'run': 'rw-v1', 'query_id': 'W-01'},
                     'B3': {'run': 'erag-v1', 'query_id': 'qst_0001'}}}
    human = {'B1': {'korrektheit': '2', 'quellenstuetzung': '2', 'enthaltung': ''},
             'B2': {'korrektheit': '1', 'quellenstuetzung': '2', 'enthaltung': ''},
             'B3': {'korrektheit': '', 'quellenstuetzung': '', 'enthaltung': 'unnoetig'}}
    auto = {('rw-v1', 'Z1-01'): {'korrektheit': '2', 'quellenstuetzung': '2', 'enthaltung': '', 'status': 'regel'},
            ('rw-v1', 'W-01'): {'korrektheit': '2', 'quellenstuetzung': '2', 'enthaltung': '', 'status': 'regel'},
            ('erag-v1', 'qst_0001'): {'korrektheit': '', 'quellenstuetzung': '', 'enthaltung': 'unnoetig',
                                      'status': 'regel'}}
    v = ar.validate(key, human, auto)
    rw = v['redwood']
    assert rw['antworten'] == 2 and rw['auto_erfolg'] == 2 and rw['falsche_erfolge'] == 1
    assert rw['fehlerquote_erfolg'] == 0.5 and rw['schwelle_verletzt'] is True
    assert v['enterpriserag']['enthaltung_gleich'] == 1.0


def test_partial_sheet_keeps_blind_ids(sheet, tmp_path):
    _, _, out, meta = sheet
    dest = tmp_path / 'zweit'
    ids = ar.partial_sheet(out, meta, {'Z1-01'}, dest)
    assert ids and all(meta['items'][b]['query_id'] == 'Z1-01' for b in ids)
    text = (dest / 'bogen.md').read_text(encoding='utf-8')
    assert all(f'## {b}' in text for b in ids) and text.count('\n## B') == len(ids)
    rows = (dest / 'bewertung.csv').read_text(encoding='utf-8-sig').splitlines()
    assert [r.split(';')[0] for r in rows[1:]] == ids


def test_prefetch_fills_the_cache_in_parallel(tmp_path):
    calls = []
    judge = ar.Judge(tmp_path / 'c.jsonl', call=lambda p: calls.append(p) or '{"quellenstuetzung": 1}', model='m')
    assert judge.prefetch(['a', 'b', 'a'], workers=2) == 2
    assert sorted(calls) == ['a', 'b']
    assert ar.Judge(tmp_path / 'c.jsonl', model='m').ask('b', ('quellenstuetzung',))['quellenstuetzung'] == 1


def test_second_rater_may_cover_a_part_and_consensus_replaces_those_rows(sheet):
    root, q, out, meta = sheet
    base = {('v1', 'Z1-01'): ('0', '2', ''), ('v3', 'Z1-01'): ('2', '1', ''), ('v3', 'W-01'): ('', '', 'unnoetig')}
    fill(root / 'a.csv', ratings_for(meta, base))
    part = [r for r in ratings_for(meta, {**base, ('v3', 'Z1-01'): ('2', '2', '')}) if meta['items'][r[0]]['run'] == 'v3'
            and meta['items'][r[0]]['query_id'] == 'Z1-01']
    fill(root / 'b.csv', part)
    args = ['auswerten', str(out / 'schluessel.json'), '--questions', str(q),
            '--bewertung', str(root / 'a.csv'), '--bewertung', str(root / 'b.csv')]
    assert ar.main(args) == 1
    assert ar.main(args + ['--konsens', str(root / 'b.csv'), '--out', str(root / 'e.json')]) == 0
    report = json.loads((root / 'e.json').read_text(encoding='utf-8'))
    assert report['uebereinstimmung']['antworten'] == 1
    assert report['ergebnis']['v3']['alle']['erfolg'] == 1          # consensus replaced the first rater's 2/1
    with pytest.raises(SystemExit):                                  # consensus must match the second rater's answers
        ar.main(args + ['--konsens', str(root / 'a.csv')])


def test_rates_refer_to_the_questions_of_the_key_not_the_whole_file(sheet, tmp_path):
    root, q, out, meta = sheet
    extra = tmp_path / 'mehr.jsonl'
    extra.write_text(q.read_text(encoding='utf-8') + '\n' + json.dumps({'query_id': 'Z1-02', 'klasse': 'Z1'}),
                     encoding='utf-8')
    fill(root / 'a.csv', ratings_for(meta, {('v1', 'Z1-01'): ('2', '2', ''), ('v3', 'Z1-01'): ('2', '2', ''),
                                            ('v3', 'W-01'): ('2', '2', '')}))
    assert ar.main(['auswerten', str(out / 'schluessel.json'), '--questions', str(extra),
                    '--bewertung', str(root / 'a.csv'), '--out', str(root / 'e.json')]) == 0
    result = json.loads((root / 'e.json').read_text(encoding='utf-8'))['ergebnis']
    assert result['v3']['alle']['fragen'] == 2 and result['v3']['Z1']['fragen'] == 1
    assert result['v1']['alle']['fragen'] == 2 and result['v1']['alle']['erfolgsquote'] == 0.5


def test_auto_summary_rates_classes_and_paired_differences():
    def row(run, qid, k, s, e='', status='regel'):
        return (run, qid), {'run': run, 'query_id': qid, 'korrektheit': k, 'quellenstuetzung': s,
                            'enthaltung': e, 'status': status}
    qids = ['Z1-AAA-BBB-01', 'Z1-AAA-BBB-02', 'W-CCC-DDD-01', 'W-CCC-DDD-02']
    questions = {qid: {'klasse': qid.split('-')[0]} for qid in qids}
    auto = dict([row('rw-v1', qid, '2', '2') if i == 0 else row('rw-v1', qid, '1', '2') for i, qid in enumerate(qids)]
                + [row('rw-v3', qid, '2', '2') for qid in qids[:3]] + [row('rw-v3', qids[3], '', '', 'unnoetig')])
    result = ar.auto_summary(auto, questions, resamples=200)['rw']
    assert result['varianten']['v1']['alle']['erfolgsquote'] == 0.25
    assert result['varianten']['v3']['Z1']['erfolgsquote'] == 1 and result['varianten']['v3']['W']['enthaltung_unnoetig'] == 1
    assert result['bootstrap']['v3 - v1']['difference'] == 0.5
    assert result['bootstrap']['einstellungen']['cluster'] == 'family' and result['bootstrap']['einstellungen']['clusters'] == 2


def test_evaluation_rejects_bad_input(sheet):
    root, q, out, meta = sheet
    fill(root / 'a.csv', ratings_for(meta, {('v1', 'Z1-01'): ('2', '2', ''), ('v3', 'Z1-01'): ('2', '2', ''),
                                            ('v3', 'W-01'): ('2', '2', '')}))
    fill(root / 'leer.csv', [])
    base = ['auswerten', str(out / 'schluessel.json'), '--questions', str(q), '--bewertung', str(root / 'a.csv')]
    for extra in (['--bewertung', str(root / 'leer.csv')], ['--resamples', '0']):
        with pytest.raises(SystemExit):
            ar.main(base + extra)
    with pytest.raises(ValueError):                                  # one rater: a consensus must be complete
        ar.main(base + ['--konsens', str(root / 'leer.csv')])


def test_auto_summary_with_one_variant_has_no_bootstrap():
    auto = {('rw-v1', 'Z1-AAA-BBB-01'): {'korrektheit': '2', 'quellenstuetzung': '2', 'enthaltung': '', 'status': 'regel'}}
    result = ar.auto_summary(auto, {'Z1-AAA-BBB-01': {'klasse': 'Z1'}}, resamples=10)['rw']
    assert result['bootstrap'] == {} and result['varianten']['v1']['alle']['erfolgsquote'] == 1


def test_cached_reply_without_json_is_fetched_again_not_a_crash(tmp_path):
    cache = tmp_path / 'c.jsonl'
    ar.Judge(cache, call=FakeLLM(['Sorry, I cannot help with that.']), model='m')._fetch('p')
    with pytest.raises(ar.MissingJudgement):                         # cache only: counts as missing
        ar.Judge(cache, call=None, model='m').ask('p', ('quellenstuetzung',))
    fake = FakeLLM(['{"quellenstuetzung": 1}'])
    judge = ar.Judge(cache, call=fake, model='m')
    assert judge.prefetch(['p']) == 1 and len(fake.prompts) == 1
    assert ar.Judge(cache, call=None, model='m').ask('p', ('quellenstuetzung',))['quellenstuetzung'] == 1
    with pytest.raises(ValueError, match='no JSON'):                 # a fresh reply without JSON: clear error
        ar.Judge(tmp_path / 'd.jsonl', call=FakeLLM(['no json']), model='m').ask('p', ('quellenstuetzung',))


def test_auto_summary_differences_follow_the_declared_direction():
    qids = ['Z1-AAA-BBB-01', 'W-CCC-DDD-01']
    auto = {}
    for variant, ok in (('v1', 0), ('v3', 1), ('v3t', 1), ('v3g', 2), ('v3gv', 2)):
        for i, qid in enumerate(qids):
            k = '2' if i < ok else '1'
            auto[(f'rw-{variant}', qid)] = {'korrektheit': k, 'quellenstuetzung': '2', 'enthaltung': '', 'status': 'regel'}
    result = ar.auto_summary(auto, {q: {'klasse': q.split('-')[0]} for q in qids}, resamples=20)['rw']['bootstrap']
    for name in ('v3 - v1', 'v3t - v3', 'v3t - v1', 'v3g - v3t', 'v3gv - v3g', 'v3gv - v1'):   # E27, E59
        assert name in result
    assert 'v3t - v3g' not in result and result['v3g - v3t']['difference'] == 0.5


def test_auto_without_api_key_stops_early_when_judgements_are_missing(tmp_path, monkeypatch, capsys):
    case = {**CASE, 'frage': 'What is the committed power?', 'benchmark_antwort': '180 kW',
            'answer_facts': ['The answer must state 180 kW.'], 'referenzdatum': '2026-06-15'}
    katalog = tmp_path / 'katalog'
    katalog.mkdir()
    (katalog / f'{CASE["id"]}.json').write_text(json.dumps(case), encoding='utf-8')
    run = tmp_path / 'v3.jsonl'
    chunks = {'S1': ('dm', 'Committed power 180 kW, previously 240 kW.')}
    run.write_text(json.dumps(rw_record('180 kW, previously 240 kW [S1].', ['S1'], chunks)) + '\n', encoding='utf-8')
    erag = tmp_path / 'erag.jsonl'
    erag.write_text('', encoding='utf-8')
    args = ['auto', '--run', f'rw-v3={run}', '--katalog', str(katalog), '--erag-fragen', str(erag),
            '--cache', str(tmp_path / 'cache.jsonl'), '--out', str(tmp_path / 'auto.csv')]
    monkeypatch.delenv('OPENAI_API_KEY', raising=False)
    monkeypatch.delenv('LLM_API_KEY', raising=False)
    with pytest.raises(SystemExit) as exc:
        ar.main(args)
    assert exc.value.code == 2 and 'OPENAI_API_KEY' in capsys.readouterr().err
    assert not (tmp_path / 'auto.csv').exists()
    # with a complete cache no key is needed
    monkeypatch.setattr(ar, 'openai_call', lambda: FakeLLM(['{"enthaltung": false, "korrektheit": 2}']))
    assert ar.main(args) == 0
    monkeypatch.setattr(ar, 'openai_call', lambda: None)
    assert ar.main(args) == 0 and (tmp_path / 'auto.csv').exists()
