"""Deterministic human projection and observation comparison."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import tempfile

import spec_ir
from spec_runtime import require


def tool_hash():
    """Changes to semantics or emission invalidate generated artifacts and approvals."""
    folder = Path(__file__).parent
    files = [folder / name for name in ('spec_artifacts.py', 'spec_ir.py', 'spec_runtime.py',
                                        'spec_tool.py', 'spec_integration.py', 'project_context.py', 'spec_changes.py')]
    data = [(path.name, hashlib.sha256(path.read_bytes()).hexdigest()) for path in files]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def human(value):
    return str(value).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('|', '&#124;').replace('\n', '<br>').replace('\r', '')


def expression_text(expr):
    if expr is None or type(expr) in (bool, int, str) or spec_ir.literal(expr):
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
    return {'not': '아님', 'floor_divide': '나눗셈 후 내림'}.get(op, op) + '(' + ', '.join(args) + ')'


def markdown_source(spec, ordered):
    lines = ['# ' + human(spec['title']), '',
             '사람이 확인하는 생성 명세서입니다. 규칙 변경은 기준 JSON 명세에 반영한 뒤 다시 생성합니다.', '',
             '- 명세 버전: `' + spec_ir.language_for(spec) + '`', '- 명세 ID: `' + spec['id'] + '`',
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
    return {'markdown': markdown_source(spec, ordered)}


def safe_output(root, name):
    require(isinstance(name, str) and name and '\\' not in name and ':' not in name, 'Expected relative POSIX path')
    relative = PurePosixPath(name)
    require(not relative.is_absolute() and '..' not in relative.parts and relative.as_posix() == name and name != '.', 'Invalid relative path')
    path = (root.resolve() / name).resolve()
    require(path.is_relative_to(root.resolve()), 'Output escapes project')
    return path


def output_paths(root, markdown):
    md = safe_output(root, markdown)
    require(md.suffix == '.md', 'Use a .md output')
    return {'markdown': md}


def write_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with temporary:
            temporary.write(data)
        os.replace(temporary.name, path)
    finally:
        Path(temporary.name).unlink(missing_ok=True)


def generate(root, spec, markdown):
    path = output_paths(root, markdown)['markdown']
    write_atomic(path, render(spec)['markdown'].encode('utf-8'))
    return {'spec_sha256': spec_ir.spec_hash(spec), 'tool_sha256': tool_hash(), 'outputs': [markdown]}


def check(root, spec, markdown):
    path = output_paths(root, markdown)['markdown']
    expected = render(spec)['markdown'].encode('utf-8')
    return [] if path.is_file() and path.read_bytes() == expected else [markdown]


def same_result(left, right):
    if type(left) is not type(right):
        return False
    if isinstance(left, list):
        return len(left) == len(right) and all(same_result(a, b) for a, b in zip(left, right))
    return left == right


def compare(spec, inputs, actual):
    expected = spec_ir.evaluate(spec, inputs)
    require(isinstance(actual, dict), 'Observed results must be an object')
    differences = []
    for key in sorted(set(expected['results']) | set(actual)):
        left, right = expected['results'].get(key), actual.get(key)
        if (key not in expected['results'] or key not in actual or not same_result(left, right)):
            differences.append({'rule': key, 'expected': left, 'actual': right,
                                'missing': key not in actual, 'unexpected': key not in expected['results']})
    return {'passed': not differences, 'mechanically_complete': not differences and not expected['unverified'],
            'unverified': expected['unverified'], 'differences': differences,
            'observed_rules': sorted(actual), 'spec_sha256': spec_ir.spec_hash(spec)}
