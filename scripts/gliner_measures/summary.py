"""Print stage-A F1 per field and macro-F1 for all scored variants of an experiment run."""
import json
import sys
from pathlib import Path

FIELDS = ('customer_name', 'document_identifier', 'document_type', 'document_version', 'effective_date',
          'expiration_date', 'organization_name', 'product_name', 'supersedes_reference')
SHORT = ('cust', 'id', 'type', 'ver', 'eff', 'exp', 'org', 'prod', 'sup')
run = Path(sys.argv[1])
for split in ('development', 'test'):
    print(f'\n### {split} (stage A, value F1)')
    print(f"{'variant':34}" + ''.join(f'{s:>6}' for s in SHORT) + '  macro')
    for path in sorted(run.glob(f'*/*.tf1.json')):
        name = f'{path.parent.name}/{path.name[:-9]}'
        if split not in name:
            continue
        rep = json.loads(path.read_text(encoding='utf-8'))
        block = next(iter(rep['stages']['A'].values()))
        f1 = [block.get(f, {}).get('f1') or 0.0 for f in FIELDS]
        print(f'{name:34}' + ''.join(f'{x:6.2f}' for x in f1) + f'  {sum(f1) / len(f1):.3f}')
