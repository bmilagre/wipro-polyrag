import json

import httpx

from wipro.answer_generation import (AnswerGenerator, SYSTEM_PROMPT, check_citations, select_context,
                                     source_block, user_prompt)


def hit(n, words=10):
    return {'doc_id': f'd{n}', 'chunk_id': f'c{n}', 'chunk_text': ' '.join(['w'] * words),
            'source': 'graph', 'cosine_similarity': 0.9}


def count(text):
    return len(text.split())


def test_whole_chunks_in_rank_order_until_the_budget_or_five_chunks():
    chosen, used = select_context([hit(i) for i in range(1, 8)], count, budget=1000)
    assert [h['doc_id'] for h in chosen] == ['d1', 'd2', 'd3', 'd4', 'd5']
    per_block = count(source_block(1, hit(1)))
    chosen, used = select_context([hit(1), hit(2, words=500), hit(3)], count, budget=per_block + 100)
    assert [h['doc_id'] for h in chosen] == ['d1'] and used == per_block   # stops, never skips ahead


def test_prompt_contains_question_reference_date_and_chunk_text_only():
    prompt = user_prompt('Which rate applies?', '2026-06-15', [hit(1)])
    assert '[S1] (document d1)' in prompt and 'Reference date: 2026-06-15' in prompt
    assert 'graph' not in prompt and '0.9' not in prompt          # no V3 attributes or scores


def test_citations_are_checked_against_the_given_sources():
    assert check_citations('The rate is 1.94 [S1][S3].', 2) == {'cited': ['S1'], 'invalid_citations': ['S3'],
                                                                 'without_citation': False}
    assert check_citations('No answer.', 2)['without_citation'] is True


def test_generator_sends_the_shared_prompt_with_fixed_decoding():
    seen = []

    def handler(request):
        if request.url.path == '/api/tags':
            return httpx.Response(200, json={'models': [{'name': 'gemma4:e4b', 'digest': 'abc'}]})
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={'message': {'content': 'It is 2.05 [S1].'}, 'done_reason': 'stop',
                                         'prompt_eval_count': 120, 'eval_count': 8})

    client = httpx.Client(transport=httpx.MockTransport(handler), base_url='http://ollama')
    generator = AnswerGenerator(client, 'gemma4:e4b', count, tokenizer_id='test')
    generator.check_model()
    result = generator.answer('Which rate applies?', '2026-06-15', [hit(1), hit(2)])
    body = seen[0]
    assert body['messages'][0]['content'] == SYSTEM_PROMPT
    assert body['options'] == {'temperature': 0, 'seed': 0, 'num_ctx': 8192, 'num_predict': 512}
    assert result['cited'] == ['S1'] and result['chunks_used'] == 2 and result['prompt_eval_count'] == 120
    assert [s['chunk_id'] for s in result['sources']] == ['c1', 'c2']
    assert generator.config()['model_digest'] == 'abc'


def test_version_facts_reach_the_prompt_only_in_the_v3g_mode_with_their_own_configuration():
    facts = ['document a1 amends document base, effective 2026-04-01']
    assert 'Confirmed links' not in user_prompt('Q?', '2026-06-15', [hit(1)])
    assert '- document a1 amends document base' in user_prompt('Q?', '2026-06-15', [hit(1)], facts)
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={'message': {'content': 'x [S1]'}})

    def make(mode):
        client = httpx.Client(transport=httpx.MockTransport(handler), base_url='http://ollama')
        g = AnswerGenerator(client, 'gemma4:e4b', count, tokenizer_id='test', model_digest='abc', facts_mode=mode)
        return g, g.answer('Q?', None, [hit(1)], facts)

    off, record = make(False)
    assert 'Confirmed links' not in seen[-1]['messages'][1]['content'] and 'facts_used' not in record
    on, record = make(True)
    assert 'Confirmed links' in seen[-1]['messages'][1]['content'] and record['facts_used'] == 1
    assert on.config_id() != off.config_id() and 'version_context' not in off.config()


def test_facts_block_size_is_recorded_outside_the_context_budget():
    def handler(request):
        return httpx.Response(200, json={'message': {'content': 'x [S1]'}})

    client = httpx.Client(transport=httpx.MockTransport(handler), base_url='http://ollama')
    g = AnswerGenerator(client, 'gemma4:e4b', count, tokenizer_id='test', model_digest='abc', facts_mode=True)
    facts = ['document a1 amends document base', 'document a2 supersedes document a1']
    record = g.answer('Q?', None, [hit(1)], facts)
    assert record['facts_used'] == 2 and record['facts_tokens'] == count('- ' + facts[0] + '\n- ' + facts[1])
    assert record['context_tokens'] == count(source_block(1, hit(1)))    # budget counts the sources only
    assert g.answer('Q?', None, [hit(1)], [])['facts_tokens'] == 0
