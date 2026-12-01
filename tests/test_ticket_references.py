from wipro.config import text_hash
from wipro.relation_resolution import Resolver

AMENDMENT = ('AMENDMENT No. 1\nto the GPU Capacity Reservation Agreement KLD-RSV-2025-03\n\n'
             'Amendment no.: KLD-RSV-2025-03-A1\n')
INVOICE = 'INVOICE\n\nInvoice no.: KLD-INV-2025-1187\nService period: November 2025\nContract: KLD-RSV-2025-03\n'
TICKET = ('description:\nFIN-2264 – invoice check, November 2025.\n\n'
          'Invoice KLD-INV-2025-1187 from Kaldera Cloud Oy does not match the contract:\n'
          '- H100 SXM rate per GPU-hour: invoice states EUR 1.94, contract value for this period is EUR 1.89 '
          '(KLD-RSV-2025-03-A1).\n\nstatus: Waiting for Kaldera\n')
WIKI = 'GPU Capacity – Suppliers & Contracts\n\nKaldera: KLD-RSV-2025-03-A1, invoices e.g. KLD-INV-2025-1187.\n'


def doc(doc_id, text, form, category=None, identifier=None):
    values = {}
    if identifier:
        values['0'] = {'field': 'document_identifier', 'status': 'confirmed', 'raw_value': identifier,
                       'normalized_value': identifier, 'subject': {'kind': 'document', 'doc_id': doc_id},
                       'scope': {'kind': 'whole_document'}}
    return {'doc_id': doc_id, 'title': None, 'original_text': text, 'original_text_sha256': text_hash(text),
            'document_form': form, 'document_type': category, 'document_identifier': identifier,
            'attributes': {'schema_version': 'extraction-jsonb-v1', 'text_sha256': text_hash(text), 'values': values}}


DOCS = [doc('a1', AMENDMENT, 'file', 'amendment', 'KLD-RSV-2025-03-A1'),
        doc('inv', INVOICE, 'file', 'invoice', 'KLD-INV-2025-1187'),
        doc('ticket', TICKET, 'issue_ticket', None, 'FIN-2264'),
        doc('wiki', WIKI, 'wiki_page')]


def resolve(doc_id, rules=('ticket-references-v1',), docs=DOCS):
    resolver = Resolver(docs, 'corpus', rules)
    document = next(d for d in docs if d['doc_id'] == doc_id)
    row = {'schema_version': 'relation-candidates-v1', 'doc_id': doc_id, 'text_sha256': document['original_text_sha256'],
           'complete': True, 'windows_expected': 1, 'windows_completed': 1, 'candidates': []}
    chunks = [{'chunk_id': doc_id + ':c', 'char_start': 0, 'char_end': len(document['original_text'])}]
    return resolver.resolve(row, document, chunks, {'run_id': 't'})


def test_ticket_references_every_named_document_but_not_itself():
    payload, edges = resolve('ticket')
    assert sorted((e['type'], e['target_node']['doc_id']) for e in edges) == [('REFERENCES', 'a1'), ('REFERENCES', 'inv')]
    assert all(e['source_node']['doc_id'] == 'ticket' for e in edges)
    assert all(c['status'] == 'confirmed' and c['validation']['rule'] == 'ticket-references-v1'
               for c in payload['candidates'])
    a1 = next(e for e in edges if e['target_node']['doc_id'] == 'a1')
    assert a1['evidence'][0]['text'].endswith('(KLD-RSV-2025-03-A1).')   # the line, identifier without the period


def test_only_tickets_take_part():
    assert resolve('wiki')[1] == []
    assert resolve('inv')[1] == []


def test_unknown_or_ambiguous_identifiers_give_no_edge():
    twin = doc('a1-copy', AMENDMENT, 'file', 'amendment', 'KLD-RSV-2025-03-A1')
    _, edges = resolve('ticket', docs=DOCS + [twin])
    assert [e['target_node']['doc_id'] for e in edges] == ['inv']
    unconfirmed = [doc('a1', AMENDMENT, 'file', 'amendment'), DOCS[1], DOCS[2]]
    _, edges = resolve('ticket', docs=unconfirmed)
    assert [e['target_node']['doc_id'] for e in edges] == ['inv']


def test_rule_is_opt_in():
    assert resolve('ticket', rules=())[1] == []
    assert resolve('ticket', rules=('contract-family-v1',))[1] == []
