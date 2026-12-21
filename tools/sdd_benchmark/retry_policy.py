"""One persisted correction budget per scenario stage; no authority to change specifications."""
import copy
import hashlib
import json
from pathlib import Path

DEFAULT = Path(__file__).with_name('retry-policy.json')
KINDS = {'proposal', 'test_evidence', 'test_fixture', 'implementation', 'transport', 'request'}


class RetryStopped(RuntimeError):
    pass


def validate_policy(value):
    if not isinstance(value, dict) or set(value) != {'version', 'max_retries_per_stage', 'stop_on_repeated_failure', 'retryable_kinds'}:
        raise ValueError('Invalid retry policy fields')
    if type(value['version']) is not int or value['version'] != 1:
        raise ValueError('Unsupported retry policy version')
    if type(value['max_retries_per_stage']) is not int or value['max_retries_per_stage'] < 0:
        raise ValueError('Retry count must be a nonnegative integer')
    if type(value['stop_on_repeated_failure']) is not bool:
        raise ValueError('Repeated failure condition must be boolean')
    kinds = value['retryable_kinds']
    if not isinstance(kinds, list) or any(not isinstance(k, str) or k not in KINDS for k in kinds) or len(set(kinds)) != len(kinds):
        raise ValueError('Invalid retryable kinds')
    return copy.deepcopy(value)


def load_policy(path=None):
    return validate_policy(json.loads(Path(path or DEFAULT).read_text(encoding='utf-8')))


class RetryController:
    def __init__(self, policy, report, persist, protected_inputs):
        self.policy = validate_policy(policy)
        self.report, self.persist, self.protected_inputs = report, persist, protected_inputs
        self.active = set()

    def state(self, stage):
        if type(stage) is not int or stage < 1:
            raise ValueError('A correction requires a positive scenario stage')
        return self.report.setdefault('retries', {}).setdefault(str(stage), {'attempts': [], 'stopped': None})

    def stop(self, stage, reason, evidence=None):
        state = self.state(stage)
        if not state['stopped']:
            state['stopped'] = {'reason': reason, 'evidence': evidence}
            self.persist()
        raise RetryStopped(state['stopped']['reason'] + ': ' + str(state['stopped']['evidence']))

    def perform(self, stage, kind, failure, action):
        state = self.state(stage)
        if state['stopped']:
            self.stop(stage, state['stopped']['reason'])
        if any(a['status'] == 'running' and (stage, a['id']) not in self.active for a in state['attempts']):
            self.stop(stage, 'interrupted_correction')
        if kind not in self.policy['retryable_kinds']:
            self.stop(stage, 'kind_not_allowed', kind)
        if len(state['attempts']) >= self.policy['max_retries_per_stage']:
            self.stop(stage, 'budget_exhausted', self.policy['max_retries_per_stage'])
        try:
            before = self.protected_inputs()
        except Exception as exc:
            self.stop(stage, 'protected_input_changed', str(exc))
        fingerprint = hashlib.sha256(json.dumps({'failure': failure, 'inputs': before}, sort_keys=True, ensure_ascii=True).encode()).hexdigest()
        if self.policy['stop_on_repeated_failure'] and any(a.get('failure_sha256') == fingerprint for a in state['attempts']):
            self.stop(stage, 'repeated_failure', failure)
        entry = {'id': len(state['attempts']) + 1, 'kind': kind, 'failure': failure,
                 'failure_sha256': fingerprint, 'protected_inputs': before, 'status': 'running'}
        state['attempts'].append(entry)
        self.persist()  # Reserve before invoking any AI or applying an amendment.
        token = (stage, entry['id'])
        self.active.add(token)
        try:
            result = action()
            if state['stopped']:
                self.stop(stage, state['stopped']['reason'])
            entry['status'] = 'returned'
            return result
        except BaseException as exc:
            entry.update(status='failed', error=type(exc).__name__ + ': ' + str(exc))
            raise
        finally:
            self.active.remove(token)
            self.persist()
            try:
                unchanged = self.protected_inputs() == before
            except Exception:
                unchanged = False
            if not unchanged:
                entry['status'] = 'stopped'
                self.stop(stage, 'protected_input_changed', kind)
