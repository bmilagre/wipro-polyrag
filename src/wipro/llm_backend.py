"""Model server backends for the SLM extractors: Ollama (default) or an OpenAI-compatible server (vLLM).

The extractors speak the small Ollama API subset they need (`GET /api/tags`, `GET /api/version`,
`POST /api/chat` with `format` = JSON schema). `OpenAICompatTransport` serves exactly that subset
from an OpenAI-compatible server, so prompts, schemas, evidence checks and rules stay unchanged:

- `/api/chat` -> `/v1/chat/completions` with `response_format: json_schema` (structured output),
  `temperature`, `seed`, `max_tokens` = `num_predict`; `finish_reason` maps to `done_reason`.
- `/api/tags` -> `/v1/models`; the digest is `vllm:<hf-model>@<revision>`, so runs on different
  runtimes or checkpoints never mix within a shard or merge (configuration lock).
- `/api/version` -> `/version`, reported as `vllm-<version>`.

Selected with environment variables, so the runner and both extractors need no new flags:
WIPRO_LLM_BACKEND=openai, WIPRO_LLM_URL (default http://127.0.0.1:8000),
WIPRO_HF_MODEL (default google/gemma-4-E4B-it), WIPRO_MODEL_REVISION (HF commit, required).
`num_ctx` is a server setting for vLLM (`--max-model-len`) and is only recorded.
"""
from __future__ import annotations

import json
import os
import time

import httpx

DEFAULT_HF_MODEL = 'google/gemma-4-E4B-it'


def backend() -> str:
    return os.environ.get('WIPRO_LLM_BACKEND', 'ollama')


class OpenAICompatTransport(httpx.BaseTransport):
    def __init__(self, base_url: str, *, hf_model: str, revision: str, timeout: float = 3600,
                 api_key: str | None = None, inner: httpx.BaseTransport | None = None):
        if not revision:
            raise ValueError('WIPRO_MODEL_REVISION (Hugging Face commit) is required for the openai backend.')
        headers = {'Authorization': f'Bearer {api_key}'} if api_key else {}
        self.client = httpx.Client(base_url=base_url.rstrip('/'), timeout=timeout, headers=headers,
                                   transport=inner, trust_env=False)
        self.digest = f'vllm:{hf_model}@{revision}'

    def _json(self, payload, status=200):
        return httpx.Response(status, json=payload)

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == 'GET' and path == '/api/tags':
            response = self.client.get('/v1/models')
            if response.status_code != 200:
                return httpx.Response(response.status_code, content=response.content)
            names = [m['id'] for m in response.json().get('data', [])]
            return self._json({'models': [{'name': n, 'digest': self.digest} for n in names]})
        if request.method == 'GET' and path == '/api/version':
            response = self.client.get('/version')
            version = response.json().get('version') if response.status_code == 200 else 'unknown'
            return self._json({'version': f'vllm-{version}'})
        if request.method == 'POST' and path == '/api/chat':
            body = json.loads(request.content)
            options = body.get('options') or {}
            payload = {'model': body['model'], 'messages': body['messages'], 'stream': False,
                       'temperature': options.get('temperature', 0)}
            if options.get('seed') is not None:
                payload['seed'] = options['seed']
            if options.get('num_predict'):
                payload['max_tokens'] = options['num_predict']
            if isinstance(body.get('format'), dict):
                payload['response_format'] = {'type': 'json_schema',
                                              'json_schema': {'name': 'extraction', 'schema': body['format']}}
            if body.get('think') is False:
                payload['chat_template_kwargs'] = {'enable_thinking': False}
            started = time.perf_counter_ns()
            response = self.client.post('/v1/chat/completions', json=payload)
            if response.status_code != 200:
                return httpx.Response(response.status_code, content=response.content)
            data = response.json()
            choice = data['choices'][0]
            usage = data.get('usage') or {}
            return self._json({'model': body['model'], 'done': True,
                               'done_reason': choice.get('finish_reason') or 'stop',
                               'message': {'role': 'assistant', 'content': choice['message'].get('content') or ''},
                               'eval_count': usage.get('completion_tokens'),
                               'prompt_eval_count': usage.get('prompt_tokens'),
                               'total_duration': time.perf_counter_ns() - started})
        return httpx.Response(404, json={'error': f'unsupported path {request.method} {path}'})

    def close(self):
        self.client.close()


def make_client(ollama_url: str, *, timeout: float) -> httpx.Client:
    """httpx client for the extractors: Ollama directly, or vLLM behind the Ollama-shaped adapter."""
    if backend() == 'ollama':
        return httpx.Client(base_url=ollama_url, timeout=timeout, trust_env=False)
    if backend() != 'openai':
        raise ValueError(f"WIPRO_LLM_BACKEND must be 'ollama' or 'openai', got {backend()!r}.")
    transport = OpenAICompatTransport(os.environ.get('WIPRO_LLM_URL', 'http://127.0.0.1:8000'),
                                      hf_model=os.environ.get('WIPRO_HF_MODEL', DEFAULT_HF_MODEL),
                                      revision=os.environ.get('WIPRO_MODEL_REVISION', ''),
                                      timeout=timeout, api_key=os.environ.get('WIPRO_LLM_API_KEY'))
    return httpx.Client(base_url='http://openai-compat', transport=transport, timeout=timeout)
