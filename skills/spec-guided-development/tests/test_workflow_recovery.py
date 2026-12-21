import copy,json,subprocess,sys,unittest
from pathlib import Path
from unittest.mock import patch
import test_workflow as base
import test_structured_sdd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import workflow,workflow_rules as rules

class RecoveryTests(unittest.TestCase):
 setUp=base.WorkflowTests.setUp
 worker=base.WorkflowTests.worker
 engine=base.WorkflowTests.engine
 review=base.WorkflowTests.review
 def test_crash_before_approval_wait_cannot_replay_request_only_consent(self):
  self.impl_fn=lambda ctx:{'status':'needs_decision','summary':'Need another policy','questions':[base.question()],'inspected_paths':['policy.md','ui.md']}
  w=self.engine();w.start('crash-gate','Implement value two','fixture:request');r=w.advance('crash-gate')
  self.assertEqual(r['phase'],'awaiting_decision',r)
  w.answer('crash-gate',r['interaction']['token'],'Change policy','fixture:answer');self.impl_fn=None
  self.plan['candidates']['policy.md']='A changed retention rule';self.plan['spec_check']['classification']='change_required'
  original=w.wait
  def crash(job,phase,*a,**kw):
   if phase=='awaiting_approval':raise KeyboardInterrupt('simulated process interruption')
   return original(job,phase,*a,**kw)
  w.wait=crash
  with self.assertRaises(KeyboardInterrupt):w.advance('crash-gate')
  w.wait=original;r=w.advance('crash-gate')
  self.assertIn(r['phase'],('awaiting_approval','blocked'),r)
  self.assertEqual((self.root/'policy.md').read_text(),'Retain records.')
 def test_unreviewed_candidate_is_rejected_in_core_and_on_retry(self):
  self.plan['candidates']['policy.md']='Approved candidate';self.plan['spec_check']['classification']='change_required'
  w=self.engine();w.start('race-consent','Update policy and implement','fixture:request');r=w.advance('race-consent')
  original=w.command;changed=[False]
  def command(job,*args,**kw):
   if args[0]=='record-approval' and not changed[0]:
    self.f.put('.sdd/changes/race-consent/candidate-policy.md','UNREVIEWED');changed[0]=True
   return original(job,*args,**kw)
  w.command=command
  with self.assertRaises(ValueError):w.approve('race-consent',r['interaction']['token'],'fixture:approval',[])
  r=w.advance('race-consent');self.assertEqual(r['phase'],'blocked',r)
  self.assertEqual((self.root/'policy.md').read_text(),'Retain records.')
  self.assertNotIn('implement',self.calls)
 def test_nested_cleanup_failure_cannot_resume(self):
  w=self.engine();w.start('cleanup','Implement value two','fixture:request');real=workflow.process_runner.run
  def run(argv,**kw):
   if 'verify' in argv:return subprocess.CompletedProcess(argv,1,json.dumps({'teardown_failed':True}),'')
   return real(argv,**kw)
  with patch.object(workflow.process_runner,'run',side_effect=run):r=w.advance('cleanup')
  self.assertEqual(r['phase'],'blocked',r);self.assertTrue(w.load('cleanup').get('teardown_failed'))
  with self.assertRaises(ValueError):w.resume('cleanup','fixture:inspection')
 def test_check_registration_is_frozen_before_any_worker(self):
  w=self.engine();w.start('registration','Implement value two','fixture:request')
  self.f.config['checks'][0]['argv']=[sys.executable,'-c','print("changed")'];self.f.save_config()
  self.assertFalse(w.status('registration')['policy_current'])
  with self.assertRaises(ValueError):w.advance('registration')
  self.assertEqual(self.calls,[])
 def test_active_process_guard_is_part_of_engine_fingerprint(self):
  policy=rules.load(self.f.config);before=rules.fingerprint(policy);read=Path.read_bytes
  def altered(path):return read(path)+(b'\n# changed guard' if path.name=='process_runner.py' else b'')
  with patch.object(Path,'read_bytes',altered):after=rules.fingerprint(policy)
  self.assertNotEqual(before,after)
 def test_completed_core_record_is_reconciled_after_controller_crash(self):
  w=self.engine();w.start('completion-crash','Implement value two','fixture:request');original=w.command
  def command(job,*args,**kw):
   result=original(job,*args,**kw)
   if args[0]=='complete':raise KeyboardInterrupt('crash after core closure')
   return result
  w.command=command
  with self.assertRaises(KeyboardInterrupt):w.advance('completion-crash')
  self.assertEqual(self.f.cli('status','--change','completion-crash')['state'],'completed')
  w.command=original;r=w.advance('completion-crash')
  self.assertEqual(r['phase'],'completed',r);self.assertTrue(r['completion_current'])
 def test_review_repair_decision_is_returned_as_a_user_interaction(self):
  self.plan_fn=lambda ctx: ({'status':'needs_decision','summary':'Choose scope','questions':[base.question()],
    'spec_check':{'classification':'needs_decision','inspected_paths':['policy.md','ui.md'],'references':[],
      'explanation':'Reviewer raised a new policy choice'}} if ctx.get('feedback') else copy.deepcopy(self.plan))
  w=self.engine(lambda args,ctx:{'status':'needs_decision','summary':'Choose scope A or B','edits':[]})
  def rejection(args):
   self.f.cli('verify','--change',args.change,'--run')
   q=self.f.cli('request-review','--change',args.change)['review_request']
   value={'version':1,**{k:q[k] for k in ('request_id','snapshot','binding')},'reviewer':'fixture','verdict':'changes_required',
    'inspected_paths':list(q['inputs']),'findings':[{'paths':['src/app.py'],'detail':'Need policy decision'}],
    'criteria':[{'id':c['id'],'result':'fail','evidence':'Need policy decision'} for c in q['criteria']]}
   self.f.put('.sdd/runtime/reject.json',json.dumps(value));self.f.cli('record-review','--change',args.change,'--result-file','.sdd/runtime/reject.json',expected=1)
   return {'status':'incomplete','dispatch_performed':True,'ready':False},1
  w.review=rejection;w.start('review-decision','Implement value two','fixture:request');r=w.advance('review-decision')
  self.assertEqual(r['phase'],'awaiting_decision',r);self.assertEqual(r['repairs_used'],1)
  self.assertEqual(w.answer('review-decision',r['interaction']['token'],'Scope A','fixture:answer')['phase'],'planning')
 def test_plan_source_version_survives_return_from_worker(self):
  w=self.engine();w.start('plan-version','Implement value two','fixture:request');original=w.invoke
  def invoke(job,role,*args):
   result=original(job,role,*args)
   if role=='plan':self.f.put('policy.md','External rule version '+str(len(self.calls)))
   return result
  w.invoke=invoke;r=w.advance('plan-version')
  self.assertEqual(r['phase'],'blocked',r);self.assertNotIn('implement',self.calls)
 def test_completion_version_change_is_rejected_before_core_closure(self):
  self.f.config['workflow']={'version':1,'rules':[{'id':'confirm','when':{'fact':'risk','equals':'low'},'checks':[],'require':['completion_confirmation']}]}
  self.f.save_config();w=self.engine();w.start('closure-race','Implement value two','fixture:request');r=w.advance('closure-race')
  w.confirm('closure-race',r['interaction']['token'],'fixture:confirmation');original=w.command
  def command(job,*args,**kw):
   if args[0]=='complete':
    self.f.put('src/app.py','value=2\n# changed after confirmation\n');self.review(w.arguments(job))
   return original(job,*args,**kw)
  w.command=command;r=w.advance('closure-race')
  self.assertEqual(r['phase'],'blocked',r)
  self.assertNotEqual(self.f.cli('status','--change','closure-race')['state'],'completed')

class StructuredTests(unittest.TestCase):
 def setUp(self):
  f=test_structured_sdd.StructuredWorkflowTests();f.setUp();self.addCleanup(f.doCleanups)
  self.f=f.f;self.root=self.f.root.resolve();self.spec=f.spec
 def test_core_expected_binding_rejects_before_generated_writes(self):
  self.f.prepare()
  self.f.cli('record-approval','--change','retention','--evidence','fixture:approval','--expected-binding','wrong',expected=1)
  self.assertFalse((self.root/'src/policy_generated.py').exists())
 def test_structured_spec_approval_acknowledges_exact_delta_before_implementation(self):
  candidate=copy.deepcopy(self.spec);candidate['inputs']['requested']['minimum']=2;calls=[]
  proposal={'status':'plan','summary':'Change minimum request','risk':'low',
   'spec_check':{'classification':'change_required','inspected_paths':['specs/booking.json'],'references':[{'path':'specs/booking.json','pointer':'/rules/0'}],'explanation':'Minimum changes'},
   'candidates':{'specs/booking.json':json.dumps(candidate)},'implementation_paths':[],
   'criteria':[{'id':'booking','description':'Booking contract','checks':['sdd-ir:booking'],'documents':['booking'],'manual':None}]}
  def worker(role,context,*args):
   if context.get('task')=='candidate_content_review':
    from test_workflow_bootstrap import accepted_content_review
    return accepted_content_review(context)
   calls.append(role);return proposal
  review=lambda args:base.WorkflowTests.review(self,args)
  w=workflow.Workflow(self.root,worker=worker,review=review);w.start('structured','Change minimum','fixture:request');r=w.advance('structured')
  self.assertEqual(r['phase'],'awaiting_approval',r)
  self.assertEqual(json.loads((self.root/'specs/booking.json').read_text()),self.spec)
  with self.assertRaises(ValueError):w.approve('structured',r['interaction']['token'],'fixture:approval',[])
  ids=[v for values in r['interaction']['pending_changes'].values() for v in values]
  w.approve('structured',r['interaction']['token'],'fixture:approval',ids)
  self.assertEqual(json.loads((self.root/'specs/booking.json').read_text()),candidate)
  self.assertTrue((self.root/'src/policy_generated.py').is_file())
  result=w.advance('structured');self.assertEqual(result['phase'],'completed',result);self.assertEqual(calls,['plan'])

if __name__=='__main__':unittest.main()
