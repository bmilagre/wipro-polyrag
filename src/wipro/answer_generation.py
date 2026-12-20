"""Shared answer generation for V1, V2 and V3 (E26, docs/v3-retrieval.md step 6).

Every variant hands over its ranked chunks; this module alone builds the prompt, so prompt,
context rules and decoding are identical for all variants. The prompt contains the question, the
reference date and the chunk texts with source labels [S1]..[S5] only: no attributes, no graph
facts, no gold (E16, E22). Context rule (docs/evaluation.md): whole chunks in retrieval order until
five chunks are reached or the next one no longer fits the token budget; labels count towards the
budget. Citations in the answer are checked against the labels that were actually given.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import re
import time

import httpx

from .config import digest

ANSWER_VERSION = 'answer-v1'
MAX_CHUNKS = 5
CONTEXT_BUDGET = 4000
MAX_NEW_TOKENS = 512

SYSTEM_PROMPT = """You answer questions about company documents. Use only the numbered sources you are given.

Rules:
- State only what the sources say. Do not add outside knowledge or assumptions.
- Cite every factual statement with its source label in square brackets, for example [S1] or [S2][S4].
- The question is asked as of the reference date. If sources give different values, say which value \
applies on the reference date and which source states the other value. If you cannot tell which \
applies, say so.
- If the sources do not contain the answer, say that briefly instead of guessing.
- Answer in the language of the question, in a few sentences."""

_CITATION = re.compile(r'\[S(\d+)\]')

# Frozen for the main measurement (E50): checked on all development runs with answers. Every answer
# record carries answer_config_id = digest(config()); FROZEN_CONFIG_ID proves model digest, prompt,
# decoding, budget and tokenizer at once (scripts/check_answer_config.py).
FROZEN_MODEL = 'gemma4:e4b'
FROZEN_MODEL_DIGEST = 'dc35e8d9c6061baa6f0fa870975ab6932e2542b579b13ea0f199fa4bb7300c9c'
FROZEN_TOKENIZER = 'gemma:6852f8d561078cc0'
FROZEN_PROMPT_SHA256 = '9766271232338b316a9d95a47ff65af70cd9efa8416a441d2de686034a299798'
FROZEN_CONFIG_ID = 'c7389945cb5cb86e3359f1de333eb1e03b25ccc59caad8592dc5f76e19189b2b'


def prompt_sha256() -> str:
    return hashlib.sha256(SYSTEM_PROMPT.encode('utf-8')).hexdigest()


def source_block(label: int, hit: dict) -> str:
    return f"[S{label}] (document {hit['doc_id']})\n{hit['chunk_text'].strip()}"


def select_context(hits: list[dict], count_tokens, budget: int = CONTEXT_BUDGET) -> tuple[list[dict], int]:
    """Whole chunks in rank order; stops at the first chunk that no longer fits."""
    chosen, used = [], 0
    for hit in hits[:MAX_CHUNKS]:
        tokens = count_tokens(source_block(len(chosen) + 1, hit))
        if used + tokens > budget:
            break
        chosen.append(hit)
        used += tokens
    return chosen, used


FACTS_HEADER = ('Confirmed links between documents (from the document graph; they do not replace the '
                'sources, cite only [S] labels):')


def user_prompt(question: str, as_of: str | None, chosen: list[dict], facts: list[str] | None = None) -> str:
    sources = '\n\n'.join(source_block(i, hit) for i, hit in enumerate(chosen, 1)) or '(no sources)'
    links = f"{FACTS_HEADER}\n" + '\n'.join(f'- {f}' for f in facts) + '\n\n' if facts else ''
    return (f"Reference date: {as_of or 'not given'}\n\nQuestion: {question.strip()}\n\n"
            f"Sources:\n\n{sources}\n\n{links}Answer:")


def check_citations(answer: str, sources: int) -> dict:
    cited = sorted({int(n) for n in _CITATION.findall(answer)})
    return {'cited': [f'S{n}' for n in cited if 1 <= n <= sources],
            'invalid_citations': [f'S{n}' for n in cited if not 1 <= n <= sources],
            'without_citation': not cited}


@dataclass
class AnswerGenerator:
    client: httpx.Client
    model: str
    count_tokens: object                 # str -> int, tokenizer of the answer model family
    tokenizer_id: str = ''
    seed: int = 0
    num_ctx: int = 8192
    think: bool | None = False
    model_digest: str | None = None
    facts_mode: bool = False             # ablation V3-G (E53): version links in the prompt; off for E50

    def options(self) -> dict:
        return {'temperature': 0, 'seed': self.seed, 'num_ctx': self.num_ctx, 'num_predict': MAX_NEW_TOKENS}

    def check_model(self) -> str:
        response = self.client.get('/api/tags')
        response.raise_for_status()
        tags = {item['name']: item for item in response.json().get('models', [])}
        if self.model not in tags or not tags[self.model].get('digest'):
            raise ValueError(f'Answer model {self.model} is not available with an identifiable digest.')
        self.model_digest = tags[self.model]['digest']
        return self.model_digest

    def config(self) -> dict:
        config = {'version': ANSWER_VERSION, 'model': self.model, 'model_digest': self.model_digest,
                  'options': self.options(), 'think': self.think, 'prompt_sha256': prompt_sha256(),
                  'context_budget': CONTEXT_BUDGET, 'max_chunks': MAX_CHUNKS, 'tokenizer': self.tokenizer_id}
        if self.facts_mode:     # only then, so the frozen configuration keeps its ID (E50)
            config['version_context'] = {'header': FACTS_HEADER}
        return config

    def config_id(self) -> str:
        return digest(self.config())

    def answer(self, question: str, as_of: str | None, hits: list[dict], facts: list[str] | None = None) -> dict:
        chosen, used = select_context(hits, self.count_tokens)
        facts = facts if self.facts_mode else None
        body = {'model': self.model, 'stream': False, 'options': self.options(),
                'messages': [{'role': 'system', 'content': SYSTEM_PROMPT},
                             {'role': 'user', 'content': user_prompt(question, as_of, chosen, facts)}]}
        if self.think is not None:
            body['think'] = self.think
        # The facts block lies outside CONTEXT_BUDGET (E53, unchanged for reproducibility); its size is
        # recorded separately so prompts over the budget stay visible.
        record = {'answer_config_id': self.config_id(), 'context_tokens': used, 'chunks_used': len(chosen),
                  **({'facts_used': len(facts or []),
                      'facts_tokens': self.count_tokens('\n'.join(f'- {f}' for f in facts)) if facts else 0}
                     if self.facts_mode else {}),
                  'sources': [{'label': f'S{i}', 'doc_id': h['doc_id'], 'chunk_id': h['chunk_id']}
                              for i, h in enumerate(chosen, 1)]}
        started = time.perf_counter()
        try:
            response = self.client.post('/api/chat', json=body)
            response.raise_for_status()
            data = response.json()
            text = data['message']['content'].strip()
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            return {**record, 'answer': None, 'technical_failure': f'{type(exc).__name__}: {exc}',
                    'answer_seconds': time.perf_counter() - started}
        return {**record, 'answer': text, **check_citations(text, len(chosen)),
                'done_reason': data.get('done_reason'), 'prompt_eval_count': data.get('prompt_eval_count'),
                'eval_count': data.get('eval_count'), 'answer_seconds': time.perf_counter() - started}
