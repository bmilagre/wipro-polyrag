"""Generative SLM as an extractor with the same interface as GLiNER2 (TF1, E36).

`OllamaSlmExtractor.extract_entities_long` mirrors the GLiNER2 call made by `extract_document`:
the same word windows (chunk_size/chunk_overlap), the same field labels and descriptions, and
output as `{'entities': {field: [{'text', 'start', 'end', 'confidence'}]}}` with global
character offsets. `extract_document` then applies the identical evidence check and field
rules to both methods.

Method-specific post-processing (part of the SLM method, reported with it):
- The model copies values verbatim; each value is located in its window (exact match first,
  then case-insensitive with flexible whitespace). The offsets come from the source text.
- A value that cannot be located keeps `start`/`end` = None and is rejected by the evidence
  check (counted as invalid evidence, i.e. false positive, E36).
- The model gives no calibrated confidence; every value gets confidence 1.0, so the threshold
  has no effect for the SLM.
- `document_type` is a classification: the model returns a label from `label_vocab` and the
  text that supports it; the label is passed on as `label`.
"""
from __future__ import annotations

from hashlib import sha256
import json
import re

import httpx

SYSTEM_PROMPT = (
    'You extract attributes from one excerpt of a document in a company knowledge base: '
    'contracts, invoices, emails, chat threads, tickets, meeting notes, wiki pages or CRM records. '
    'Treat every field independently: also when the excerpt is not a contract, list the '
    'organizations, customers, suppliers, products, identifiers and references it explicitly names. '
    'For every field, list each value that the excerpt explicitly states. '
    'Copy every value character for character from the excerpt; do not normalize, translate, '
    'complete or infer values. Use a separate item for each distinct value. '
    'For names, identifiers, references and dates, copy only the value itself. '
    'For document_type, copy the shortest contiguous phrase or header fragment that shows the '
    'type; one short phrase is enough. Never copy an entire email, thread, paragraph or excerpt '
    'as classification evidence. Do not concatenate separate passages into one text value. '
    'Return an empty list for a field the excerpt does not state. '
    'Use only the excerpt, not general knowledge.'
)


def word_windows(text: str, size: int, overlap: int) -> list[tuple[int, int]]:
    """Character ranges of windows of `size` words with `overlap` words of overlap."""
    if size <= 0 or not 0 <= overlap < size:
        raise ValueError('Window size must be positive and overlap smaller than the size.')
    words = [m.span() for m in re.finditer(r'\S+', text)]
    if not words:
        return []
    out, step = [], size - overlap
    for i in range(0, len(words), step):
        part = words[i:i + size]
        out.append((part[0][0], part[-1][1]))
        if i + size >= len(words):
            break
    return out


def locate(window: str, value: str) -> tuple[int, int] | None:
    """Position of a copied value in the window: exact, then case/whitespace tolerant."""
    value = value.strip()
    if not value:
        return None
    i = window.find(value)
    if i >= 0:
        return i, i + len(value)
    tokens = value.split()
    m = re.search(r'\s+'.join(map(re.escape, tokens)), window, re.I)
    return m.span() if m else None


def response_schema(fields: list[str], label_vocab: list[str]) -> dict:
    item = {'type': 'object', 'properties': {'text': {'type': 'string'}}, 'required': ['text']}
    typed = {'type': 'object', 'required': ['label', 'text'],
             'properties': {'label': {'type': 'string', 'enum': label_vocab}, 'text': {'type': 'string'}}}
    return {'type': 'object', 'required': fields,
            'properties': {f: {'type': 'array', 'items': typed if f == 'document_type' else item}
                           for f in fields}}


def user_prompt(excerpt: str, labels: dict[str, str], label_vocab: list[str]) -> str:
    lines = ['Fields (name: definition):']
    lines += [f'- {name}: {description}' for name, description in labels.items()]
    if 'document_type' in labels:
        lines.append('For document_type, choose the label from this list that describes the whole '
                     'document and copy only a short verbatim phrase or header fragment that '
                     'supports that label, not the whole document. If no phrase names the type, copy '
                     'one short line that shows the form of the document, without line breaks (for example '
                     'a single "Subject: ..." line, one chat message or one ticket field name): ' + ', '.join(label_vocab))
    lines += ['', 'Excerpt:', '"""', excerpt, '"""']
    return '\n'.join(lines)


class OllamaSlmExtractor:
    def __init__(self, url: str, model: str, *, label_vocab: list[str], seed: int = 0,
                 num_ctx: int = 4096, num_predict: int = 512, timeout: float = 600,
                 think: bool | None = None, client: httpx.Client | None = None):
        self.model = model
        self.think = think                 # None: do not send; False disables a thinking mode
        self.label_vocab = sorted(set(label_vocab))
        self.options = {'temperature': 0, 'seed': seed, 'num_ctx': num_ctx, 'num_predict': num_predict}
        self.client = client or httpx.Client(base_url=url, timeout=timeout, trust_env=False)
        self.log: list[dict] = []          # raw responses for provenance
        self.stats = {'windows': 0, 'invalid_json': 0, 'values': 0, 'unlocated': 0}

    def prompt_sha256(self) -> str:
        return sha256((SYSTEM_PROMPT + '\n' + json.dumps(self.label_vocab)).encode()).hexdigest()

    def _ask(self, excerpt: str, labels: dict[str, str]) -> dict | None:
        body = {'model': self.model, 'stream': False, 'options': self.options,
                'format': response_schema(list(labels), self.label_vocab),
                'messages': [{'role': 'system', 'content': SYSTEM_PROMPT},
                             {'role': 'user', 'content': user_prompt(excerpt, labels, self.label_vocab)}]}
        if self.think is not None:
            body['think'] = self.think
        response = self.client.post('/api/chat', json=body)
        response.raise_for_status()
        data = response.json()
        content = data.get('message', {}).get('content', '')
        self.log.append({'content': content, 'eval_count': data.get('eval_count'),
                         'total_duration_ns': data.get('total_duration')})
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            self.stats['invalid_json'] += 1
            return None
        if not isinstance(parsed, dict):
            self.stats['invalid_json'] += 1
            return None
        return parsed

    def extract_entities_long(self, text, labels, *, threshold=0.5, chunk_size=384, chunk_overlap=64,
                              batch_size=1, include_spans=True, include_confidence=True):
        del threshold, batch_size, include_spans, include_confidence   # GLiNER-only arguments
        entities: dict[str, list[dict]] = {name: [] for name in labels}
        for w_start, w_end in word_windows(text, chunk_size, chunk_overlap):
            window = text[w_start:w_end]
            self.stats['windows'] += 1
            parsed = self._ask(window, labels)
            if parsed is None:
                continue
            for field in labels:
                for item in parsed.get(field) or []:
                    if not isinstance(item, dict) or not isinstance(item.get('text'), str):
                        continue
                    self.stats['values'] += 1
                    span = locate(window, item['text'])
                    if span is None:
                        self.stats['unlocated'] += 1
                        value = {'text': item['text'], 'start': None, 'end': None, 'confidence': 1.0}
                    else:
                        start, end = w_start + span[0], w_start + span[1]
                        value = {'text': text[start:end], 'start': start, 'end': end, 'confidence': 1.0}
                    if field == 'document_type' and isinstance(item.get('label'), str):
                        value['label'] = item['label']
                    entities[field].append(value)
        return {'entities': entities}
