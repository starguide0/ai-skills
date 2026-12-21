import copy,json,sys,unittest
import test_sdd
sys.path.insert(0,str(test_sdd.SCRIPT.parent))
import workflow,sdd

def question(ident='scope',depends_on=None):
 return {'id':ident,'subject':'Requested behavior','question':'Which requested scope should apply?',
  'options':[{'id':'existing','label':'Existing rule','consequence':'Preserve the current policy'},
             {'id':'changed','label':'Changed rule','consequence':'Prepare an explicit policy change'}],
  'recommended':'existing','depends_on':depends_on or [],'affects':['behavior:scope']}

class WorkflowTests(unittest.TestCase):
 def setUp(self):
  self.f=test_sdd.WorkflowTests();self.f.setUp();self.addCleanup(self.f.doCleanups);self.root=self.f.root.resolve()
  self.f.config['checks'][0]['argv']=[sys.executable,'-c',"import runpy; assert runpy.run_path('src/app.py')['value']==2"]
  self.f.save_config();self.calls=[]
  self.plan={'status':'plan','summary':'Implement requested value using current rules','risk':'low',
   'spec_check':{'classification':'within_spec','inspected_paths':['policy.md','ui.md'],'references':[{'path':'policy.md','pointer':''}],'explanation':'Existing policy applies'},
   'candidates':{'policy.md':None,'ui.md':None},'implementation_paths':['src/app.py'],'verification_candidates':[],
   'criteria':[{'id':'value','description':'Requested value is two','checks':['test'],'documents':['policy','ui'],'manual':None}]}
  self.impl_value=2;self.plan_fn=None;self.impl_fn=None
 def worker(self,role,context,schema,options,directory):
  if context.get('task')=='candidate_content_review':
   from test_workflow_bootstrap import accepted_content_review
   return accepted_content_review(context)
  self.calls.append(role)
  if context.get('task')=='answer_resolution':
   return {'status':'answer_resolution','decisions':[
    {'id':ident,'verdict':'resolved','answer_evidence':answer['evidence'],'quote':answer['text'],
     'reason':'The fixture reply supplies the requested decision','decision':answer['text'],'follow_up':None,'references':[]}
    for ident,answer in context['received_answers'].items()]}
  if role=='plan':return self.plan_fn(context) if self.plan_fn else copy.deepcopy(self.plan)
  if self.impl_fn:return self.impl_fn(context)
  return {'status':'implementation','summary':'Implemented','inspected_paths':['policy.md','ui.md'],
   'edits':[{'path':'src/app.py','before_sha256':context['allowed_files']['src/app.py'],'content':'value='+str(self.impl_value)+'\n'}]}
 def review(self,args):
  self.f.cli('verify','--change',args.change,'--run')
  request=self.f.cli('request-review','--change',args.change)['review_request']
  result={'version':1,**{k:request[k] for k in ('request_id','snapshot','binding')},'reviewer':'fixture', 'verdict':'pass',
   'inspected_paths':list(request['inputs']),'findings':[],
   'criteria':[{'id':c['id'],'result':'pass','evidence':'Independent fixed check passed'} for c in request['criteria']]}
  self.f.put('.sdd/runtime/review.json',json.dumps(result));self.f.cli('record-review','--change',args.change,'--result-file','.sdd/runtime/review.json')
  return {'ready':True,'status':'reviewed','dispatch_performed':True},0
 def engine(self,repair=None):return workflow.Workflow(self.root,worker=self.worker,review=self.review,repair=repair)
 def test_whole_request_reuses_real_core_checks_and_completion(self):
  w=self.engine();w.start('request-one','Set the value to two','fixture:request')
  result=w.advance('request-one')
  self.assertEqual(result['phase'],'completed',result)
  self.assertEqual(self.calls,['plan','implement'])
  self.assertTrue(self.f.cli('status','--change','request-one')['completion_current'])
 def test_missing_front_spec_assessment_never_calls_implementation(self):
  del self.plan['spec_check'];w=self.engine();w.start('missing','Do work','fixture:request')
  result=w.advance('missing');self.assertEqual(result['phase'],'blocked',result)
  self.assertNotIn('implement',self.calls);self.assertEqual((self.root/'src/app.py').read_text(),'value = 1\n')
 def test_changed_spec_requires_explicit_approval_before_any_code(self):
  self.plan['candidates']['policy.md']='Updated approved retention rule.';self.plan['spec_check']['classification']='change_required'
  w=self.engine();w.start('policy-change','Change the rule and implement','fixture:request')
  result=w.advance('policy-change');self.assertEqual(result['phase'],'awaiting_approval',result)
  self.assertEqual(self.calls,['plan']);self.assertEqual((self.root/'policy.md').read_text(),'Retain records.')
  with self.assertRaises(ValueError):w.approve('policy-change','wrong-token','fixture:approval',[])
  w.approve('policy-change',result['interaction']['token'],'fixture:approval',[])
  self.assertEqual((self.root/'policy.md').read_text(),'Updated approved retention rule.')
  self.assertEqual(w.advance('policy-change')['phase'],'completed')
 def test_user_questions_wait_without_writing_or_dispatching_implementation(self):
  self.plan_fn=lambda ctx:{'status':'needs_decision','summary':'Choose scope','questions':[question()],
   'spec_check':{'classification':'needs_decision','inspected_paths':['policy.md','ui.md'],'references':[],'explanation':'Missing policy'}}
  w=self.engine();w.start('question','Ambiguous request','fixture:request');r=w.advance('question')
  self.assertEqual(r['phase'],'awaiting_decision');self.assertEqual(self.calls,['plan'])
  self.plan_fn=None;w.answer('question',r['interaction']['token'],'Use existing rule','fixture:answer')
  self.assertEqual(w.advance('question')['phase'],'completed')
 def test_project_rule_adds_real_registered_check_and_completion_gate(self):
  marker=self.root/'.sdd/runtime/extra.txt'
  self.f.config['checks'].append({'name':'extra','argv':[sys.executable,'-c','from pathlib import Path;Path('+repr(str(marker))+').write_text("ran")']})
  self.f.config['workflow']={'version':1,'baseline_checks':['test'],'rules':[{'id':'source','when':{'fact':'implementation_paths','matches':['src/*']},'checks':['extra'],'require':['completion_confirmation']}]}
  self.f.save_config();w=self.engine();w.start('custom','Implement value two','fixture:request');r=w.advance('custom')
  self.assertTrue(marker.exists());self.assertEqual(r['phase'],'awaiting_completion',r)
  self.assertNotEqual(self.f.cli('status','--change','custom')['state'],'completed')
  w.confirm('custom',r['interaction']['token'],'fixture:confirmation')
  self.assertEqual(w.advance('custom')['phase'],'completed')
 def test_policy_changes_do_not_hot_reload_an_active_request(self):
  self.plan['risk']='high';w=self.engine();w.start('frozen','Implement value two','fixture:request');r=w.advance('frozen')
  self.assertEqual(r['phase'],'awaiting_approval')
  self.f.config['workflow']={'version':1,'rules':[]};self.f.save_config()
  with self.assertRaisesRegex(ValueError,'policy'):w.approve('frozen',r['interaction']['token'],'fixture:approval',[])
  self.assertEqual(self.calls,['plan'])
 def test_failed_checks_use_bounded_existing_repair_and_recheck(self):
  self.impl_value=3
  def repair(args,context):
   return {'status':'repair','summary':'Use approved expected value','edits':[{'path':'src/app.py','before_sha256':context['allowed_files']['src/app.py'],'content':'value=2\n'}]}
  w=self.engine(repair);w.start('repair','Implement value two','fixture:request');r=w.advance('repair')
  self.assertEqual(r['phase'],'completed',r);self.assertEqual(r['repairs_used'],1)
 def test_needs_decision_classification_cannot_be_smuggled_in_a_plan(self):
  self.plan['spec_check']['classification']='needs_decision';self.plan['spec_check']['references']=[]
  w=self.engine();w.start('contradiction','Implement value two','fixture:request');r=w.advance('contradiction')
  self.assertEqual(r['phase'],'blocked',r);self.assertNotIn('implement',self.calls)
 def test_context_changed_after_packet_is_rejected_before_worker_dispatch(self):
  w=self.engine();w.start('context-race','Implement value two','fixture:request');original=w.packet
  def packet(job):
   value=original(job);self.f.put('policy.md','External rule change');return value
  w.packet=packet;r=w.advance('context-race')
  self.assertEqual(r['phase'],'blocked',r);self.assertEqual(self.calls,[])
 def test_completion_confirmation_is_bound_to_the_reviewed_snapshot(self):
  self.f.config['workflow']={'version':1,'rules':[{'id':'confirm','when':{'fact':'risk','equals':'low'},'checks':[],'require':['completion_confirmation']}]}
  self.f.save_config();w=self.engine();w.start('confirm-version','Implement value two','fixture:request');r=w.advance('confirm-version')
  w.confirm('confirm-version',r['interaction']['token'],'fixture:confirmation')
  self.f.put('src/app.py','value=2\n# later edit\n');self.review(w.arguments(w.load('confirm-version')))
  r=w.advance('confirm-version');self.assertEqual(r['phase'],'awaiting_completion',r)
 def test_explicit_enabled_development_event_enters_front_gate(self):
  self.f.config['workflow']={'version':1,'enabled':True};self.f.save_config();w=self.engine()
  result=workflow.handle_event(w,{'event':'development-request','id':'host-request','request':'Implement value two','evidence':'fixture:host'})
  self.assertEqual(result['phase'],'completed',result);self.assertEqual(self.calls,['plan','implement'])
 def test_completed_record_does_not_claim_current_completion_after_later_edits(self):
  w=self.engine();w.start('stale-close','Implement value two','fixture:request');r=w.advance('stale-close')
  self.assertTrue(r['completed']);self.f.put('src/app.py','value=3\n')
  r=w.status('stale-close');self.assertFalse(r['completed']);self.assertFalse(r['completion_current'])
 def test_duplicate_start_is_idempotent_and_host_route_is_explicit(self):
  w=self.engine();w.start('same','Implement value two','fixture:request');w.start('same','Implement value two','fixture:request')
  with self.assertRaises(ValueError):w.start('same','Different request','fixture:other')
  self.assertEqual(self.calls,[])
  r=workflow.handle_event(w,{'event':'request','id':'same'})
  self.assertEqual(r['next_action'],'ignored_event');self.assertEqual(self.calls,[])

 def test_plan_feedback_clears_after_successful_plan_and_registration(self):
  seen_feedback=[]
  attempts=[0]
  def plan_fn(ctx):
   seen_feedback.append(ctx.get('feedback'))
   attempts[0]+=1
   if attempts[0]==1:
    bad=copy.deepcopy(self.plan);bad['implementation_paths']=['outside/evil.py'];return bad
   return copy.deepcopy(self.plan)
  self.plan_fn=plan_fn
  w=self.engine();w.start('fb-clear','Implement value two','fixture:request');r=w.advance('fb-clear')
  self.assertEqual(r['phase'],'completed',r)
  self.assertIsNone(seen_feedback[0])
  self.assertIsNotNone(seen_feedback[1])
  self.assertIsNone(w.load('fb-clear').get('plan_feedback'))

if __name__=='__main__':unittest.main()
