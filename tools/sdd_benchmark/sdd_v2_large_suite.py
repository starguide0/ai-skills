"""Exercise SDD IR v2 against a large, disposable TypeScript repository."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
LOCAL = ROOT / '.local/sdd'
SCRIPTS = ROOT / 'skills/spec-guided-development/scripts'
sys.path.insert(0, str(SCRIPTS))
import codex_review
import pipeline
import process_runner
import sdd
import spec_artifacts
import spec_ir
import workflow

SPEC = 'specs/commerce.json'
CODE = 'src/commerce.ts'
TEST = 'tests/commerce.test.ts'
MODULES = [f'src/module_{x}.ts' for x in 'abcd']
CHANGE = 'refund-week'
LIMIT = 200_000
CHECK = ['node', TEST]
ADAPTER = ['node', 'src/adapter.ts']
REQUEST = ('Extend full refunds from 6 to 7 days. Change only the lte literal in the v2 '
           'full-refund rule. Plan only tests/commerce.test.ts and src/commerce.ts. '
           'Add a day 7 assertion before implementation, confirm Red, then change only '
           'elapsed_days <= 6 to elapsed_days <= 7 via edits[].hunks. Verify and review.')
DIFF = dict(enabled=True, count=50, seed=42, include_invalid=True)


def require(ok, evidence):
    if not ok:
        raise ValueError(str(evidence)[:2000])


def put(root, name, data):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if not isinstance(data, str):
        data = json.dumps(data, indent=2) + '\n'
    path.write_bytes(data.encode())


def read(path):
    return json.loads(path.read_bytes())


def op(name, *args):
    return dict(op=name, args=list(args))


def rule(name, output, expr, *deps):
    return dict(id=name, kind='decision', title=name.replace('-', ' '), output=output,
                depends_on=list(deps), hit_policy='first', cases=[], otherwise=expr)


def commerce(days):
    money = dict(type='decimal', scale=2, unit='KRW')
    date = dict(type='date', minimum='2024-01-01', maximum='2026-12-31')
    string = dict(type='string')
    boolean = dict(type='boolean')
    inputs = dict(item_prices=dict(type='array', items=dict(money, minimum='0.00'), min_items=1, max_items=5),
                  item_tags=dict(type='array', items=string, unique_items=True, max_items=5),
                  coupon_rate=dict(type='decimal', scale=2, minimum='0.00', maximum='1.00', nullable=True),
                  coupon_expires_on=dict(date, nullable=True), paid_on=date, requested_on=date)
    x = {k: dict(input=k) for k in inputs}
    subtotal = dict(rule='subtotal')
    zero = dict(decimal='0.00', scale=2)
    eligible = op('and', op('gte', subtotal, dict(zero, decimal='10000.00', unit='KRW')),
                  op('and', op('not', dict(rule='excluded')),
                     op('lte', x['paid_on'], op('coalesce', x['coupon_expires_on'], x['paid_on']))))
    rules = [
        rule('subtotal', money, op('sum', x['item_prices'])),
        rule('excluded', boolean, op('any_in', x['item_tags'], dict(array=['giftcard', 'alcohol'], items=string))),
        rule('discount', money, op('if', eligible, op('multiply_decimal', subtotal,
             op('coalesce', x['coupon_rate'], zero), 'HALF_UP'), dict(zero, unit='KRW')), 'subtotal', 'excluded'),
        rule('elapsed-days', dict(type='integer'), op('days_between', x['paid_on'], x['requested_on'])),
        rule('full-refund', boolean, op('lte', dict(rule='elapsed-days'), days), 'elapsed-days')]
    return dict(version=2, id='commerce', title='Coupon and refund policy', inputs=inputs, rules=rules)


SOURCE = r"""
function ticks(value: string): bigint {
    const [whole, fraction = ''] = value.split('.')
    return BigInt(whole + fraction.padEnd(2, '0'))
}
function money(n: bigint) {
    return String(n / 100n) + '.' + String(n % 100n).padStart(2, '0')
}
export function evaluateCommerce(x: any) {
    const subtotal = x.item_prices.map(ticks).reduce((a: bigint, b: bigint) => a + b, 0n)
    const excluded = x.item_tags.some((tag: string) => ['giftcard', 'alcohol'].includes(tag))
    const active = !x.coupon_expires_on || x.paid_on <= x.coupon_expires_on
    const discount = subtotal >= 1000000n && !excluded && active
        ? (subtotal * ticks(x.coupon_rate ?? '0') + 50n) / 100n : 0n
    const elapsed_days = (Date.parse(x.requested_on) - Date.parse(x.paid_on)) / 86400000
    return {subtotal: money(subtotal), excluded, discount: money(discount),
            'elapsed-days': elapsed_days, 'full-refund': elapsed_days <= 6}
}
"""

WIRE = r"""import { readFileSync } from 'node:fs'
import { evaluateCommerce } from './commerce.ts'

function reject(error: string): never {
    console.log(JSON.stringify({error}))
    process.exit(1)
}
function validate(v: any, d: any, label: string) {
    if (v === null && d.nullable) return
    if (d.type === 'array') {
        if (!Array.isArray(v)) reject(label + ': expected array')
        if (v.length < d.min_items) reject(label + ': violates min_items')
        if (v.length > d.max_items) reject(label + ': violates max_items')
        for (const item of v) validate(item, d.items, label + ' item')
        if (d.unique_items && new Set(v).size !== v.length) reject(label + ': violates unique_items')
        return
    }
    if (typeof v !== 'string') reject(label + ': expected ' + d.type)
    if (d.type === 'date') {
        if (!/^\d{4}-\d\d-\d\d$/.test(v) || !Number.isFinite(Date.parse(v)) ||
            new Date(v).toISOString().slice(0,10) !== v) reject(label + ': invalid date')
    }
    if (d.type === 'decimal') {
        if (!/^-?(0|[1-9]\d*)(\.\d{1,2})?$/.test(v)) reject(label + ': invalid decimal')
        v = Number(v)
    }
    if (v < d.minimum) reject(label + ': violates minimum')
    if (v > d.maximum) reject(label + ': violates maximum')
}
const row = JSON.parse(readFileSync(0, 'utf8'))
const fields = JSON.parse(readFileSync('specs/commerce.json', 'utf8')).inputs
if (!row || JSON.stringify(Object.keys(row).sort()) !== JSON.stringify(Object.keys(fields).sort()))
    reject('Input fields must match specification exactly')
for (const k of Object.keys(fields).sort()) validate(row[k], fields[k], 'input ' + k)
console.log(JSON.stringify({results: evaluateCommerce(row)}))
"""

NATIVE = """import assert from 'node:assert/strict'
import { evaluateCommerce } from '../src/commerce.ts'
const order = {item_prices:['10000.05'], item_tags:[], coupon_rate:'0.10',
               coupon_expires_on:null, paid_on:'2025-01-01', requested_on:'2025-01-07'}
const refund = (day: number) => evaluateCommerce({...order, requested_on:'2025-01-0'+(day+1)})['full-refund']
assert.equal(evaluateCommerce(order).discount, '1000.01')
assert.equal(refund(6), true)
assert.equal(refund(8), false)
"""


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args], text=True).strip()


def checkpoint(root, label, parent=None):
    git(root, 'add', '-A', '--', '.', ':!.sdd/changes')
    tree = git(root, 'write-tree')
    oid = git(root, 'commit-tree', tree, '-m', label, *(['-p', parent] if parent else []))
    git(root, 'update-ref', 'HEAD', oid)
    return oid


def table(name, count):
    return f'export const {name} = [\n' + ''.join(
        f'    "{name}-region-{i:05d}", // legacy routing entry\n' for i in range(count)) + '] as const\n'


def seed(root):
    root.mkdir()
    git(root, 'init', '-q')
    for key, value in [('user.name', 'SDD'), ('user.email', 'sdd@example.invalid'), ('core.autocrlf', 'false')]:
        git(root, 'config', key, value)
    put(root, '.gitignore', '.sdd/runtime/\n')
    spec = commerce(6)
    put(root, SPEC, spec)
    put(root, 'commerce.md', spec_artifacts.render(spec)['markdown'])
    put(root, CODE, table('regions', 615) + SOURCE + table('markets', 615))
    for path in MODULES:
        put(root, path, table(Path(path).stem, 1140))
    put(root, ADAPTER[1], WIRE)
    put(root, TEST, NATIVE)
    cases = []
    for day, tags, discount in [(6, [], '1000.01'), (8, ['giftcard', 'book'], '0.00')]:
        row = dict(item_prices=['10000.05'], item_tags=tags, coupon_rate='0.10',
                   coupon_expires_on=None, paid_on='2025-01-01', requested_on=f'2025-01-0{day+1}')
        expected = {'subtotal': '10000.05', 'excluded': bool(tags), 'discount': discount,
                    'elapsed-days': day, 'full-refund': day == 6}
        cases.append(dict(inputs=row, expected=expected))
    put(root, 'tests/cases.json', cases)
    doc = dict(id='commerce', path=SPEC, kind='behavior', depends_on=[], code=['src/*'], tests=['tests/*'],
               structured=dict(markdown='commerce.md', cases='tests/cases.json', adapter=ADAPTER[1], adapter_argv=ADAPTER))
    put(root, '.sdd/config.json', dict(version=1, documents=[doc], checks=[dict(name='test', argv=CHECK)],
        workflow=dict(tdd_mode='red_green', diff_test=DIFF, limits=dict(source_chars=LIMIT))))
    return checkpoint(root, 'Seed v2 commerce')


class SuiteWorkflow(workflow.Workflow):
    def __init__(self, root):
        super().__init__(root)
        self.phases = []
        self.baselines = {p: dict(content=(root / p).read_text(), sha256=sdd.digest(root / p)) for p in MODULES}

    def save(self, job):
        super().save(job)
        if not self.phases or self.phases[-1] != job['phase']:
            self.phases.append(job['phase'])

    def packet(self, job):
        # Worker packets lack baselines. Supply only the seed modules here.
        # Review is deliberately outside this override.
        original = codex_review.source_inputs

        def worker_sources(root, request, limit):
            return original(root, dict(request, prior_implementation=self.baselines), limit)

        with patch.object(codex_review, 'source_inputs', worker_sources):
            return super().packet(job)


def proposal(path, sha, old, new):
    edit = dict(path=path, before_sha256=sha, hunks=[dict(old_text=old, new_text=new)])
    return dict(status='implementation', summary='Extend refund boundary', inspected_paths=[SPEC], edits=[edit])


def deterministic(role, ctx):
    if role == 'plan':
        check = dict(classification='change_required', inspected_paths=[SPEC],
                     references=[dict(path=SPEC, pointer='/rules/4')], explanation='Day seven is currently excluded')
        criterion = dict(id='refund', description='Refund through day seven, exclude day eight',
                         checks=['test', 'sdd-ir:commerce'], documents=['commerce'], manual=None)
        return dict(result=dict(status='plan', summary='Extend refund period', risk='low', spec_check=check,
                    candidates={SPEC: json.dumps(commerce(7), indent=2)}, implementation_paths=[TEST, CODE],
                    verification_candidates=[], criteria=[criterion]))
    if role == 'candidate_content_review':
        return dict(result=dict(verdict='pass', findings=[], classifications=[
            dict(path=SPEC, rule_id=r['id'], category='business-rule', reason='Commerce policy')
            for r in json.loads(ctx['candidates'][SPEC])['rules']]))
    if role == 'implement':
        path, = ctx['allowed_files']
        old, new = ('elapsed_days <= 6', 'elapsed_days <= 7')
        if path == TEST:
            old = 'assert.equal(refund(8), false)'
            new = 'assert.equal(refund(7), true)\n' + old
        return dict(result=proposal(path, ctx['allowed_files'][path], old, new))
    if role == 'review':
        req = ctx['request']
        return dict(version=1, **{k: req[k] for k in ('request_id', 'snapshot', 'binding')},
                    reviewer='deterministic', verdict='pass', findings=[], inspected_paths=list(req['inputs']),
                    criteria=[dict(id=c['id'], result='pass', evidence='Day 7 included, day 8 excluded by Node test')
                              for c in req['criteria']])
    raise ValueError(role)


def cli(root, script, *args):
    cmd = [sys.executable, '-B', str(SCRIPTS / script), '--root', str(root), *args]
    proc = subprocess.run(cmd, cwd=root, capture_output=True, encoding='utf-8', timeout=300)
    require(proc.returncode in (0, 1) and proc.stdout, proc.stderr)
    data = json.loads(proc.stdout)
    require(data.get('passed', data.get('red_confirmed')) is (proc.returncode == 0), data)
    return data


def ci(root, base):
    return cli(root, 'sdd_ci.py', 'check', '--change', CHANGE, '--base-ref', base)


def happy(root, args, report):
    base = report['initial_commit'] = seed(root)
    original = (root / CODE).read_bytes()
    sizes = {p: (root / p).stat().st_size for p in [CODE, *MODULES]}
    report.update(sizes=sizes, worker_baselines=MODULES, source_chars=LIMIT)
    engine = SuiteWorkflow(root)
    report['phases'] = engine.phases
    engine.start(CHANGE, REQUEST, 'benchmark:request')
    for i in range(12):
        status = engine.advance(CHANGE)
        phase = status['phase']
        if phase == 'completed':
            break
        if phase == 'awaiting_approval':
            task = status['interaction']
            ids = [k for changes in task['pending_changes'].values() for k in changes]
            engine.approve(CHANGE, task['token'], 'benchmark:approval', ids)
            continue
        job = engine.load(CHANGE)
        require(phase == 'awaiting_agent', (job.get('error'), status))
        task = status['interaction']
        role = task['role']
        ctx = read(root / task['context'])
        call = dict(role=role, actor=task['agent'], phase=job['agent_task']['resume_phase'])
        report['calls'].append(call)
        if role == 'implement':
            require(read(root / SPEC) == commerce(7), 'Unexpected approved specification')
            if ctx['phase'] == 'implementing':
                tdd = job['tdd']
                report['red'] = tdd['reports']['test']
                report['seal'] = tdd['seals'][TEST]
                require(report['red']['red_confirmed'] and report['seal'] == sdd.digest(root / TEST), tdd)
                shutil.copytree(root, root.parent / 'red')
        if role == 'review':
            rows = {r['path']: r for r in ctx['source_inputs']}
            report['review'] = {p: {k: rows[p].get(k, False) for k in ('diff_first', 'unchanged_from_baseline')}
                                for p in sizes}
            require(sum(sizes.values()) > LIMIT and rows[CODE].get('diff_first') and
                    all(rows[p].get('unchanged_from_baseline') for p in MODULES), report['review'])
        if args.mode == 'live-codex':
            value = live(root, args, task, call, i)
        else:
            value = deterministic(role, ctx)
        if call['phase'] == 'implementing':
            edits = value['result']['edits']
            call['formats'] = ['hunks' if 'hunks' in e else 'content' for e in edits]
            report['used_hunks'] = len(edits) == 1 and edits[0]['path'] == CODE and bool(edits[0].get('hunks'))
            report['implementation_bytes'] = call.get('output_bytes', len(json.dumps(value).encode()))
        if role == 'review':
            report['verdict'] = value['verdict']
        engine.submit_agent_result(CHANGE, task['token'], value, task['agent'], f'benchmark:response-{i}')
    else:
        raise ValueError('Too many workflow turns')
    required = ['planning', 'awaiting_approval', 'establishing', 'test_authoring', 'verify_red',
                'implementing', 'verifying', 'reviewing', 'completing', 'completed']
    phases = iter(engine.phases)
    require(all(p in phases for p in required), engine.phases)
    job = engine.load(CHANGE)
    state = read(sdd.state_path(root, CHANGE))
    report['checks'] = [r['name'] for r in state['verification']['results'] if r['exit_code'] == 0]
    report['diff'] = job['diff_results']['commerce']
    report['completion_current'] = status['completion_current']
    require(report['used_hunks'] and report['implementation_bytes'] < len(original) // 4 and
            (root / CODE).read_bytes() == original.replace(b'elapsed_days <= 6', b'elapsed_days <= 7'), 'Expected minimal hunk')
    require({'test', 'sdd-ir:commerce'} <= set(report['checks']) and report['diff']['passed'] and
            report['completion_current'] and report['verdict'] == 'pass', 'Verification incomplete')
    checkpoint(root, 'Complete refund change', base)
    report['ci'] = ci(root, base)
    require(report['ci']['passed'] and '.sdd/freshness.json' in report['ci']['checks']['changed_files'], report['ci'])



def rejected(action, reason):
    try:
        action()
    except ValueError as exc:
        require(reason in str(exc), exc)
        return str(exc)
    raise ValueError('Expected rejection: ' + reason)


def static_guards(root):
    results = {}
    integer = dict(type='integer')
    for kind in [dict(type='decimal', scale=2), dict(integer, nullable=True)]:
        spec = dict(read(root / SPEC), version=1, inputs={'x': kind}, rules=[rule('constant', integer, 1)])
        spec_ir.validate(dict(spec, version=2))
        reason = 'unsupported type' if kind['type'] == 'decimal' else 'nullable'
        results[reason] = rejected(lambda: spec_ir.validate(spec), reason)
    for name in ('add', 'lt'):
        expr = op(name, dict(input='x'), 1)
        spec = dict(read(root / SPEC), inputs={'x': dict(integer, nullable=True)},
                    rules=[rule('result', integer if name == 'add' else dict(type='boolean'), expr)])
        results[name] = rejected(lambda: spec_ir.validate(spec), name + ': nullable operand')
    return results


def mutant(root, label, old, new, field):
    path = shutil.copytree(root, root.parent / label)
    source = (path / CODE).read_text()
    require(source.count(old) == 1, old)
    put(path, CODE, source.replace(old, new))
    result = cli(path, 'spec_tdd.py', 'diff-test', '--spec', SPEC, '--adapter-cmd', json.dumps(ADAPTER),
                 '--count', '100', '--seed', '42', '--include-invalid')
    witnesses = [m for m in result['mismatches'] if 'results' in m['reference'] and
                 'results' in m['actual'] and m['reference']['results'][field] != m['actual']['results'][field]]
    require(not result['passed'] and witnesses, result)
    return dict(tested=result['tested'], passed=True, diff_passed=result['passed'], witness=witnesses[0])


def adversarial(root):
    mutations = [('F2a', ' + 50n', ' + 0n', 'discount'), ('F2b', '.some(', '.every(', 'excluded'),
                 ('F2c', 'elapsed_days <= 7', 'elapsed_days < 7', 'full-refund')]
    with ThreadPoolExecutor(3) as pool:
        jobs = {m[0]: pool.submit(mutant, root, *m) for m in mutations}
        return {key: job.result() for key, job in jobs.items()}


def hunks(root):
    state, assessment, allowed = pipeline.implementation_context(root, CHANGE, [CODE])
    baseline = dict(snapshot=assessment['snapshot'], binding=state['approval']['binding'])
    before = (root / CODE).read_bytes()
    results = {}
    for key, old, reason in [('duplicate', '] as const', 'Ambiguous hunk'),
                             ('missing', 'unknown fragment', 'Hunk text not found'),
                             ('stale', 'elapsed_days <= 6', 'does not match original file version')]:
        sha = '0' * 64 if key == 'stale' else allowed[CODE]
        value = proposal(CODE, sha, old, 'elapsed_days <= 7')
        results[key] = rejected(lambda: pipeline.apply_implementation(root, CHANGE, baseline, [CODE], value), reason)
        require((root / CODE).read_bytes() == before, key)
    return results


def oversized(root):
    old = table('regions', 6000)
    put(root, CODE, old.replace('legacy', 'modern', 2200))
    request = dict(inputs={CODE: sdd.digest(root / CODE)}, prior_implementation={
        CODE: dict(content=old, sha256=hashlib.sha256(old.encode()).hexdigest())})
    row, = codex_review.source_inputs(root, request, limit=len(old))
    size = len(row['unified_diff'])
    require(size > LIMIT, size)
    return dict(diff_chars=size, error=rejected(
        lambda: codex_review.source_inputs(root, request, limit=LIMIT), 'inline source budget'))


def red_guards(root):
    results = {}
    for label, content in [('green', NATIVE), ('syntax', 'const broken = ;')]:
        path = shutil.copytree(root, root.parent / label)
        put(path, TEST, content)
        data = cli(path, 'spec_tdd.py', 'check-red', '--spec', SPEC, '--check-cmd', json.dumps(CHECK))
        require(not data['red_confirmed'] and (data['exit_code'] == 0) == (label == 'green'), data)
        if label == 'syntax':
            require('SyntaxError' in data['output'], data)
        results[label] = data
    engine = SuiteWorkflow(root)
    job = engine.load(CHANGE)
    before = (root / TEST).read_bytes()
    require(job['agent_task']['resume_phase'] == 'implementing' and job['tdd']['seals'][TEST] == sdd.digest(root / TEST),
            'Expected sealed Red test')
    value = proposal(TEST, sdd.digest(root / TEST), 'assert.equal(refund(6), true)', 'assert.ok(true)')
    results['sealed'] = rejected(lambda: engine.submit_agent_result(
        CHANGE, job['interaction']['token'], dict(result=value), 'main', 'probe:sealed'), 'task schema')
    require((root / TEST).read_bytes() == before, 'Sealed test changed')
    return results


def ci_guards(root, base):
    results = {}
    for name in ['.sdd/freshness.json', MODULES[0]]:
        path = shutil.copytree(root, root.parent / Path(name).stem)
        if name.endswith('json'):
            put(path, name, dict(version=1, roots=[]))
        else:
            with (path / name).open('ab') as stream:
                stream.write(b'// out of scope\n')
        checkpoint(path, 'Unauthorized change', git(path, 'rev-parse', 'HEAD'))
        data = ci(path, base)
        require(not data['passed'] and any(v.get('path') == name for v in data['violations']), data)
        results[name] = data['violations']
    return results


def shim(root, unsafe=False):
    if os.name != 'nt':
        return dict(skipped='Windows only')
    put(root, 'sdd-bench-shim.cmd', '@echo off\necho %~1\n')
    env = dict(os.environ, PATH=str(root) + os.pathsep + os.environ['PATH'])

    def run(arg):
        return process_runner.run(['sdd-bench-shim', arg], cwd=root, env=env, timeout=10,
                                  capture_output=True, text=True)
    if unsafe:
        return {c: rejected(lambda: run('a' + c + 'b'), 'Unsafe Windows batch argument') for c in '&|>'}
    result = run('ok arg')
    require(result.returncode == 0 and result.stdout.strip() == 'ok arg', result)
    return dict(stdout=result.stdout.strip())



def probes(root, report):
    actions = [
        ('ir_v2_static_guards', static_guards),
        ('ir_v2_adversarial_diff_test', adversarial),
        ('hunks_safety_guards', hunks),
        ('diff_first_oversized_budget', oversized),
        ('red_green_and_sealed_test_guards', red_guards),
        ('ci_freshness_and_scope_guards', lambda p: ci_guards(p, report['initial_commit'])),
        ('windows_batch_metachar_guard', lambda p: shim(p, unsafe=True))]
    for index, (name, action) in enumerate(actions, 1):
        key = f'F{index}'
        row = report['faults'][key] = dict(name=name, passed=False)
        try:
            source = root.parent / 'red' if index in (3, 5) else root
            path = shutil.copytree(source, root.parent / key)
            row.update(details=action(path), passed=True)
        except Exception as exc:
            row['error'] = repr(exc)



def live(root, args, task, call, index):
    binary = args.codex_bin or shutil.which('codex') or (
        r'C:\Users\Administrator\AppData\Local\Programs\OpenAI\Codex\bin\codex.exe')
    schema = root / task['schema']
    contract = schema.read_text(encoding='utf-8')
    prompt = (root / task['prompt']).read_text(encoding='utf-8')
    prompt += '\nContext:\n' + (root / task['context']).read_text(encoding='utf-8')
    if call['phase'] == 'implementing':
        prompt += '\nUse only edits[].hunks for src/commerce.ts. Replace elapsed_days <= 6 with elapsed_days <= 7.'
    cmd = [binary, 'exec', '-s', 'read-only', '-c', 'approval_policy="never"', '-C', str(root)]
    if args.model:
        cmd += ['-m', args.model]
    for fallback in (False, True):
        out = root.parent / f'codex-{index}-{int(fallback)}.json'
        opts = [] if fallback else ['--output-schema', str(schema)]
        if fallback:
            prompt += '\nReturn only JSON, without fences, matching this schema:\n' + contract
        call['fallback'] = fallback
        proc = subprocess.run([*cmd, *opts, '-o', str(out), '-'], cwd=root, input=prompt,
                              capture_output=True, encoding='utf-8', errors='replace', timeout=900)
        if proc.returncode:
            error = (proc.stderr or proc.stdout)[-2500:]
            if not fallback and 'schema' in error.lower():
                call['schema_error'] = error
                continue
            raise RuntimeError(error)
        call['output_bytes'] = out.stat().st_size
        return read(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=['deterministic', 'live-codex'], required=True)
    parser.add_argument('--output-dir', required=True, type=Path)
    parser.add_argument('--codex-bin')
    parser.add_argument('--model')
    args = parser.parse_args()
    out = args.output_dir.resolve()
    if LOCAL.resolve() not in out.parents or (out.exists() and (not out.is_dir() or any(out.iterdir()))):
        print(json.dumps(dict(passed=False, error='Choose an empty directory under .local/sdd')))
        return 1
    out.mkdir(parents=True, exist_ok=True)
    os.environ.update(TMP=str(out), TEMP=str(out), TMPDIR=str(out), PYTHONDONTWRITEBYTECODE='1')
    root = out / 'workspace'
    report = dict(mode=args.mode, passed=False, calls=[], faults={}, areas={}, diff_options=DIFF)
    try:
        happy(root, args, report)
        report['shim'] = shim(out)
        report['areas'] = dict(
            approval='awaiting_approval' in report['phases'] and 'establishing' in report['phases'],
            red_green=report['red']['red_confirmed'] and report['seal'] == sdd.digest(root / TEST),
            implementation=report['used_hunks'], verification=report['diff']['passed'],
            review=report['verdict'] == 'pass', completion_ci=report['completion_current'] and report['ci']['passed'])
        probes(root, report)
        report['passed'] = all(report['areas'].values()) and all(r['passed'] for r in report['faults'].values())
    except Exception as exc:
        report['error'] = repr(exc)
    put(out, 'report.json', report)
    summary = dict(mode=args.mode, passed=report['passed'], report=str(out / 'report.json'),
                   areas=report['areas'], faults={k: r['passed'] for k, r in report['faults'].items()})
    if 'error' in report:
        summary['error'] = report['error']
    print(json.dumps(summary))
    return int(not report['passed'])


if __name__ == '__main__':
    sys.exit(main())
