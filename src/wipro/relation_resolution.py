"""Verified relation-run loading and deterministic endpoint resolution (no fuzzy joins)."""
from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass
import json
from pathlib import Path
import re
import unicodedata

from .config import digest, text_hash
from .extraction_import import _safe_json
from .relation_schema import (ENTITY_KINDS, RELATION_TYPES, RULE_VERSION, RESPONSE_VERSION, candidate_id,
                              check_relation, response_schema_sha256, schema_sha256, valid_span)
from .slm_extraction import word_windows
from .contract_family import RULE as CONTRACT_FAMILY, derive as derive_contract_family
from .ticket_references import RULE as TICKET_REFERENCES, derive as derive_ticket_references
from .version_edges import RULE as VERSION_EDGES, changed_terms, repair as repair_version_edge, scope_kind

RESOLVER_RULES = (VERSION_EDGES, CONTRACT_FAMILY, TICKET_REFERENCES)


def canonical(text):
    return ' '.join(unicodedata.normalize('NFKC', text).casefold().split())


@dataclass(frozen=True)
class RelationRun:
    rows: dict
    provenance: dict

    @classmethod
    def load(cls, path, manifest_path=None):
        path = Path(path)
        manifest_path = Path(manifest_path) if manifest_path else path.with_suffix('.manifest.json')
        content = path.read_bytes().decode('utf-8')
        manifest_content = manifest_path.read_bytes().decode('utf-8')
        manifest = json.loads(manifest_content)
        if (not isinstance(manifest, dict) or manifest.get('schema_version') != 'relation-run-v1'
                or manifest.get('output_sha256') != text_hash(content)):
            raise ValueError('Relation file and manifest do not match.')
        if manifest.get('complete') is not True:
            raise ValueError('Incomplete relation run cannot synchronize or remove graph data.')
        if ('response_schema_version' in manifest or 'response_schema_sha256' in manifest):
            if (manifest.get('response_schema_version') != RESPONSE_VERSION
                    or manifest.get('response_schema_sha256') != response_schema_sha256()):
                raise ValueError('Relation response schema differs; use the frozen run code or extract a new run.')
        if manifest.get('word_window') != 384 or manifest.get('word_overlap') != 64:
            raise ValueError('Unsupported relation window configuration.')
        if (manifest.get('relation_schema_sha256') != schema_sha256()
                or manifest.get('rule_version') != RULE_VERSION
                or manifest.get('relation_types') != list(RELATION_TYPES)):
            raise ValueError('Relation schema/rules differ; use the frozen run code or extract a new run.')
        if not manifest.get('model') or not manifest.get('model_digest') or manifest.get('method') != 'slm':
            raise ValueError('Relation run lacks SLM model provenance.')
        rows = {}
        for line in content.splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError('Invalid relation document.')
            doc_id = row.get('doc_id')
            if (row.get('schema_version') != 'relation-candidates-v1' or not isinstance(doc_id, str)
                    or not doc_id or doc_id in rows or not isinstance(row.get('candidates'), list)):
                raise ValueError('Invalid or duplicate relation document.')
            if row.get('complete') is not True:
                raise ValueError(f'{doc_id}: incomplete extraction blocks graph synchronization.')
            ids = set()
            for candidate in row['candidates']:
                if (not isinstance(candidate, dict) or not isinstance(candidate.get('evidence'), dict)
                        or candidate.get('type') not in RELATION_TYPES or candidate.get('candidate_id') != candidate_id(candidate)):
                    raise ValueError('Invalid relation candidate identity or type.')
                if candidate['candidate_id'] in ids:
                    raise ValueError('Duplicate relation candidate.')
                ids.add(candidate['candidate_id'])
                for side in ('source', 'target'):
                    endpoint = candidate.get(side, {})
                    if (not isinstance(endpoint, dict) or endpoint.get('kind') not in ENTITY_KINDS or not isinstance(endpoint.get('text'), str)
                            or type(endpoint.get('current_document')) is not bool):
                        raise ValueError('Invalid relation endpoint.')
                if any(not isinstance(candidate.get(key), str) for key in ('role', 'scope', 'conditions', 'valid_from', 'valid_to')):
                    raise ValueError('Invalid relationship context.')
            rows[doc_id] = row
        if not rows or manifest.get('documents') != len(rows):
            raise ValueError('Relation run is empty or its document count differs.')
        _safe_json(rows)
        _safe_json(manifest)
        provenance = {'manifest': manifest, 'manifest_sha256': text_hash(manifest_content)}
        provenance['run_id'] = digest(provenance)
        return cls(rows, provenance)


class Resolver:
    def __init__(self, documents, namespace, rules=()):
        unknown = set(rules) - set(RESOLVER_RULES)
        if unknown:
            raise ValueError(f'Unknown resolver rules: {sorted(unknown)}')
        self.namespace = namespace
        self.rules = tuple(rules)
        self.documents = {doc['doc_id']: doc for doc in documents}
        self.aliases = defaultdict(set)
        self.identifiers = defaultdict(set)   # confirmed document identifiers only (version-edges-v2)
        for doc in documents:
            for name in (doc['doc_id'], doc.get('title')):
                if name:
                    self.aliases[canonical(name)].add(doc['doc_id'])
            attributes = doc.get('attributes') or {}
            if (attributes.get('schema_version') == 'extraction-jsonb-v1'
                    and attributes.get('text_sha256') == doc.get('original_text_sha256')):
                for value in attributes.get('values', {}).values():
                    if (value.get('field') == 'document_identifier' and value.get('status') == 'confirmed'
                            and value.get('subject') == {'kind': 'document', 'doc_id': doc['doc_id']}
                            and value.get('scope') == {'kind': 'whole_document'}):
                        for alias in (value.get('raw_value'), value.get('normalized_value')):
                            if isinstance(alias, str) and alias:
                                self.aliases[canonical(alias)].add(doc['doc_id'])
                                self.identifiers[' '.join(alias.casefold().split()).strip(' .,;:')].add(doc['doc_id'])

    def endpoint(self, endpoint, owner):
        kind, name = endpoint['kind'], endpoint['text']
        if kind == 'Document':
            ids = {owner} if endpoint['current_document'] else self.aliases.get(canonical(name), set())
            if len(ids) != 1:
                return None, 'Document endpoint is missing or ambiguous'
            doc_id = next(iter(ids))
            return {'entity_id': 'doc_' + digest(doc_id), 'kind': kind, 'doc_id': doc_id,
                    'name': self.documents[doc_id].get('title') or doc_id}, None
        key = canonical(name)
        if not key or key in ('this agreement', 'the contract', 'agreement', 'contract', 'customer', 'supplier', 'product'):
            return None, 'Endpoint needs an explicit named identity'
        if kind == 'Contract' and not re.search(r'\d', name):
            return None, 'Contract endpoint needs an explicit stable identifier'
        # Unqualified person/organization names are only identified within their document.
        scope = self.namespace
        legal_name = re.search(r'(?:,?\s+)(?:inc\.?|ltd\.?|llc|gmbh|ag|as|oy|corp\.?|corporation)\s*$', name, re.I)
        if kind == 'Person' or (kind == 'Organization' and not legal_name):
            scope += ':' + owner
        return {'entity_id': 'entity_' + digest({'kind': kind, 'name': key, 'namespace': scope}),
                'kind': kind, 'name': name, 'namespace': scope}, None

    def resolve(self, row, document, chunks, provenance):
        doc_id, text = document['doc_id'], document['original_text']
        if row.get('complete') is not True:
            raise ValueError(f'{doc_id}: incomplete extraction blocks graph synchronization.')
        if row['text_sha256'] != text_hash(text) or row['text_sha256'] != document['original_text_sha256']:
            raise ValueError(f'{doc_id}: relation and stored source hashes differ.')
        expected = len(word_windows(text, 384, 64))
        if row.get('windows_expected') != expected or row.get('windows_completed') != expected:
            raise ValueError(f'{doc_id}: incomplete window coverage blocks graph synchronization.')
        candidates, edges = [], {}
        terms = changed_terms(text) if VERSION_EDGES in self.rules else []
        items = [(deepcopy(original), None) for original in row['candidates']]   # (candidate, deriving rule)
        if CONTRACT_FAMILY in self.rules:
            # E47: header-based family edges; the category and identifier are confirmed columns.
            for derived in derive_contract_family(text, doc_id, document.get('document_type'),
                                                  document.get('document_identifier'), self.identifiers):
                derived['candidate_id'] = candidate_id(derived)
                items.append((derived, CONTRACT_FAMILY))
        if TICKET_REFERENCES in self.rules:
            # E49: an issue ticket references the documents whose confirmed identifier it names.
            for derived in derive_ticket_references(text, doc_id, document.get('document_form'), self.identifiers):
                derived['candidate_id'] = candidate_id(derived)
                items.append((derived, TICKET_REFERENCES))
        for candidate, from_rule in items:
            if from_rule:
                spans = [candidate['evidence']] + [candidate[side]['evidence'] for side in ('source', 'target')
                                                   if not candidate[side]['current_document']]
                issues = [] if all(valid_span(text, span) for span in spans) else ['Evidence does not match the source']
            else:
                issues = check_relation(text, candidate)
            source, source_issue = self.endpoint(candidate['source'], doc_id)
            target, target_issue = self.endpoint(candidate['target'], doc_id)
            issues += [issue for issue in (source_issue, target_issue) if issue]
            repair = None
            if VERSION_EDGES in self.rules and not from_rule:
                issues, repair = repair_version_edge(text, doc_id, candidate, issues,
                                                     (target or {}).get('doc_id'), self.identifiers)
                if repair:
                    target_doc = repair['target_doc_id']
                    target = {'entity_id': 'doc_' + digest(target_doc), 'kind': 'Document', 'doc_id': target_doc,
                              'name': self.documents[target_doc].get('title') or target_doc}
            if source and target and source['entity_id'] == target['entity_id']:
                issues.append('Self-relation is not supported')
            if candidate['type'] in ('HAS_PARTY', 'HAS_PRODUCT') and not from_rule:
                identifiers = re.findall(r'\b(?:contract|agreement)\s+(?:no\.?\s*:?\s*)?([\w/-]+)', candidate['evidence'].get('text', ''), re.I)
                if len({canonical(value) for value in identifiers}) > 1:
                    issues.append('Several contracts in the evidence need explicit disambiguation')
            evidence = candidate['evidence']
            chunk_ids = []
            if type(evidence.get('start')) is int and type(evidence.get('end')) is int:
                chunk_ids = sorted({chunk['chunk_id'] for chunk in chunks
                    if chunk['char_start'] < evidence['end'] and evidence['start'] < chunk['char_end']})
            if not chunk_ids:
                issues.append('Evidence has no stored chunk reference')
            rule = from_rule or RULE_VERSION + ('+' + VERSION_EDGES if repair else '')
            candidate['validation'] = {'rule': rule, 'issues': issues, 'pending': issues}
            if repair:
                candidate['version_repair'] = repair
            candidate['status'] = ('rejected' if not valid_span(text, candidate['evidence'])
                                   else 'candidate' if issues else 'confirmed')
            candidate['resolved_source'], candidate['resolved_target'] = source, target
            candidate['evidence'] = {**evidence, 'doc_id': doc_id, 'chunk_ids': chunk_ids}
            candidates.append(candidate)
            if issues:
                continue
            identity = {'type': candidate['type'], 'source': source['entity_id'], 'target': target['entity_id'],
                        'owner_doc_id': doc_id,
                        **{key: candidate[key] for key in ('role', 'scope', 'conditions', 'valid_from', 'valid_to')}}
            edge_id = 'relation_' + digest(identity)
            edge = edges.setdefault(edge_id, {'edge_id': edge_id, **identity, 'source_node': source,
                'target_node': target, 'evidence': [], 'candidate_ids': [], 'provenance': provenance,
                'text_sha256': row['text_sha256']})
            if VERSION_EDGES in self.rules and candidate['type'] in ('AMENDS', 'SUPERSEDES'):
                edge['scope_kind'] = scope_kind(candidate['scope'])   # not part of the identity (E45)
                edge['changed_terms'] = terms                          # not part of the identity (E48)
            if candidate['evidence'] not in edge['evidence']:
                edge['evidence'].append(candidate['evidence'])
            for extra in ((repair or {}).get('heading_evidence'), candidate.get('contract_evidence')):
                if extra:
                    extra = {key: extra[key] for key in ('text', 'start', 'end')}
                    extra = {**extra, 'doc_id': doc_id, 'chunk_ids': sorted({chunk['chunk_id'] for chunk in chunks
                             if chunk['char_start'] < extra['end'] and extra['start'] < chunk['char_end']})}
                    if extra not in edge['evidence']:
                        edge['evidence'].append(extra)
            edge['candidate_ids'].append(candidate['candidate_id'])
        payload = {'schema_version': 'relation-jsonb-v1', 'complete': True,
                   'source_sha256': row['text_sha256'], 'provenance': provenance,
                   'namespace': self.namespace, 'can_replace': all(c['status'] == 'confirmed' for c in candidates),
                   'candidates': candidates}
        return payload, list(edges.values())
