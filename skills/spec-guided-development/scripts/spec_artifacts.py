"""Deterministic human projection, Python emission and observation comparison."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import tempfile

import spec_ir
import spec_runtime
from spec_runtime import require

SYMBOLS = {'eq': '==', 'ne': '!=', 'lt': '<', 'lte': '<=', 'gt': '>', 'gte': '>=',
           'add': '+', 'subtract': '-', 'multiply': '*', 'and': 'and', 'or': 'or'}


def tool_hash():
    """Changes to semantics or emission invalidate generated artifacts and approvals."""
    folder = Path(__file__).parent
    files = [folder / name for name in ('spec_artifacts.py', 'spec_ir.py', 'spec_runtime.py',
                                        'spec_tool.py', 'spec_integration.py', 'project_context.py', 'spec_changes.py')]
    data = [(path.name, hashlib.sha256(path.read_bytes()).hexdigest()) for path in files]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def emit_expression(expr):
    if type(expr) in (bool, int, str):
        return repr(expr)
    if 'input' in expr:
        return 'inputs[' + repr(expr['input']) + ']'
    if 'rule' in expr:
        return 'results[' + repr(expr['rule']) + ']'
    if 'value' in expr:
        return repr(expr['value'])
    op = expr['op']
    args = [emit_expression(arg) for arg in expr['args']]
    if op == 'not':
        return '(not ' + args[0] + ')'
    if op == 'if':
        return '(' + args[1] + ' if ' + args[0] + ' else ' + args[2] + ')'
    if op == 'floor_divide':
        return 'divide(' + ', '.join(args) + ')'
    return '(' + (' ' + SYMBOLS[op] + ' ').join(args) + ')'


def python_source(spec, ordered):
    runtime = Path(spec_runtime.__file__).read_text(encoding='utf-8')
    lines = ['# Generated from ' + spec_ir.LANGUAGE + '; edit the canonical specification.',
             'import json', 'import sys', runtime,
             'SPEC_SHA256 = ' + repr(spec_ir.spec_hash(spec)),
             'TOOL_SHA256 = ' + repr(tool_hash()),
             'INPUTS = ' + repr(spec['inputs']), '', 'def evaluate(inputs):',
             '    check_inputs(inputs, INPUTS)', '    results = {}', '    constraints = []']
    unverified = []
    for rule in ordered:
        ident, kind = rule['id'], rule['kind']
        key = repr(ident)
        if kind == 'review':
            unverified.append(ident)
            continue
        if kind == 'constraint':
            lines += ['    results[' + key + '] = ' + emit_expression(rule['assert']),
                      '    constraints.append(results[' + key + '])']
        elif kind == 'decision':
            lines += ['    matches = []']
            for case in rule['cases']:
                when = emit_expression(case['when'])
                if rule['hit_policy'] == 'first':
                    when = 'not matches and (' + when + ')'
                lines += ['    if ' + when + ':', '        matches.append(lambda: ' + emit_expression(case['then']) + ')']
            lines += ['    results[' + key + '] = choose(matches, lambda: ' + emit_expression(rule['otherwise'])
                      + ', ' + repr(rule['hit_policy']) + ', ' + key + ')']
        else:
            lines += ['    state = ' + emit_expression(rule['state']), '    event = ' + emit_expression(rule['event']),
                      '    check_value(state, ' + repr(rule['output']) + ', ' + repr(ident + ' current state') + ')',
                      '    matches = []']
            for case in rule['cases']:
                lines += ['    if state == ' + repr(case['from']) + ' and event == ' + repr(case['event'])
                          + ' and (' + emit_expression(case['when']) + '):',
                          '        matches.append(' + repr(case['to']) + ')']
            lines += ['    results[' + key + '] = transition(matches, state, ' + repr(rule['on_unmatched']) + ', ' + key + ')']
        if kind != 'constraint':
            lines += ['    check_value(results[' + key + '], ' + repr(rule['output']) + ', ' + repr(ident + ' output') + ')']
    lines += ["    return {'results': results, 'constraints_passed': all(constraints), 'unverified': "
              + repr(sorted(unverified)) + '}', '', "if __name__ == '__main__':",
              '    try:', '        result = evaluate(json.load(sys.stdin))',
              '        print(json.dumps(result, ensure_ascii=True, allow_nan=False))',
              '    except (ValueError, TypeError, KeyError) as error:',
              "        print(json.dumps({'error': str(error)}, ensure_ascii=True))", '        sys.exit(1)', '']
    source = '\n'.join(lines)
    compile(source, '<generated policy>', 'exec')
    return source


def human(value):
    return str(value).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('|', '&#124;').replace('\n', '<br>').replace('\r', '')


def expression_text(expr):
    if type(expr) in (bool, int, str):
        return json.dumps(expr, ensure_ascii=False)
    if 'input' in expr:
        return '입력.' + expr['input']
    if 'rule' in expr:
        return '규칙.' + expr['rule']
    if 'value' in expr:
        return str(expr['value']) + ' [' + expr['unit'] + ']'
    op, args = expr['op'], [expression_text(arg) for arg in expr['args']]
    symbols = {'eq': '=', 'ne': '≠', 'lt': '<', 'lte': '≤', 'gt': '>', 'gte': '≥',
               'add': '+', 'subtract': '−', 'multiply': '×', 'and': '그리고', 'or': '또는'}
    if op in symbols:
        return '(' + (' ' + symbols[op] + ' ').join(args) + ')'
    if op == 'if':
        return '(' + args[0] + '이면 ' + args[1] + ', 아니면 ' + args[2] + ')'
    return {'not': '아님', 'floor_divide': '나눗셈 후 내림'}[op] + '(' + ', '.join(args) + ')'


def markdown_source(spec, ordered):
    lines = ['# ' + human(spec['title']), '',
             '사람이 확인하는 생성 명세서입니다. 규칙 변경은 기준 JSON 명세에 반영한 뒤 다시 생성합니다.', '',
             '- 명세 버전: `' + spec_ir.LANGUAGE + '`', '- 명세 ID: `' + spec['id'] + '`',
             '- 명세 SHA-256: `' + spec_ir.spec_hash(spec) + '`',
             '- 변환기 SHA-256: `' + tool_hash() + '`', '', '## 입력', '',
             '| 이름 | 타입·제약 |', '|---|---|']
    for name in sorted(spec['inputs']):
        lines.append('| ' + name + ' | ' + human(json.dumps(spec['inputs'][name], ensure_ascii=False, sort_keys=True)) + ' |')
    for rule in ordered:
        kind = rule['kind']
        lines += ['', '## ' + rule['id'] + ' — ' + human(rule['title']), '',
                  '- 종류: ' + kind, '- 의존 규칙: ' + (', '.join(rule['depends_on']) or '없음')]
        if rule.get('description'):
            lines += ['- 설명: ' + human(rule['description'])]
        if rule.get('source_refs'):
            lines += ['- 요구 근거: ' + human(', '.join(rule['source_refs']))]
        if kind == 'constraint':
            lines += ['- 성립 조건: ' + human(expression_text(rule['assert']))]
        elif kind == 'review':
            lines += ['- **자동 검증 미지원 — 별도 검토 필요**']
        else:
            lines += ['- 출력: ' + human(json.dumps(rule['output'], ensure_ascii=False, sort_keys=True))]
            if kind == 'decision':
                lines += ['- 일치 정책: ' + rule['hit_policy'],
                          '- otherwise: ' + human(expression_text(rule['otherwise'])), '',
                          '| 경우 | 조건 | 결과 |', '|---|---|---|']
                for case in rule['cases']:
                    lines.append('| ' + case['id'] + ' | ' + human(expression_text(case['when'])) + ' | ' + human(expression_text(case['then'])) + ' |')
            else:
                lines += ['- 현재 상태: ' + human(expression_text(rule['state'])),
                          '- 이벤트: ' + human(expression_text(rule['event'])),
                          '- on_unmatched: ' + rule['on_unmatched'], '',
                          '| 경우 | 이전 상태 | 이벤트 | 조건 | 다음 상태 |', '|---|---|---|---|---|']
                for case in rule['cases']:
                    lines.append('| ' + ' | '.join(human(case[key]) if key != 'when' else human(expression_text(case[key]))
                                                   for key in ('id', 'from', 'event', 'when', 'to')) + ' |')
    if 'knowledge' in spec:
        k = spec['knowledge']
        lines += ['', '## 업무 의미', '', '| 개념 | 상태 | 의미 | 입력 | 근거 |', '|---|---|---|---|---|']
        for item in k['concepts']:
            lines.append('| ' + ' | '.join(human(v) for v in [item['title'], item['status'], item['meaning'],
                         ', '.join(item['inputs']), ', '.join(item['source_refs'])]) + ' |')
        lines += ['', '## 결정과 이유', '', '| 결정 | 상태 | 적용 대상 | 내용 | 이유 | 근거 |', '|---|---|---|---|---|---|']
        for item in k['decisions']:
            lines.append('| ' + ' | '.join(human(v) for v in [item['id'], item['status'], ', '.join(item['applies_to']),
                         item['statement'], item.get('rationale', '미기록'), ', '.join(item['source_refs'])]) + ' |')
        lines += ['', '## 미결정 사항', '']
        lines += ['- ' + human(item['question']) + ' — ' + human(item['impact']) for item in k['open_questions']]
        if not k['open_questions']:
            lines += ['기록된 미결정 사항이 없습니다. 모든 요구가 확정됐다는 증명은 아닙니다.']
        lines += ['', '## 출처', '']
        lines += ['- ' + human(item['id'] + ': ' + item['reference'] + ' — ' + item['summary']) for item in k['sources']]
    raw = json.dumps(spec, ensure_ascii=False, sort_keys=True, indent=2)
    # Preserve every canonical field without allowing embedded backticks to close the fence.
    fence = '`' * max(3, max((len(m.group()) + 1 for m in re.finditer(r'`+', raw)), default=3))
    lines += ['', '## 기준 명세의 전체 표현', '', fence + 'json', raw, fence, '']
    return '\n'.join(lines)


def render(spec):
    spec = json.loads(spec_ir.canonical(spec))
    ordered = spec_ir.validate(spec)
    return {'markdown': markdown_source(spec, ordered), 'python': python_source(spec, ordered)}


def safe_output(root, name):
    require(isinstance(name, str) and name and '\\' not in name and ':' not in name, 'Expected relative POSIX path')
    relative = PurePosixPath(name)
    require(not relative.is_absolute() and '..' not in relative.parts and relative.as_posix() == name and name != '.', 'Invalid relative path')
    path = (root.resolve() / name).resolve()
    require(path.is_relative_to(root.resolve()), 'Output escapes project')
    return path


def output_paths(root, markdown, python):
    md, py = safe_output(root, markdown), safe_output(root, python)
    require(md != py and md.suffix == '.md' and py.suffix == '.py', 'Use distinct .md/.py outputs')
    return {'markdown': md, 'python': py}


def generate(root, spec, markdown, python):
    outputs, paths = render(spec), output_paths(root, markdown, python)
    temporary = []
    try:
        for key, path in paths.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
                handle.write(outputs[key].encode('utf-8'))
                temporary.append((Path(handle.name), path))
        # Each replace is atomic; this is not a multi-file transaction or editor lock.
        for source, target in temporary:
            os.replace(source, target)
    finally:
        for source, _ in temporary:
            source.unlink(missing_ok=True)
    return {'spec_sha256': spec_ir.spec_hash(spec), 'tool_sha256': tool_hash(), 'outputs': [markdown, python]}


def check(root, spec, markdown, python):
    outputs, paths = render(spec), output_paths(root, markdown, python)
    return [path.relative_to(root.resolve()).as_posix() for key, path in paths.items()
            if not path.is_file() or path.read_bytes() != outputs[key].encode('utf-8')]


def compare(spec, inputs, actual):
    expected = spec_ir.evaluate(spec, inputs)
    require(isinstance(actual, dict), 'Observed results must be an object')
    differences = []
    for key in sorted(set(expected['results']) | set(actual)):
        left, right = expected['results'].get(key), actual.get(key)
        if (key not in expected['results'] or key not in actual or type(left) is not type(right) or left != right):
            differences.append({'rule': key, 'expected': left, 'actual': right,
                                'missing': key not in actual, 'unexpected': key not in expected['results']})
    return {'passed': not differences, 'mechanically_complete': not differences and not expected['unverified'],
            'unverified': expected['unverified'], 'differences': differences,
            'observed_rules': sorted(actual), 'spec_sha256': spec_ir.spec_hash(spec)}
