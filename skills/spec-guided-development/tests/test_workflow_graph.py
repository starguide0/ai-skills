import json,sys,unittest,subprocess
from pathlib import Path
import test_workflow as base
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import workflow

class GraphTests(unittest.TestCase):
 setUp=base.WorkflowTests.setUp
 worker=base.WorkflowTests.worker
 engine=base.WorkflowTests.engine
 review=base.WorkflowTests.review
 def test_real_graph_contains_distinct_phases_and_no_legacy_loop(self):
  import workflow_graph
  graph=workflow_graph.build(self.engine(),None).get_graph()
  for name in ('planning','registering','establishing','implementing','verifying','reviewing','completing','await_input'):
   self.assertIn(name,graph.nodes)
  self.assertNotIn('for _ in range(30)',Path(workflow.__file__).read_text(encoding='utf-8'))
 def test_pending_approval_has_a_durable_interrupt_and_repeated_advance_does_not_call_ai(self):
  self.plan['risk']='high';w=self.engine();w.start('graph-wait','Implement value two','user:req');r=w.advance('graph-wait')
  self.assertEqual(r['phase'],'awaiting_approval',r)
  path=w.directory('graph-wait')/'graph.sqlite3';self.assertTrue(path.is_file())
  import workflow_graph
  self.assertTrue(workflow_graph.inspection(w,'graph-wait')['interrupted'])
  other=self.engine();self.assertEqual(other.advance('graph-wait')['phase'],'awaiting_approval')
  self.assertEqual(self.calls,['plan'])
  other.approve('graph-wait',r['interaction']['token'],'user:approval',[])
  self.assertEqual(other.advance('graph-wait')['phase'],'completed')
  self.assertEqual(self.calls,['plan','implement'])
 def test_graph_resume_input_is_not_user_authorization(self):
  self.plan['risk']='high';w=self.engine();w.start('no-bypass','Implement value two','user:req');r=w.advance('no-bypass')
  import workflow_graph
  # Even an explicit low-level resume signal cannot create approval.
  workflow_graph.run(w,'no-bypass',force_resume=True)
  self.assertEqual(w.status('no-bypass')['phase'],'awaiting_approval');self.assertEqual(self.calls,['plan'])
 def test_completed_phase_is_not_reexecuted_after_process_restart(self):
  w=self.engine();w.start('done','Implement value two','user:req');self.assertEqual(w.advance('done')['phase'],'completed')
  previous=list(self.calls);self.assertEqual(self.engine().advance('done')['phase'],'completed');self.assertEqual(self.calls,previous)
 def test_crash_after_phase_write_is_reconciled_without_replaying_model(self):
  w=self.engine();w.start('phase-crash','Implement value two','user:req');original=w.implement
  def implementation(job):
   original(job);raise KeyboardInterrupt('after implementation phase was saved')
  w.implement=implementation
  with self.assertRaises(KeyboardInterrupt):w.advance('phase-crash')
  self.assertEqual(self.calls,['plan','implement'])
  self.assertEqual(self.engine().advance('phase-crash')['phase'],'completed')
  self.assertEqual(self.calls,['plan','implement'])
 def test_crash_after_model_result_before_staging_reuses_exact_saved_response(self):
  w=self.engine();w.start('response-crash','Implement value two','user:req')
  w.stage=lambda *args:(_ for _ in ()).throw(KeyboardInterrupt('after result before staging'))
  with self.assertRaises(KeyboardInterrupt):w.advance('response-crash')
  self.assertEqual(self.calls,['plan'])
  self.assertEqual(self.engine().advance('response-crash')['phase'],'completed')
  self.assertEqual(self.calls,['plan','implement'])
 def test_actual_separate_python_process_resumes_sqlite_without_replanning(self):
  self.plan['risk']='high';w=self.engine();w.start('process-resume','Implement value two','user:req');r=w.advance('process-resume')
  w.approve('process-resume',r['interaction']['token'],'user:approval',[])
  code=r'''
import argparse,json,subprocess,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1]);import workflow,sdd
root=Path(sys.argv[2]);roles=[]
def worker(role,context,*args):
 roles.append(role);assert role=='implement','Planner must not be repeated in a fresh process'
 return {'status':'implementation','summary':'Use approved value','inspected_paths':['policy.md','ui.md'],
   'edits':[{'path':'src/app.py','before_sha256':context['allowed_files']['src/app.py'],'content':'value=2'+chr(10)}]}
def cli(*args):
 p=subprocess.run([sys.executable,str(Path(sdd.__file__)),'--root',str(root),*args],capture_output=True,text=True,encoding='utf-8')
 assert p.returncode==0,p.stdout+p.stderr
 return json.loads(p.stdout)
def review(args):
 cli('verify','--change',args.change,'--run');q=cli('request-review','--change',args.change)['review_request']
 value={'version':1,**{k:q[k] for k in ('request_id','snapshot','binding')},'reviewer':'fixed-process-fixture',
  'verdict':'pass','inspected_paths':list(q['inputs']),'findings':[],
  'criteria':[{'id':c['id'],'result':'pass','evidence':'Real fixed unit check passed'} for c in q['criteria']]}
 path=root/'.sdd/runtime/process-review.json';path.write_text(json.dumps(value),encoding='utf-8')
 cli('record-review','--change',args.change,'--result-file','.sdd/runtime/process-review.json')
 return {'ready':True,'status':'reviewed','dispatch_performed':True},0
engine=workflow.Workflow(root,worker=worker,review=review)
result=engine.advance('process-resume');print(json.dumps({'result':result,'roles':roles}))
'''
  proc=subprocess.run([sys.executable,'-c',code,str(Path(workflow.__file__).parent),str(self.root)],capture_output=True,text=True,encoding='utf-8',timeout=90)
  self.assertEqual(proc.returncode,0,proc.stdout+proc.stderr);value=json.loads(proc.stdout)
  self.assertEqual(value['result']['phase'],'completed',value);self.assertEqual(value['roles'],['implement'])
  self.assertEqual(self.calls,['plan'])

if __name__=='__main__':unittest.main()
