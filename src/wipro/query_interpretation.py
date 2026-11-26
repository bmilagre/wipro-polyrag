"""V3 query interpretation (E17): one local SLM call, then deterministic rule checks.

The SLM only copies spans from the question and labels them; it never normalizes dates and never
sees gold data. Every accepted value must occur in the question text. Dates are parsed here with
their precision preserved (a month stays a month). Only checked conditions may trigger filters.
"""
from __future__ import annotations

import calendar
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from hashlib import sha256
import json
import re

import httpx

from .document_category import CATEGORIES, CATEGORY_TERMS
from .relation_resolution import canonical
from .relation_schema import ENTITY_KINDS

INTERPRETATION_VERSION = 'v3-interpretation-v2'
INTENTS = ('fact', 'valid_value', 'contradiction', 'unclear')
TIME_ROLES = ('validity', 'assessment', 'unclear')
ENTITY_KIND_VALUES = tuple(kind for kind in ENTITY_KINDS if kind != 'Document')

SYSTEM_PROMPT = """You analyse a business question for a document search system. You do not answer it.
Copy text spans exactly as they appear in the question; never invent, translate or normalize them.
- entities: named organizations, contracts (identifiers), products, pools, locations, services, projects or persons.
  Copy only the name itself, never a following common noun: in "Nimbusforge GPU reservation" the entity is "Nimbusforge".
  A possessive company name ("Redwood's") is the organization "Redwood". Companies, providers, suppliers and customers
  are Organization, never Person; use Person only for named individuals.
- customer: the organization the question explicitly names as the customer, else "".
- document_type: the business document type the question explicitly asks about, else "".
- sought_fact: the fact asked for, in a few words copied from the question (e.g. "committed power").
- intent: "valid_value" if the question asks which value applies or applied at some time, "contradiction" if it asks about conflicting values, "fact" for a plain fact, else "unclear".
- times: every date or period in the question, copied exactly, with role "validity" (the time the value must be valid), "assessment" (the time from which the question is asked, e.g. "As of 20 June, ... for July") or "unclear".
- ambiguities: short notes on anything that cannot be determined from the question."""


def response_schema() -> dict:
    text = {'type': 'string'}
    return {
        'type': 'object',
        'properties': {
            'entities': {'type': 'array', 'items': {
                'type': 'object', 'properties': {'text': text, 'kind': {'type': 'string', 'enum': list(ENTITY_KIND_VALUES)}},
                'required': ['text', 'kind']}},
            'customer': text,
            'document_type': {'type': 'string', 'enum': [''] + list(CATEGORIES)},
            'sought_fact': text,
            'intent': {'type': 'string', 'enum': list(INTENTS)},
            'times': {'type': 'array', 'items': {
                'type': 'object', 'properties': {'text': text, 'role': {'type': 'string', 'enum': list(TIME_ROLES)}},
                'required': ['text', 'role']}},
            'ambiguities': {'type': 'array', 'items': text},
        },
        'required': ['entities', 'customer', 'document_type', 'sought_fact', 'intent', 'times', 'ambiguities'],
    }


def prompt_sha256() -> str:
    return sha256((SYSTEM_PROMPT + '\n' + json.dumps(response_schema(), sort_keys=True)).encode()).hexdigest()


def user_prompt(question: str, as_of: str | None) -> str:
    reference = f'Reference date of the question set: {as_of}\n' if as_of else ''
    return f'{reference}Question: {question}'


# --- dates -------------------------------------------------------------------------------------

_MONTHS = {name.casefold(): number for number, name in enumerate(calendar.month_name) if name}
_MONTHS.update({name.casefold(): number for number, name in enumerate(calendar.month_abbr) if name})
_MONTH = r'(' + '|'.join(sorted(_MONTHS, key=len, reverse=True)) + r')\.?'


@dataclass(frozen=True)
class Period:
    """Half-open interval [start, end) with the precision stated in the question."""
    start: date
    end: date
    precision: str      # 'day' | 'month' | 'year'

    def as_dict(self) -> dict:
        return {'start': self.start.isoformat(), 'end': self.end.isoformat(), 'precision': self.precision}


def _month_period(year: int, month: int) -> Period:
    return Period(date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1]) + timedelta(days=1),
                  'month')


def parse_period(text: str) -> Period | None:
    """Parse one copied date expression; None if it is not an explicit, complete date or period."""
    value = ' '.join(text.strip().strip('.,;').split())
    try:
        if m := re.fullmatch(r'(\d{4})-(\d{2})-(\d{2})', value):
            day = date(int(m[1]), int(m[2]), int(m[3]))
            return Period(day, day + timedelta(days=1), 'day')
        if m := re.fullmatch(r'(?:the\s+)?(\d{1,2})(?:st|nd|rd|th)?\.?\s+(?:of\s+)?' + _MONTH + r',?\s+(\d{4})', value, re.I):
            day = date(int(m[3]), _MONTHS[m[2].casefold()], int(m[1]))
            return Period(day, day + timedelta(days=1), 'day')
        if m := re.fullmatch(_MONTH + r'\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})', value, re.I):
            day = date(int(m[3]), _MONTHS[m[1].casefold()], int(m[2]))
            return Period(day, day + timedelta(days=1), 'day')
        if m := re.fullmatch(r'(\d{4})-(\d{2})', value):
            return _month_period(int(m[1]), int(m[2]))
        if m := re.fullmatch(_MONTH + r',?\s+(\d{4})', value, re.I):
            return _month_period(int(m[2]), _MONTHS[m[1].casefold()])
        if m := re.fullmatch(r'(\d{4})', value):
            return Period(date(int(m[1]), 1, 1), date(int(m[1]) + 1, 1, 1), 'year')
    except ValueError:      # e.g. 31 February
        return None
    return None


# --- interpretation ----------------------------------------------------------------------------

@dataclass
class Interpretation:
    entities: list[dict] = field(default_factory=list)
    customer: str | None = None
    document_type: str | None = None
    sought_fact: str | None = None
    intent: str = 'unclear'
    validity: Period | None = None
    validity_origin: str | None = None          # 'question' | 'reference_date' | None
    assessment: Period | None = None
    rejected: list[dict] = field(default_factory=list)
    ambiguities: list[str] = field(default_factory=list)
    valid: bool = True

    def as_dict(self) -> dict:
        data = asdict(self)
        data['validity'] = self.validity.as_dict() if self.validity else None
        data['assessment'] = self.assessment.as_dict() if self.assessment else None
        return data


def _occurs(span: str, question: str) -> bool:
    return bool(span.strip()) and canonical(span) in canonical(question)


def check(raw: object, question: str, as_of: str | None) -> Interpretation:
    """Rule checks for the SLM output. Anything not traceable to the question is rejected."""
    result = Interpretation()
    if not isinstance(raw, dict):
        result.valid = False
        result.rejected.append({'field': '*', 'reason': 'output is not an object'})
        return result
    for entity in raw.get('entities') or []:
        if (isinstance(entity, dict) and entity.get('kind') in ENTITY_KIND_VALUES
                and isinstance(entity.get('text'), str) and _occurs(entity['text'], question)):
            result.entities.append({'text': entity['text'].strip(), 'kind': entity['kind']})
        else:
            result.rejected.append({'field': 'entities', 'value': entity, 'reason': 'not in question or invalid kind'})
    customer = raw.get('customer')
    if isinstance(customer, str) and customer.strip():
        if _occurs(customer, question):
            result.customer = customer.strip()
        else:
            result.rejected.append({'field': 'customer', 'value': customer, 'reason': 'not in question'})
    doc_type = raw.get('document_type')
    if isinstance(doc_type, str) and doc_type:
        # The type must be named in the question with the same words the category rule uses.
        # A question naming a further type ("invoiced ... does it match the contract?") needs both
        # kinds of document, so no type narrows the search.
        words = {m.group(0).casefold() for terms in CATEGORY_TERMS.values()
                 for m in re.finditer(r'\b(?:' + terms + r')', question, re.I)}
        own = re.compile(r'(?:' + CATEGORY_TERMS[doc_type] + r')$', re.I) if doc_type in CATEGORY_TERMS else None
        if own and words and any(own.match(w) for w in words) and not all(own.match(w) for w in words):
            result.rejected.append({'field': 'document_type', 'value': doc_type, 'reason': 'several types named in question'})
        elif own and any(own.match(w) for w in words):
            result.document_type = doc_type
        else:
            result.rejected.append({'field': 'document_type', 'value': doc_type, 'reason': 'type not named in question'})
    fact = raw.get('sought_fact')
    if isinstance(fact, str) and fact.strip():
        if _occurs(fact, question):
            result.sought_fact = fact.strip()
        else:
            result.rejected.append({'field': 'sought_fact', 'value': fact, 'reason': 'not in question'})
    intent = raw.get('intent')
    result.intent = intent if intent in INTENTS else 'unclear'
    validity, assessment, unclear = [], [], []
    for item in raw.get('times') or []:
        text = item.get('text') if isinstance(item, dict) else None
        if not isinstance(text, str) or not _occurs(text, question):
            result.rejected.append({'field': 'times', 'value': item, 'reason': 'not in question'})
            continue
        period = parse_period(text)
        if period is None:
            result.rejected.append({'field': 'times', 'value': item, 'reason': 'not an explicit complete date'})
            continue
        {'validity': validity, 'assessment': assessment}.get(item.get('role'), unclear).append(period)
    if len(unclear) == 1 and not validity:
        validity = unclear          # a single date of unclear role is the time the value must hold
    elif unclear:
        result.ambiguities.append('several dates with unclear role')
    if len(validity) == 1:
        result.validity, result.validity_origin = validity[0], 'question'
    elif len(validity) > 1:
        result.ambiguities.append('several validity dates')
    if len(assessment) == 1:
        result.assessment = assessment[0]
    if result.validity is None and not validity and not unclear and as_of:
        if mentions_date(question):
            # The question names a date the model did not report; never fall back to the reference date.
            result.ambiguities.append('date in question not interpreted; reference date not used')
            return _finish(result, raw)
        period = parse_period(as_of)
        if period is not None and period.precision == 'day':
            result.validity, result.validity_origin = period, 'reference_date'
    return _finish(result, raw)


def _finish(result: Interpretation, raw: dict) -> Interpretation:
    result.ambiguities += [a for a in raw.get('ambiguities') or [] if isinstance(a, str) and a.strip()]
    # Without any checked search condition the interpretation cannot narrow the search (E16 fallback).
    if not (result.entities or result.customer or result.document_type or result.sought_fact
            or result.validity_origin == 'question'):
        result.valid = False
    return result


_DATE_HINT = re.compile(r'\b\d{4}-\d{2}\b|\b' + _MONTH + r'(?=[\s,]|$)|\b(?:19|20)\d{2}\b', re.I)


def mentions_date(question: str) -> bool:
    # "may" is a month and a verb; only count it next to a day or year.
    for m in _DATE_HINT.finditer(question):
        if m.group(0).casefold().rstrip('.') == 'may' and not re.search(
                r'\d\s*$', question[:m.start()]) and not re.match(r'\s*\d', question[m.end():]):
            continue
        return True
    return False


class SlmInterpreter:
    """One structured Ollama chat call per question; same client conventions as the extractors."""

    def __init__(self, client: httpx.Client, model: str, *, seed: int = 0, num_ctx: int = 4096,
                 num_predict: int = 512, think: bool | None = False):
        self.client, self.model, self.think = client, model, think
        self.options = {'temperature': 0, 'seed': seed, 'num_ctx': num_ctx, 'num_predict': num_predict}
        self.model_digest = None

    def check_model(self) -> str:
        """Record the installed model digest; refuse a model without an identifiable digest."""
        response = self.client.get('/api/tags')
        response.raise_for_status()
        tags = {item['name']: item for item in response.json().get('models', [])}
        if self.model not in tags or not tags[self.model].get('digest'):
            raise ValueError(f'SLM {self.model} is not available with an identifiable digest.')
        self.model_digest = tags[self.model]['digest']
        return self.model_digest

    def config(self) -> dict:
        return {'version': INTERPRETATION_VERSION, 'model': self.model, 'model_digest': self.model_digest,
                'options': self.options, 'think': self.think, 'prompt_sha256': prompt_sha256()}

    def ask(self, question: str, as_of: str | None) -> dict:
        body = {'model': self.model, 'stream': False, 'options': self.options, 'format': response_schema(),
                'messages': [{'role': 'system', 'content': SYSTEM_PROMPT},
                             {'role': 'user', 'content': user_prompt(question, as_of)}]}
        if self.think is not None:
            body['think'] = self.think
        response = self.client.post('/api/chat', json=body)
        response.raise_for_status()
        data = response.json()
        if data.get('done_reason') not in (None, 'stop'):
            raise ValueError(f"Interpretation truncated ({data.get('done_reason')}).")
        return json.loads(data['message']['content'])

    def interpret(self, question: str, as_of: str | None) -> tuple[Interpretation, dict]:
        """Returns the checked interpretation and the raw output (or the technical failure)."""
        try:
            raw = self.ask(question, as_of)
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            result = check({}, question, as_of)
            result.valid = False
            return result, {'technical_failure': f'{type(exc).__name__}: {exc}'}
        return check(raw, question, as_of), {'raw': raw}
