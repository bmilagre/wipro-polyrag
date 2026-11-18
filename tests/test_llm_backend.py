"""OpenAI-compatible (vLLM) backend behind the Ollama-shaped API the extractors use."""
import json

import httpx
import pytest

from wipro.corpus import Document
from wipro.llm_backend import OpenAICompatTransport, make_client
from wipro.relation_extraction import SlmRelationExtractor
from wipro.slm_extraction import OllamaSlmExtractor

TEXT = 'AGREEMENT\nSupplier: Acme Ltd\nContract: MSA-2025-001'


def vllm(content, finish='stop'):
    calls = []

    def handler(request):
        if request.url.path == '/v1/models':
            return httpx.Response(200, json={'data': [{'id': 'gemma4:e4b'}]})
        if request.url.path == '/version':
            return httpx.Response(200, json={'version': '0.33.0'})
        assert request.url.path == '/v1/chat/completions'
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={'choices': [{'message': {'content': content}, 'finish_reason': finish}],
                                         'usage': {'prompt_tokens': 900, 'completion_tokens': 40}})
    transport = OpenAICompatTransport('http://vllm', hf_model='google/gemma-4-E4B-it', revision='abc123',
                                      inner=httpx.MockTransport(handler))
    return httpx.Client(base_url='http://openai-compat', transport=transport), calls


def test_tags_and_version_identify_runtime_and_checkpoint():
    client, _ = vllm('{}')
    tags = client.get('/api/tags').json()
    assert tags == {'models': [{'name': 'gemma4:e4b', 'digest': 'vllm:google/gemma-4-E4B-it@abc123'}]}
    assert client.get('/api/version').json() == {'version': 'vllm-0.33.0'}


def test_attribute_request_keeps_prompt_schema_and_decoding_options():
    client, calls = vllm(json.dumps({'supplier_name': [{'text': 'Acme Ltd'}]}))
    extractor = OllamaSlmExtractor('http://unused', 'gemma4:e4b', label_vocab=['agreement'], num_predict=1024,
                                   think=False, client=client)
    entities = extractor.extract_entities_long(TEXT, {'supplier_name': 'Supplier'})['entities']
    assert entities['supplier_name'][0]['text'] == 'Acme Ltd' and entities['supplier_name'][0]['start'] is not None
    call = calls[0]
    assert call['model'] == 'gemma4:e4b' and call['temperature'] == 0 and call['seed'] == 0
    assert call['max_tokens'] == 1024 and call['chat_template_kwargs'] == {'enable_thinking': False}
    assert call['response_format']['type'] == 'json_schema'
    assert call['response_format']['json_schema']['schema']['required'] == ['supplier_name']
    assert call['messages'][0]['role'] == 'system'
    assert extractor.log[0]['eval_count'] == 40


def test_truncated_vllm_answer_makes_the_relation_window_incomplete():
    client, _ = vllm('{"relations": [', finish='length')
    row, raw = SlmRelationExtractor(client, 'gemma4:e4b').extract(Document('d1', TEXT))
    assert row['complete'] is False and raw[0]['done_reason'] == 'length'


def test_server_errors_are_passed_through():
    def handler(request):
        return httpx.Response(400, json={'error': 'schema not supported'})
    transport = OpenAICompatTransport('http://vllm', hf_model='m', revision='r', inner=httpx.MockTransport(handler))
    client = httpx.Client(base_url='http://openai-compat', transport=transport)
    response = client.post('/api/chat', json={'model': 'm', 'messages': [], 'format': {'type': 'object'}})
    assert response.status_code == 400


def test_backend_is_chosen_by_environment(monkeypatch):
    monkeypatch.delenv('WIPRO_LLM_BACKEND', raising=False)
    assert isinstance(make_client('http://localhost:11434', timeout=5)._transport, httpx.HTTPTransport)
    monkeypatch.setenv('WIPRO_LLM_BACKEND', 'openai')
    monkeypatch.delenv('WIPRO_MODEL_REVISION', raising=False)
    with pytest.raises(ValueError, match='REVISION'):
        make_client('http://localhost:11434', timeout=5)
    monkeypatch.setenv('WIPRO_MODEL_REVISION', 'abc')
    assert isinstance(make_client('http://localhost:11434', timeout=5)._transport, OpenAICompatTransport)
    monkeypatch.setenv('WIPRO_LLM_BACKEND', 'other')
    with pytest.raises(ValueError):
        make_client('http://localhost:11434', timeout=5)
