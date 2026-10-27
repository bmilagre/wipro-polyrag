import pytest
from wipro.extraction_schema import annotation_template, load_schema


def test_template_does_not_turn_missing_review_into_negative_gold():
    template = annotation_template('P05', 'a' * 64)
    assert len(template['fields']) == 34
    assert all(f == {'review_status': 'unreviewed', 'values': []}
               for f in template['fields'].values())
    template['fields']['person_name']['values'].append('example')
    assert annotation_template('P06', 'b' * 64)['fields']['person_name']['values'] == []


@pytest.mark.parametrize('doc_id,digest', [('', 'a'*64), ('P05', 'not-a-hash')])
def test_requires_source_identity(doc_id, digest):
    with pytest.raises(ValueError):
        annotation_template(doc_id, digest)


def test_distinct_version_and_validity_targets_are_preserved():
    fields = {f['name']: f for f in load_schema()['fields']}
    assert len(fields) == 34
    assert {'document_version', 'contract_version', 'product_version',
            'effective_date', 'event_date', 'target_effective_date',
            'document_owner', 'last_modified_date', 'referenced_record_identifier'} <= fields.keys()
