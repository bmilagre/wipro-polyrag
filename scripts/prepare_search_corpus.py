"""Build the shared E24 corpus without changing source IDs or texts.

Selection labels and generator metadata are confined to the audit files.
This command does not import documents or modify a database.
"""
import argparse
from collections import Counter
from hashlib import sha256
import heapq
import json
from pathlib import Path
import tempfile

SELECTION_DOMAIN = b'wipro-e24-v1\0'
PROVENANCE_KEYS = {'dataset', 'revision', 'version', 'synthetic', 'generator'}


def digest(path):
    with path.open('rb') as stream:
        return sha256_file(stream)


def sha256_file(stream):
    h = sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b''):
        h.update(block)
    return h.hexdigest()


def rows(path):
    with path.open(encoding='utf-8') as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + '\n', encoding='utf-8')


def rank(doc_id):
    return sha256(SELECTION_DOMAIN + doc_id.encode('utf-8')).digest(), doc_id


def select_ids(ids, mandatory, count):
    ids = set(ids)
    if not mandatory <= ids:
        raise ValueError(f'Missing mandatory documents: {sorted(mandatory - ids)}')
    if not len(mandatory) <= count <= len(ids):
        raise ValueError('Requested count must include every mandatory document and fit the source.')
    remainder = heapq.nsmallest(count - len(mandatory), ids - mandatory, key=rank)
    return mandatory | set(remainder)


def pipeline_document(row):
    # Retain source provenance, never template-provided field answers or family IDs.
    result = {k: row.get(k) for k in ('doc_id', 'text', 'title', 'source_uri')}
    metadata = row.get('source_metadata', {})
    result['source_metadata'] = {'source_type': metadata['source_type']} if 'source_type' in metadata else {}
    provenance = metadata.get('wipro_provenance', {})
    result['source_metadata']['wipro_provenance'] = {k: v for k, v in provenance.items() if k in PROVENANCE_KEYS}
    return result


def build(enterprise, redwood, annotations, output, count=50000, redwood_count=75, corpus_format='wipro-e24-v1'):
    """E24 corpus. E32: later versions keep the same enterprise selection (same SELECTION_DOMAIN and
    count) and only exchange the Redwood build; `redwood_count` and `corpus_format` name that version."""
    if output.exists():
        raise ValueError(f'Output already exists; choose a new directory: {output}')
    inputs = {}
    for label, directory, hash_key in [('enterprise', enterprise, 'output_files'), ('redwood', redwood, 'sha256')]:
        manifest = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))
        inputs[f'{label}/manifest.json'] = digest(directory / 'manifest.json')
        for name in ('corpus.jsonl', 'questions.jsonl'):
            actual = digest(directory / name)
            if actual != manifest[hash_key][name]:
                raise ValueError(f'Input hash mismatch: {label}/{name}')
            inputs[f'{label}/{name}'] = actual
    original = {i for q in rows(enterprise / 'questions.jsonl') for i in q['relevant_doc_ids']}
    annotated = set()
    paths = sorted(annotations.glob('*.json'))
    if not paths:
        raise ValueError('No F/Z annotation files found.')
    for path in paths:
        case = json.loads(path.read_text(encoding='utf-8'))
        annotated.update(case['muss'])
        annotated.update(d['doc_id'] for d in case['darf_nicht'])
        annotated.update(d['doc_id'] for d in case.get('kandidaten', []))
        inputs[f'annotations/{path.name}'] = digest(path)
    mandatory = original | annotated
    ids = set()
    for row in rows(enterprise / 'corpus.jsonl'):
        if row['doc_id'] in ids:
            raise ValueError(f'Duplicate enterprise ID: {row["doc_id"]}')
        ids.add(row['doc_id'])
    selected = select_ids(ids, mandatory, count)
    redwood_rows = list(rows(redwood / 'corpus.jsonl'))
    redwood_ids = {d['doc_id'] for d in redwood_rows}
    if len(redwood_ids) != len(redwood_rows) or redwood_ids & ids:
        raise ValueError('Duplicate or overlapping Redwood IDs.')
    if len(redwood_rows) != redwood_count:
        raise ValueError(f'{corpus_format} expects {redwood_count} Redwood documents, found {len(redwood_rows)}.')
    redwood_refs = {i for q in rows(redwood / 'questions.jsonl') for i in q['relevant_doc_ids']}
    if not redwood_refs <= redwood_ids:
        raise ValueError('Missing Redwood references.')
    sources = Counter()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='e24-', dir=output.parent) as temporary:
        stage = Path(temporary)
        with (stage / 'corpus.jsonl').open('w', encoding='utf-8', newline='\n') as stream:
            # Stable source order; selection itself is independent of source order.
            for row in rows(enterprise / 'corpus.jsonl'):
                if row['doc_id'] not in selected:
                    continue
                sources['enterprise/' + row.get('source_metadata', {}).get('source_type', 'unknown')] += 1
                stream.write(json.dumps(pipeline_document(row), ensure_ascii=False, sort_keys=True) + '\n')
            for row in redwood_rows:
                sources['redwood'] += 1
                stream.write(json.dumps(pipeline_document(row), ensure_ascii=False, sort_keys=True) + '\n')
        selection = {
            'enterprise_ids': sorted(selected), 'redwood_ids': sorted(redwood_ids),
            'original_reference_ids': sorted(original), 'annotation_reference_ids': sorted(annotated),
            'mandatory_enterprise_ids': sorted(mandatory),
        }
        write_json(stage / 'selection.json', selection)
        manifest = {
            'format': corpus_format, 'selection': {
                'method': 'mandatory-union-plus-lowest-sha256',
                'hash_input': 'UTF-8(wipro-e24-v1) + NUL + UTF-8(doc_id)',
                'tie_breaker': 'doc_id lexicographic', 'output_order': 'source order, enterprise then redwood',
            },
            'counts': {'enterprise_source': len(ids), 'enterprise': len(selected), 'redwood': len(redwood_ids),
                       'total': len(selected) + len(redwood_ids), 'original_references': len(original),
                       'annotation_references': len(annotated), 'mandatory': len(mandatory),
                       'additional_mandatory': len(mandatory - original), 'hash_selected': len(selected - mandatory)},
            'coverage': {'missing_enterprise_references': [], 'missing_redwood_references': [],
                         'redwood_unique_reference_ids': len(redwood_refs)},
            'documents_by_source': dict(sorted(sources.items())), 'input_sha256': inputs,
            'builder_sha256': digest(Path(__file__)),
            'metadata_policy': 'source_type and provenance dataset/revision/version/synthetic/generator only',
            'output_sha256': {name: digest(stage / name) for name in ('corpus.jsonl', 'selection.json')},
        }
        write_json(stage / 'manifest.json', manifest)
        # Publish only after complete validation and writing; never overwrite an existing corpus.
        if output.exists():
            raise ValueError('Output appeared during generation.')
        stage.rename(output)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--enterprise', type=Path, default=Path('data/enterpriserag-full'))
    parser.add_argument('--redwood', type=Path, required=True)
    parser.add_argument('--annotations', type=Path, default=Path('annotations/testkatalog'))
    parser.add_argument('--output', type=Path, default=Path('data/search-corpus-e24'))
    parser.add_argument('--redwood-count', type=int, default=75,
                        help='expected number of Redwood documents (E24: 75; Redwood 0.4.0: 281)')
    parser.add_argument('--format', dest='corpus_format', default='wipro-e24-v1',
                        help='format name in the manifest (E24: wipro-e24-v1; with Redwood 0.4.0: wipro-e24-v2)')
    args = parser.parse_args()
    manifest = build(args.enterprise, args.redwood, args.annotations, args.output,
                     redwood_count=args.redwood_count, corpus_format=args.corpus_format)
    print(json.dumps({'output': str(args.output), 'counts': manifest['counts'], 'coverage': manifest['coverage'],
                      'output_sha256': manifest['output_sha256']}, indent=2))


if __name__ == '__main__':
    main()
