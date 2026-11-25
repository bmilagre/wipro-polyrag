from wipro.config import text_hash
from wipro.relation_resolution import Resolver

MLA = ('MODEL LICENSE AGREEMENT\n\nContract no.: ORL-LIC-2025-04\nVersion 1.0 – executed copy\n\nbetween\n\n'
       'Orrery Labs ("Licensor")\nand\nRedwood Inference, Inc. ("Licensee")\n\n1. TERMS\n')
MSA = ('MASTER SERVICES AGREEMENT\n\nContract no.: RWC-MSA-2025-0614\n\nbetween\n\n'
       'Redwood Inference, Inc. ("Provider")\nand\nCorvina Bank ("Customer")\n\n1. TERMS\n')
AMENDMENT = ('AMENDMENT No. 1\nto the Model License Agreement ORL-LIC-2025-04\n\n'
             'Amendment no.: ORL-LIC-2025-04-A1\n\nbetween\n\nOrrery Labs ("Licensor")\nand\n'
             'Redwood Inference, Inc. ("Licensee")\n\n1. CHANGES\n')
INVOICE = ('INVOICE\n\nInvoice no.: ORL-INV-2026-0072\nService period: May 2026\nContract: ORL-LIC-2025-04\n\n'
           'Issued by: Orrery Labs\nBill to: Redwood Inference, Inc.\n')
DRAFT = ('Status: DRAFT – not binding – Version 0.3\n\n'
         'DRAFT AMENDMENT to the Model License Agreement ORL-LIC-2025-04\n\nDraft no.: ORL-LIC-2025-04-N2\n\n'
         'between\n\nOrrery Labs ("Licensor")\nand\nRedwood Inference, Inc. ("Licensee")\n')
MAIL = 'From: a@orrery.ai\nSubject: Contract: ORL-LIC-2025-04\n\nPlease check the revenue share.\n'


def doc(doc_id, text, category=None, identifier=None):
    values = {}
    if identifier:
        values['0'] = {'field': 'document_identifier', 'status': 'confirmed', 'raw_value': identifier,
                       'normalized_value': identifier, 'subject': {'kind': 'document', 'doc_id': doc_id},
                       'scope': {'kind': 'whole_document'}}
    return {'doc_id': doc_id, 'title': None, 'original_text': text, 'original_text_sha256': text_hash(text),
            'document_type': category, 'document_identifier': identifier,
            'attributes': {'schema_version': 'extraction-jsonb-v1', 'text_sha256': text_hash(text), 'values': values}}


DOCS = [doc('mla', MLA, 'model_license_agreement', 'ORL-LIC-2025-04'),
        doc('msa', MSA, 'master_services_agreement', 'RWC-MSA-2025-0614'),
        doc('a1', AMENDMENT, 'amendment', 'ORL-LIC-2025-04-A1'),
        doc('inv', INVOICE, 'invoice'), doc('draft', DRAFT, 'draft_amendment'), doc('mail', MAIL)]


def resolve(doc_id, rules=('contract-family-v1',)):
    resolver = Resolver(DOCS, 'corpus', rules)
    document = next(d for d in DOCS if d['doc_id'] == doc_id)
    row = {'schema_version': 'relation-candidates-v1', 'doc_id': doc_id, 'text_sha256': document['original_text_sha256'],
           'complete': True, 'windows_expected': 1, 'windows_completed': 1, 'candidates': []}
    chunks = [{'chunk_id': doc_id + ':c', 'char_start': 0, 'char_end': len(document['original_text'])}]
    return resolver.resolve(row, document, chunks, {'run_id': 't'})


def summary(edges):
    return sorted((e['type'], e['target_node'].get('doc_id') or e['target_node']['name'], e['role']) for e in edges)


def test_contract_describes_its_contract_node_and_has_its_parties():
    payload, edges = resolve('mla')
    assert summary(edges) == [('DESCRIBES', 'ORL-LIC-2025-04', ''),
                              ('HAS_PARTY', 'Orrery Labs', 'supplier'),
                              ('HAS_PARTY', 'Redwood Inference, Inc.', 'customer')]
    assert all(c['status'] == 'confirmed' and c['validation']['rule'] == 'contract-family-v1' for c in payload['candidates'])
    party = next(e for e in edges if e['type'] == 'HAS_PARTY' and e['role'] == 'supplier')
    assert party['source_node']['kind'] == 'Contract' and party['source_node']['name'] == 'ORL-LIC-2025-04'
    assert [ev['text'] for ev in party['evidence']] == ['Orrery Labs ("Licensor")', 'Contract no.: ORL-LIC-2025-04']


def test_provider_and_customer_roles_and_one_contract_node_per_identifier():
    _, msa = resolve('msa')
    assert summary(msa)[1:] == [('HAS_PARTY', 'Corvina Bank', 'customer'), ('HAS_PARTY', 'Redwood Inference, Inc.', 'supplier')]
    _, mla = resolve('mla')
    nodes = {e['source_node']['entity_id'] for e in mla if e['type'] == 'HAS_PARTY'}
    assert nodes == {next(e for e in mla if e['type'] == 'DESCRIBES')['target_node']['entity_id']}


def test_change_documents_and_invoices_reference_their_contract_document():
    _, amendment = resolve('a1')
    assert ('REFERENCES', 'mla', '') in summary(amendment)
    assert ('DESCRIBES', 'ORL-LIC-2025-04-A1', '') in summary(amendment)
    _, invoice = resolve('inv')
    assert summary(invoice) == [('REFERENCES', 'mla', '')]
    _, draft = resolve('draft')
    assert summary(draft) == [('REFERENCES', 'mla', '')]   # a draft refers to the contract, describes nothing


def test_documents_without_confirmed_category_or_identifier_get_no_family_edge():
    assert resolve('mail')[1] == []
    no_id = doc('x', MSA, 'master_services_agreement', None)
    resolver = Resolver(DOCS + [no_id], 'corpus', ('contract-family-v1',))
    row = {'schema_version': 'relation-candidates-v1', 'doc_id': 'x', 'text_sha256': no_id['original_text_sha256'],
           'complete': True, 'windows_expected': 1, 'windows_completed': 1, 'candidates': []}
    _, edges = resolver.resolve(row, no_id, [{'chunk_id': 'c', 'char_start': 0, 'char_end': len(MSA)}], {'run_id': 't'})
    assert edges == []


def test_rule_is_opt_in():
    assert resolve('mla', rules=())[1] == []
