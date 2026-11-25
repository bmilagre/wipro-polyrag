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

    def test_method_from_manifest_wins_over_folder_name(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / 'prompt-tests'
            root.mkdir()
            (root / 'candidates.jsonl').write_text(json.dumps({'schema_version': 'extraction-candidates-v2', 'doc_id': 'one', 'candidates': []}) + '\n')
            self.assertEqual(discover(root)[0][0]['method'], 'GLiNER')
            (root / 'candidates.manifest.json').write_text(json.dumps({'method': 'slm'}))
            self.assertEqual(discover(root)[0][0]['method'], 'SLM')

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

    def test_original_text_and_method_tabs_render_with_raw_output(self):
        (self.slm / 'final.manifest.json').write_text(json.dumps({
            'method': 'slm', 'model': 'gemma', 'word_window': 384, 'word_overlap': 64, 'labels_pack': 'slm-v3-v1',
            'options': {'temperature': 0, 'seed': 0}, 'document_type_labels': ['invoice']}))
        answer = {'content': json.dumps({'customer_name': [{'text': 'Acme'}]}), 'eval_count': 7, 'total_duration_ns': 2e9}
        (self.slm / 'final.raw.jsonl').write_text(''.join(json.dumps({'doc_id': d, 'windows': [answer]}) + '\n' for d in ('doc-1', 'doc-2')))
        app = self.app()
        self.assertEqual(len(app.exception), 0)
        markdown = ' '.join(m.value for m in app.markdown)
        self.assertIn('Customer: Acme', markdown)          # original text shown
        self.assertIn('Dieses Dokument Schritt für Schritt', markdown)
        self.assertIn('System-Prompt', markdown)
        self.assertIn('customer_name', ' '.join(c.value for c in app.code))  # raw answer / user prompt
        marks = next(r for r in app.radio if r.label == 'Markierungen im Text')
        marks.set_value(marks.options[2]).run()
        self.assertEqual(len(app.exception), 0)
        self.assertIn('<mark', ' '.join(m.value for m in app.markdown))

    def test_graph_tab_without_relation_run_explains_what_to_choose(self):
        app = self.app()
        self.assertEqual(len(app.exception), 0)
        relations = next(t for t in app.text_input if t.label == 'Relations-Run (optional, JSONL)')
        relations.input(str(self.root / 'missing.jsonl')).run()
        self.assertEqual(len(app.exception), 0)
        self.assertTrue(any('Kein Relations-Run gewählt' in i.value for i in app.info))
        (self.root / 'rel.jsonl').write_text(json.dumps({'schema_version': 'relation-candidates-v1', 'doc_id': 'doc-1', 'candidates': []}) + '\n')
        relations.input(str(self.root / 'rel.jsonl')).run()
        self.assertEqual(len(app.exception), 0)
        self.assertTrue(any('Keine Relationen in diesem Dokument' in i.value for i in app.info))
        (self.root / 'rel.jsonl').write_text(''.join(json.dumps({'schema_version': 'relation-candidates-v1', 'doc_id': d,
            'candidates': [{'type': 'MENTIONS'}] if d == 'doc-2' else []}) + '\n' for d in ('doc-1', 'doc-2')))
        next(t for t in app.text_input if t.label == 'Relations-Run (optional, JSONL)').input(str(self.root / 'rel.jsonl')).run()
        next(t for t in app.toggle if t.label == 'Nur Dokumente mit Relationen').set_value(True).run()
        self.assertEqual(len(app.exception), 0)
        self.assertEqual(next(s for s in app.selectbox if s.label == 'Dokument').options, ['doc-2  ·  doc-2  ·  1 Relationen'])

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

    def test_extended_run_displays_thirteen_fields_even_without_new_findings(self):
        core = ['document_type', 'document_identifier', 'document_version', 'effective_date',
                'expiration_date', 'organization_name', 'customer_name', 'product_name', 'supersedes_reference']
        extra = ['supplier_name', 'contract_identifier',
                 'amends_reference', 'references_document']
        for folder, fields in ((self.gliner, core), (self.slm, core + extra)):
            path = folder / 'final.jsonl'
            rows = [json.loads(line) for line in path.read_text().splitlines()]
            for row in rows:
                row['requested_fields'] = fields
            path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
        app = self.app()
        table = app.dataframe[0].value
        self.assertEqual(len(table), 13)
        self.assertIn('Dokumentverweis', list(table['Attribut']))
        reference = table[table['Attribut'] == 'Dokumentverweis'].iloc[0]
        gliner_column = next(c for c in table.columns if c.startswith('GLiNER'))
        slm_column = next(c for c in table.columns if c.startswith('SLM'))
        self.assertEqual(reference[gliner_column], 'Nicht angefragt')
        self.assertEqual(reference[slm_column], 'Kein Fund')


class MethodTests(unittest.TestCase):
    def test_prompting_is_taken_from_the_project_module(self):
        from core import load_prompting, prompt_matches
        prompting = load_prompting(Path(__file__).resolve().parents[2] / 'src/wipro/slm_extraction.py')
        self.assertIsNotNone(prompting)
        self.assertEqual(prompting['word_windows']('a b c d e', 3, 1), [(0, 5), (4, 9)])
        self.assertIn('Excerpt:', prompting['user_prompt']('text', {'customer_name': 'desc'}, ['invoice']))
        digest = hashlib.sha256(prompting['SYSTEM_PROMPT'].encode()).hexdigest()
        self.assertTrue(prompt_matches(prompting, {'system_prompt_sha256': digest}))
        self.assertFalse(prompt_matches(prompting, {'system_prompt_sha256': '0' * 64}))
        self.assertIsNone(prompt_matches(prompting, {}))
        self.assertIsNone(load_prompting(Path('missing.py')))

    def test_raw_values_and_pipeline_counts(self):
        from core import pipeline_counts, raw_values, read_raw, reason_de
        raw = {'windows': [{'content': json.dumps({'a': [{'text': 'x'}, {'text': 'y'}], 'b': []})}, {'content': 'not json'}]}
        self.assertEqual(raw_values(raw), (2, 2, 1))
        self.assertEqual(raw_values(None), (0, 0, 0))
        row = {'candidates': [
            {'status': 'confirmed', 'validation': {'rule': 'field-context-v1', 'evidence_matches_source': True}},
            {'status': 'candidate', 'validation': {'rule': 'source-span-v1', 'evidence_matches_source': True}},
            {'status': 'rejected', 'validation': {'rule': 'source-span-v1', 'evidence_matches_source': False}}]}
        self.assertEqual(pipeline_counts(row), {'findings': 3, 'invalid_evidence': 1, 'valid_evidence': 2, 'field_rule': 1,
                                                'candidate': 1, 'confirmed': 1, 'rejected': 1})
        self.assertEqual(reason_de('invoice date is not a effective date'), 'Invoice-Datum ist kein Gültigkeitsdatum')
        self.assertEqual(reason_de('Explicit own-document attribute in header'), 'Eindeutiges Attribut im Dokumentkopf (bestätigt)')
        self.assertEqual(reason_de('Unknown rule'), 'Unknown rule')
        with tempfile.TemporaryDirectory() as folder:
            run = Path(folder) / 'candidates.jsonl'
            self.assertEqual(read_raw(run), {})
            (Path(folder) / 'candidates.raw.jsonl').write_text(json.dumps({'doc_id': 'a', 'windows': []}) + '\n')
            self.assertEqual(list(read_raw(run)), ['a'])


class GraphTests(unittest.TestCase):
    def test_read_relations_keeps_only_requested_documents(self):
        from core import read_relations
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'relations.jsonl'
            path.write_text(''.join(json.dumps({'schema_version': 'relation-candidates-v1', 'doc_id': d, 'candidates': []}) + '\n'
                                    for d in ('a', 'b', 'c')))
            self.assertEqual(sorted(read_relations(path, ['a', 'c', 'missing'])), ['a', 'c'])

    def test_project_resolver_loads(self):
        from core import load_resolver
        parts = load_resolver(Path(__file__).resolve().parents[2] / 'src')
        self.assertIsNotNone(parts)
        self.assertEqual(parts[1]('2026-01-01'), '2026-01-01')

    def test_preview_projects_confirmed_edges_and_dot_marks_status(self):
        from core import endpoint_text, graph_dot, graph_preview
        doc = {'entity_id': 'doc_1', 'kind': 'Document', 'name': 'Titel', 'doc_id': 'a'}
        org = {'entity_id': 'entity_2', 'kind': 'Organization', 'name': 'Acme AG', 'namespace': 'g'}
        confirmed = {'type': 'HAS_PARTY', 'role': 'customer', 'status': 'confirmed', 'resolved_source': doc, 'resolved_target': org,
                     'source': {'kind': 'Document', 'text': '', 'current_document': True}, 'target': {'kind': 'Organization', 'text': 'Acme AG'}}
        open_one = {'type': 'MENTIONS', 'role': '', 'status': 'candidate', 'resolved_source': doc, 'resolved_target': None,
                    'source': {'kind': 'Document', 'text': '', 'current_document': True}, 'target': {'kind': 'Person', 'text': 'Kim "K" Lee'}}
        class FakeResolver:
            def __init__(self, documents, namespace):
                self.documents = documents
            def resolve(self, row, document, chunks, provenance):
                assert chunks[0]['char_end'] == len(document['original_text'])
                edge = {'edge_id': 'relation_1', 'type': 'HAS_PARTY', 'source_node': doc, 'target_node': org, 'owner_doc_id': 'a',
                        'role': 'customer', 'scope': '', 'conditions': '', 'valid_from': '1 January 2026', 'valid_to': '',
                        'evidence': [{'text': 'Customer: Acme AG'}]}
                return {'candidates': [confirmed, open_one]}, [edge]
        payload, nodes, edges = graph_preview((FakeResolver, lambda value: '2026-01-01'), {'doc_id': 'a'},
                                              {'text': 'Customer: Acme AG', 'title': 'Titel'}, {'a': {'text': 'Customer: Acme AG'}})
        self.assertEqual([n['label'] for n in nodes], ['Document', 'Organization'])
        self.assertEqual(edges[0]['valid_from'], '2026-01-01')
        self.assertIsNone(edges[0]['valid_to'])
        dot = graph_dot(payload)
        self.assertIn('HAS_PARTY (customer)', dot)
        self.assertIn('penwidth=2', dot)          # confirmed edge
        self.assertIn('style=dashed', dot)        # open candidate
        self.assertIn('Kim \\"K\\" Lee', dot)     # quotes escaped
        self.assertIn('Organization\\nAcme AG', dot)  # DOT line break
        self.assertEqual(endpoint_text({'text': '', 'current_document': True}), '(dieses Dokument)')


class TradeoffTests(unittest.TestCase):
    def test_timing_ignores_rows_without_seconds(self):
        from core import timing
        rows = {'a': {'seconds': 1.0}, 'b': {'seconds': 3.0}, 'c': {}, 'd': {'seconds': True}}
        self.assertEqual(timing(rows, ['a', 'b', 'c', 'd', 'missing']),
                         {'documents': 2, 'total': 4.0, 'mean': 2.0, 'median': 2.0})
        self.assertEqual(timing({}, ['a'])['documents'], 0)

    def test_speed_ratio_uses_only_documents_timed_in_both_runs(self):
        from core import speed_ratio
        left = {'a': {'seconds': 1.0}, 'b': {'seconds': 1.0}, 'c': {'seconds': 100.0}}
        right = {'a': {'seconds': 17.0}, 'b': {'seconds': 17.0}, 'c': {}}
        self.assertEqual(speed_ratio(left, right, ['a', 'b', 'c']), (17.0, 2))
        self.assertEqual(speed_ratio(left, {}, ['a']), (None, 0))

    def test_manifest_setup_reports_hardware_or_says_it_is_unknown(self):
        from core import run_manifest, run_setup
        with tempfile.TemporaryDirectory() as folder:
            run = Path(folder) / 'candidates.jsonl'
            self.assertEqual(run_manifest(run), {})
            (Path(folder) / 'candidates.manifest.json').write_text(json.dumps(
                {'model_id': 'gliner', 'device': 'cpu', 'torch_threads': 8, 'model_load_seconds': 6.0}))
            self.assertEqual(run_setup(run_manifest(run)), {'model': 'gliner', 'device': 'CPU, 8 Threads', 'model_load_seconds': 6.0})
        self.assertIn('nicht protokolliert', run_setup({'model': 'gemma', 'ollama_version': '1'})['device'])

    def test_macro_f1_pools_blocks_and_counts_unscored_fields_as_zero(self):
        from core import macro_f1
        def fake_score(results, gold, fields):
            self.assertEqual(set(results), {'a'})  # only documents with gold and prediction
            c = lambda p, ph, g, gh: {'predictions': p, 'pred_hits': ph, 'gold': g, 'gold_hits': gh}
            return {'stages': {'A': {'development/value': {'x': c(2, 1, 1, 1)}, 'test/value': {'x': c(2, 1, 1, 0)}}}}
        macro, per_field, documents = macro_f1(fake_score, ('x', 'y'), {'a': {}, 'b': {}}, {'a': {}}, ['a', 'b'])
        self.assertEqual(documents, 1)
        self.assertAlmostEqual(per_field['x'], 0.5)  # P 2/4, R 1/2
        self.assertIsNone(per_field['y'])
        self.assertAlmostEqual(macro, 0.25)
        self.assertEqual(macro_f1(fake_score, ('x',), {}, {}, ['a']), (None, {}, 0))


if __name__ == '__main__':
    unittest.main()
