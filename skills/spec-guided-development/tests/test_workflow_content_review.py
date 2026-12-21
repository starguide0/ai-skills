import copy,json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import workflow_content_review as review

class CandidateContentReviewTests(unittest.TestCase):
 def test_native_schema_requires_empty_findings_for_pass(self):
  branches=review.schema()['properties']['result']['anyOf']
  self.assertEqual(branches[0]['properties']['verdict']['enum'],['pass'])
  self.assertEqual(branches[0]['properties']['findings']['maxItems'],0)
 def setUp(self):
  self.cfg={'documents':[{'path':'spec.json','kind':'domain-contract'}]}
  self.sources={'spec.json':json.dumps({'rules':[{'id':'retention'}]})}
  self.result={'verdict':'pass','findings':[],'classifications':[{'path':'spec.json','rule_id':'retention',
               'category':'business-rule','reason':'Controls record retention'}]}
 def test_every_rule_must_have_one_classification(self):
  review.validate(self.result,self.cfg,self.sources)
  self.result['classifications']=[]
  with self.assertRaisesRegex(ValueError,'omits'):review.validate(self.result,self.cfg,self.sources)
 def test_passing_label_cannot_override_wrong_owner(self):
  self.result['classifications'][0]['category']='api-contract'
  with self.assertRaisesRegex(ValueError,'different owner'):review.validate(self.result,self.cfg,self.sources)
 def test_unresolved_semantic_findings_block_consent(self):
  self.result['findings']=['One clause mixes business and source-layout obligations']
  with self.assertRaisesRegex(ValueError,'requires correction'):review.validate(self.result,self.cfg,self.sources)
 def test_rejected_review_preserves_actionable_findings_even_with_invalid_rows(self):
  self.result['verdict']='changes_required'
  self.result['findings']=['Move verification procedures out of service rules']
  self.result['classifications']*=2
  with self.assertRaisesRegex(ValueError,'Move verification procedures'):review.validate(self.result,self.cfg,self.sources)
