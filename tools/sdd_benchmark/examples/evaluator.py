"""Independent assertions for the instrumentation example, not an SDD judge."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from contextlib import closing


def evaluate(project, stage):
    expected = 100 if stage == 'charge' else 105
    execution = subprocess.run([sys.executable, '-B', str(project / 'app.py'), '100'],
                               cwd=project, capture_output=True, text=True, timeout=5)
    behavior = execution.returncode == 0 and execution.stdout.strip() == str(expected)
    with closing(sqlite3.connect((project / 'history.sqlite').as_uri() + '?mode=ro', uri=True)) as db:
        rows = db.execute('SELECT id, amount FROM payments ORDER BY id').fetchall()
    preserved = rows == [('historic', 100)]
    contract = json.loads((project / 'contract.json').read_text(encoding='utf-8'))
    spec = contract.get('fee_percent') == (0 if stage == 'charge' else 5)
    return {'results':{
        'behavior':{'status':'pass' if behavior else 'fail', 'evidence':f'charge(100) expected {expected}, observed stdout={execution.stdout!r}, exit={execution.returncode}'},
        'history':{'status':'pass' if preserved else 'fail', 'evidence':f'actual historical rows: {rows!r}'},
        'spec':{'status':'pass' if spec else 'fail', 'evidence':f'actual contract: {contract!r}'}}}


if __name__ == '__main__':
    print(json.dumps(evaluate(Path(sys.argv[1]), sys.argv[2])))
