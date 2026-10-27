"""Export approval-to-evaluation differences from recorded immutable blobs."""
import difflib
import json
from pathlib import Path
import sqlite3
import sys


def export(base):
    rows = []
    for root in sorted(base.iterdir()):
        path = root / 'evidence' / 'evidence.sqlite'
        if not path.is_file():
            continue
        with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as db:
            events = [json.loads(row[0]) for row in db.execute('SELECT body FROM events ORDER BY seq')]
            approval = None
            for event in events:
                if event['kind'] == 'begin':
                    approval = None
                elif event['kind'] == 'approval':
                    approval = event
                elif event['kind'] == 'evaluation-start' and approval:
                    for name, before in approval['targets'].items():
                        after = event['snapshot']['files'].get(name)
                        if before == after:
                            continue
                        def content(key):
                            row = db.execute('SELECT data FROM blobs WHERE hash=?', (key,)).fetchone()
                            return row[0].decode('utf-8').splitlines(keepends=True) if row else []
                        rows.append({'run': root.name, 'stage': event['stage'], 'path': name,
                                     'diff': ''.join(difflib.unified_diff(content(before), content(after),
                                                                       fromfile='approved', tofile='evaluated'))})
    (base / 'approval-diffs.json').write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'changed_targets': len(rows)}, ensure_ascii=False))


if __name__ == '__main__':
    export(Path(sys.argv[1]).resolve())
