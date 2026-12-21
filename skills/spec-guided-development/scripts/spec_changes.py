"""Exact structural contract deltas; intent and consent remain external evidence."""
import hashlib
import json

from spec_runtime import require


def encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(',', ':'), allow_nan=False)


def normalized(value, records=False, unordered=False):
    if isinstance(value, dict):
        return {key: normalized(item, key in ('rules', 'sources', 'concepts', 'decisions', 'open_questions'),
                                key in ('enum', 'depends_on', 'source_refs', 'concept_refs', 'inputs', 'applies_to', 'affects', 'supersedes'))
                for key, item in value.items()}
    if isinstance(value, list):
        if records and value and all(isinstance(item, dict) and isinstance(item.get('id'), str) for item in value):
            return {item['id']: normalized(item) for item in value}
        items = [normalized(item) for item in value]
        return sorted(items, key=encoded) if unordered else items
    return value


def compare(before, after):
    """IDs stabilize record paths. Ordered decision cases retain their order."""
    before = normalized({k: v for k, v in before.items() if k != 'title'})
    after = normalized({k: v for k, v in after.items() if k != 'title'})
    changes = []

    def walk(old, new, path):
        if isinstance(old, dict) and isinstance(new, dict):
            for key in sorted(set(old) | set(new)):
                pointer = path + '/' + key.replace('~', '~0').replace('/', '~1')
                if key not in old or key not in new:
                    record = {'path': pointer, 'kind': 'added' if key not in old else 'removed',
                              'before': old.get(key), 'after': new.get(key)}
                    changes.append(record)
                else:
                    walk(old[key], new[key], pointer)
        elif encoded(old) != encoded(new):
            changes.append({'path': path, 'kind': 'changed', 'before': old, 'after': new})

    walk(before, after, '#')
    for item in changes:
        item['change_id'] = hashlib.sha256(encoded(item).encode()).hexdigest()
    return changes


def authorize(changes, acknowledgements, required=False):
    require(isinstance(acknowledgements, list), 'accepted_spec_changes must be an array')
    expected = {c['change_id'] for c in changes}
    seen = set()
    for item in acknowledgements:
        require(isinstance(item, dict) and set(item) == {'change_id', 'reason'}, 'Each accepted spec change needs change_id and reason')
        ident = item['change_id']
        require(isinstance(ident, str) and ident in expected and ident not in seen, 'Unknown, stale or duplicate accepted spec change')
        require(isinstance(item['reason'], str) and bool(item['reason'].strip()), 'Spec change approval scope needs a nonempty reason')
        seen.add(ident)
    pending = sorted(expected - seen)
    require(not required or not pending, 'Unacknowledged specification changes; inspect spec_changes and approve exact deltas: ' + ', '.join(pending))
    return pending
