'''Deterministic review aids for common declarations. Raw diffs remain authoritative.'''
import difflib
import json
from pathlib import Path
import re


def as_object(value):
    return value if isinstance(value, dict) else {}


def document(text):
    try:
        return as_object(json.loads(text))
    except ValueError:
        return {}


def detect_kind(path, content_text):
    if isinstance(document(content_text).get('openapi'), str):
        return 'openapi'
    return {'.sql': 'sql', '.proto': 'protobuf'}.get(Path(path).suffix.lower(), 'generic')


def operations(text):
    data = document(text)
    for path, methods in as_object(data.get('paths')).items():
        for method, value in as_object(methods).items():
            if method.lower() in ('get', 'put', 'post', 'delete', 'options', 'head', 'patch', 'trace'):
                yield method.upper() + ' ' + path, json.dumps(value, sort_keys=True)
    schemas = as_object(data.get('components')).get('schemas')
    for name, value in as_object(schemas).items():
        yield 'components.schemas.' + name, json.dumps(value, sort_keys=True)


SQL = re.compile(r'\b(CREATE\s+TABLE|ALTER\s+TABLE|CREATE\s+(?:UNIQUE\s+)?INDEX)\s+'
                 r'(?:IF\s+(?:NOT\s+)?EXISTS\s+)?([^\s(;]+)[^;]*', re.I)
PROTO = re.compile(r'\b(message|service|rpc|enum)\s+(\w+)[^;{]*(?:;|{)')


def declarations(kind, text):
    if kind == 'openapi':
        yield from operations(text)
        return
    marker = '--' if kind == 'sql' else '//'
    text = re.sub(r'/\*.*?\*/|' + marker + r'[^\n]*', ' ', text, flags=re.S)
    for match in (SQL if kind == 'sql' else PROTO).finditer(text):
        end = match.end()
        label, name = match.groups()
        if kind == 'sql':
            label = ' '.join(label.upper().split()).replace('UNIQUE ', '')
        elif text[end - 1] == '{':
            depth = 1
            while depth and end < len(text):
                depth += (text[end] == '{') - (text[end] == '}')
                end += 1
        yield label + ' ' + name, ' '.join(text[match.start():end].split())


def summarize_diff(path, before_text, after_text):
    kind = detect_kind(path, after_text)
    if kind == 'generic':
        kind = detect_kind(path, before_text)
    result = dict(kind=kind, added=[], removed=[], changed=[], details={})
    if kind == 'generic':
        a, b = before_text.splitlines(), after_text.splitlines()
        for op, i, j, k, n in difflib.SequenceMatcher(None, a, b).get_opcodes():
            if op == 'replace':
                result['changed'].append({'before': a[i:j], 'after': b[k:n]})
            elif op == 'insert':
                result['added'].extend(b[k:n])
            elif op == 'delete':
                result['removed'].extend(a[i:j])
        return result

    def index(text):
        entries = {}
        for key, body in declarations(kind, text):
            entries.setdefault(key, []).append(body)
        return entries

    before, after = index(before_text), index(after_text)
    for key in sorted(before.keys() | after.keys()):
        if before.get(key) == after.get(key):
            continue
        category = 'added' if key not in before else 'removed' if key not in after else 'changed'
        result[category].append(key)
        result['details'][key] = {'before': before.get(key), 'after': after.get(key)}
    return result
