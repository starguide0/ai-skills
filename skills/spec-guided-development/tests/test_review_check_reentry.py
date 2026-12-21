import copy,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import workflow
import test_workflow as base

class ReviewCheckReentryTests(unittest.TestCase):
 def test_only_current_approved_failed_checks_can_reenter_verification(self):
  state={'verification':{'passed':False,'snapshot':'current','results':[{'exit_code':1}]}}
  status={'approval_current':True,'problems':[],'snapshot':'current'}
  self.assertTrue(workflow.current_checks_failed(state,status))
  for patch in [{'approval_current':False},{'problems':['Unexpected external edit']},{'snapshot':'newer'}]:
   self.assertFalse(workflow.current_checks_failed(state,{**status,**patch}))
  state['verification']['passed']=True;self.assertFalse(workflow.current_checks_failed(state,status))

class ActualReviewReentryTests(unittest.TestCase):
 setUp=base.WorkflowTests.setUp
 worker=base.WorkflowTests.worker
 def test_added_check_failure_returns_to_existing_repair_node(self):
  self.f.put('policy.md','The export has value two and feature_ready true.\n')
  self.plan['criteria'][0]['description']='Export value two and feature_ready true'
  self.f.put('.sdd/runtime/check-control.json','{"ready_check":false}')
  self.f.config['checks'][0]['argv']=[sys.executable,'-c',
    "import json,runpy; d=runpy.run_path('src/app.py'); assert d['value']==2; c=json.load(open('.sdd/runtime/check-control.json')); assert not c['ready_check'] or d.get('feature_ready') is True"]
  self.f.save_config();reviews=[]
  def review(args):
   reviews.append(True)
   if len(reviews)==1:
    self.f.put('.sdd/runtime/check-control.json','{"ready_check":true}')
    self.f.cli('verify','--change',args.change,'--run',expected=1)
    return {'ready':False,'status':'incomplete','dispatch_performed':False,'next_action':'fix_implementation'},1
   return base.WorkflowTests.review(self,args)
  def repair(args,context):
   return {'status':'repair','summary':'Implement the already approved readiness flag','edits':[
    {'path':'src/app.py','before_sha256':context['allowed_files']['src/app.py'],'content':'value=2\nfeature_ready=True\n'}]}
  w=workflow.Workflow(self.root,worker=self.worker,review=review,repair=repair)
  w.start('review-reentry','Implement the approved export and readiness flag','fixture:request')
  result=w.advance('review-reentry');self.assertEqual(result['phase'],'completed',result)
  self.assertEqual(result['repairs_used'],1);self.assertGreaterEqual(len(reviews),2)

if __name__=='__main__':unittest.main()
