import importlib.util
import json
from pathlib import Path

import httpx
import pytest

SPEC = importlib.util.spec_from_file_location(
    'nacharbeit_review', Path(__file__).resolve().parents[1] / 'scripts' / 'nacharbeit_review.py')
nr = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(nr)

TEXT = 'Header\nThis document refers to D-old.\nTail'
ITEM = {'type': 'REFERENCES', 'source': {'kind': 'Document', 'text': '', 'current_document': True},
        'target': {'kind': 'Document', 'text': 'D-old', 'current_document': False},
        'evidence': 'Header\nThis document refers to D-old.', 'role': '', 'scope': '', 'conditions': '',
        'valid_from': '', 'valid_to': ''}


def test_literal_newline_fails_strict_but_reparses_with_unchanged_checks():
    content = json.dumps({'relations': [ITEM]}).replace('\\n', '\n')   # literal control character
    raw = {'content': content, 'done_reason': 'stop'}
    with pytest.raises(json.JSONDecodeError):
        nr.parse_relations(raw, 0, TEXT, TEXT)
    [candidate] = nr.parse_relations(raw, 0, TEXT, TEXT, strict=False)
    assert candidate['status'] == 'candidate'
    assert candidate['evidence']['start'] == 0 and candidate['target']['evidence']['text'] == 'D-old'


def test_truncated_relation_answer_is_never_accepted():
    raw = {'content': json.dumps({'relations': [ITEM]}), 'done_reason': 'length'}
    with pytest.raises(ValueError):
        nr.parse_relations(raw, 0, TEXT, TEXT, strict=False)


def test_complete_items_before_cut_are_only_counted():
    content = '{"relations": [' + json.dumps(ITEM) + ', ' + json.dumps(ITEM)[:40] + '   \n   '
    assert nr._complete_relation_items(content) == 1


def test_attribute_schema_limits_copied_text_only_in_profile():
    original = nr.attribute_schema(['document_type', 'product_name'], ['wiki_page'], None)
    limited = nr.attribute_schema(['document_type', 'product_name'], ['wiki_page'],
                                  nr.PROFILES['nacharbeit-v1']['attributes']['text_max_length'])
    assert 'maxLength' not in original['properties']['document_type']['items']['properties']['text']
    assert limited['properties']['document_type']['items']['properties']['text']['maxLength'] == 200
    assert limited['properties']['product_name']['items']['properties']['text']['maxLength'] == 300


def test_attribute_parse_locates_values_in_window_and_rejects_truncation():
    labels = {'document_type': '', 'product_name': ''}
    excerpt = TEXT[7:]
    raw = {'content': json.dumps({'document_type': [{'label': 'wiki_page', 'text': 'This document'}],
                                  'product_name': [{'text': 'unknown product'}]}), 'done_reason': 'stop'}
    entities = nr.parse_attributes(raw, 7, excerpt, TEXT, labels)
    assert entities['document_type'][0] == {'text': 'This document', 'start': 7, 'end': 20,
                                            'confidence': 1.0, 'label': 'wiki_page'}
    assert entities['product_name'][0]['start'] is None
    with pytest.raises(ValueError):
        nr.parse_attributes({**raw, 'done_reason': 'length'}, 7, excerpt, TEXT, labels)


def test_attribute_call_sends_original_prompt_and_profile_options():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={'message': {'content': '{}'}, 'done_reason': 'stop', 'eval_count': 3})

    client = httpx.Client(base_url='http://x', transport=httpx.MockTransport(handler))
    settings = {'options': {'temperature': 0, 'seed': 0, 'num_ctx': 8192, 'num_predict': 1024}, 'think': False,
                'document_type_labels': ['wiki_page']}
    raw, options, _ = nr.call_attributes(client, 'gemma4:e4b', settings, nr.PROFILES['original']['attributes'], 'abc')
    assert options == settings['options'] and seen['think'] is False
    assert seen['messages'][0]['content'] == nr.sx.SYSTEM_PROMPT and raw['eval_count'] == 3
