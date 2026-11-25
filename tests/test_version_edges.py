import pytest

from wipro.config import text_hash
from wipro.relation_extraction import bind_relation
from wipro.relation_resolution import Resolver
from wipro.version_edges import heading_target, scope_kind

BASE = 'Service Agreement\nDocument identifier: RW-VALE-BASE-2027\n\n1. Telemetry retention is 6 months.\n'
MLA = 'MODEL LICENSE AGREEMENT\nContract no.: ORL-LIC-2025-04\n\n4.1 Revenue share 9%.\n'
OF1 = 'ORDER FORM No. 01\nOrder Form no.: OF-RWC-MSA-2025-0731-01\n\n1. Capacity 8 GPUs.\n'


def identifier(value):
    return {'field': 'document_identifier', 'status': 'confirmed', 'raw_value': value, 'normalized_value': value,
            'subject': None, 'scope': {'kind': 'whole_document'}}


def doc(doc_id, text, ident=None):
    values = {}
    if ident:
        v = identifier(ident)
        v['subject'] = {'kind': 'document', 'doc_id': doc_id}
        values['0'] = v
    return {'doc_id': doc_id, 'title': None, 'original_text': text, 'original_text_sha256': text_hash(text),
            'attributes': {'schema_version': 'extraction-jsonb-v1', 'text_sha256': text_hash(text), 'values': values}}


TARGETS = [doc('base', BASE, 'RW-VALE-BASE-2027'), doc('mla', MLA, 'ORL-LIC-2025-04'),
           doc('of1', OF1, 'OF-RWC-MSA-2025-0731-01')]


def raw(relation, evidence, target, scope='', kind='Document'):
    return {'type': relation, 'source': {'kind': 'Document', 'text': '', 'current_document': True},
            'target': {'kind': kind, 'text': target, 'current_document': False}, 'evidence': evidence,
            'role': '', 'scope': scope, 'conditions': '', 'valid_from': '', 'valid_to': ''}


def resolve(text, items, rules=('version-edges-v1',)):
    source = doc('src', text)
    resolver = Resolver(TARGETS + [source], 'corpus', rules)
    row = {'schema_version': 'relation-candidates-v1', 'doc_id': 'src', 'text_sha256': text_hash(text),
           'complete': True, 'windows_expected': 1, 'windows_completed': 1,
           'candidates': [bind_relation(text, 0, text, item) for item in items]}
    payload, edges = resolver.resolve(row, source, [{'chunk_id': 'c', 'char_start': 0, 'char_end': len(text)}],
                                      {'run_id': 't'})
    return payload['candidates'], edges


def test_partial_supersession_takes_the_affected_contract_from_the_heading():
    text = ('AMENDMENT No. 1\nto the Model License Agreement ORL-LIC-2025-04\n\n'
            '1.2 This Amendment No. 1 supersedes Clause 4.1 (Revenue Share).\n')
    item = raw('SUPERSEDES', '1.2 This Amendment No. 1 supersedes Clause 4.1 (Revenue Share).',
               'Model License Agreement ORL-LIC-2025-04', scope='Clause 4.1 (Revenue Share)')
    assert resolve(text, [item], rules=())[0][0]['status'] == 'candidate'
    [c], [edge] = resolve(text, [item])
    assert c['status'] == 'confirmed' and c['version_repair']['target_from'] == 'heading'
    assert c['validation']['rule'] == 'relation-checks-v1+version-edges-v1'
    assert (edge['type'], edge['target_node']['doc_id'], edge['scope']) == ('SUPERSEDES', 'mla', 'Clause 4.1 (Revenue Share)')
    assert [e['text'] for e in edge['evidence']] == [item['evidence'], 'ORL-LIC-2025-04']


def test_provision_target_becomes_the_scope():
    text = ('AMENDMENT No. 1\nto the Model License Agreement ORL-LIC-2025-04\n\n'
            '1.2 This Amendment No. 1 supersedes Schedule 2 (Service Levels).\n')
    item = raw('SUPERSEDES', '1.2 This Amendment No. 1 supersedes Schedule 2 (Service Levels).', 'Schedule 2 (Service Levels)')
    [c], [edge] = resolve(text, [item])
    assert c['status'] == 'confirmed' and edge['scope'] == 'Schedule 2 (Service Levels)'
    assert edge['target_node']['doc_id'] == 'mla'


def test_identifier_inside_the_target_text_resolves_the_target():
    text = 'ORDER FORM No. 02\n\n1.2 This Order Form supersedes Order Form OF-RWC-MSA-2025-0731-01 in its entirety.\n'
    item = raw('SUPERSEDES', '1.2 This Order Form supersedes Order Form OF-RWC-MSA-2025-0731-01 in its entirety.',
               'Order Form OF-RWC-MSA-2025-0731-01', scope='in its entirety')
    [c], [edge] = resolve(text, [item])
    assert c['version_repair']['target_from'] == 'identifier_in_target'
    assert edge['target_node']['doc_id'] == 'of1'


@pytest.mark.parametrize('sentence,scope,relation,expected', [
    ('The parties supplement Clause 4 (telemetry retention) of RW-VALE-BASE-2027 from 2027-02-01.',
     'Clause 4 (telemetry retention)', 'AMENDS', 'AMENDS'),
    ('From 2027-05-01, Clause 4 (telemetry retention) of RW-VALE-BASE-2027 is deleted and replaced in full.',
     'Clause 4 (telemetry retention)', 'AMENDS', 'SUPERSEDES'),
    ('The parties substitute a new Annex T for the whole of Annex T in RW-VALE-BASE-2027, effective 2027-06-01.',
     'Annex T', 'AMENDS', 'SUPERSEDES'),
])
def test_executed_statements_without_this_document_as_subject(sentence, scope, relation, expected):
    text = 'Service Addendum\nDocument identifier: RW-VALE-ADD-1\n\n' + sentence + '\n'
    [c], [edge] = resolve(text, [raw(relation, sentence, 'RW-VALE-BASE-2027', scope=scope)])
    assert c['status'] == 'confirmed' and (edge['type'], edge['target_node']['doc_id']) == (expected, 'base')
    assert c['version_repair']['original_type'] == relation


@pytest.mark.parametrize('heading,sentence', [
    ('Discussion Draft', 'The parties supplement Clause 4 (telemetry retention) of RW-VALE-BASE-2027.'),
    ('Service Addendum', 'If approved, this proposal would amend Clause 4 (telemetry retention) of RW-VALE-BASE-2027.'),
    ('Service Addendum', 'The parties may supplement Clause 4 (telemetry retention) of RW-VALE-BASE-2027.'),
    ('Archive Index', 'Clause 4 (telemetry retention) of RW-VALE-BASE-2027 is listed in the archive.'),
])
def test_drafts_proposals_modal_statements_and_mentions_stay_unconfirmed(heading, sentence):
    text = heading + '\nDocument identifier: RW-VALE-X\n\n' + sentence + '\n'
    [c], edges = resolve(text, [raw('AMENDS', sentence, 'RW-VALE-BASE-2027', scope='Clause 4 (telemetry retention)')])
    assert c['status'] == 'candidate' and edges == [] and 'version_repair' not in c


def test_unknown_or_ambiguous_target_and_unsupported_target_without_heading_stay_unconfirmed():
    text = 'Service Addendum\n\nThe parties supplement Clause 4 (telemetry retention) of RW-OTHER-2027.\n'
    [c], _ = resolve(text, [raw('AMENDS', 'The parties supplement Clause 4 (telemetry retention) of RW-OTHER-2027.',
                                'RW-OTHER-2027', scope='Clause 4 (telemetry retention)')])
    assert c['status'] == 'candidate'
    text = 'AMENDMENT No. 1\n\n1.2 This Amendment No. 1 supersedes Clause 4.1 (Revenue Share).\n'
    [c], _ = resolve(text, [raw('SUPERSEDES', '1.2 This Amendment No. 1 supersedes Clause 4.1 (Revenue Share).',
                                'Model License Agreement ORL-LIC-2025-04', scope='Clause 4.1 (Revenue Share)')])
    assert c['status'] == 'candidate'   # target not quoted and no heading names the contract


def test_other_relation_types_and_unknown_rules_are_untouched():
    with pytest.raises(ValueError, match='Unknown resolver rules'):
        Resolver([], 'corpus', ('nope',))
    text = 'Note\n\nThe parties supplement Clause 4 of RW-VALE-BASE-2027.\n'
    [c], _ = resolve(text, [raw('REFERENCES', 'The parties supplement Clause 4 of RW-VALE-BASE-2027.', 'RW-VALE-BASE-2027')])
    assert 'version_repair' not in c


def test_heading_target_needs_exactly_one_to_the_agreement_line():
    assert heading_target('AMENDMENT No. 1\nto the Master Services Agreement RWC-MSA-2025-0688\n') == (
        'RWC-MSA-2025-0688', 49, 66)
    assert heading_target('AMENDMENT\nto the MSA RW-1\nto the Order Form OF-2\n') is None
    assert heading_target('Notes about the Master Services Agreement RWC-MSA-2025-0688\n') is None


@pytest.mark.parametrize('scope,kind', [
    ('in its entirety', 'document'), ('entire document', 'document'), ('scope: entire document', 'document'),
    ('the whole agreement', 'document'), ('Clause 4.1 (Revenue Share)', 'part'), ('Schedule A', 'part'),
    ('§3 and §5', 'part'), ('the whole of Annex T', 'part'), ('', None), (None, None)])
def test_scope_kind_is_decided_in_the_relation_check(scope, kind):
    assert scope_kind(scope) == kind


def test_version_edges_carry_scope_kind_outside_their_identity():
    text = 'ORDER FORM No. 02\n\n1.2 This Order Form supersedes Order Form OF-RWC-MSA-2025-0731-01 in its entirety.\n'
    item = raw('SUPERSEDES', '1.2 This Order Form supersedes Order Form OF-RWC-MSA-2025-0731-01 in its entirety.',
               'Order Form OF-RWC-MSA-2025-0731-01', scope='in its entirety')
    _, [edge] = resolve(text, [item])
    assert edge['scope_kind'] == 'document'
    partial = ('AMENDMENT No. 1\nto the Model License Agreement ORL-LIC-2025-04\n\n'
               '1.2 This Amendment No. 1 supersedes Clause 4.1 (Revenue Share).\n')
    _, [edge] = resolve(partial, [raw('SUPERSEDES', '1.2 This Amendment No. 1 supersedes Clause 4.1 (Revenue Share).',
                                      'Model License Agreement ORL-LIC-2025-04', scope='Clause 4.1 (Revenue Share)')])
    assert edge['scope_kind'] == 'part'
