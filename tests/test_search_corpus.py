import importlib.util
import json
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location('prepare_search_corpus', Path(__file__).parents[1] / 'scripts/prepare_search_corpus.py')
corpus = importlib.util.module_from_spec(spec)
spec.loader.exec_module(corpus)


def test_selection_is_exact_order_independent_and_keeps_mandatory():
    ids = ['d' + str(i) for i in range(30)]
    mandatory = {'d0', 'd29'}
    selected = corpus.select_ids(ids, mandatory, 8)
    assert len(selected) == 8
    assert mandatory <= selected
    assert selected == corpus.select_ids(reversed(ids), mandatory, 8)


@pytest.mark.parametrize('mandatory,count', [({'missing'}, 5), ({'d0', 'd1'}, 1), (set(), 50)])
def test_invalid_selection_fails(mandatory, count):
    with pytest.raises(ValueError):
        corpus.select_ids(['d0', 'd1', 'd2'], mandatory, count)


def test_pipeline_document_preserves_text_and_strips_oracle_metadata():
    source = {'doc_id': 'original', 'text': 'Signed 10 June.\r\nEffective 1 July.',
              'title': 'Agreement', 'source_uri': None,
              'source_metadata': {'source_type': 'google_drive', 'gold': True,
                                  'wipro_provenance': {'dataset': 'redwood', 'version': '0.3.0',
                                                       'family': 'test', 'key': 'A01', 'kind': 'agreement',
                                                       'issue_date': '2025-06-10'}}}
    row = corpus.pipeline_document(source)
    assert row['text'] == source['text']
    assert row['doc_id'] == source['doc_id']
    assert row['source_metadata'] == {'source_type': 'google_drive',
                                      'wipro_provenance': {'dataset': 'redwood', 'version': '0.3.0'}}


def test_build_is_reproducible_and_checks_coverage_and_source_hashes(tmp_path):
    def make_source(name, documents, questions, hash_key):
        directory = tmp_path / name
        directory.mkdir()
        for filename, data in [('corpus.jsonl', documents), ('questions.jsonl', questions)]:
            (directory / filename).write_text(''.join(json.dumps(row) + '\n' for row in data), encoding='utf-8', newline='')
        corpus.write_json(directory / 'manifest.json', {hash_key: {
            name: corpus.digest(directory / name) for name in ('corpus.jsonl', 'questions.jsonl')}})
        return directory

    docs = [{'doc_id': f'e{i}', 'text': f'text {i}'} for i in range(10)]
    enterprise = make_source('enterprise', docs, [{'relevant_doc_ids': ['e0']}], 'output_files')
    redwood = make_source('redwood', [{'doc_id': f'r{i}', 'text': f'redwood {i}'} for i in range(75)],
                          [{'relevant_doc_ids': ['r0']}], 'sha256')
    annotations = tmp_path / 'annotations'
    annotations.mkdir()
    corpus.write_json(annotations / 'F.json', {'muss': ['e9'], 'darf_nicht': [{'doc_id': 'e8'}],
                                             'kandidaten': [{'doc_id': 'e7'}]})
    a = corpus.build(enterprise, redwood, annotations, tmp_path / 'a', count=5)
    b = corpus.build(enterprise, redwood, annotations, tmp_path / 'b', count=5)
    assert a == b
    assert a['counts']['total'] == 80
    assert a['counts']['mandatory'] == 4
    assert len(list(corpus.rows(tmp_path / 'a/corpus.jsonl'))) == 80
    with pytest.raises(ValueError, match='already exists'):
        corpus.build(enterprise, redwood, annotations, tmp_path / 'a', count=5)
    with (enterprise / 'corpus.jsonl').open('a') as stream:
        stream.write('{}\n')
    with pytest.raises(ValueError, match='hash mismatch'):
        corpus.build(enterprise, redwood, annotations, tmp_path / 'c', count=5)
    assert not (tmp_path / 'c').exists()


def test_redwood_count_is_checked_and_versioned(tmp_path):
    def make_source(name, documents, questions, hash_key):
        directory = tmp_path / name
        directory.mkdir()
        for filename, data in [('corpus.jsonl', documents), ('questions.jsonl', questions)]:
            (directory / filename).write_text(''.join(json.dumps(row) + '\n' for row in data), encoding='utf-8', newline='')
        corpus.write_json(directory / 'manifest.json', {hash_key: {
            name: corpus.digest(directory / name) for name in ('corpus.jsonl', 'questions.jsonl')}})
        return directory

    enterprise = make_source('enterprise', [{'doc_id': f'e{i}', 'text': 't'} for i in range(10)],
                             [{'relevant_doc_ids': ['e0']}], 'output_files')
    redwood = make_source('redwood', [{'doc_id': f'r{i}', 'text': 'r'} for i in range(281)],
                          [{'relevant_doc_ids': ['r0']}], 'sha256')
    annotations = tmp_path / 'annotations'
    annotations.mkdir()
    corpus.write_json(annotations / 'F.json', {'muss': ['e9'], 'darf_nicht': []})
    with pytest.raises(ValueError, match='expects 75 Redwood documents, found 281'):
        corpus.build(enterprise, redwood, annotations, tmp_path / 'v1', count=5)
    v1_ids = corpus.select_ids({f'e{i}' for i in range(10)}, {'e0', 'e9'}, 5)
    m = corpus.build(enterprise, redwood, annotations, tmp_path / 'v2', count=5,
                     redwood_count=281, corpus_format='wipro-e24-v2')
    assert m['format'] == 'wipro-e24-v2'
    assert m['counts']['total'] == 286
    selection = json.loads((tmp_path / 'v2/selection.json').read_text(encoding='utf-8'))
    assert set(selection['enterprise_ids']) == v1_ids
