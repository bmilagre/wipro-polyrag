"""Versioned relation vocabulary and conservative, source-based eligibility checks."""
from importlib.resources import files
import json
import re

from .config import digest, text_hash
from .extraction_scoring import norm_date

SCHEMA_TEXT = files('wipro.schemas').joinpath('relations-v1.json').read_text(encoding='utf-8')
SCHEMA = json.loads(SCHEMA_TEXT)
RELATION_TYPES = tuple(SCHEMA['relations'])
ENTITY_KINDS = tuple(SCHEMA['entity_kinds'])
RULE_VERSION = 'relation-checks-v1'
RESPONSE_VERSION = 'relation-output-v2'


def response_schema():
    # Separate branches make the direction and identity selector constraints part
    # of Ollama's decoding grammar, rather than relying on prompt instructions.
    def endpoint(kinds, current=False):
        return {'type': 'object', 'additionalProperties': False,
                'properties': {'kind': {'type': 'string', 'enum': kinds},
                               'text': {'type': 'string', **({'enum': ['']} if current else {'minLength': 1})},
                               'current_document': {'type': 'boolean', 'enum': [current]}},
                'required': ['kind', 'text', 'current_document']}
    branches = []
    for name, definition in SCHEMA['relations'].items():
        properties = {'type': {'type': 'string', 'enum': [name]},
                      'source': endpoint(definition['source'], current=definition['source'] == ['Document']),
                      'target': endpoint(definition['target']),
                      **{key: {'type': 'string'} for key in ('evidence', 'role', 'scope', 'conditions', 'valid_from', 'valid_to')}}
        properties['role'] = {'type': 'string', 'enum': ['customer', 'supplier'] if name == 'HAS_PARTY' else ['']}
        branches.append({'type': 'object', 'additionalProperties': False,
                         'properties': properties, 'required': list(properties)})
    return {'type': 'object', 'additionalProperties': False, 'required': ['relations'],
            'properties': {'relations': {'type': 'array', 'items': {'anyOf': branches}}}}


def response_schema_sha256():
    return digest(response_schema())


def valid_item(item):
    if not isinstance(item, dict) or item.get('type') not in RELATION_TYPES:
        return False
    if set(item) != {'type', 'source', 'target', 'evidence', 'role', 'scope', 'conditions', 'valid_from', 'valid_to'}:
        return False
    for key in ('evidence', 'role', 'scope', 'conditions', 'valid_from', 'valid_to'):
        if not isinstance(item.get(key), str):
            return False
    for side in ('source', 'target'):
        value = item.get(side)
        kinds = SCHEMA['relations'][item['type']][side]
        current = side == 'source' and kinds == ['Document']
        if (not isinstance(value, dict) or value.get('kind') not in kinds
                or not isinstance(value.get('text'), str) or type(value.get('current_document')) is not bool):
            return False
        if set(value) != {'kind', 'text', 'current_document'}:
            return False
        if value['current_document'] != current or (value['text'] != '' if current else not value['text'].strip()):
            return False
    return item['role'] in (('customer', 'supplier') if item['type'] == 'HAS_PARTY' else ('',))


def valid_span(text, span):
    if not isinstance(span, dict):
        return False
    start, end = span.get('start'), span.get('end')
    return (type(start) is int and type(end) is int and 0 <= start < end <= len(text)
            and text[start:end] == span.get('text'))


def candidate_id(candidate):
    return digest({key: candidate.get(key) for key in ('type', 'source', 'target', 'evidence',
                                                     'role', 'scope', 'conditions', 'valid_from', 'valid_to')})


def check_relation(text, candidate):
    """Return issues. Eligibility still requires unique endpoint resolution."""
    issues = []
    relation = candidate.get('type')
    if relation not in RELATION_TYPES:
        return ['Unknown relation type']
    quote = candidate.get('evidence')
    if not valid_span(text, quote):
        return ['Evidence does not match the source']
    sentence = quote['text']
    endpoints = {}
    for side in ('source', 'target'):
        endpoint = candidate.get(side, {})
        if endpoint.get('kind') not in SCHEMA['relations'][relation][side]:
            issues.append(f'Invalid {side} kind')
        if endpoint.get('current_document'):
            if endpoint.get('kind') != 'Document' or endpoint.get('text'):
                issues.append('Current-document endpoint must be a Document with empty text')
            if side == 'target':
                issues.append('Target must identify another object')
        else:
            mention = endpoint.get('evidence')
            if (not valid_span(text, mention) or mention['text'] != endpoint.get('text')
                    or not quote['start'] <= mention['start'] < mention['end'] <= quote['end']):
                issues.append(f'{side} mention is not supported by the relation evidence')
            else:
                endpoints[side] = mention
                if endpoint['kind'] == 'Contract':
                    prefix = text[quote['start']:mention['start']]
                    cue = r'\b(?:contract|agreement|vertrag|msa)\s*(?:(?:no\.?|number|id|identifier)\s*)?[:#]?\s*$'
                    if not re.search(cue, prefix, re.I) and not re.match(r'(?:contract|agreement|vertrag)\s+', endpoint['text'], re.I):
                        issues.append('Contract identity lacks explicit contract context')
    if issues:
        return issues
    if re.search(r"\b(?:not|never|cannot|proposed|draft|nicht|weder|entwurf)\b|n't\b", sentence, re.I):
        issues.append('Negated, proposed or draft statement needs review')
    for key in ('scope', 'conditions', 'valid_from', 'valid_to'):
        value = candidate.get(key, '')
        if not isinstance(value, str) or (value and value not in sentence):
            issues.append(f'{key} must be copied from the evidence')
    if re.search(r'\b(?:if|unless|except|only|wenn|sofern|nur)\b', sentence, re.I) and not candidate.get('conditions'):
        issues.append('Conditional statement needs explicit conditions')
    for key in ('valid_from', 'valid_to'):
        raw = candidate.get(key)
        if raw and not re.fullmatch(r'\d{4}-\d{2}-\d{2}', norm_date(raw) or ''):
            issues.append(f'{key} cannot be normalized to an unambiguous date')
    if candidate.get('valid_from') and candidate.get('valid_to'):
        if (norm_date(candidate['valid_from']) or '') > (norm_date(candidate['valid_to']) or ''):
            issues.append('Conflicting temporal bounds')
    if candidate.get('valid_from') and not re.search(r'\b(?:effective|takes effect|from|wirksam|ab)\b', sentence, re.I):
        issues.append('Validity start has no explicit temporal cue')
    if candidate.get('valid_to') and not re.search(r'\b(?:until|through|expires?|ends?|bis|endet)\b', sentence, re.I):
        issues.append('Validity end has no explicit temporal cue')
    target = endpoints.get('target')
    source = endpoints.get('source')
    before = text[quote['start']:target['start']] if target else ''
    after = text[target['end']:quote['end']] if target else ''
    between = text[source['end']:target['start']] if source and target and source['end'] <= target['start'] else ''
    cues = {
        'REFERENCES': r'\b(?:see|refer\w*|according to|pursuant to|siehe|verweis\w*)\b[^.;\n]{0,80}$',
        'AMENDS': r'\b(?:amend\w*|supplement\w*|ändert|ergänzt)\b[^.;\n]{0,80}$',
        'SUPERSEDES': r'\b(?:supersed\w*|replac\w*|succeeds|ersetzt)\b[^.;\n]{0,80}$',
        'APPLIES_TO': r'\b(?:applies? to|applies? only to|applicable to|gilt für|gilt nur für)\b[^.;\n]{0,80}$',
    }
    if relation in cues:
        if not re.search(cues[relation], between if source else before, re.I):
            issues.append('Missing explicit relationship cue before target')
        if not source and relation in ('AMENDS', 'SUPERSEDES'):
            prefix = before.rsplit('\n', 1)[-1].strip()
            if not re.match(r'(?:(?:this|the present|dies\w*)\b[^.;]{0,50}\s)?(?:amend\w*|supplement\w*|supersed\w*|replac\w*|succeeds|ändert|ergänzt|ersetzt)\b', prefix, re.I):
                issues.append('Implicit source is not explicitly the current document')
    if relation == 'HAS_PARTY':
        role = candidate.get('role')
        terms = {'customer': r'(?:customer|client|kunde)', 'supplier': r'(?:supplier|provider|lieferant|anbieter)'}
        term = terms.get(role)
        prefix = before.rsplit('\n', 1)[-1]
        _referred = r'(?:hereinafter\s+)?referred\s+to\s+(?:herein\s+)?as'
        if not term or not (re.search(term + r'\s*:\s*$', prefix, re.I)
                           or re.match(r'\s*\([^)]{0,40}?' + term + r'[^)]{0,20}?\)', after, re.I)
                           or re.match(r'\s+(?:' + _referred + r')\s+(?:the\s+)?["\']?' + term + r'["\']?\b', after, re.I)
                           or re.match(r'\s+(?:is|as)\s+(?:the\s+)?' + term + r'\b', after, re.I)):
            issues.append('Customer/supplier role is not explicit for the target')
    elif candidate.get('role'):
        issues.append('Role is only supported for HAS_PARTY')
    if relation == 'HAS_PRODUCT' and not re.search(r'\b(?:includes?|covers?|provides?|comprises?|umfasst|enthält)\b|\bproduct\s*:', between, re.I):
        issues.append('Co-occurrence does not establish a contractual product assignment')
    if relation == 'DESCRIBES':
        heading = text.splitlines()[0].strip() if text.splitlines() else ''
        own_prefix = text[text.rfind('\n', 0, target['start']) + 1:target['start']] if target else ''
        header_contract = (candidate['source'].get('current_document') and candidate['target']['kind'] == 'Contract'
            and quote['start'] < 500 and re.search(r'\b(?:agreement|contract|vertrag)\b', heading, re.I)
            and re.fullmatch(r'\s*(?:[\w -]*agreement|contract|vertrag)\s*(?:(?:no\.?|number|id|identifier)\s*)?[:#]?\s*', own_prefix, re.I)
            and not re.search(r'\b(?:see|refer\w*|amend\w*|draft|under|to)\b', heading + ' ' + own_prefix, re.I))
        if not header_contract and not re.search(r'\b(?:this document describes|this document concerns|dieses dokument beschreibt)\b[^.;\n]{0,80}$', before, re.I):
            issues.append('Mention alone does not establish the document subject')
    if relation in ('AMENDS', 'SUPERSEDES', 'APPLIES_TO') and not candidate.get('scope'):
        issues.append('Affected scope is not explicit')
    if relation in ('AMENDS', 'SUPERSEDES') and candidate.get('scope'):
        scope = candidate['scope'].casefold()
        if candidate['target']['text'].casefold() in scope and not re.search(r'\b(?:entire|whole|full|vollständig|gesamt\w*)\b', scope):
            issues.append('Target identifier alone does not establish the affected scope')
    if candidate['source'].get('current_document') and relation == 'REFERENCES':
        if not re.match(r'\s*(?:see|refer\w*|according to|pursuant to|this document|siehe|verweis\w*)\b', before.rsplit('\n', 1)[-1], re.I):
            issues.append('Reference source is not explicitly the current document')
    if candidate['source'].get('current_document') and relation == 'APPLIES_TO':
        prefix = before.rsplit('\n', 1)[-1].strip().casefold()
        scope = candidate.get('scope', '').casefold()
        if not (prefix.startswith(('this document', 'this agreement', 'this clause', 'dieses dokument', 'diese regelung'))
                or (scope and prefix.startswith(scope))):
            issues.append('Applicability needs an explicit current-document or provision subject')
    return issues


def schema_sha256():
    return text_hash(SCHEMA_TEXT)
