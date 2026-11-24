"""Read-only extraction input and deterministic JSONB payloads; no model or AGE calls."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import json
import math
from pathlib import Path

from .config import digest, text_hash
from .extraction_schema import FIELD_NAMES

IMPORT_VERSION = 'extraction-jsonb-v1'
STATUSES = {'candidate', 'confirmed', 'rejected', 'conflict'}


def _has_nul(value) -> bool:
    if isinstance(value, str):
        return '\x00' in value
    if isinstance(value, dict):
        return any(_has_nul(k) or _has_nul(v) for k, v in value.items())
    if isinstance(value, list):
        return any(_has_nul(v) for v in value)
    return False


def _safe_json(value):
    encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
    encoded.encode('utf-8', errors='strict')
    # Only a real NUL character fails in JSONB. A source text may contain the literal
    # characters backslash-u0000 (e.g. a pasted log line); they are stored escaped.
    if _has_nul(value):
        raise ValueError('Extraction data contains NUL, which PostgreSQL JSONB cannot store.')


def _hash(value):
    return isinstance(value, str) and len(value) == 64 and all(c in '0123456789abcdef' for c in value)


def _manifest_chain(path, manifest_path=None, seen=None):
    path = Path(path).resolve()
    seen = set() if seen is None else seen
    if path in seen or len(seen) >= 10:
        raise ValueError('Extraction manifest chain contains a cycle or is too deep.')
    seen.add(path)
    manifest_path = Path(manifest_path) if manifest_path else path.with_suffix('.manifest.json')
    if not manifest_path.is_file():
        raise ValueError(f'Missing extraction manifest: {manifest_path}')
    manifest_content = manifest_path.read_bytes().decode('utf-8')
    manifest = json.loads(manifest_content)
    if not isinstance(manifest, dict):
        raise ValueError('Extraction manifest must be a JSON object.')
    output_hash = text_hash(path.read_bytes().decode('utf-8'))
    if manifest.get('output_sha256') != output_hash:
        raise ValueError(f'Extraction file does not match manifest output_sha256: {path}')
    # Input lists and timings are not needed once each document is source-checked.
    metadata = {k: v for k, v in manifest.items() if k not in ('input_documents', 'stats', 'totals', 'seconds_total')}
    chain = [{'manifest_sha256': text_hash(manifest_content), 'metadata': metadata}]
    if manifest.get('method') and (manifest.get('model') or manifest.get('model_id')):
        return chain
    if not manifest.get('input') or not manifest.get('input_sha256'):
        raise ValueError('Manifest has no model provenance or post-processing input chain.')
    # Downloaded manifests can retain VM paths: prefer the input beside the output.
    recorded = Path(manifest['input'])
    choices = [parent / recorded.name for parent in list(path.parents)[:6]] + [recorded]
    source = next((p for p in choices if p.resolve() != path and p.is_file()
                   and text_hash(p.read_bytes().decode('utf-8')) == manifest['input_sha256']), None)
    if source is None:
        raise ValueError('Post-processing input is missing or its hash differs; provide the original run files.')
    return chain + _manifest_chain(source, seen=seen)


@dataclass(frozen=True)
class ExtractionRun:
    rows: dict
    provenance: dict

    @classmethod
    def load(cls, path: Path, manifest_path: Path | None = None):
        path = Path(path)
        chain = _manifest_chain(path, manifest_path)
        model = chain[-1]['metadata']
        revision = model.get('model_digest') or model.get('checkpoint_revision')
        if not isinstance(revision, str) or not revision:
            raise ValueError('Extraction manifest must identify a model digest or checkpoint revision.')
        provenance = {'import_version': IMPORT_VERSION, 'output_sha256': chain[0]['metadata']['output_sha256'],
                      'method': model['method'], 'model': model.get('model') or model['model_id'],
                      'model_revision': revision, 'manifests': chain}
        provenance['run_id'] = digest(provenance)
        rows = {}
        content = path.read_bytes().decode('utf-8')
        if text_hash(content) != provenance['output_sha256']:
            raise ValueError('Extraction file changed while loading.')
        for number, line in enumerate(content.splitlines(), 1):
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict) or row.get('schema_version') != 'extraction-candidates-v2':
                raise ValueError(f'Line {number}: expected extraction-candidates-v2.')
            doc_id = row.get('doc_id')
            if not isinstance(doc_id, str) or not doc_id or doc_id in rows or not _hash(row.get('text_sha256')):
                raise ValueError(f'Line {number}: invalid or duplicate source identity.')
            if not isinstance(row.get('candidates'), list):
                raise ValueError(f'{doc_id}: candidates must be an array.')
            if row.get('confirmed_edges'):
                raise ValueError('AGE edges are not supported by the JSONB attribute importer.')
            for key in ('labels_pack', 'labels_pack_sha256'):
                if key in row and key in model and row[key] != model[key]:
                    raise ValueError(f'{doc_id}: {key} differs from the model manifest.')
            for candidate in row['candidates']:
                if not isinstance(candidate, dict) or candidate.get('field') not in FIELD_NAMES:
                    raise ValueError(f'{doc_id}: unknown extraction field.')
                if candidate.get('status') not in STATUSES or not isinstance(candidate.get('evidence'), dict):
                    raise ValueError(f'{doc_id}: invalid candidate status or evidence.')
            _safe_json(row)
            rows[doc_id] = row
        if not rows:
            raise ValueError('Extraction file contains no documents.')
        _safe_json(provenance)
        return cls(rows, provenance)

    def validate_source(self, doc_id, text):
        row = self.rows[doc_id]
        if text_hash(text) != row['text_sha256']:
            raise ValueError(f'{doc_id}: extraction and document text hashes differ.')
        confirmed = []
        for candidate in row['candidates']:
            evidence = candidate['evidence']
            start, end = evidence.get('start'), evidence.get('end')
            valid = (type(start) is int and type(end) is int and 0 <= start < end <= len(text)
                     and isinstance(evidence.get('text'), str) and text[start:end] == evidence['text'])
            validation = candidate.get('validation') or {}
            if not isinstance(validation, dict):
                raise ValueError(f'{doc_id}: invalid validation record.')
            if (candidate['status'] != 'rejected' or validation.get('evidence_matches_source')) and not valid:
                raise ValueError(f'{doc_id}: extraction evidence does not match the source.')
            score = candidate.get('score')
            if score is not None and (type(score) not in (int, float) or not math.isfinite(score) or not 0 <= score <= 1):
                raise ValueError(f'{doc_id}: invalid model score.')
            if candidate['status'] == 'confirmed':
                if (validation.get('evidence_matches_source') is not True
                        or validation.get('pending') != [] or not validation.get('rule') or not validation.get('reason')
                        or not isinstance(candidate.get('subject'), dict) or not candidate['subject']
                        or not isinstance(candidate.get('scope'), dict) or not candidate['scope']
                        or candidate.get('normalized_value') is None):
                    raise ValueError(f'{doc_id}: confirmed attribute lacks completed validation, subject, scope or normalization.')
                confirmed.append(candidate)
        if 'confirmed_attributes' in row:
            if sorted(digest(c) for c in row['confirmed_attributes']) != sorted(digest(c) for c in confirmed):
                raise ValueError(f'{doc_id}: confirmed_attributes is inconsistent with candidate statuses.')

    def validate_corpus(self, documents):
        missing = set(self.rows)
        for doc in documents:
            if doc.doc_id in self.rows:
                self.validate_source(doc.doc_id, doc.text)
                missing.discard(doc.doc_id)
            yield doc
        if missing:
            raise ValueError(f'Extraction documents missing from the corpus: {sorted(missing)[:5]}')

    def payload(self, doc_id, text, chunks):
        self.validate_source(doc_id, text)
        row = self.rows[doc_id]
        candidates, values, identities = [], {}, set()
        for original in row['candidates']:
            candidate = deepcopy(original)
            evidence = candidate['evidence']
            start, end = evidence.get('start'), evidence.get('end')
            chunk_ids = []
            if type(start) is int and type(end) is int and 0 <= start < end <= len(text) and text[start:end] == evidence.get('text'):
                for chunk in chunks:
                    get = chunk.get if isinstance(chunk, dict) else lambda key: getattr(chunk, key)
                    if get('char_start') < end and start < get('char_end'):
                        chunk_ids.append(get('chunk_id'))
                if not chunk_ids:
                    raise ValueError(f'{doc_id}: no stored chunk covers the extraction evidence.')
            candidate['candidate_id'] = digest({'doc_id': doc_id, 'field': candidate['field'],
                'raw_value': candidate.get('raw_value'), 'label': candidate.get('label'),
                'subject': candidate.get('subject'), 'scope': candidate.get('scope'),
                'evidence': {key: evidence.get(key) for key in ('text', 'start', 'end')}})
            if candidate['candidate_id'] in identities:
                raise ValueError(f'{doc_id}: duplicate candidate identity.')
            identities.add(candidate['candidate_id'])
            candidate['run_id'] = self.provenance['run_id']
            candidate['evidence'] = {**evidence, 'doc_id': doc_id, 'chunk_ids': sorted(set(chunk_ids))}
            candidates.append(candidate)
            if candidate['status'] == 'confirmed':
                values[candidate['candidate_id']] = candidate
        attributes = {'schema_version': IMPORT_VERSION, 'text_sha256': row['text_sha256'],
                      'provenance': self.provenance, 'values': values,
                      'requested_fields': row.get('requested_fields', []), 'postprocess': row.get('postprocess')}
        return {'attributes': attributes, 'extraction_candidates': candidates}


def import_action(old, payload, *, replace=False):
    if old['attributes'] == payload['attributes'] and old['extraction_candidates'] == payload['extraction_candidates']:
        return 'unchanged'
    if (old['attributes'] or old['extraction_candidates']) and not replace:
        raise ValueError('Different JSONB extractions already exist; use the explicit replacement option.')
    return 'updated'
