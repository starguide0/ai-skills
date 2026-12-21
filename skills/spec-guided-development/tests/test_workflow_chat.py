import copy
import unittest
from unittest.mock import patch

import test_workflow as fixtures
import sdd
import workflow


class ChatWorkflowTests(unittest.TestCase):
    def setUp(self):
        fixtures.WorkflowTests.setUp(self)
        guard = patch.object(workflow.workers, 'CodexWorker', side_effect=AssertionError('unexpected CLI worker'))
        guard.start()
        self.addCleanup(guard.stop)

    def result(self, status, value, evidence='host:main', actor='main'):
        engine = workflow.Workflow(self.root)
        return engine.submit_agent_result('chat-change', status['interaction']['token'], value, actor, evidence)

    def start(self):
        engine = workflow.Workflow(self.root)
        engine.start('chat-change', 'Change the value to two.', 'user:request')
        return engine.advance('chat-change')

    def test_host_waits_for_real_approval_then_separate_review_result(self):
        self.plan['risk'] = 'high'
        with patch.object(workflow.workers, 'CodexWorker', side_effect=AssertionError('unexpected CLI worker')):
            plan = self.start()
            self.assertEqual(plan['phase'], 'awaiting_agent')
            self.assertEqual(plan['interaction']['agent'], 'main')
            with self.assertRaisesRegex(ValueError, 'schema'):
                self.result(plan, {'result': {'status': 'plan'}})
            self.result(plan, {'result': self.plan})
            engine = workflow.Workflow(self.root)
            approval = engine.advance('chat-change')
            self.assertEqual(approval['phase'], 'awaiting_approval', approval)
            self.assertEqual((self.root / 'src/app.py').read_text().strip(), 'value = 1')
            engine.approve('chat-change', approval['interaction']['token'], 'user:approval', [])
            implementation = engine.advance('chat-change')
            self.assertEqual(implementation['interaction']['role'], 'implement')
            context = sdd.read_json(self.root / implementation['interaction']['context'])
            result = fixtures.WorkflowTests.worker(self, 'implement', context, {}, {}, None)
            self.result(implementation, {'result': result})
            review = engine.advance('chat-change')
            self.assertEqual(review['interaction']['agent'], 'subagent')
            context = sdd.read_json(self.root / review['interaction']['context'])
            req = context['request']
            value = {'version': 1, **{k: req[k] for k in ('request_id', 'snapshot', 'binding')},
                     'reviewer': 'fixture-reviewer', 'verdict': 'pass', 'inspected_paths': list(req['inputs']),
                     'findings': [], 'criteria': [{'id': 'value', 'result': 'pass', 'evidence': 'Inspected the assignment and test output.'}]}
            with self.assertRaisesRegex(ValueError, 'assigned agent'):
                self.result(review, value)
            self.result(review, value, 'host:review-thread', 'subagent')
            done = engine.advance('chat-change')
            self.assertTrue(done['completion_current'], done)

    def test_changed_inputs_reject_an_outstanding_agent_response(self):
        plan = self.start()
        (self.root / 'src/app.py').write_text('value=3\n', encoding='utf-8')
        before = copy.deepcopy(plan['interaction'])
        with self.assertRaisesRegex(ValueError, 'Project changed'):
            self.result(plan, {'result': self.plan})
        self.assertEqual(workflow.Workflow(self.root).status('chat-change')['interaction'], before)

    def test_failed_check_requests_bounded_repair_before_review(self):
        plan = self.start()
        self.result(plan, {'result': self.plan})
        engine = workflow.Workflow(self.root)
        implementation = engine.advance('chat-change')
        self.assertEqual(implementation['interaction']['role'], 'implement')
        context = sdd.read_json(self.root / implementation['interaction']['context'])
        self.impl_value = 3
        candidate = fixtures.WorkflowTests.worker(self, 'implement', context, {}, {}, None)
        self.result(implementation, {'result': candidate})
        repair = engine.advance('chat-change')
        self.assertEqual(repair['interaction']['role'], 'repair', repair)
        self.assertEqual(repair['interaction']['agent'], 'main')
        context = sdd.read_json(self.root / repair['interaction']['context'])
        self.assertIn('actual_check_failures', context)
        correction = {'status': 'repair', 'summary': 'Use the approved value.',
                      'edits': [{'path': 'src/app.py', 'before_sha256': context['allowed_files']['src/app.py'],
                                 'content': 'value = 2\n'}]}
        self.result(repair, correction)
        review = engine.advance('chat-change')
        self.assertEqual(review['interaction']['role'], 'review', review)
        self.assertEqual(review['repairs_used'], 1)
        self.assertFalse(review['completion_current'])
