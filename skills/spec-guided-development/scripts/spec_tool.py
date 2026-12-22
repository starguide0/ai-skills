"""Explicit executable-specification CLI; no file watcher, model calls or installation."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

import process_runner
import spec_artifacts
import spec_ir
import project_context
from spec_runtime import require


def validate_argv(argv):
    require(isinstance(argv, list) and argv and all(isinstance(arg, str) and arg.strip() and '\\0' not in arg
                                                   for arg in argv), 'Expected a nonempty array of nonempty strings')
    return argv


def adapter_command(adapter, adapter_argv):
    if adapter_argv is not None:
        return validate_argv(adapter_argv)
    if adapter is None:
        return None
    return [sys.executable, '-B', str(adapter)] if Path(adapter).suffix == '.py' else [str(adapter)]


def observe(root, argv, inputs, timeout):
    proc = process_runner.run(argv, cwd=root, input=json.dumps(inputs), capture_output=True,
                              text=True, encoding='utf-8', timeout=timeout)
    try:
        payload = spec_ir.parse_data(proc.stdout)
        if isinstance(payload, dict):
            if proc.returncode == 0 and isinstance(payload.get('results'), dict) and 'error' not in payload:
                return {'results': payload['results']}
            if proc.returncode == 1 and set(payload) == {'error'} and isinstance(payload['error'], str) and payload['error']:
                return payload
    except ValueError:
        pass
    raise ValueError(f'Invalid adapter response (exit {proc.returncode}): {proc.stderr[-1000:]} {proc.stdout[-1000:]}')


def run_cases(root, spec, cases, adapter=None, adapter_argv=None, timeout=30):
    argv = adapter_command(adapter, adapter_argv)
    require(type(timeout) is int and 0 < timeout <= 86400, 'timeout must be 1..86400')
    rules = spec_ir.validate(spec)
    require(isinstance(cases, list) and bool(cases), 'At least one independent case is required')
    results, observed_rules = [], set()
    for index, case in enumerate(cases):
        spec_ir.strict_object(case, {'inputs'}, {'expected', 'expected_error'}, label='case')
        require(('expected' in case) != ('expected_error' in case), 'Choose expected results or expected_error')
        negative = 'expected_error' in case
        if negative:
            spec_ir.text(case['expected_error'], 'expected_error')
        try:
            reference = spec_ir.evaluate(spec, case['inputs'])
            if negative:
                result = {'passed': False, 'mechanically_complete': False, 'error': 'Expected rejection but specification accepted input'}
            else:
                result = spec_artifacts.compare(spec, case['inputs'], case['expected'])
                observed_rules.update(reference['results'])
        except ValueError as exc:
            matches = negative and str(exc) == case['expected_error']
            result = {'passed': matches, 'mechanically_complete': matches, 'observed_error': str(exc)}
        if argv is not None:
            try:
                payload = observe(root, argv, case['inputs'], timeout)
                if negative or 'error' in payload:
                    matched = negative and payload == {'error': case['expected_error']}
                    compared = {'passed': matched, 'mechanically_complete': matched, 'observed': payload}
                else:
                    compared = spec_artifacts.compare(spec, case['inputs'], payload['results'])
            except (ValueError, TypeError) as exc:
                compared = {'passed': False, 'mechanically_complete': False, 'error': str(exc)}
            result['reference_passed'] = result['passed']
            result['adapter'] = compared
            result['passed'] = result['passed'] and compared['passed']
            result['mechanically_complete'] = result['mechanically_complete'] and compared['mechanically_complete']
        results.append({'case': index, **result})
    unobserved = sorted({r['id'] for r in rules if r['kind'] != 'review'} - observed_rules)
    review_only = sorted(r['id'] for r in rules if r['kind'] == 'review')
    issues = project_context.blockers(spec, root)
    return {'passed': all(r['passed'] for r in results),
            'mechanically_complete': all(r['mechanically_complete'] for r in results) and not unobserved and not review_only and not issues,
            'blocking_issues': issues,
            'unobserved_rules': unobserved, 'review_required': review_only,
            'cases': results, 'limit': 'Observed inputs and declared rules only; adapter truth and requirement completeness need independent review.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    sub = parser.add_subparsers(dest='command', required=True)
    for command in ('validate', 'diff', 'context', 'check-answer', 'impact', 'preview', 'generate', 'check', 'evaluate', 'compare', 'cases'):
        p = sub.add_parser(command)
        p.add_argument('--spec', required=True)
        if command == 'impact':
            p.add_argument('--config')
            p.add_argument('--cross-doc', action='store_true')
        if command == 'diff':
            p.add_argument('--previous', required=True)
        if command in ('context', 'check-answer', 'impact'):
            p.add_argument('--target', default='all' if command == 'context' else None, required=command == 'impact')
        if command == 'check-answer':
            p.add_argument('--answer', required=True)
            p.set_defaults(target='all')
        if command in ('generate', 'check', 'preview'):
            p.add_argument('--markdown', required=True)
        if command in ('evaluate', 'compare'):
            p.add_argument('--inputs', required=True)
        if command == 'compare':
            p.add_argument('--observed', required=True)
        if command == 'cases':
            p.add_argument('--cases', required=True)
            p.add_argument('--adapter')
            p.add_argument('--adapter-cmd')
            p.add_argument('--timeout', type=int, default=30)
    args = parser.parse_args()
    root = args.root.resolve()
    def path(name):
        return spec_artifacts.safe_output(root, name)
    def read(name):
        return spec_ir.read_data(path(name))
    spec = spec_ir.read_spec(path(args.spec))
    if args.command == 'diff':
        import spec_changes
        changes = spec_changes.compare(spec_ir.read_spec(path(args.previous)), spec)
        return {'spec_changes': changes, 'limit': 'Exact structural changes; human approval and semantic completeness require review.'}, 0
    if args.command == 'context':
        return project_context.query(spec, args.target, root), 0
    if args.command == 'impact':
        result = project_context.impact(spec, [args.target])
        if args.config or args.cross_doc:
            cfg = read(args.config or '.sdd/config.json')
            result['cross_document_impact'] = project_context.cross_document_impact(cfg, args.spec)
        return result, 0
    if args.command == 'check-answer':
        result = project_context.check_answer(spec, project_context.query(spec, args.target, root), read(args.answer))
        return result, 0 if result['valid'] else 1
    if args.command == 'validate':
        rules = spec_ir.validate(spec)
        return {'valid': True, 'spec_sha256': spec_ir.spec_hash(spec),
                'executable_rules': [r['id'] for r in rules if r['kind'] != 'review'],
                'review_required': [r['id'] for r in rules if r['kind'] == 'review']}, 0
    if args.command == 'preview':
        target = path(args.markdown)
        require(target != path(args.spec) and target.suffix == '.md', 'Preview needs a distinct .md path')
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(spec_artifacts.render(spec)['markdown'].encode('utf-8'))
        return {'preview': args.markdown, 'spec_sha256': spec_ir.spec_hash(spec)}, 0
    if args.command in ('generate', 'check'):
        outputs = spec_artifacts.output_paths(root, args.markdown)
        require(path(args.spec) not in outputs.values(), 'Output cannot overwrite source specification')
        if args.command == 'generate':
            return spec_artifacts.generate(root, spec, args.markdown), 0
        mismatches = spec_artifacts.check(root, spec, args.markdown)
        return {'current': not mismatches, 'mismatches': mismatches}, int(bool(mismatches))
    if args.command == 'evaluate':
        result = spec_ir.evaluate(spec, read(args.inputs))
        return result, int(bool(result['unverified']) or not result['constraints_passed'])
    if args.command == 'compare':
        result = spec_artifacts.compare(spec, read(args.inputs), read(args.observed))
        return result, 0 if result['mechanically_complete'] else 1
    require(0 < args.timeout <= 86400, 'timeout must be 1..86400')
    result = run_cases(root, spec, read(args.cases), path(args.adapter) if args.adapter else None,
                       validate_argv(json.loads(args.adapter_cmd)) if args.adapter_cmd is not None else None, args.timeout)
    return result, 0 if result['mechanically_complete'] else 1


if __name__ == '__main__':
    try:
        result, code = main()
    except (ValueError, OSError, KeyError, TypeError, RecursionError, subprocess.TimeoutExpired) as exc:
        result, code = {'error': str(exc), 'teardown_failed': bool(getattr(exc, 'teardown_failed', False))}, 1
    print(json.dumps(result, ensure_ascii=True, indent=2, allow_nan=False))
    sys.exit(code)
