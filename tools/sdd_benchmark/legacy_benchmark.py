"""Register the original scenarios and adapt their existing evaluator to the portable protocol."""
import argparse
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys

import series
from portable_benchmark import save, validate


def export(domain, root):
    if domain not in ('payment', 'inventory', 'collaboration'):
        raise ValueError('Unknown legacy suite: ' + domain)
    root.mkdir(parents=True, exist_ok=False)
    stages = series.suite(domain).STAGES
    names = ('spec', 'behavior', 'regression', 'migration', 'process', 'impact')
    weights = (25, 25, 15, 10, 15, 10)
    criteria = [{'id': name, 'weight': weight, 'critical': name in ('behavior', 'regression', 'migration')}
                for name, weight in zip(names, weights)]
    manifest = {'version': 1, 'id': domain, 'spec_paths': ['docs/current.md', 'contract.json'],
        'implementation_patterns': ['service.py', 'tests/*'], 'max_retries': 1,
        'stages': [{'id': str(stage['id']), 'request': stage['request']} for stage in stages]}
    evaluation = {'version': 1, 'stages': [{'id': str(stage['id']), 'answer': stage['answers'], 'timeout': 360,
        'argv': ['@python', '@benchmark/legacy_benchmark.py', 'evaluate', domain, '@evidence/carry.json'],
        'files': ['@benchmark/series.py', '@benchmark/suites/' + domain + '.py'], 'criteria': criteria} for stage in stages]}
    public, private = root / 'scenario.json', root / 'evaluation.json'
    save(public, validate(manifest, 'scenario'))
    save(private, validate(evaluation, 'evaluation'))
    return public, private


def evaluate(domain, carry, project, stage_id, context):
    stage = series.stage_for(series.suite(domain), stage_id)
    prior = series.load_json(carry) if carry.is_file() else {}
    try:
        activity = series.invoke(project, prior, stage['activities'])
    except (OSError, ValueError, RuntimeError) as exc:
        activity = {'results': [{'ok': False, 'error': str(exc)}], 'state': prior}
    if any(not r['ok'] or isinstance(r['value'], dict) and 'error' in r['value'] for r in activity['results']):
        print(json.dumps({'results': {name: {'status': 'fail', 'evidence': 'Stage activities failed: ' + json.dumps(activity['results'])}
            for name in ('spec', 'behavior', 'regression', 'migration', 'process', 'impact')}}))
        return
    # The existing evaluator expects the state after the stage activities at
    # data/state.json. Supply it in memory to leave the assessed tree untouched.
    load = series.load_json
    series.load_json = lambda path: activity['state'] if Path(path) == project / 'data/state.json' else load(path)
    try:
        output = StringIO()
        with redirect_stdout(output):
            series.independent_evaluation(domain, project, stage_id, context)
    finally:
        series.load_json = load
    result = json.loads(output.getvalue())
    result['carry'] = activity['state']
    print(json.dumps(result, ensure_ascii=True))


if __name__ == '__main__':
    if sys.argv[1:2] == ['evaluate']:
        _, _, domain, carry, project, stage, context = sys.argv
        evaluate(domain, Path(carry), Path(project), stage, Path(context))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument('domain', choices=('payment', 'inventory', 'collaboration'))
        parser.add_argument('output', type=Path)
        args = parser.parse_args()
        for path in export(args.domain, args.output):
            print(path)
