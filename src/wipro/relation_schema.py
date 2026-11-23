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
RESPONSE_VERSION = 'relation-output-v3'
MAX_RELATIONS = 15   # per window (v3); with MAX_EVIDENCE the answer always fits the token budget
MAX_EVIDENCE = 600   # characters per evidence quote (v3)
MENTION_EXCLUDED_KINDS = ('Person',)   # v3: persons only via roles, not as bare mentions (email headers, attendee lists)

# A clause character; "No." / "Nr." abbreviations do not end the clause.
_CLAUSE = r'(?:[^.;\n]|(?<=\bno)\.|(?<=\bnr)\.)'
_SECTION = r'(?:\d+(?:\.\d+)*[.)]?\s+|\([a-z0-9]{1,4}\)\s+|[-*•]\s+)?'
_SELF_NOUN = (r'(?:this|the present|dies\w*)\s+(?:document|agreement|contract|amendment|addendum|supplement'
              r'|order(?:\s+form)?|renewal\s+order|schedule|annex|appendix|exhibit|clause|section|provision'
              r'|dokument|vertrag|nachtrag|vereinbarung|regelung|klausel|bestimmung|anlage|anhang)\b'
              r'(?:\s+(?:no\.?|nr\.?|number)\s*[\w-]+)?')
_CHANGE_VERB = r'(?:amend\w*|supplement\w*|modif(?:y|ies)|supersed\w*|replac\w*|succeeds|ändert|ergänzt|ersetzt)'
_PROVISION = r'(?:\w+\s+)?(?:schedule|annex|appendix|exhibit|attachment|anlage|anhang|beilage)\b'
_ONLY_SCOPE = r'\W*(?:only|solely|exclusively|nur|ausschlie(?:ss|ß)lich)?\W*'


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
                      'target': endpoint([k for k in definition['target'] if name != 'MENTIONS' or k not in MENTION_EXCLUDED_KINDS]),
                      **{key: {'type': 'string'} for key in ('evidence', 'role', 'scope', 'conditions', 'valid_from', 'valid_to')}}
        properties['evidence'] = {'type': 'string', 'maxLength': MAX_EVIDENCE}
        properties['role'] = {'type': 'string', 'enum': ['customer', 'supplier'] if name == 'HAS_PARTY' else ['']}
        branches.append({'type': 'object', 'additionalProperties': False,
                         'properties': properties, 'required': list(properties)})
    return {'type': 'object', 'additionalProperties': False, 'required': ['relations'],
            'properties': {'relations': {'type': 'array', 'maxItems': MAX_RELATIONS, 'items': {'anyOf': branches}}}}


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
    target = endpoints.get('target')
    source = endpoints.get('source')
    before = text[quote['start']:target['start']] if target else ''
    after = text[target['end']:quote['end']] if target else ''
    between = text[source['end']:target['start']] if source and target and source['end'] <= target['start'] else ''
    if re.search(r"\b(?:not|never|cannot|proposed|draft|nicht|weder|entwurf)\b|n't\b", sentence, re.I):
        issues.append('Negated, proposed or draft statement needs review')
    for key in ('scope', 'conditions', 'valid_from', 'valid_to'):
        value = candidate.get(key, '')
        if not isinstance(value, str) or (value and value not in sentence):
            issues.append(f'{key} must be copied from the evidence')
    conditional = sentence
    if relation == 'APPLIES_TO' and target:
        # "applies only to X" / "applies to X only" restricts the target; it is not a condition.
        conditional = (re.sub(r'\b(?:(?:applies?|applicable)\s+only\s+to|gilt\s+nur\s+für)\b', ' ', before, flags=re.I)
                       + ' ' + re.sub(r'^\s+only\b', ' ', after, flags=re.I))
    if re.search(r'\b(?:if|unless|except|only|wenn|sofern|nur)\b', conditional, re.I) and not candidate.get('conditions'):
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
    reference_cue = (r'(?:see|refer\w*|according to|pursuant to|in accordance with'
                     r'|as (?:defined|set out|specified|described) in|siehe|verweis\w*|gemä(?:ss|ß))')
    cues = {
        'REFERENCES': r'\b' + reference_cue + r'\b[^.;\n]{0,80}$',
        'AMENDS': r'\b(?:amend\w*|supplement\w*|modif(?:y|ies)|ändert|ergänzt)\b' + _CLAUSE + r'{0,80}$',
        'SUPERSEDES': r'\b(?:supersed\w*|replac\w*|succeeds|ersetzt)\b' + _CLAUSE + r'{0,80}$',
        'APPLIES_TO': r'\b(?:applies? to|applies? only to|applicable to|gilt für|gilt nur für)\b' + _CLAUSE + r'{0,80}$',
    }
    # A leading "AMENDMENT No. 1 / to the ... Agreement" heading names the current document as the amendment.
    amendment_heading = (relation == 'AMENDS' and not source and target and not text[:quote['start']].strip()
        and re.fullmatch(r'\s*(?:amendment|addendum|supplement|nachtrag)\s*(?:(?:no\.?|nr\.?|number)\s*[\w-]+)?\s*\n'
                         r'\s*(?:to|zu[mr]?)\s+(?:the\s+|de[mn]\s+)?'
                         r'(?:(?:[\w-]+\s+){0,4}(?:agreement|contract|vertrag\w*|vereinbarung)\s+(?:(?:no\.?|nr\.?|number)\s*:?\s*)?)?',
                         before, re.I))
    if relation in cues and not amendment_heading:
        if not re.search(cues[relation], between if source else before, re.I):
            issues.append('Missing explicit relationship cue before target')
        if not source and relation in ('AMENDS', 'SUPERSEDES'):
            prefix = re.sub('^' + _SECTION, '', before.rsplit('\n', 1)[-1].strip(), flags=re.I)
            scope = candidate.get('scope', '')
            # "For <scope>, this agreement succeeds ..." keeps the current document as the subject.
            lead = re.match(re.escape(scope) + r'\s*,\s*', prefix, re.I) if scope else None
            prefix = prefix[lead.end():] if lead else prefix
            if not re.match(r'(?:(?:this|the present|dies\w*)\b' + _CLAUSE + r'{0,50}\s)?' + _CHANGE_VERB + r'\b', prefix, re.I):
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
    if relation == 'HAS_PRODUCT':
        reverse = text[target['end']:source['start']] if source and target and target['end'] <= source['start'] else ''
        forward = re.search(r'\b(?:includes?|covers?|provides?|comprises?|delivers?|supplies|umfasst|enthält|beinhaltet|liefert)\b'
                            r'|\b(?:products?|produkte?)\s*:', between, re.I)
        # "<product> is provided under <contract>" states the same assignment in passive voice.
        passive = re.match(r'\s*,?\s*(?:which\s+)?(?:is|are|shall be|will be)\s+(?:provided|delivered|supplied|licen[cs]ed|included|covered)'
                           r'\s+(?:under|by|in|pursuant to)\b' + _CLAUSE + r'{0,40}$', reverse, re.I)
        if not (forward or passive):
            issues.append('Co-occurrence does not establish a contractual product assignment')
    if relation == 'DESCRIBES':
        heading = text.splitlines()[0].strip() if text.splitlines() else ''
        own_prefix = text[text.rfind('\n', 0, target['start']) + 1:target['start']] if target else ''
        header_contract = (candidate['source'].get('current_document') and candidate['target']['kind'] == 'Contract'
            and quote['start'] < 500 and re.search(r'\b(?:agreement|contract|vertrag)\b', heading, re.I)
            and re.fullmatch(r'\s*(?:[\w -]*agreement|contract|vertrag)\s*(?:(?:no\.?|number|id|identifier)\s*)?[:#]?\s*', own_prefix, re.I)
            and not re.search(r'\b(?:see|refer\w*|amend\w*|draft|under|to)\b', heading + ' ' + own_prefix, re.I))
        subject = (r'\b(?:(?:this|the present)\s+(?:document|agreement|contract|order\s+form)\s+(?:describes|concerns|sets\s+out)'
                   r'|(?:dieses\s+dokument|dieser\s+vertrag)\s+(?:beschreibt|betrifft))\b[^.;\n]{0,80}$')
        if not header_contract and not re.search(subject, before, re.I):
            issues.append('Mention alone does not establish the document subject')
    if relation in ('AMENDS', 'SUPERSEDES', 'APPLIES_TO') and re.fullmatch(_ONLY_SCOPE, candidate.get('scope', ''), re.I):
        issues.append('Affected scope is not explicit')
    if relation in ('AMENDS', 'SUPERSEDES') and candidate.get('scope'):
        scope = candidate['scope'].casefold()
        # "supersedes Schedule 1." replaces exactly that named provision as a whole.
        whole_provision = (relation == 'SUPERSEDES' and re.match(_PROVISION, candidate['target']['text'], re.I)
                           and re.fullmatch(r'\s*[.;]?\s*', after))
        if (candidate['target']['text'].casefold() in scope and not whole_provision
                and not re.search(r'\b(?:entire|whole|full|vollständig|gesamt\w*)\b', scope)):
            issues.append('Target identifier alone does not establish the affected scope')
    if candidate['source'].get('current_document') and relation == 'REFERENCES':
        prefix = re.sub('^' + _SECTION, '', before.rsplit('\n', 1)[-1].strip(), flags=re.I)
        if not re.match(r'(?:' + reference_cue + '|' + _SELF_NOUN + r')\b', prefix, re.I):
            issues.append('Reference source is not explicitly the current document')
    if candidate['source'].get('current_document') and relation == 'APPLIES_TO':
        prefix = re.sub('^' + _SECTION, '', before.rsplit('\n', 1)[-1].strip(), flags=re.I)
        scope = candidate.get('scope', '')
        if not (re.match(_SELF_NOUN, prefix, re.I) or (scope and prefix.casefold().startswith(scope.casefold()))):
            issues.append('Applicability needs an explicit current-document or provision subject')
    return issues


def schema_sha256():
    return text_hash(SCHEMA_TEXT)
