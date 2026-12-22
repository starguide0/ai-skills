"""Typed project meaning, decision provenance and deterministic context traversal.

Records preserve declared intent; file hashes authenticate bytes, not human consent.
No LLM inference, source-code interpretation or Markdown rule extraction occurs here.
"""
import hashlib
import re
from pathlib import PurePosixPath

from spec_runtime import require


def local_path(value):
    require(isinstance(value, str) and value and '\\' not in value and ':' not in value, 'Evidence path must be relative POSIX path')
    path = PurePosixPath(value)
    require(not path.is_absolute() and '..' not in path.parts and path.as_posix() == value and value != '.', 'Invalid evidence path')
    return value


def validate_knowledge(spec):
    from spec_ir import ID, strict_object, text
    knowledge = spec.get('knowledge')
    if knowledge is None:
        require('knowledge' not in spec, 'knowledge must be an object')
        require(not any(rule.get('concept_refs') for rule in spec['rules']), 'concept_refs require knowledge records')
        require(not any(rule.get('source_refs') for rule in spec['rules']), 'source_refs require knowledge records')
        return
    strict_object(knowledge, {'sources', 'concepts', 'decisions', 'open_questions'}, label='knowledge')
    maps = {}
    for group in ('sources', 'concepts', 'decisions', 'open_questions'):
        require(isinstance(knowledge[group], list), group + ' must be an array')
        records = {}
        for record in knowledge[group]:
            require(isinstance(record, dict), 'Knowledge record must be an object')
            ident = record.get('id')
            require(isinstance(ident, str) and ID.fullmatch(ident) and ident not in records, 'Invalid/duplicate ' + group + ' id')
            records[ident] = record
        maps[group] = records
    sources = maps['sources']
    for source in sources.values():
        strict_object(source, {'id', 'kind', 'reference', 'summary'}, {'path', 'sha256', 'excerpt'}, 'source')
        require(source['kind'] in ('approval', 'requirement', 'observation', 'reference'), 'Unknown source kind')
        for key in ('reference', 'summary'):
            text(source[key], 'source ' + key)
        require(('path' in source) == ('sha256' in source), 'Local evidence needs both path and sha256')
        if 'path' in source:
            local_path(source['path'])
            require(isinstance(source['sha256'], str) and re.fullmatch('[0-9a-f]{64}', source['sha256']), 'Invalid evidence SHA-256')
        if 'excerpt' in source:
            text(source['excerpt'], 'source excerpt')

    def refs(record, required=True):
        values = record.get('source_refs', [])
        require(isinstance(values, list) and all(isinstance(v, str) and v in sources for v in values)
                and len(set(values)) == len(values), 'Unknown/duplicate source reference')
        if required:
            require(bool(values), 'Declared meaning/decision needs source references')
        return values

    def intent_basis(record):
        require(any(sources[ident]['kind'] in ('approval', 'requirement') for ident in refs(record)),
                'Observation alone cannot establish approved business meaning or decisions')

    for concept in maps['concepts'].values():
        strict_object(concept, {'id', 'title', 'status', 'meaning', 'inputs', 'source_refs'}, {'owner'}, 'concept')
        require(concept['status'] in ('confirmed', 'unresolved'), 'Unknown concept status')
        for key in ('title', 'meaning'):
            text(concept[key], 'concept ' + key)
        require(isinstance(concept['inputs'], list) and all(isinstance(v, str) and v in spec['inputs'] for v in concept['inputs'])
                and len(set(concept['inputs'])) == len(concept['inputs']), 'Unknown/duplicate concept input')
        refs(concept, required=False)
        if concept['status'] == 'confirmed':
            intent_basis(concept)
        if 'owner' in concept:
            text(concept['owner'], 'concept owner')
    targets = ({'rule:' + r['id'] for r in spec['rules']} | {'input:' + name for name in spec['inputs']}
               | {'concept:' + ident for ident in maps['concepts']})

    def target_list(values):
        require(isinstance(values, list) and bool(values) and all(isinstance(v, str) and v in targets for v in values)
                and len(set(values)) == len(values), 'Unknown/duplicate knowledge target')

    for decision in maps['decisions'].values():
        strict_object(decision, {'id', 'status', 'statement', 'applies_to', 'source_refs'},
                      {'rationale', 'supersedes'}, 'decision')
        require(decision['status'] in ('accepted', 'proposed', 'superseded'), 'Unknown decision status')
        text(decision['statement'], 'decision statement')
        target_list(decision['applies_to'])
        refs(decision, required=False)
        if decision['status'] == 'accepted':
            intent_basis(decision)
        if 'rationale' in decision:
            text(decision['rationale'], 'decision rationale')
        supersedes = decision.get('supersedes', [])
        require(isinstance(supersedes, list) and len(set(supersedes)) == len(supersedes)
                and all(isinstance(v, str) and v in maps['decisions'] and v != decision['id'] for v in supersedes),
                'Unknown/self superseded decision')
        require(all(maps['decisions'][v]['status'] == 'superseded' for v in supersedes), 'Superseded decisions must be marked historical')
    visiting, done = set(), set()
    def visit(ident):
        require(ident not in visiting, 'Decision history cycle')
        if ident in done:
            return
        visiting.add(ident)
        for previous in maps['decisions'][ident].get('supersedes', []):
            visit(previous)
        visiting.remove(ident)
        done.add(ident)
    for ident in maps['decisions']:
        visit(ident)
    for question in maps['open_questions'].values():
        strict_object(question, {'id', 'question', 'affects', 'impact'}, {'source_refs', 'options'}, 'open question')
        text(question['question'], 'question')
        text(question['impact'], 'question impact')
        target_list(question['affects'])
        refs(question, required=False)
        if 'options' in question:
            options = question['options']
            require(isinstance(options, list) and len(options) >= 2, 'Options need at least two choices')
            seen = set()
            for option in options:
                strict_object(option, {'id', 'label', 'consequence'}, label='option')
                require(isinstance(option['id'], str) and ID.fullmatch(option['id']) and option['id'] not in seen, 'Invalid/duplicate option id')
                seen.add(option['id'])
                text(option['label'], 'option label')
                text(option['consequence'], 'option consequence')
    for rule in spec['rules']:
        refs(rule, required=False)
        concepts = rule.get('concept_refs', [])
        require(isinstance(concepts, list) and len(set(concepts)) == len(concepts)
                and all(isinstance(v, str) and v in maps['concepts'] for v in concepts), 'Unknown rule concept reference')


def graph(spec, history=False, proposed=False):
    nodes, edges, pointers = {}, {}, {}
    def node(ident, record, pointer):
        nodes[ident], pointers[ident], edges[ident] = record, pointer, set()
    for name, descriptor in spec['inputs'].items():
        node('input:' + name, descriptor, '#/inputs/' + name)
    for index, rule in enumerate(spec['rules']):
        node('rule:' + rule['id'], rule, '#/rules/' + str(index))
    knowledge = spec.get('knowledge', {'sources': [], 'concepts': [], 'decisions': [], 'open_questions': []})
    for group, kind in [('sources', 'source'), ('concepts', 'concept'), ('decisions', 'decision'), ('open_questions', 'question')]:
        for index, record in enumerate(knowledge[group]):
            node(kind + ':' + record['id'], record, '#/knowledge/' + group + '/' + str(index))
    for ident, record in nodes.items():
        edges[ident].update('source:' + ref for ref in record.get('source_refs', []) if 'source:' + ref in nodes)
    def input_refs(value):
        found = set()
        if isinstance(value, dict):
            if set(value) == {'input'}:
                found.add('input:' + value['input'])
            else:
                for child in value.values():
                    found.update(input_refs(child))
        elif isinstance(value, list):
            for child in value:
                found.update(input_refs(child))
        return found
    for rule in spec['rules']:
        ident = 'rule:' + rule['id']
        edges[ident].update('rule:' + dep for dep in rule['depends_on'])
        edges[ident].update('concept:' + ref for ref in rule.get('concept_refs', []))
        # Search executable fields only: descriptive strings cannot create dependencies.
        for key in ('assert', 'cases', 'otherwise', 'state', 'event'):
            if key in rule:
                edges[ident].update(input_refs(rule[key]))
    for concept in knowledge['concepts']:
        for name in concept['inputs']:
            edges['input:' + name].add('concept:' + concept['id'])
    for decision in knowledge['decisions']:
        if decision['status'] == 'accepted' or (proposed and decision['status'] == 'proposed'):
            for target in decision['applies_to']:
                edges[target].add('decision:' + decision['id'])
        if history:
            edges['decision:' + decision['id']].update('decision:' + d for d in decision.get('supersedes', []))
    for question in knowledge['open_questions']:
        for target in question['affects']:
            edges[target].add('question:' + question['id'])
    return nodes, edges, pointers


def closure(edges, start):
    found, pending = set(), list(start)
    while pending:
        ident = pending.pop()
        if ident not in found:
            found.add(ident)
            pending.extend(edges.get(ident, set()) - found)
    return found


def evidence(source, root):
    result = {**source, 'evidence_status': 'declared'}
    if 'path' not in source:
        return result
    path = (root.resolve() / local_path(source['path'])).resolve()
    require(path.is_relative_to(root.resolve()), 'Evidence resolved outside project')
    if not path.is_file():
        result['evidence_status'] = 'missing'
        return result
    raw = path.read_bytes()
    actual = hashlib.sha256(raw).hexdigest()
    result['actual_sha256'] = actual
    result['evidence_status'] = 'current' if actual == source['sha256'] else 'changed'
    if result['evidence_status'] == 'current' and 'excerpt' in source:
        try:
            matches = source['excerpt'] in raw.decode('utf-8-sig')
        except UnicodeDecodeError:
            matches = False
        if not matches:
            result['evidence_status'] = 'excerpt_mismatch'
    return result


def cross_document_impact(cfg, path):
    from graphlib import TopologicalSorter
    docs = {doc['id']: doc for doc in cfg['documents']}
    roots = {key for key, doc in docs.items() if doc['path'] == path}
    require(len(roots) == 1 and len(docs) == len(cfg['documents']), 'Unknown or duplicate document')
    order = TopologicalSorter({key: doc['depends_on'] for key, doc in docs.items()}).static_order()
    downstream = []
    for key in order:
        require(key in docs, 'Unknown dependency: ' + key)
        doc = docs[key]
        if roots.intersection(doc['depends_on']):
            roots.add(key)
            downstream.append({field: doc[field] for field in ('id', 'path', 'code', 'tests')})
    shared = {item['path']: sorted(item['consumers']) for item in cfg.get('shared_dependencies', [])
              if roots.intersection(item['consumers'])}
    return {'downstream_documents': downstream, 'shared_dependency_consumers': shared}


def impact(spec, targets):
    from spec_ir import validate
    validate(spec)
    nodes, edges, _ = graph(spec)
    require(bool(targets) and all(t in nodes for t in targets), 'Unknown context/impact target')
    reverse = {ident: set() for ident in nodes}
    for consumer, providers in edges.items():
        for provider in providers:
            reverse[provider].add(consumer)
    affected = closure(reverse, targets)
    return {'targets': sorted(targets), 'affected_rules': sorted(t for t in affected if t.startswith('rule:')),
            'affected_nodes': sorted(affected), 'limit': 'Declared relations and expression input references only; missing relations remain unknown.'}


def blockers(spec, root):
    from spec_ir import validate
    validate(spec)
    nodes, edges, _ = graph(spec)
    issues = {}
    for rule in spec['rules']:
        target = 'rule:' + rule['id']
        for ident in closure(edges, [target]):
            record = nodes[ident]
            reason = None
            if ident.startswith('question:'):
                reason = 'unresolved decision'
            elif ident.startswith('concept:') and record['status'] == 'unresolved':
                reason = 'unresolved business meaning'
            elif ident.startswith('source:'):
                status = evidence(record, root)['evidence_status']
                if status not in ('current', 'declared'):
                    reason = 'evidence ' + status
            if reason:
                item = issues.setdefault(ident, {'target': ident, 'reason': reason, 'affected_rules': []})
                item['affected_rules'].append(target)
    for item in issues.values():
        item['affected_rules'].sort()
    return [issues[key] for key in sorted(issues)]


def evidence_inputs(spec, root):
    nodes, edges, _ = graph(spec)
    active = closure(edges, [n for n in nodes if n.startswith('rule:')])
    return {nodes[n]['path']: evidence(nodes[n], root).get('actual_sha256')
            for n in sorted(active) if n.startswith('source:') and 'path' in nodes[n]}


def build_answer_contract(packet):
    """One query-scoped citation contract for generation and deterministic checking.

    Reverse impact IDs locate consumers; only supplied original records are citable.
    """
    allowed = {
        'rule_ids': sorted(r['id'] for r in packet['rules']),
        'decision_ids': sorted(d['id'] for d in packet['decisions']['accepted']),
        'source_ids': sorted(s['id'] for s in packet['sources']),
        'citations': sorted(c['pointer'] for c in packet['citations']),
    }
    def reference_array(values):
        schema = {'type': 'array', 'items': {'type': 'string'}}
        if values:
            schema['items']['enum'] = values
        else:
            schema['maxItems'] = 0
        return schema
    properties = {
        'target': {'type': 'string', 'enum': [packet['target']]},
        'spec_sha256': {'type': 'string', 'enum': [packet['spec_sha256']]},
        'answer': {'type': 'string', 'minLength': 1},
        **{key: reference_array(allowed[key]) for key in ('rule_ids', 'decision_ids', 'source_ids')},
        'rationale': {'type': ['string', 'null']}, 'unknown': {'type': 'boolean'},
        'evidence_status': {'type': 'string'}, 'can_implement': {'type': 'boolean'},
        'citations': {**reference_array(allowed['citations']), 'minItems': 1},
    }
    return {'target': packet['target'], 'spec_sha256': packet['spec_sha256'],
            'citation_namespace': 'Original specification JSON, not this context packet',
            'allowed_references': allowed,
            'field_types': {'unknown': 'boolean: true only when no applicable accepted rationale is recorded',
                            'rule_ids': 'array of IDs from allowed_references.rule_ids only',
                            'decision_ids': 'array of IDs from allowed_references.decision_ids only',
                            'source_ids': 'array of IDs from allowed_references.source_ids only',
                            'citations': 'array of original pointers from allowed_references.citations',
                            'can_implement': 'boolean', 'answer': 'nonempty string',
                            'rationale': 'string or null', 'target': 'string',
                            'spec_sha256': 'string', 'evidence_status': 'string'},
            'rationale': 'Copy the applicable recorded rationale verbatim, or null when unrecorded; explain separately in answer.',
            'reference_policy': 'Use only allowed_references. affected_rules is navigation, not permission to cite rule records. Empty allowed IDs require an empty array. Query a rule separately if its original is needed.',
            'schema': {'type': 'object', 'additionalProperties': False,
                       'required': list(properties), 'properties': properties},
            'required': list(properties)}


def query(spec, target, root):
    from spec_ir import spec_hash, validate
    validate(spec)
    nodes, edges, pointers = graph(spec, history=True, proposed=True)
    require(target == 'all' or target in nodes, 'Unknown context target: ' + target)
    selected = set(nodes) if target == 'all' else closure(edges, [target])
    records = lambda prefix: [nodes[n] for n in sorted(selected) if n.startswith(prefix + ':')]
    decisions = {status: [d for d in records('decision') if d['status'] == status]
                 for status in ('accepted', 'proposed', 'superseded')}
    sources = [evidence(source, root) for source in records('source')]
    source_status = {s['id']: s['evidence_status'] for s in sources}
    accepted = decisions['accepted']
    unknowns = ['decision:' + d['id'] + ':rationale' for d in accepted if 'rationale' not in d]
    for ident in sorted(selected):
        if ident.startswith(('rule:', 'concept:', 'input:')) and not any(ident in d['applies_to'] for d in accepted):
            unknowns.append(ident + ':decision_basis')
    if not accepted or any('rationale' not in d for d in accepted):
        rationale_status = 'unrecorded'
    else:
        statuses = {source_status[ref] for d in accepted for ref in d['source_refs']}
        rationale_status = ('stale' if statuses - {'current', 'declared'} else
                            'recorded_unverified' if 'declared' in statuses else 'recorded')
    affected = impact(spec, [target])['affected_rules'] if target != 'all' else [n for n in nodes if n.startswith('rule:')]
    selected_rules = {n for n in selected if n.startswith('rule:')} | set(affected)
    issues = [issue for issue in blockers(spec, root) if selected_rules.intersection(issue['affected_rules'])]
    packet = {'target': target, 'spec_sha256': spec_hash(spec),
            'knowledge_status': 'recorded' if 'knowledge' in spec else 'unrecorded',
            'rules': records('rule'), 'concepts': records('concept'), 'decisions': decisions,
            'sources': sources, 'open_questions': records('question'), 'unknowns': sorted(unknowns),
            'rationale_status': rationale_status, 'blocking_issues': issues,
            'ready_for_implementation': not issues,
            'affected_rules': sorted(affected),
            'citations': [{'target': n, 'pointer': pointers[n]} for n in sorted(selected)],
            'instructions': 'Answer from cited current rules and confirmed meanings. Attribute each reason only to its applies_to targets. Separate proposed/superseded decisions, observations and declared references from approved intent. An unrecorded rationale is unknown; do not infer it from code or plausible business benefits. Copy citation pointers from citations exactly: they refer to the original specification; packet-local pointers such as #/decisions/accepted/0 are not specification citations. Use the answer_contract and check-answer for consequential rationale answers. File hashes verify content freshness, not the truth of claims or human consent.'}
    packet['answer_contract'] = build_answer_contract(packet)
    return packet


def check_answer(spec, packet, answer):
    """Check a scoped rationale answer's attribution/version, not its free-text semantics."""
    errors = []
    def check(condition, detail):
        if not condition:
            errors.append(detail)
    if not isinstance(answer, dict):
        return {'valid': False, 'errors': ['Answer must be an object']}
    from spec_ir import spec_hash
    check(packet['spec_sha256'] == spec_hash(spec), 'Context packet belongs to another specification version')
    contract = build_answer_contract(packet)
    required = contract['required']
    check(set(required) == set(answer), 'Missing or unknown answer fields')
    check(answer.get('target') == packet['target'] and answer.get('spec_sha256') == packet['spec_sha256'], 'Answer target/version is stale or different')
    check(isinstance(answer.get('answer'), str) and bool(answer['answer'].strip()), 'Explanation required')
    selected = {}
    for key, records in [('rule_ids', packet['rules']), ('decision_ids', packet['decisions']['accepted']), ('source_ids', packet['sources'])]:
        values = answer.get(key)
        ids = {r['id']: r for r in records}
        valid = isinstance(values, list) and all(isinstance(v, str) and v in contract['allowed_references'][key] for v in values)
        check(valid, 'Unknown or non-current ' + key + '; allowed=' + str(contract['allowed_references'][key]))
        selected[key] = [ids[v] for v in values] if valid else []
    citations = answer.get('citations')
    allowed = set(contract['allowed_references']['citations'])
    check(isinstance(citations, list) and bool(citations) and all(isinstance(c, str) and c in allowed for c in citations),
          'Citations must copy original specification pointers from the context packet')
    pointer_by_target = {c['target']: c['pointer'] for c in packet['citations']}
    for key, prefix in [('rule_ids', 'rule:'), ('decision_ids', 'decision:'), ('source_ids', 'source:')]:
        for record in selected[key]:
            check(isinstance(citations, list) and pointer_by_target[prefix + record['id']] in citations,
                  'Every cited record ID needs its original specification pointer')
    statuses = {s['evidence_status'] for s in selected['source_ids']}
    expected_status = ('none' if not statuses else next(iter(statuses)) if len(statuses) == 1 else 'mixed')
    check(answer.get('evidence_status') == expected_status, 'Evidence status overstates or mislabels cited sources')
    check(type(answer.get('unknown')) is bool, 'unknown must be boolean')
    check(type(answer.get('can_implement')) is bool and (not answer.get('can_implement') or packet['ready_for_implementation']),
          'Unresolved context cannot be reported implementable')
    if answer.get('unknown') is True:
        check(answer.get('rationale') is None, 'Unknown rationale must be null')
        check(not any(packet['target'] in d['applies_to'] and 'rationale' in d for d in packet['decisions']['accepted']),
              'Applicable recorded rationale exists; do not label it unrecorded')
    else:
        applicable = [d for d in selected['decision_ids'] if packet['target'] in d['applies_to'] and 'rationale' in d]
        matched = [d for d in applicable if answer.get('rationale') == d['rationale']]
        check(bool(matched), 'Rationale is not an exact recorded reason for the requested target')
        cited_sources = {source['id'] for source in selected['source_ids']}
        check(any(set(d['source_refs']) <= cited_sources for d in matched), 'Applicable decision sources must be cited')
    return {'valid': not errors, 'errors': errors,
            'limit': 'Checks identifiers, applicable recorded rationale, original pointers and source status; free-text explanation meaning and human consent still need review.'}
