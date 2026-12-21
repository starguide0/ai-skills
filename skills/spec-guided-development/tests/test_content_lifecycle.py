import json,sys,unittest
import test_sdd
sys.path.insert(0,str(test_sdd.SCRIPT.parent))

class ContentLifecycleTests(unittest.TestCase):
 def setUp(self):
  self.f=test_sdd.WorkflowTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
  self.f.put('api.json',json.dumps({'invariants':['Keep stock nonnegative']}))
  self.f.put('api-draft.json',json.dumps({'invariants':['Keep stock nonnegative']}))
  self.f.config['documents'].append({'id':'api','path':'api.json','kind':'api-contract','depends_on':[], 'code':[], 'tests':[]})
  self.f.save_config()
  self.f.plan['documents'].append({'id':'api','draft':'api-draft.json','criteria':['cancel']})
  self.f.plan['scope'].append('api.json');self.f.save_plan()
 def test_prepare_rejects_duplicate_draft_without_changing_canonical(self):
  original=(self.f.root/'api.json').read_bytes()
  self.f.put('api-draft.json',json.dumps({'invariants':['Keep stock nonnegative']*2}))
  result=self.f.cli('prepare','--change','retention','--proposal','proposal.md','--plan','plan.json',expected=1)
  self.assertIn('duplicate-definition',result['error'])
  self.assertEqual((self.f.root/'api.json').read_bytes(),original)
 def test_approval_rechecks_candidate_content_after_prepare(self):
  self.f.prepare()
  self.f.put('api-draft.json',json.dumps({'invariants':['Keep stock nonnegative']*2}))
  result=self.f.cli('record-approval','--change','retention','--evidence','fixture:consent',expected=1)
  self.assertIn('duplicate-definition',result['error'])
 def test_review_receives_cross_scope_candidates_from_approved_package(self):
  value={'invariants':['Keep stock nonnegative'],'operations':[{'id':'reserve','constraints':['Keep stock nonnegative']}]}
  self.f.put('api-draft.json',json.dumps(value));self.f.prepare();self.f.approve()
  self.f.put('api.json',json.dumps(value));self.f.put('src/app.py','value=2\n')
  self.f.cli('verify','--change','retention','--run')
  result=self.f.cli('request-review','--change','retention')['review_request']
  self.assertTrue(result['content_audit']['semantic_review_required'])
  self.assertEqual(len(result['content_audit']['review_candidates']),1)
 def test_structural_success_preserves_semantic_review_requirement(self):
  self.f.prepare()
  state=json.loads((self.f.root/'.sdd/runtime/retention.json').read_text(encoding='utf-8'))
  import sdd
  root=self.f.root.resolve()
  planned=sdd.plan_data(root,sdd.config(root),state)
  self.assertTrue(planned['content_audit']['semantic_review_required'])
  self.assertTrue(planned['content_audit']['mechanically_valid'])

if __name__=='__main__':unittest.main()
