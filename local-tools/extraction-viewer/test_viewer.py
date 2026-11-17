import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import tempfile
import unittest

from core import (discover, field_summary, gold_display, gold_evidence, highlighted,
                  read_gold, read_rows, source_matches)


class DataTests(unittest.TestCase):
    def test_gold_distinguishes_absent_unreviewed_and_missing_references(self):
        gold = {'fields': {
            'customer_name': {'review_status': 'present', 'values': [{'raw_value': 'Acme', 'evidence': [{'text': 'Acme', 'start': 0, 'end': 4}]}]},
            'effective_date': {'review_status': 'not_stated', 'values': []},
            'product_name': {'review_status': 'unreviewed', 'values': []},
            'other': {'review_status': 'ambiguous', 'values': []}}}
        self.assertEqual(gold_display(gold, 'customer_name'), 'Acme')
        self.assertEqual(gold_display(gold, 'effective_date'), 'Nicht im Dokument angegeben')
        self.assertEqual(gold_display(gold, 'product_name'), 'Nicht annotiert')
        self.assertEqual(gold_display(gold, 'unknown'), 'Nicht annotiert')
        self.assertEqual(gold_display(gold, 'other'), 'Uneindeutig')
        self.assertEqual(gold_display(None, 'customer_name'), 'Keine Referenz vorhanden')
        self.assertEqual(len(gold_evidence(gold, ['customer_name'])), 1)
        self.assertEqual(gold_evidence(gold, ['effective_date']), [])

    def test_gold_loader_only_returns_requested_document(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / 'one.json'
            p.write_text(json.dumps({'doc_id': 'one', 'fields': {}}))
            self.assertIsNotNone(read_gold(folder, 'one'))
            self.assertIsNone(read_gold(folder, 'missing'))
            self.assertIsNone(read_gold(Path(folder) / 'missing-folder', 'one'))

    def test_empty_fields_and_requested_fields_are_visible(self):
        fields, summary = field_summary([
            {"requested_fields": ["customer_name", "custom_field"], "candidates": []},
            {"candidates": [{"field": "customer_name", "raw_value": "Acme"}]}
        ], {"customer_name": "Kunde", "product_name": "Produkt"})
        self.assertEqual(fields, ["customer_name", "product_name", "custom_field"])
        self.assertEqual(summary[0]["Links"], "Kein Fund")
        self.assertEqual(summary[0]["Rechts"], "Acme")
        self.assertEqual(summary[1]["Links"], "Nicht angefragt")
        self.assertEqual(summary[1]["Rechts"], "Kein Fund")

    def test_independent_roots_preserve_slm_detection(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / 'slm-run'
            root.mkdir()
            (root / 'final.jsonl').write_text(json.dumps({'schema_version': 'extraction-candidates-v2', 'doc_id': 'one', 'candidates': []}) + '\n')
            options, _ = discover(root)
            self.assertEqual(options[0]['method'], 'SLM')
            self.assertEqual(options[0]['label'], 'final.jsonl')

    def test_overlapping_spans_escaped_and_invalid_spans_ignored(self):
        text = '<ab>cd'
        candidates = [{"evidence": {"start": 0, "end": 3, "text": '<ab'}},
                      {"evidence": {"start": 2, "end": 5, "text": 'b>c'}},
                      {"evidence": {"start": 4, "end": 6, "text": 'WRONG'}}]
        rendered = highlighted(text, candidates)
        self.assertIn('&lt;a', rendered)
        self.assertNotIn('WRONG', rendered)
        self.assertNotIn('<ab', rendered)
        class Text(HTMLParser):
            def __init__(self):
                super().__init__()
                self.parts = []
            def handle_data(self, value):
                self.parts.append(value)
        parser = Text()
        parser.feed(rendered)
        self.assertEqual(''.join(parser.parts), text)

    def test_tooltips_follow_exact_overlap_and_escape_attributes(self):
        candidates = [
            {'field': 'organization_name', 'evidence': {'start': 0, 'end': 4, 'text': 'Acme'}},
            {'field': 'customer_name', 'evidence': {'start': 0, 'end': 2, 'text': 'Ac'}},
        ]
        rendered = highlighted('Acme', candidates, {'organization_name': 'Organisation', 'customer_name': 'Kunde'})
        self.assertIn('title="Kunde (customer_name) · Organisation (organization_name)"', rendered)
        self.assertIn('title="Organisation (organization_name)"', rendered)
        self.assertIn('>Ac</mark>', rendered)
        self.assertIn('>me</mark>', rendered)
        escaped = highlighted('A', [{'field': '\"<bad>', 'evidence': {'start': 0, 'end': 1, 'text': 'A'}}])
        self.assertIn('title="&quot;&lt;bad&gt;"', escaped)

    def test_source_version_must_match(self):
        row = {"text_sha256": hashlib.sha256(b'original').hexdigest()}
        self.assertTrue(source_matches(row, {"text": 'original'}))
        self.assertFalse(source_matches(row, {"text": 'changed'}))
        self.assertFalse(source_matches(row, None))

    def test_discovery_and_duplicate_detection(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            row = {'schema_version': 'extraction-candidates-v2', 'doc_id': 'doc1', 'candidates': []}
            (root / 'final.jsonl').write_text(json.dumps(row) + '\n')
            (root / 'candidates.raw.jsonl').write_text(json.dumps(row) + '\n')
            (root / 'unrelated.jsonl').write_text('{"doc_id":"other"}\n')
            self.assertEqual(len(discover(root)[0]), 1)
            (root / 'final.jsonl').write_text((json.dumps(row) + '\n') * 2)
            with self.assertRaisesRegex(ValueError, 'doppelte'):
                read_rows(root / 'final.jsonl')


class AppTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.gliner = self.root / 'gliner-run'
        self.slm = self.root / 'slm-run'
        self.alternative = self.root / 'slm-alternative'
        self.gold = self.root / 'gold'
        for folder in (self.gliner, self.slm, self.alternative, self.gold):
            folder.mkdir()
        text = 'Customer: Acme'
        text_hash = hashlib.sha256(text.encode()).hexdigest()
        candidate = {'field': 'customer_name', 'raw_value': 'Acme',
                     'score': 0.9, 'status': 'candidate',
                     'evidence': {'text': 'Acme', 'start': 10, 'end': 14}}
        rows = [{'schema_version': 'extraction-candidates-v2', 'doc_id': doc_id,
                 'text_sha256': text_hash, 'candidates': [candidate],
                 'confirmed_attributes': []} for doc_id in ('doc-1', 'doc-2')]
        for folder in (self.gliner, self.slm, self.alternative):
            (folder / 'final.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in rows))
        self.corpus = self.root / 'corpus.jsonl'
        self.corpus.write_text(''.join(json.dumps({'doc_id': row['doc_id'],
            'title': row['doc_id'], 'text': text}) + '\n' for row in rows))
        for row in rows:
            (self.gold / (row['doc_id'] + '.json')).write_text(json.dumps({
                'doc_id': row['doc_id'], 'text_sha256': text_hash, 'split': 'test',
                'fields': {'customer_name': {'review_status': 'present',
                    'values': [{'raw_value': 'Acme', 'evidence': [candidate['evidence']]}]}}}))

    def tearDown(self):
        self.temp.cleanup()

    def app(self):
        from streamlit.testing.v1 import AppTest
        app = AppTest.from_file(str(Path(__file__).with_name('app.py')), default_timeout=40).run()
        app.text_input(key='root-Links').input(str(self.gliner))
        app.text_input(key='root-Rechts').input(str(self.slm))
        next(t for t in app.text_input if t.label == 'Quellkorpus (JSONL)').input(str(self.corpus))
        app.run()
        next(t for t in app.text_input if t.label == 'Gold-Referenzen (optional)').input(str(self.gold)).run()
        self.assertEqual(len(app.exception), 0)
        return app

    def test_switch_document_field_run_and_missing_gold(self):
        app = self.app()
        def select(label):
            return next(s for s in app.selectbox if s.label == label)
        select('Dokument').select('doc-2').run()
        select('Attribut für Textmarkierung und Detailprüfung').select('customer_name').run()
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(len(app.dataframe[0].value), 9)
        self.assertIn('Gold-Referenz', app.dataframe[0].value.columns)
        self.assertIn('Acme', list(app.dataframe[0].value['Gold-Referenz']))
        app.text_input(key='root-Rechts').input(str(self.alternative)).run()
        self.assertEqual(len(app.exception), 0)
        self.assertIn('slm-alternative', app.selectbox(key='run-Rechts').value)
        self.assertIn('gliner-run', app.selectbox(key='run-Links').value)
        select('Gold-Attribut').select('customer_name').run()
        next(t for t in app.text_input if t.label == 'Gold-Referenzen (optional)').input(str(self.root / 'missing')).run()
        self.assertEqual(len(app.exception), 0)
        self.assertTrue(all(app.dataframe[0].value['Gold-Referenz'] == 'Keine Referenz vorhanden'))
        self.assertEqual(len(app.get('form')), 0)

    def test_same_variant_in_both_columns_and_hash_mismatch(self):
        app = self.app()
        app.text_input(key='root-Rechts').input(str(self.gliner)).run()
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(len(set(app.dataframe[0].value.columns)), len(app.dataframe[0].value.columns))
        row = json.loads((self.gold / 'doc-1.json').read_text())
        row['text_sha256'] = 'different-version'
        (self.gold / 'doc-1.json').write_text(json.dumps(row))
        app.run()
        self.assertEqual(len(app.exception), 0)
        self.assertTrue(any('unterschiedliche oder unbekannte Textversionen' in warning.value for warning in app.warning))

    def test_extended_run_displays_fourteen_fields_even_without_new_findings(self):
        core = ['document_type', 'document_identifier', 'document_version', 'effective_date',
                'expiration_date', 'organization_name', 'customer_name', 'product_name', 'supersedes_reference']
        extra = ['supplier_name', 'contract_identifier',
                 'amends_reference', 'references_document', 'email_address']
        for folder, fields in ((self.gliner, core), (self.slm, core + extra)):
            path = folder / 'final.jsonl'
            rows = [json.loads(line) for line in path.read_text().splitlines()]
            for row in rows:
                row['requested_fields'] = fields
            path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
        app = self.app()
        table = app.dataframe[0].value
        self.assertEqual(len(table), 14)
        self.assertIn('E-Mail-Adresse', list(table['Attribut']))
        email = table[table['Attribut'] == 'E-Mail-Adresse'].iloc[0]
        gliner_column = next(c for c in table.columns if c.startswith('GLiNER'))
        slm_column = next(c for c in table.columns if c.startswith('SLM'))
        self.assertEqual(email[gliner_column], 'Nicht angefragt')
        self.assertEqual(email[slm_column], 'Kein Fund')


if __name__ == '__main__':
    unittest.main()
