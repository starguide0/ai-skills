"""Strict, local decision questions and explicit user answers for workflow jobs."""

import copy
import re

from spec_runtime import require


_ID_PATTERN = r'^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$'
_QUESTION_KEYS = {'id', 'subject', 'question', 'options', 'recommended', 'depends_on', 'affects'}


def question_schema():
    """Return the closed JSON schema for one decision question."""
    identifier = {'type': 'string', 'pattern': _ID_PATTERN}
    text = {'type': 'string', 'minLength': 1, 'pattern': r'\S'}
    return {
        'type': 'object', 'additionalProperties': False,
        'required': sorted(_QUESTION_KEYS),
        'properties': {
            'id': dict(identifier), 'subject': dict(text), 'question': dict(text),
            'options': {
                'type': 'array', 'minItems': 2, 'maxItems': 3,
                'items': {
                    'type': 'object', 'additionalProperties': False,
                    'required': ['id', 'label', 'consequence'],
                    'properties': {'id': dict(identifier), 'label': dict(text),
                                   'consequence': dict(text)},
                },
            },
            'recommended': {'anyOf': [dict(identifier), {'type': 'null'}]},
            'depends_on': {'type': 'array', 'items': dict(identifier)},
            'affects': {'type': 'array', 'minItems': 1,
                        'items': dict(text)},
        },
    }


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _identifier(value):
    return isinstance(value, str) and re.fullmatch(_ID_PATTERN, value) is not None


def settled(record):
    answer = record.get('answer')
    if not isinstance(answer, dict) or answer.get('option') == 'defer':
        return False
    return answer.get('option') is not None or (record.get('resolution') or {}).get('verdict') == 'resolved'


def received_answers(job):
    """Free-text replies awaiting assessment. Earlier dispositions remain in history."""
    return {ident: copy.deepcopy(record['answer']) for ident, record in job.get('decisions', {}).items()
            if record.get('answer') and record['answer']['option'] is None and not record.get('resolution')}


def apply_resolutions(job, value, verify_references):
    """Accept one grounded, closed result for each currently received answer."""
    received = received_answers(job)
    require(isinstance(value, dict) and set(value) == {'status', 'decisions'}
            and value['status'] == 'answer_resolution' and isinstance(value['decisions'], list),
            'Invalid answer resolution response')
    rows = {}
    for row in value['decisions']:
        keys = {'id', 'verdict', 'answer_evidence', 'quote', 'reason', 'decision', 'follow_up', 'references'}
        require(isinstance(row, dict) and set(row) == keys, 'Invalid answer resolution fields')
        ident, verdict = row['id'], row['verdict']
        require(_identifier(ident) and ident in received and ident not in rows, 'Invalid or duplicate answer decision ID')
        answer = received[ident]
        require(row['answer_evidence'] == answer['evidence'], 'Answer resolution must cite the latest reply evidence')
        require(_text(row['quote']) and row['quote'] in answer['text'], 'Answer resolution quote must appear in the latest reply')
        require(verdict in ('resolved', 'clarify', 'deferred') and _text(row['reason']), 'Invalid answer resolution verdict or reason')
        require(_text(row['decision']) if verdict == 'resolved' else row['decision'] is None,
                'Only a resolved answer may state a decision')
        require(_text(row['follow_up']) if verdict == 'clarify' else row['follow_up'] is None,
                'Only a clarification may supply a follow-up question')
        verify_references(row['references'])
        rows[ident] = row
    require(set(rows) == set(received), 'Answer resolution must cover every received answer')
    for ident, row in rows.items():
        record = job['decisions'][ident]
        record['resolution'] = copy.deepcopy(row)
        if row['verdict'] == 'clarify':
            # Rephrase the question without silently changing its scope or options.
            record.setdefault('question_history', []).append(copy.deepcopy(record['question']))
            record['question']['question'] = row['follow_up']
    return any(row['verdict'] == 'clarify' for row in rows.values())


def validate_questions(questions, existing_records):
    """Validate a batch against already answered prerequisites without mutation."""
    require(isinstance(questions, list) and len(questions) <= 3,
            'Questions must be a list of at most three items')
    require(isinstance(existing_records, dict), 'Decision records must be a map')
    seen = set()
    for question in questions:
        require(isinstance(question, dict) and set(question) == _QUESTION_KEYS,
                'Question fields must match the contract exactly')
        identifier = question['id']
        require(_identifier(identifier), 'Invalid question id')
        require(identifier not in seen, 'Duplicate question id: ' + identifier)
        seen.add(identifier)
        for field in ('subject', 'question'):
            require(_text(question[field]), field + ' must be nonempty text')
        options = question['options']
        require(isinstance(options, list) and 2 <= len(options) <= 3,
                'Questions require two or three options')
        option_ids, labels = set(), set()
        for option in options:
            require(isinstance(option, dict) and set(option) == {'id', 'label', 'consequence'},
                    'Option fields must match the contract exactly')
            require(_identifier(option['id']) and option['id'] != 'defer',
                    'Invalid or reserved option id')
            require(_text(option['label']) and _text(option['consequence']),
                    'Option label and consequence must be nonempty text')
            require(option['id'] not in option_ids and option['label'].strip() not in labels,
                    'Option ids and labels must be distinct')
            option_ids.add(option['id'])
            labels.add(option['label'].strip())
        require(question['recommended'] is None or
                (isinstance(question['recommended'], str) and question['recommended'] in option_ids),
                'Recommended must identify an option or be null')
        affects = question['affects']
        require(isinstance(affects, list) and affects and all(_text(item) for item in affects),
                'Affects must list nonempty concept or behavior subjects')
        require(len(set(affects)) == len(affects), 'Affects subjects must be distinct')
        dependencies = question['depends_on']
        require(isinstance(dependencies, list) and all(_identifier(item) for item in dependencies),
                'Depends_on must list decision ids')
        require(len(set(dependencies)) == len(dependencies), 'Duplicate prerequisite')
        for dependency in dependencies:
            require(dependency != identifier and dependency in existing_records and
                    settled(existing_records[dependency]),
                    'Prerequisite must already be answered: ' + dependency)
        if identifier in existing_records:
            record = existing_records[identifier]
            require(not settled(record), 'Resolved decision ids cannot be reused: ' + identifier)
            require(record['question'] == question,
                    'Changed questions require a new decision id: ' + identifier)
    return copy.deepcopy(questions)


def record_questions(job, questions, snapshot):
    """Merge validated pending questions while retaining original evidence and choices."""
    records = job.get('decisions', {})
    validated = validate_questions(questions, records)
    additions = {question['id']: {'question': question, 'snapshot': copy.deepcopy(snapshot),
                                  'answer': None, 'history': []}
                 for question in validated if question['id'] not in records}
    if 'decisions' not in job:
        job['decisions'] = {}
    job['decisions'].update(additions)
    return validated


def pending(job):
    """Return all unresolved decision ids in insertion order."""
    return [identifier for identifier, record in job.get('decisions', {}).items()
            if not settled(record)]


def active_questions(job):
    """Return copies of the current wording for every pending decision."""
    return [copy.deepcopy(job['decisions'][identifier]['question']) for identifier in pending(job)]


def apply_answers(job, answers, evidence):
    """Apply a complete explicit answer batch atomically; defer stays pending."""
    require(isinstance(answers, list), 'Answers must be a list')
    require(_text(evidence), 'Answer evidence must be nonempty text')
    pending_ids = set(pending(job))
    validated = {}
    for answer in answers:
        require(isinstance(answer, dict) and set(answer) == {'id', 'option', 'text'},
                'Answer fields must match the contract exactly')
        identifier = answer['id']
        require(_identifier(identifier) and identifier in pending_ids,
                'Answers must identify pending decisions')
        require(identifier not in validated, 'Duplicate answer id: ' + identifier)
        option, text = answer['option'], answer['text']
        require(isinstance(text, str), 'Answer text must be a string')
        options = {item['id'] for item in job['decisions'][identifier]['question']['options']}
        require(option is None or (isinstance(option, str) and option in options | {'defer'}),
                'Answer option must identify an option, defer, or be null')
        require(option not in (None, 'defer') or _text(text),
                'Custom and deferred answers require explanatory text')
        validated[identifier] = {'option': option, 'text': text, 'evidence': evidence}
    require(set(validated) == pending_ids, 'Answer batch must cover all pending decisions')
    for identifier, answer in validated.items():
        record = job['decisions'][identifier]
        resolution = record.pop('resolution', None)
        if record['answer'] is not None:
            previous = copy.deepcopy(record['answer'])
            if resolution is not None:
                previous['resolution'] = resolution
            record['history'].append(previous)
        record['answer'] = answer
    return copy.deepcopy(validated)
