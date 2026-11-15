import pytest

from wipro.extraction_scoring import CORE_FIELDS, _counts, is_role_name, norm_date, norm_value, score, score_value

TEXT = 'Amendment No. 2\nDocument version: Version 1.0\nEffective date: 1 February 2026\nAcme Corp and Beta LLC'
SHA = 'a' * 64


def gold_doc(fields, *, split='test', span=False):
    doc = {'doc_id': 'd1', 'text_sha256': SHA, 'split': split,
           'fields': {f: {'review_status': 'unreviewed', 'values': []} for f in CORE_FIELDS}}
    if span:
        doc['gold_granularity'] = 'span'
    for name, (status, values) in fields.items():
        doc['fields'][name] = {'review_status': status, 'values': values}
    return doc


def gv(raw, start, end, **extra):
    return {'raw_value': raw, 'evidence': [{'start': start, 'end': end, 'text': raw}], **extra}


def cand(field, raw, start, end, *, status='candidate', valid=True, normalized=None):
    return {'field': field, 'raw_value': raw, 'normalized_value': normalized, 'status': status,
            'evidence': {'start': start, 'end': end, 'text': raw},
            'validation': {'evidence_matches_source': valid}}


def run(gold, cands, **kw):
    return score({'d1': {'doc_id': 'd1', 'text_sha256': SHA, 'candidates': cands}}, {'d1': gold}, **kw)


def m(report, stage, field, block='test/value'):
    return report['stages'][stage][block][field]


def test_date_and_value_normalization():
    assert norm_date('1 February 2026') == '2026-02-01'
    assert norm_date('February 1st, 2026') == '2026-02-01'
    assert norm_date('01.02.2026') == '2026-02-01'
    assert norm_date('February 2026') == '2026-02'
    assert norm_date('31 February 2026') is None
    assert norm_date('upon signature') is None
    assert norm_value('document_version', 'Version 1.0') == norm_value('document_version', '1.0')
    assert norm_value('document_identifier', 'KLD-RSV 2025-03') == 'kld-rsv2025-03'


def test_value_mode_counts_distinct_values():
    gold = gold_doc({'effective_date': ('present', [gv('2026-02-01', 0, 1)]),
                     'organization_name': ('present', [gv('Acme Corp', 0, 1), gv('Beta LLC', 0, 1)])})
    r = run(gold, [cand('effective_date', '1 February 2026', 62, 77),
                   cand('organization_name', 'Acme Corp', 78, 87),
                   cand('organization_name', 'ACME corp', 90, 99),   # same normalized value
                   cand('organization_name', 'Gamma', 1, 2)])
    assert m(r, 'A', 'effective_date')['f1'] == 1.0
    org = m(r, 'A', 'organization_name')
    assert (org['predictions'], org['pred_hits'], org['gold'], org['gold_hits']) == (2, 1, 2, 1)


def test_not_stated_is_false_positive_and_ambiguous_is_unscored():
    gold = gold_doc({'document_version': ('not_stated', []), 'customer_name': ('ambiguous', [])})
    r = run(gold, [cand('document_version', '1.0', 0, 3), cand('customer_name', 'Acme Corp', 0, 9)])
    v = m(r, 'A', 'document_version')
    assert v['precision'] == 0.0 and v['recall'] is None
    assert m(r, 'A', 'customer_name')['unscored_predictions'] == 1
    assert m(r, 'A', 'customer_name')['documents'] == 0


def test_stage_b_drops_rejected_and_b_confirmed_keeps_confirmed():
    gold = gold_doc({'document_version': ('present', [gv('Version 1.0', 34, 45)])})
    cands = [cand('document_version', 'Version 1.0', 34, 45, status='confirmed', normalized='1.0'),
             cand('document_version', '2', 13, 14, status='rejected'),
             cand('document_version', '3', 0, 1)]
    r = run(gold, cands)
    assert m(r, 'A', 'document_version')['predictions'] == 3
    assert m(r, 'B', 'document_version')['predictions'] == 2
    assert m(r, 'B_confirmed', 'document_version')['precision'] == 1.0
    assert m(r, 'A', 'document_version')['span_exact'] == 1


def test_invalid_evidence_is_false_positive_on_a_and_b_only():
    gold = gold_doc({'document_identifier': ('present', [gv('Amendment No. 2', 0, 15)])})
    r = run(gold, [cand('document_identifier', 'Amendment No. 2', 0, 15),
                   cand('document_identifier', 'X-1', 500, 503, valid=False, status='rejected')])
    for stage in ('A', 'B'):
        c = m(r, stage, 'document_identifier')
        assert (c['predictions'], c['invalid_evidence'], c['precision']) == (2, 1, 0.5)
    assert m(r, 'B_confirmed', 'document_identifier')['invalid_evidence'] == 0


def test_document_type_label_is_used_on_stage_a():
    gold = gold_doc({'document_type': ('present', [gv('support_ticket', 0, 7)])})
    r = run(gold, [cand('document_type', 'Request type: Support', 0, 21, normalized='support_ticket'),
                   cand('document_type', 'Ticket', 0, 6)])
    c = m(r, 'A', 'document_type')
    assert (c['predictions'], c['pred_hits'], c['recall']) == (2, 1, 1.0)


def test_duplicate_gold_values_count_once():
    gold = gold_doc({'product_name': ('present', [gv('Drive', 0, 5), gv('Drive', 10, 15)])})
    assert m(run(gold, [cand('product_name', 'Drive', 0, 5)]), 'A', 'product_name')['recall'] == 1.0


def test_reference_target_is_accepted():
    gold = gold_doc({'supersedes_reference': ('present', [gv('supersedes Service Order 1', 0, 26, target='Service Order 1')])})
    r = run(gold, [cand('supersedes_reference', 'Service Order 1', 11, 26)])
    assert m(r, 'A', 'supersedes_reference')['f1'] == 1.0


def test_span_mode_requires_half_of_prediction_inside_gold():
    clause = 'This Agreement expires on 31 December 2030 unless renewed.'
    gold = gold_doc({'expiration_date': ('present', [gv(clause, 100, 100 + len(clause))])}, span=True)
    inside = cand('expiration_date', '31 December 2030', 126, 142)
    too_long = cand('expiration_date', 'x' * 200, 0, 200)          # 58 of 200 characters inside
    r = run(gold, [inside, too_long])
    c = m(r, 'A', 'expiration_date', 'test/span')
    assert (c['predictions'], c['pred_hits'], c['gold_hits']) == (2, 1, 1)


def test_span_mode_names_ignore_role_words():
    gold = gold_doc({'organization_name': ('present', [gv('Acme Corp', 0, 9), gv('Distributor', 20, 31)])}, span=True)
    r = run(gold, [cand('organization_name', 'Acme Corp', 0, 9)])
    names = m(r, 'A', 'organization_name:names', 'test/span')
    assert (names['gold'], names['gold_hits'], names['recall']) == (1, 1, 1.0)
    assert m(r, 'A', 'organization_name', 'test/span')['recall'] == 0.5
    assert is_role_name('the distributor') and not is_role_name('acme distributor inc')


def test_missing_prediction_and_split_filter_and_hash_check():
    gold = gold_doc({'document_type': ('present', [gv('invoice', 0, 7)])}, split='development')
    r = score({}, {'d1': gold})
    assert r['missing_predictions'] == ['d1']
    assert m(r, 'A', 'document_type', 'development/value')['recall'] == 0.0
    assert score({}, {'d1': gold}, splits=('test',))['documents'] == 0
    with pytest.raises(ValueError):
        score({'d1': {'doc_id': 'd1', 'text_sha256': 'b' * 64, 'candidates': []}}, {'d1': gold})



def test_stage_b_compares_rule_values_in_gold_form():
    gold = {'values': [{'raw_value': 'Nimbusforge Compute, Inc.'}]}
    pred = {'field': 'customer_name', 'raw_value': 'Nimbusforge Compute, Inc.',
            'normalized_value': 'Nimbusforge Compute, Inc.', 'evidence': {'start': 0, 'end': 25}}
    for stage in ('A', 'B'):
        c = _counts()
        score_value('customer_name', gold, [pred], stage, c)
        assert c['pred_hits'] == 1 and c['gold_hits'] == 1, stage


def test_product_lenient_is_default_and_only_for_product():
    gold = gold_doc({'product_name': ('present', [gv('L40S', 0, 1), gv('Dedicated pools', 0, 1)]),
                     'organization_name': ('present', [gv('Acme Corp', 0, 1)])})
    cands = [cand('product_name', '48 × L40S servers', 0, 1), cand('product_name', 'EU-West Dedicated pool', 0, 1),
             cand('organization_name', 'Acme Corps', 0, 1)]
    strict, lenient = run(gold, cands, value_norm='strict'), run(gold, cands)
    assert m(strict, 'A', 'product_name')['f1'] == 0.0
    assert m(lenient, 'A', 'product_name')['f1'] == 1.0
    assert m(lenient, 'A', 'organization_name')['f1'] == 0.0   # other fields stay strict
    assert strict['value_norm'] == 'strict' and lenient['value_norm'] == 'product-lenient-v1'
    with pytest.raises(ValueError):
        run(gold, cands, value_norm='loose')


def test_gold_aliases_are_accepted_values():
    gold = gold_doc({'product_name': ('present', [gv('Dedicated pools', 0, 1, aliases=['Dedicated pool'])])})
    r = run(gold, [cand('product_name', 'Dedicated pool', 0, 1), cand('product_name', 'dedicated pools', 0, 1)],
            value_norm='strict')
    p = m(r, 'A', 'product_name')
    assert (p['predictions'], p['pred_hits'], p['gold'], p['gold_hits']) == (2, 2, 1, 1)
