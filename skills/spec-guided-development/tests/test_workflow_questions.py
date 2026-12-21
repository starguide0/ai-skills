import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))

from workflow_questions import (active_questions, apply_answers, apply_resolutions, pending, question_schema,
                                record_questions, validate_questions)


def question(identifier='storage', depends_on=None):
    return {'id': identifier, 'subject': 'Persistence', 'question': 'Where should data live?',
            'options': [{'id': 'local', 'label': 'Local', 'consequence': 'Single device'},
                        {'id': 'cloud', 'label': 'Cloud', 'consequence': 'Shared access'}],
            'recommended': 'local', 'depends_on': depends_on or [], 'affects': ['persistence']}


class WorkflowQuestionsTests(unittest.TestCase):
    def test_text_schema_accepts_normal_human_question_text(self):
        self.assertRegex('Normal meaningful question',question_schema()['properties']['subject']['pattern'])

    def test_schema_matches_exact_question_contract(self):
        schema = question_schema()
        self.assertFalse(schema['additionalProperties'])
        self.assertEqual(set(schema['required']), set(question()))
        self.assertEqual(schema['properties']['options']['minItems'], 2)
        self.assertEqual(schema['properties']['options']['maxItems'], 3)

    def test_validation_rejects_duplicates_and_invalid_fields(self):
        for questions in ([question(), question()], [question(str(i)) for i in range(4)]):
            with self.assertRaises(ValueError):
                validate_questions(questions, {})
        variants = []
        for key, value in [('id', 'Bad ID'), ('subject', ''), ('affects', []),
                           ('recommended', 'missing'), ('depends_on', 'storage')]:
            candidate = question()
            candidate[key] = value
            variants.append(candidate)
        candidate = question()
        candidate['options'][1]['id'] = 'local'
        variants.append(candidate)
        candidate = question()
        candidate['options'][1]['label'] = 'Local'
        variants.append(candidate)
        candidate = question()
        candidate['extra'] = True
        variants.append(candidate)
        for candidate in variants:
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                validate_questions([candidate], {})

    def test_dependencies_require_previously_settled_record(self):
        job = {}
        record_questions(job, [question()], 'v1')
        dependent = question('sync', ['storage'])
        with self.assertRaises(ValueError):
            validate_questions([question('sync', ['missing'])], job['decisions'])
        with self.assertRaises(ValueError):
            validate_questions([dependent], job['decisions'])
        apply_answers(job, [{'id': 'storage', 'option': 'defer', 'text': 'Need costs'}], 'user')
        with self.assertRaises(ValueError):
            validate_questions([dependent], job['decisions'])
        apply_answers(job, [{'id': 'storage', 'option': 'local', 'text': ''}], 'user')
        self.assertEqual(validate_questions([dependent], job['decisions']), [dependent])

    def test_selected_and_custom_answers_keep_original_question(self):
        job = {}
        original = question()
        record_questions(job, [original, question('sync')], {'revision': 1})
        original['subject'] = 'Changed outside helper'
        apply_answers(job, [{'id': 'storage', 'option': 'local', 'text': ''},
                            {'id': 'sync', 'option': None, 'text': 'Manual sync'}], 'chat:1')
        self.assertEqual(pending(job), ['sync'])
        self.assertEqual(active_questions(job), [question('sync')])
        self.assertEqual(job['decisions']['storage']['question']['subject'], 'Persistence')
        self.assertEqual(job['decisions']['sync']['answer'],
                         {'option': None, 'text': 'Manual sync', 'evidence': 'chat:1'})
        apply_resolutions(job, {'status': 'answer_resolution', 'decisions': [{
            'id': 'sync', 'verdict': 'resolved', 'answer_evidence': 'chat:1', 'quote': 'Manual sync',
            'reason': 'The user chose how synchronization is triggered.', 'decision': 'Use manual sync.',
            'follow_up': None, 'references': [],
        }]}, lambda references: self.assertEqual(references, []))
        self.assertEqual(pending(job), [])

    def test_answer_batch_is_complete_and_atomic(self):
        job = {}
        record_questions(job, [question(), question('sync')], 'v1')
        for answers in (
            [{'id': 'storage', 'option': 'local', 'text': ''}],
            [{'id': 'storage', 'option': 'local', 'text': ''},
             {'id': 'sync', 'option': 'arbitrary text', 'text': ''}],
            [{'id': 'storage', 'option': 'local', 'text': ''},
             {'id': 'sync', 'option': None, 'text': ' '}],
            [{'id': 'storage', 'option': 'local', 'text': ''},
             {'id': 'storage', 'option': 'cloud', 'text': ''}],
        ):
            before = copy.deepcopy(job)
            with self.assertRaises(ValueError):
                apply_answers(job, answers, 'user')
            self.assertEqual(job, before)

    def test_defer_stays_pending_and_history_retains_explanation(self):
        job = {}
        record_questions(job, [question()], 'v1')
        with self.assertRaises(ValueError):
            apply_answers(job, [{'id': 'storage', 'option': 'defer', 'text': ''}], 'user')
        apply_answers(job, [{'id': 'storage', 'option': 'defer', 'text': 'Need input'}], 'user')
        self.assertEqual(pending(job), ['storage'])
        self.assertEqual(active_questions(job), [question()])
        apply_answers(job, [{'id': 'storage', 'option': 'cloud', 'text': ''}], 'user:2')
        self.assertEqual(pending(job), [])
        self.assertEqual(job['decisions']['storage']['history'][0]['text'], 'Need input')

    def test_settled_ids_cannot_be_replayed_and_merge_preserves_records(self):
        job = {}
        record_questions(job, [question()], 'v1')
        apply_answers(job, [{'id': 'storage', 'option': 'local', 'text': ''}], 'user')
        before = copy.deepcopy(job)
        with self.assertRaises(ValueError):
            record_questions(job, [question()], 'v2')
        self.assertEqual(job, before)
        record_questions(job, [question('sync', ['storage'])], 'v2')
        self.assertEqual(job['decisions']['storage'], before['decisions']['storage'])

    def test_pending_replay_keeps_snapshot_and_changed_question_is_atomic(self):
        job = {}
        record_questions(job, [question()], 'v1')
        record_questions(job, [question()], 'v2')
        self.assertEqual(job['decisions']['storage']['snapshot'], 'v1')
        changed = question()
        changed['question'] = 'A different decision?'
        before = copy.deepcopy(job)
        with self.assertRaises(ValueError):
            record_questions(job, [question('sync'), changed], 'v3')
        self.assertEqual(job, before)

    def test_answers_reject_extra_fields_and_settled_replay(self):
        job = {}
        record_questions(job, [question()], 'v1')
        with self.assertRaises(ValueError):
            apply_answers(job, [{'id': 'storage', 'option': 'local', 'text': '',
                                 'extra': 'bad'}], 'user')
        apply_answers(job, [{'id': 'storage', 'option': 'local', 'text': ''}], 'user')
        before = copy.deepcopy(job)
        with self.assertRaises(ValueError):
            apply_answers(job, [{'id': 'storage', 'option': 'cloud', 'text': ''}], 'user:2')
        self.assertEqual(job, before)


if __name__ == '__main__':
    unittest.main()
