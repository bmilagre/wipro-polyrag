"""Join finished shard runs (attributes or relations) into one file with one manifest.

    uv run python scripts/merge_shards.py --output runs/slm-13-full/candidates.jsonl \
        runs/slm-13-full-s1/candidates.jsonl runs/slm-13-full-s2/candidates.jsonl \
        runs/slm-13-full-s3/candidates.jsonl runs/slm-13-full-s4/candidates.jsonl

Each input needs its .manifest.json (and ideally .raw.jsonl) beside it. Refuses shards that
differ in model digest, options, prompt, schema, field profile or corpus, overlap, are
incomplete (relations), or do not cover shards 1..N. The merged file can be imported or
synchronized like a single run.
"""
import argparse
import json
from pathlib import Path

from wipro.sharding import merge_runs


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('inputs', type=Path, nargs='+', help='shard output files (candidates.jsonl or relations.jsonl)')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        summary = merge_runs(args.inputs, args.output)
    except (ValueError, KeyError) as exc:
        parser.error(str(exc))
    if isinstance(summary['ollama_versions'], list) and len(summary['ollama_versions']) > 1:
        print(f"Warning: shards ran on different Ollama versions {summary['ollama_versions']}; "
              'recorded in the manifest.')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
