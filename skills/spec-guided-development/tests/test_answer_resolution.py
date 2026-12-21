import unittest

import test_workflow as base
import workflow


class AnswerResolution(unittest.TestCase):
    setUp = base.WorkflowTests.setUp
    review = base.WorkflowTests.review

    def start_question(self, verdict='clarify', forged=False):
        self.verdict, self.forged = verdict, forged
        self.dispatched = []

        def worker(role, context, schema, options, directory):
            self.dispatched.append(context.get('task', role))
            if context.get('task') == 'answer_resolution':
                text = context['received_answers']['scope']['text']
                return {'status': 'answer_resolution', 'decisions': [{
                    'id': 'scope', 'verdict': self.verdict, 'answer_evidence': 'user:reply',
                    'quote': 'fabricated' if self.forged else text, 'reason': 'Answer assessment',
                    'decision': 'Keep the existing rule.' if self.verdict == 'resolved' else None,
                    'follow_up': 'Should the existing rule remain in effect?' if self.verdict == 'clarify' else None,
                    'references': [],
                }]}
            if len(self.dispatched) == 1:
                return {'status': 'needs_decision', 'summary': 'Choose scope', 'questions': [base.question()],
                        'spec_check': {'classification': 'needs_decision', 'inspected_paths': ['policy.md', 'ui.md'],
                                       'references': [], 'explanation': 'Missing policy'}}
            return base.WorkflowTests.worker(self, role, context, schema, options, directory)

        w = workflow.Workflow(self.root, worker=worker, review=self.review)
        w.start('answer-check', 'Implement value two', 'user:request')
        return w, w.advance('answer-check')

    def test_ambiguous_reply_follows_up_under_same_id_until_resolved(self):
        w, result = self.start_question()
        old_token = result['interaction']['token']
        received = w.answer('answer-check', old_token, 'No further clarification needed.', 'user:reply')
        self.assertEqual(received['pending_decisions'], ['scope'])
        self.assertEqual(self.dispatched, ['plan'])
        result = w.advance('answer-check')
        self.assertEqual(result['phase'], 'awaiting_decision')
        self.assertEqual(result['interaction']['questions'][0]['id'], 'scope')
        self.assertIn('remain in effect', result['interaction']['questions'][0]['question'])
        self.assertNotEqual(old_token, result['interaction']['token'])
        self.assertNotIn('implement', self.dispatched)
        self.verdict = 'resolved'
        with self.assertRaises(ValueError):
            w.answer('answer-check', old_token, 'Keep the old rule.', 'user:reply')
        w.answer('answer-check', result['interaction']['token'], 'Keep the old rule.', 'user:reply')
        result = w.advance('answer-check')
        self.assertEqual(result['phase'], 'completed', result)
        record = w.load('answer-check')['decisions']['scope']
        self.assertEqual(record['history'][0]['text'], 'No further clarification needed.')
        self.assertEqual(record['resolution']['decision'], 'Keep the existing rule.')

    def test_invented_quote_blocks_and_preserves_pending_answer(self):
        w, result = self.start_question(verdict='resolved', forged=True)
        w.answer('answer-check', result['interaction']['token'], 'Keep the old rule.', 'user:reply')
        result = w.advance('answer-check')
        self.assertEqual(result['phase'], 'blocked')
        self.assertIn('quote', result['error'])
        self.assertEqual(result['pending_decisions'], ['scope'])
        self.assertNotIn('implement', self.dispatched)
