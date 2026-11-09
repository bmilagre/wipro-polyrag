"""Run the local GLiNER candidate stage; no database or graph writes.

Use a pinned checkpoint directory. Conservative field rules distinguish candidates, rejected/conflicting values
and confirmed own-document attributes. Contract/graph resolution is separate.
"""
import argparse
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import time

from wipro.corpus import read_jsonl
from wipro.extraction import extract_document
from wipro.extraction_validation import RULE_VERSION


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('corpus', type=Path)
    parser.add_argument('--checkpoint', type=Path, required=True, help='Local immutable snapshot directory')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--doc-id', action='append', required=True, help='Explicit development IDs; repeatable')
    parser.add_argument('--threshold', type=float, default=0.5, help='Development setting; not a confirmation threshold')
    args = parser.parse_args()
    checkpoint = args.checkpoint.resolve()
    if not (checkpoint / 'config.json').is_file():
        parser.error('Checkpoint must be an existing local directory.')
    if args.output.exists():
        parser.error('Output exists; choose a new path.')
    wanted = set(args.doc_id)
    documents = [d for d in read_jsonl(args.corpus) if d.doc_id in wanted]
    if {d.doc_id for d in documents} != wanted:
        parser.error('One or more requested IDs are missing from the corpus.')
    # Import lazily: base retrieval keeps its existing dependency set.
    from gliner2 import AutoExtractor
    import torch
    started = time.perf_counter()
    model = AutoExtractor.from_pretrained(str(checkpoint), local_files_only=True)
    model.eval()
    load_seconds = time.perf_counter() - started
    results = []
    for document in documents:
        started = time.perf_counter()
        with torch.inference_mode():
            result = extract_document(document, model, threshold=args.threshold)
        result['seconds'] = time.perf_counter() - started
        results.append(result)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation only after all requested documents complete successfully.
    with args.output.open('x', encoding='utf-8') as stream:
        for result in results:
            stream.write(json.dumps(result, ensure_ascii=False, allow_nan=False) + '\n')
    manifest = {'checkpoint_directory': str(checkpoint), 'checkpoint_revision': checkpoint.name,
                'checkpoint_config_sha256': sha256((checkpoint / 'config.json').read_bytes()).hexdigest(),
                'runtime': {p: version(p) for p in ('gliner2', 'torch', 'transformers')},
                'threshold': args.threshold, 'word_window': 384, 'word_overlap': 64,
                'device': str(next(model.parameters()).device), 'model_load_seconds': load_seconds,
                'documents': len(results), 'output_sha256': sha256(args.output.read_bytes()).hexdigest(),
                'validation_rules': RULE_VERSION,
                'processor_sha256': {name: sha256((Path(__file__).resolve().parents[1] / 'src/wipro' / name).read_bytes()).hexdigest()
                                     for name in ('extraction.py', 'extraction_validation.py')},
                'input_documents': {result['doc_id']: result['text_sha256'] for result in results},
                'status': 'development; conservative field validation; no database writes or graph edges'}
    args.output.with_suffix('.manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(manifest, indent=2))


if __name__ == '__main__':
    main()
