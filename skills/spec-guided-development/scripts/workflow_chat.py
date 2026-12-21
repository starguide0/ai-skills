"""Durable handoff between the local workflow and the current chat host."""
import re
import uuid

import sdd


class AwaitAgent(Exception):
    """The graph must wait for a chat response before re-entering this phase."""


def schema_matches(schema, value):
    """Validate the closed subset emitted by the workflow's response contracts."""
    types = {'object': dict, 'array': list, 'string': str, 'integer': int, 'null': type(None)}
    allowed = schema.get('type', list(types))
    if isinstance(allowed, str):
        allowed = [allowed]
    if type(value) not in [types[name] for name in allowed]:
        return False
    if 'enum' in schema and value not in schema['enum']:
        return False
    if 'anyOf' in schema and not any(schema_matches(choice, value) for choice in schema['anyOf']):
        return False
    if isinstance(value, dict):
        properties = schema.get('properties', {})
        return (set(schema.get('required', ())) <= set(value)
                and (schema.get('additionalProperties', True) or set(value) <= set(properties))
                and all(schema_matches(properties[key], value[key]) for key in properties.keys() & value.keys()))
    if isinstance(value, list):
        return (schema.get('minItems', 0) <= len(value) <= schema.get('maxItems', len(value))
                and ('items' not in schema or all(schema_matches(schema['items'], item) for item in value)))
    if isinstance(value, str):
        return (len(value) >= schema.get('minLength', 0)
                and ('pattern' not in schema or re.search(schema['pattern'], value) is not None))
    if type(value) is int:
        return schema.get('minimum', value) <= value <= schema.get('maximum', value)
    return True


def verify_packet(engine, task):
    for name, digest in task['files'].items():
        sdd.require(sdd.digest(sdd.safe(engine.root, name)) == digest, 'Agent task input changed: ' + name)


def exchange(engine, job, role, agent, snapshot, context, schema, prompt):
    """Publish one immutable task or consume the submitted result on phase re-entry."""
    binding = sdd.object_hash({'phase': job['phase'], 'role': role, 'agent': agent, 'snapshot': snapshot,
                               'context': context, 'schema': schema, 'prompt': prompt})
    task = job.get('agent_task')
    if task is None:
        directory = engine.directory(job['id']) / 'agent' / uuid.uuid4().hex
        directory.mkdir(parents=True, exist_ok=False)
        paths = {key: (directory / name).relative_to(engine.root).as_posix() for key, name in
                 {'context': 'context.json', 'schema': 'schema.json', 'prompt': 'prompt.txt', 'result': 'result.json'}.items()}
        sdd.write_json(directory / 'context.json', context)
        sdd.write_json(directory / 'schema.json', schema)
        (directory / 'prompt.txt').write_text(prompt, encoding='utf-8')
        task = {'binding': binding, 'resume_phase': job['phase'], 'paths': paths,
                'files': {paths[name]: sdd.digest(sdd.safe(engine.root, paths[name]))
                          for name in ('context', 'schema', 'prompt')}}
        job['agent_task'] = task
        engine.wait(job, 'awaiting_agent', expected_snapshot=snapshot, role=role, agent=agent,
                    binding=binding, context=paths['context'], schema=paths['schema'], prompt=paths['prompt'])
        raise AwaitAgent()
    sdd.require(task['binding'] == binding and task.get('submitted'), 'Agent reply input changed or was not submitted')
    verify_packet(engine, task)
    result_path = sdd.safe(engine.root, task['paths']['result'])
    sdd.require(sdd.digest(result_path) == task['submitted']['sha256'], 'Submitted agent reply changed')
    result = sdd.read_json(result_path)
    job.pop('agent_task')
    return result, result_path


def submit(engine, job, value, actor, evidence):
    task = job['agent_task']
    sdd.require(actor == job['interaction']['agent'], 'Response must come from the assigned agent')
    sdd.require(not task.get('submitted'), 'Agent response was already submitted')
    verify_packet(engine, task)
    schema = sdd.read_json(sdd.safe(engine.root, task['paths']['schema']))
    if not schema_matches(schema, value):
        if job.get('required_decision') and job['interaction'].get('role') == 'plan':
            inner = value.get('result') if isinstance(value, dict) else None
            if isinstance(inner, dict) and inner.get('status') in ('plan', 'registration'):
                job.update(phase='blocked', interaction=None,
                           error='Pending policy decision requires user questions; bypass rejected')
                job.pop('agent_task', None)
                engine.save(job)
                raise ValueError(job['error'])
            if isinstance(inner, dict) and inner.get('status') == 'needs_decision':
                if 'edits' in inner or 'candidates' in inner:
                    job.update(phase='blocked', interaction=None,
                               error='Decision request cannot include edits or candidates while required_decision is locked')
                    job.pop('agent_task', None)
                    engine.save(job)
                    raise ValueError(job['error'])
                job['plan_failures'] = job.get('plan_failures', 0) + 1
                if job['plan_failures'] >= job['policy']['limits']['max_plans']:
                    job.update(phase='blocked', interaction=None,
                               error='Invalid-plan retry budget exhausted while required_decision is locked')
                    job.pop('agent_task', None)
                engine.save(job)
        raise ValueError('Agent response does not match the task schema')
    path = sdd.safe(engine.root, task['paths']['result'])
    sdd.write_json(path, value)
    receipt = {'role': job['interaction']['role'], 'actor': actor, 'evidence': evidence,
               'binding': task['binding'], 'path': task['paths']['result'], 'sha256': sdd.digest(path)}
    task['submitted'] = receipt
    job.setdefault('agent_receipts', []).append(receipt)
    job.update(phase=task['resume_phase'], interaction=None)
    engine.save(job)
