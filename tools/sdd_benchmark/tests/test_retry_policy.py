import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from retry_policy import RetryController, RetryStopped, load_policy, validate_policy


class RetryPolicyTests(unittest.TestCase):
    def fixture(self, **changes):
        policy = {**load_policy(), **changes}
        report = {}
        saves = []
        protected = {'spec': 'approved', 'oracle': 'original'}
        make = lambda: RetryController(policy, report, lambda: saves.append(copy.deepcopy(report)), lambda: dict(protected))
        return make(), report, saves, protected, make

    def test_different_routes_share_one_stage_budget(self):
        c, report, _, _, _ = self.fixture(max_retries_per_stage=2)
        self.assertEqual(c.perform(1, 'proposal', 'bad proposal', lambda: 'fixed'), 'fixed')
        c.perform(1, 'test_evidence', 'missing coverage', lambda: None)
        with self.assertRaisesRegex(RetryStopped, 'budget_exhausted'):
            c.perform(1, 'test_fixture', 'wrong setup', lambda: self.fail('must not execute'))
        self.assertEqual(len(report['retries']['1']['attempts']), 2)

    def test_request_restart_does_not_reset_budget(self):
        c, _, _, _, make = self.fixture(max_retries_per_stage=1)
        c.perform(2, 'implementation', 'bad output', lambda: None)
        with self.assertRaisesRegex(RetryStopped, 'budget_exhausted'):
            make().perform(2, 'request', 'restart with new change id', lambda: None)

    def test_repeat_stops_even_when_route_changes(self):
        c, _, _, _, _ = self.fixture()
        c.perform(1, 'proposal', {'error': 'same'}, lambda: None)
        with self.assertRaisesRegex(RetryStopped, 'repeated_failure'):
            c.perform(1, 'test_evidence', {'error': 'same'}, lambda: None)

    def test_repeat_condition_is_configurable(self):
        c, _, _, _, _ = self.fixture(stop_on_repeated_failure=False)
        for _ in range(2):
            c.perform(1, 'proposal', 'same', lambda: None)

    def test_disallowed_route_never_executes(self):
        c, _, _, _, _ = self.fixture(retryable_kinds=['test_fixture'])
        with self.assertRaisesRegex(RetryStopped, 'kind_not_allowed'):
            c.perform(1, 'implementation', 'failure', lambda: self.fail('must not execute'))

    def test_zero_disables_corrections(self):
        c, _, _, _, _ = self.fixture(max_retries_per_stage=0)
        with self.assertRaisesRegex(RetryStopped, 'budget_exhausted'):
            c.perform(1, 'test_fixture', 'failure', lambda: None)

    def test_failed_correction_consumes_budget(self):
        c, report, _, _, _ = self.fixture(max_retries_per_stage=1)
        with self.assertRaisesRegex(ValueError, 'bad correction'):
            c.perform(1, 'proposal', 'failure', lambda: (_ for _ in ()).throw(ValueError('bad correction')))
        self.assertEqual(report['retries']['1']['attempts'][0]['status'], 'failed')
        with self.assertRaisesRegex(RetryStopped, 'budget_exhausted'):
            c.perform(1, 'request', 'new attempt', lambda: None)

    def test_protected_input_change_always_stops(self):
        c, report, _, protected, _ = self.fixture()
        with self.assertRaisesRegex(RetryStopped, 'protected_input_changed'):
            c.perform(1, 'test_fixture', 'failure', lambda: protected.update(oracle='changed'))
        self.assertEqual(report['retries']['1']['stopped']['reason'], 'protected_input_changed')

    def test_interrupted_correction_cannot_be_replayed_implicitly(self):
        c, report, _, _, make = self.fixture()
        report['retries'] = {'1': {'attempts': [{'id': 1, 'status': 'running'}], 'stopped': None}}
        with self.assertRaisesRegex(RetryStopped, 'interrupted_correction'):
            make().perform(1, 'request', 'retry', lambda: None)

    def test_reservation_is_saved_before_action(self):
        c, _, saves, _, _ = self.fixture()
        c.perform(1, 'proposal', 'failure', lambda: self.assertEqual(saves[-1]['retries']['1']['attempts'][0]['status'], 'running'))

    def test_different_stages_have_independent_budgets(self):
        c, _, _, _, _ = self.fixture(max_retries_per_stage=1)
        c.perform(1, 'proposal', 'failure', lambda: None)
        c.perform(2, 'proposal', 'failure', lambda: None)

    def test_invalid_configuration_is_rejected(self):
        for changes in ({'max_retries_per_stage': True}, {'max_retries_per_stage': -1},
                        {'stop_on_repeated_failure': 1}, {'retryable_kinds': ['approve_spec']}, {'unknown': True}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_policy({**load_policy(), **changes})

    def test_nested_transport_recovery_spends_the_same_budget(self):
        c, report, _, _, _ = self.fixture()
        value=c.perform(1,'proposal','bad proposal',lambda:c.perform(1,'transport','timeout',lambda:'response'))
        self.assertEqual(value,'response')
        self.assertEqual([x['status'] for x in report['retries']['1']['attempts']],['returned','returned'])
        with self.assertRaisesRegex(RetryStopped,'budget_exhausted'):
            c.perform(1,'request','restart',lambda:None)

    def test_caught_nested_stop_cannot_be_reported_as_success(self):
        c, _, _, _, _ = self.fixture(max_retries_per_stage=1)
        def action():
            try:c.perform(1,'transport','timeout',lambda:None)
            except RetryStopped:return 'pretend success'
        with self.assertRaisesRegex(RetryStopped,'budget_exhausted'):
            c.perform(1,'proposal','bad proposal',action)


if __name__ == '__main__':
    unittest.main()
