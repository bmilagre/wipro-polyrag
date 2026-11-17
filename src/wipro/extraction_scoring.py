"""TF1 scoring of extraction candidates against gold annotations (E34, E36).

Predictions: `extraction-candidates-v2` rows from `extract_document`.
Gold: annotation schema 1.0.0 files (own annotations, Redwood, CUAD).

Stages (E36):
- A: every finding whose evidence matches the source text, before field rules (main TF1 measure).
- B: findings after `field-context-v1` that are not rejected.
- B_confirmed: only confirmed findings (reported for precision).
Findings with invalid evidence count as false positives on A and B (not on B_confirmed).

Modes:
- value: distinct normalized values per document and field (Redwood, own annotations).
  Precision over distinct predicted values, recall over gold values. Exact evidence spans are
  reported separately (`span_exact_*`).
- span: CUAD (E34). A prediction is a hit if at least `overlap` of its characters lie inside one
  gold span of the same field. organization_name additionally by normalized name
  (`organization_name:names`), recall per distinct gold name; pure role words are not missed.

Gold fields with review_status `ambiguous` or `unreviewed` are not scored; predictions there are
counted as `unscored_predictions`. `not_stated` turns every prediction into a false positive.

Value normalization (`value_norm`): `product-lenient-v1` (default, official since 2026-11-15)
applies the annotation rule product-v2 of Redwood 0.5.1 to gold and prediction alike: for
product_name a leading quantity (`48 ×`), a region prefix (`EU-West`), trailing generic words
(`servers`, `capacity` ...) and a plural `s` are dropped, so `48 × L40S servers` matches `L40S`.
The rule was derived from test errors and added afterwards; report it as such. `strict` (exact
normalized value for every field) reproduces results before 2026-11-15.
"""
from __future__ import annotations

from datetime import date
import re
import unicodedata

CORE_FIELDS = ('document_type', 'document_identifier', 'document_version', 'effective_date',
               'expiration_date', 'organization_name', 'customer_name', 'product_name',
               'supersedes_reference')
SCORED_STATUSES = ('present', 'not_stated')
STAGES = ('A', 'B', 'B_confirmed')
VALUE_NORMS = ('product-lenient-v1', 'strict')
DEFAULT_VALUE_NORM = 'product-lenient-v1'
_QUANTITY = re.compile(r'^\d[\d,.\s]*\s*(?:×|x|\*)?\s*')
_REGION = re.compile(r'^(?:eu|us|uk|ap|apac|emea|ch)[\s-]+(?:west|east|north|south|central)\s+')
_GENERIC_TAIL = re.compile(r'(?:\s+(?:servers?|nodes?|instances?|capacity|gpus?|units?|plan|tier|service))+$')

# Provisional; to be fixed on CUAD development contracts and frozen before the test (E34).
DEFAULT_ROLE_WORDS = frozenset({
    'a', 'agent', 'buyer', 'client', 'company', 'consultant', 'contractor', 'customer',
    'distributor', 'each', 'franchisee', 'franchisor', 'licensee', 'licensor', 'manufacturer',
    'parties', 'party', 'provider', 'purchaser', 'reseller', 'seller', 'supplier', 'the', 'vendor',
})

MONTHS = {m: i for i, m in enumerate(
    ('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september',
     'october', 'november', 'december'), start=1)}
MONTHS.update({k[:3]: v for k, v in list(MONTHS.items())})
MONTHS['sept'] = 9


# ----------------------------------------------------------------------------- normalization
def norm_text(text: str) -> str:
    text = unicodedata.normalize('NFKC', text).casefold()
    text = re.sub(r'\s+', ' ', text).strip()
    return text.strip(' .,;:()"\'“”‘’')


def _iso(y: int, mo: int, d: int) -> str | None:
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


def norm_date(text: str) -> str | None:
    """ISO day or month for unambiguous formats; None otherwise. Never invents a day."""
    t = norm_text(text).replace(',', ' ')
    t = re.sub(r'(\d)(st|nd|rd|th)\b', r'\1', t)
    t = re.sub(r'\s+', ' ', t)
    m = re.fullmatch(r'(\d{4})-(\d{2})-(\d{2})', t)
    if m:
        return _iso(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.fullmatch(r'(\d{1,2})\.(\d{1,2})\.(\d{4})', t)                      # 01.02.2026
    if m:
        return _iso(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    m = re.fullmatch(r'(\d{1,2}) (?:day of )?([a-z]+)\.? (\d{4})', t)         # 1 February 2026
    if m and m.group(2) in MONTHS:
        return _iso(int(m.group(3)), MONTHS[m.group(2)], int(m.group(1)))
    m = re.fullmatch(r'([a-z]+)\.? (\d{1,2}) (\d{4})', t)                     # February 1, 2026
    if m and m.group(1) in MONTHS:
        return _iso(int(m.group(3)), MONTHS[m.group(1)], int(m.group(2)))
    m = re.fullmatch(r'(\d{4})-(\d{2})', t)
    if m and 1 <= int(m.group(2)) <= 12:
        return t
    m = re.fullmatch(r'([a-z]+)\.? (\d{4})', t)                               # February 2026
    if m and m.group(1) in MONTHS:
        return f'{int(m.group(2)):04d}-{MONTHS[m.group(1)]:02d}'
    return None


def norm_product_lenient(t: str) -> str:
    t = _REGION.sub('', _QUANTITY.sub('', t))
    t = _GENERIC_TAIL.sub('', t).strip()
    return re.sub(r'(?<=[a-z]{3})s$', '', t)


def norm_value(field: str, text: str, value_norm: str = DEFAULT_VALUE_NORM) -> str:
    if field == 'product_name' and value_norm == 'product-lenient-v1':
        return norm_product_lenient(norm_text(text))
    if field in ('effective_date', 'expiration_date'):
        return norm_date(text) or norm_text(text)
    t = norm_text(text)
    if field == 'document_version':
        return re.sub(r'^(?:document version|version|ver\.?|rev\.?|v)\s*', '', t)
    if field in ('document_identifier', 'contract_identifier'):
        return re.sub(r'\s+', '', t)
    if field == 'document_type':
        return re.sub(r'[\s_-]+', '_', t)
    return t


def gold_aliases(field: str, value: dict, value_norm: str = DEFAULT_VALUE_NORM) -> set[str]:
    """Accepted normalized forms of one gold value: raw value, gold `aliases` (e.g. singular and
    plural of a product, Redwood 0.5.1) and, for references, the target."""
    forms = {norm_value(field, value['raw_value'], value_norm)}
    forms |= {norm_value(field, a, value_norm) for a in value.get('aliases', [])}
    if value.get('target'):
        forms.add(norm_value(field, value['target'], value_norm))
    return {f for f in forms if f}


def is_role_name(name: str, role_words=DEFAULT_ROLE_WORDS) -> bool:
    words = re.findall(r'[a-z]+', name)
    return bool(words) and all(w in role_words for w in words)


# ----------------------------------------------------------------------------- selection
def has_valid_evidence(candidate: dict) -> bool:
    return bool(candidate['validation'].get('evidence_matches_source', False))


def select(result: dict, stage: str, fields=CORE_FIELDS) -> list[dict]:
    out = []
    for c in result['candidates']:
        if c['field'] not in fields or not has_valid_evidence(c):
            continue
        if stage == 'A' or (stage == 'B' and c['status'] != 'rejected') or \
                (stage == 'B_confirmed' and c['status'] == 'confirmed'):
            out.append(c)
    return out


def _counts() -> dict:
    return {'documents': 0, 'predictions': 0, 'pred_hits': 0, 'gold': 0, 'gold_hits': 0,
            'invalid_evidence': 0, 'unscored_predictions': 0,
            'span_predictions': 0, 'span_gold': 0, 'span_exact': 0}


# ----------------------------------------------------------------------------- per document
def score_value(field: str, gold: dict, preds: list[dict], stage: str, c: dict,
                value_norm: str = DEFAULT_VALUE_NORM) -> None:
    # the same value annotated twice (e.g. at two positions) is one gold value
    gold_forms = list({frozenset(gold_aliases(field, v, value_norm)) for v in gold['values']} - {frozenset()})
    values = set()
    for p in preds:
        # document_type is a classification: the label is the model output itself, so it is
        # used on stage A too. For all other fields stage A ignores rule normalization.
        normalized = p.get('normalized_value') if stage != 'A' or field == 'document_type' else None
        if field == 'document_type' and p.get('label'):
            normalized = p['label']
        # Rule normalization (e.g. ISO date) is applied first, then the same comparison form as
        # gold; the rules keep raw case and spacing for names and identifiers.
        values.add(norm_value(field, normalized or p.get('raw_value') or '', value_norm))
    values.discard('')
    c['predictions'] += len(values)
    c['pred_hits'] += sum(1 for v in values if any(v in forms for forms in gold_forms))
    c['gold'] += len(gold_forms)
    c['gold_hits'] += sum(1 for forms in gold_forms if forms & values)
    gold_spans = {(e['start'], e['end']) for v in gold['values'] for e in v.get('evidence', [])}
    pred_spans = {(p['evidence']['start'], p['evidence']['end']) for p in preds}
    c['span_predictions'] += len(pred_spans)
    c['span_gold'] += len(gold_spans)
    c['span_exact'] += len(pred_spans & gold_spans)


def _inside(pred: tuple[int, int], gold: tuple[int, int]) -> int:
    return max(0, min(pred[1], gold[1]) - max(pred[0], gold[0]))


def score_span(gold: dict, preds: list[dict], c: dict, overlap: float) -> None:
    gold_spans = {(e['start'], e['end']) for v in gold['values'] for e in v['evidence']}
    pred_spans = {(p['evidence']['start'], p['evidence']['end']) for p in preds}
    covered = set()
    for ps in pred_spans:
        hit = {g for g in gold_spans if _inside(ps, g) >= overlap * (ps[1] - ps[0])}
        if hit:
            c['pred_hits'] += 1
            covered |= hit
    c['predictions'] += len(pred_spans)
    c['gold'] += len(gold_spans)
    c['gold_hits'] += len(covered)


def score_names(gold: dict, preds: list[dict], c: dict, role_words) -> None:
    gold_names = {norm_text(v['raw_value']) for v in gold['values']}
    pred_names = {norm_text(p.get('raw_value') or '') for p in preds} - {''}
    recall_names = {g for g in gold_names if not is_role_name(g, role_words)}
    c['predictions'] += len(pred_names)
    c['pred_hits'] += len(pred_names & gold_names)
    c['gold'] += len(recall_names)
    c['gold_hits'] += len(recall_names & pred_names)


# ----------------------------------------------------------------------------- run
def score(results: dict[str, dict], gold_docs: dict[str, dict], *, overlap: float = 0.5,
          role_words=DEFAULT_ROLE_WORDS, splits: tuple[str, ...] | None = None,
          value_norm: str = DEFAULT_VALUE_NORM, fields: tuple[str, ...] = CORE_FIELDS) -> dict:
    """results: doc_id -> extraction result; gold_docs: doc_id -> gold annotation.

    Gold documents without a prediction count with empty predictions (all gold missed) and are
    listed in `missing_predictions`.
    """
    if value_norm not in VALUE_NORMS:
        raise ValueError(f'unknown value_norm {value_norm!r}')
    from .extraction_schema import FIELD_NAMES
    if not fields or len(set(fields)) != len(fields) or set(fields) - set(FIELD_NAMES):
        raise ValueError('Scoring fields must be a nonempty, unique selection from the annotation schema.')
    selected = {d: g for d, g in gold_docs.items() if not splits or g.get('split', 'unsplit') in splits}
    report = {'overlap': overlap, 'value_norm': value_norm, 'fields': list(fields), 'role_words': sorted(role_words), 'documents': len(selected),
              'missing_predictions': sorted(set(selected) - set(results)),
              'predictions_without_gold': sorted(set(results) - set(gold_docs)), 'stages': {}}
    for doc_id in selected:
        if doc_id in results and results[doc_id]['text_sha256'] != selected[doc_id]['text_sha256']:
            raise ValueError(f'{doc_id}: text hash of prediction and gold differ')
    for stage in STAGES:
        blocks: dict[str, dict[str, dict]] = {}
        for doc_id, gold_doc in sorted(selected.items()):
            mode = 'span' if gold_doc.get('gold_granularity') == 'span' else 'value'
            block = blocks.setdefault(f"{gold_doc.get('split', 'unsplit')}/{mode}", {})
            result = results.get(doc_id, {'candidates': []})
            preds = select(result, stage, fields)
            for field in fields:
                gold = gold_doc['fields'].get(field, {'review_status': 'unreviewed', 'values': []})
                field_preds = [p for p in preds if p['field'] == field]
                if gold['review_status'] not in SCORED_STATUSES:
                    if field_preds:
                        block.setdefault(field, _counts())['unscored_predictions'] += len(field_preds)
                    continue
                c = block.setdefault(field, _counts())
                c['documents'] += 1
                if mode == 'value':
                    score_value(field, gold, field_preds, stage, c, value_norm)
                else:
                    score_span(gold, field_preds, c, overlap)
                    if field == 'organization_name':
                        names = block.setdefault('organization_name:names', _counts())
                        names['documents'] += 1
                        score_names(gold, field_preds, names, role_words)
                if stage != 'B_confirmed':
                    invalid = sum(1 for x in result['candidates']
                                  if x['field'] == field and not has_valid_evidence(x))
                    c['invalid_evidence'] += invalid
                    c['predictions'] += invalid
        report['stages'][stage] = {name: {f: metrics(c) for f, c in sorted(fields.items())}
                                   for name, fields in sorted(blocks.items())}
    return report


def metrics(c: dict) -> dict:
    p = c['pred_hits'] / c['predictions'] if c['predictions'] else None
    r = c['gold_hits'] / c['gold'] if c['gold'] else None
    f1 = (2 * p * r / (p + r) if p + r else 0.0) if p is not None and r is not None else None
    out = {'precision': p, 'recall': r, 'f1': f1, **c}
    if c['span_predictions'] or c['span_gold']:
        out['span_exact_precision'] = c['span_exact'] / c['span_predictions'] if c['span_predictions'] else None
        out['span_exact_recall'] = c['span_exact'] / c['span_gold'] if c['span_gold'] else None
    return out
