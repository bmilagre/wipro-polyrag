import pytest
from wipro.extraction import CORE_FIELDS
from wipro.extraction_schema import (FIELD_NAMES, LABELS_PACKS, SLM_V3_FIELDS, SLM_V3_LABELS_PACK,
                                     annotation_template, labels_pack_sha256,
                                     load_labels_pack, load_schema)
from wipro.slm_extraction import user_prompt


def test_labels_pack_tf1_v2_is_default_and_covers_core_fields():
    labels = load_labels_pack()
    assert set(labels) == set(CORE_FIELDS)
    assert labels['customer_name'] != load_labels_pack('tf1-v1')['customer_name']
    assert 'Bill to' in labels['customer_name'] or 'Customer:' in labels['customer_name']


def test_slm_v3_has_exactly_the_selected_four_extra_fields():
    labels = load_labels_pack(SLM_V3_LABELS_PACK)
    assert tuple(labels) == SLM_V3_FIELDS
    assert len(labels) == 13
    assert set(labels) <= set(FIELD_NAMES)
    assert {field: labels[field] for field in CORE_FIELDS} == load_labels_pack('tf1-v2')
    assert set(labels) - set(CORE_FIELDS) == {
        'supplier_name', 'contract_identifier',
        'amends_reference', 'references_document'}
    assert 'email_address' not in labels
    for legacy in ('tf1-v1', 'tf1-v1-en', 'tf1-v2'):
        assert tuple(load_labels_pack(legacy)) == CORE_FIELDS


def test_labels_pack_tf1_v1_matches_schema_descriptions():
    schema = {f['name']: f['description'] for f in load_schema()['fields']}
    labels = load_labels_pack('tf1-v1')
    assert labels == {name: schema[name] for name in CORE_FIELDS}


def test_labels_pack_tf1_v1_en_is_english_translation_without_new_examples():
    en = load_labels_pack('tf1-v1-en')
    assert list(en) == list(load_labels_pack('tf1-v1'))
    assert en != load_labels_pack('tf1-v1')
    # Language-only ablation: none of the dataset-specific hints that tf1-v2 adds.
    for hint in ('Bill to', 'Customer:', 'L40S', 'Hosted API'):
        assert all(hint not in description for description in en.values())
    assert all(ch not in description for description in en.values() for ch in 'äöüÄÖÜ')


def test_labels_pack_sha256_covers_every_pack_and_differs():
    digests = {name: labels_pack_sha256(name) for name in LABELS_PACKS}
    assert len(set(digests.values())) == len(LABELS_PACKS)
    with pytest.raises(ValueError):
        labels_pack_sha256('tf1-v9')


def test_unknown_labels_pack_is_rejected():
    with pytest.raises(ValueError):
        load_labels_pack('tf1-v9')


def test_slm_and_gliner_paths_share_the_same_pack_text():
    labels = load_labels_pack('tf1-v2')
    prompt = user_prompt('Excerpt text.', labels, ['Order Form'])
    for name, description in labels.items():
        assert f'- {name}: {description}' in prompt


def test_template_does_not_turn_missing_review_into_negative_gold():
    template = annotation_template('P05', 'a' * 64)
    assert len(template['fields']) == 35   # 34 annotated fields + service_period (E46, rule only)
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
    assert len(fields) == 35
    assert {'document_version', 'contract_version', 'product_version',
            'effective_date', 'event_date', 'target_effective_date',
            'document_owner', 'last_modified_date', 'referenced_record_identifier'} <= fields.keys()
