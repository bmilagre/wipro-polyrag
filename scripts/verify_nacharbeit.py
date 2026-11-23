#!/usr/bin/env python3
"""Verify a separately supplied review ZIP or its extracted directory, offline."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path, PurePosixPath
import zipfile


def digest(data):
    return hashlib.sha256(data).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify(path, handoff):
    archive = None
    try:
        if path.is_file():
            with path.open('rb') as stream:
                require(hashlib.file_digest(stream, 'sha256').hexdigest() == handoff['zip_sha256'], 'ZIP SHA-256 differs from the handoff')
            archive = zipfile.ZipFile(path)
            names = [i.filename for i in archive.infolist() if not i.is_dir()]
            require(len(names) == len(set(names)), 'Duplicate ZIP members')
            prefix = handoff['directory_name'] + '/'
            require(all(n.startswith(prefix) and '..' not in PurePosixPath(n).parts for n in names), 'Unexpected ZIP paths')
            names = {n[len(prefix):] for n in names}
            read = lambda name: archive.read(prefix + name)
        else:
            require(path.is_dir(), 'Expected a ZIP or extracted package directory')
            require(not any(f.is_symlink() for f in path.rglob('*')), 'Package contains symbolic links')
            names = {f.relative_to(path).as_posix() for f in path.rglob('*') if f.is_file()}
            read = lambda name: (path / name).read_bytes()
        manifest_bytes = read('PAKET-MANIFEST.json')
        require(digest(manifest_bytes) == handoff['package_manifest_sha256'], 'Package manifest differs from the handoff')
        manifest = json.loads(manifest_bytes)
        listed = {e['relative_path'] for e in manifest['files']}
        require(len(listed) == len(manifest['files']), 'Duplicate manifest entries')
        require(names == listed | {'PAKET-MANIFEST.json'}, 'Package files differ from manifest')
        for entry in manifest['files']:
            name = entry['relative_path']
            require(not PurePosixPath(name).is_absolute() and '..' not in PurePosixPath(name).parts, 'Unsafe manifest path')
            data = read(name)
            require(len(data) == entry['bytes'] and digest(data) == entry['sha256'], f'Invalid file: {name}')
        docs = [json.loads(line) for line in read('dokumente.jsonl').splitlines()]
        by_doc = {d['doc_id']: d for d in docs}
        tasks = [json.loads(line) for line in read('nacharbeit.jsonl').splitlines()]
        require(len(docs) == len(by_doc) == handoff['documents'], 'Unexpected document count')
        require(len(tasks) == len({t['case_id'] for t in tasks}) == handoff['tasks'], 'Unexpected task count or duplicate case IDs')
        require({t['doc_id'] for t in tasks} == set(by_doc), 'Document/task IDs differ')
        require(dict(Counter(t['job'] for t in tasks)) == handoff['tasks_by_job'], 'Unexpected jobs')
        require(sum(len(t['failed_windows']) for t in tasks) == handoff['failed_windows'], 'Unexpected window count')
        for task in tasks:
            text = by_doc[task['doc_id']]['text']
            require(digest(text.encode()) == task['text_sha256'], 'Original text hash mismatch')
            require(task['status'] == 'pending_review', 'Package has already modified tasks')
            for window in task['failed_windows']:
                require(0 <= window['start'] < window['end'] <= len(text), 'Invalid window offsets')
                excerpt = text[window['start']:window['end']]
                require(excerpt == window['excerpt'] and digest(excerpt.encode()) == window['excerpt_sha256'], 'Window text mismatch')
        for doc_id, document in by_doc.items():
            packet = json.loads(read(f'faelle/{doc_id}.json'))
            require(packet['document'] == document, f'Document packet differs: {doc_id}')
            require(packet['cases'] == [t for t in tasks if t['doc_id'] == doc_id], f'Tasks differ: {doc_id}')
        return {'status': 'verified_not_reviewed', 'documents': len(docs), 'tasks': len(tasks), 'failed_windows': handoff['failed_windows'], 'tasks_by_job': handoff['tasks_by_job']}
    finally:
        if archive:
            archive.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package', type=Path)
    parser.add_argument('--handoff', type=Path, default=Path(__file__).resolve().parents[1] / 'docs/manifeste/nacharbeit-20261119.json')
    args = parser.parse_args()
    try:
        result = verify(args.package, json.loads(args.handoff.read_text()))
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile) as error:
        parser.exit(1, f'Paketprüfung fehlgeschlagen: {error}\n')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
