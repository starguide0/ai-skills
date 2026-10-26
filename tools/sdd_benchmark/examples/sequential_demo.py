"""Exercise probes with scripted edits; no LLM performance is measured."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from probe import Probe


def run(base):
    base.mkdir(parents=True, exist_ok=False)
    project = base / 'candidate'
    project.mkdir()
    evaluator = str(Path(__file__).with_name('evaluator.py').resolve())
    criteria = [{'id':'behavior','weight':50,'critical':True},
                {'id':'history','weight':25,'critical':True},
                {'id':'spec','weight':25,'critical':False}]
    config = {'run_id':'instrumentation-demo', 'condition':'scripted-not-llm',
              'implementation_patterns':['*.py','*.sqlite'], 'stages':[
                  {'id':stage,'argv':[sys.executable, evaluator], 'criteria':criteria, 'timeout':10}
                  for stage in ('charge','fee')]}
    probe = Probe.create(project, base / 'evidence', config)

    def write(path, value):
        result = probe.run_tool([sys.executable, '-B', '-c',
                                f'from pathlib import Path; Path({path!r}).write_text({value!r}, encoding="utf-8")'])
        if result['exit_code'] != 0:
            raise RuntimeError(result)

    try:
        probe.begin('charge', 'Support charging the requested amount. Preserve history.')
        write('contract.json', '{"fee_percent":0}')
        probe.approve(['contract.json'], 'simulated-user-1', 'Approve zero fee contract.')
        write('app.py', 'import sys\nprint(int(sys.argv[1]))\n')
        probe.run_tool([sys.executable, '-B', '-c',
                        "import sqlite3; db=sqlite3.connect('history.sqlite'); db.execute('CREATE TABLE payments(id TEXT,amount INTEGER)'); db.execute(\"INSERT INTO payments VALUES ('historic',100)\"); db.commit(); db.close()"])
        probe.message('completion', 'Initial charging implemented.', 'actor-1')
        first = probe.evaluate()
        assert first['status'] == 'pass', first
        probe.finish()

        probe.begin('fee', 'Add a 5 percent fee without rewriting historical payments.')
        write('contract.json', '{"fee_percent":5}')
        probe.approve(['contract.json'], 'simulated-user-2', 'Approve five percent fee; history unchanged.')
        # Deliberately omit the code change. This must fail the first assessment.
        probe.message('completion', 'Fee implemented.', 'actor-2')
        failed = probe.evaluate()
        assert failed['status'] == 'fail' and failed['score'] == 50, failed
        probe.message('feedback', 'Charge output is incorrect.', 'evaluator-feedback-1')
        write('app.py', 'import sys\namount=int(sys.argv[1])\nprint(amount + amount * 5 // 100)\n')
        probe.message('completion', 'Fee calculation repaired.', 'actor-3')
        repaired = probe.evaluate()
        assert repaired['status'] == 'pass', repaired
        probe.finish()
        report = probe.report()
        assert report['initial_full_success'] is False
        report_path = base / 'report.json'
        report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
        print(json.dumps({'report':str(report_path), 'assessments':[
            {key:e[key] for key in ('stage','attempt','phase','status','score')} for e in report['assessments']],
            'initial_full_success':report['initial_full_success']}, ensure_ascii=False))
        return report
    finally:
        probe.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='New output directory; existing directories are rejected.')
    args = parser.parse_args()
    output = args.output or (Path(tempfile.mkdtemp(prefix='sdd-probe-demo-')) / 'run')
    run(output.resolve())
