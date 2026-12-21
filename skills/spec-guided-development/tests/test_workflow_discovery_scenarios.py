"""Sequential request scenarios with fixed replies and real core/files/checks."""
import copy,json,subprocess,sys,unittest
from pathlib import Path
from unittest.mock import patch
import test_workflow_bootstrap as initial
import test_workflow as existing
import workflow,sdd,workflow_registration

class DiscoveryScenarios(unittest.TestCase):
 setUp=initial.BootstrapTests.setUp
 def cli(self,*args,expected=0):
  proc=subprocess.run([sys.executable,str(Path(sdd.__file__)),'--root',str(self.root),*args],capture_output=True,text=True,encoding='utf-8')
  self.assertEqual(proc.returncode,expected,proc.stdout+proc.stderr);return json.loads(proc.stdout)
 def put(self,name,content):
  path=self.root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(content,encoding='utf-8')
 def review(self,args):
  self.cli('verify','--change',args.change,'--run');q=self.cli('request-review','--change',args.change)['review_request']
  value={'version':1,**{k:q[k] for k in ('request_id','snapshot','binding')},'reviewer':'independent-fixed-fixture',
   'verdict':'pass','inspected_paths':list(q['inputs']),'findings':[],
   'criteria':[{'id':c['id'],'result':'pass','evidence':'Actual fixed expected value check passed'} for c in q['criteria']]}
  self.put('.sdd/runtime/review.json',json.dumps(value));self.cli('record-review','--change',args.change,'--result-file','.sdd/runtime/review.json')
  return {'ready':True,'status':'reviewed','dispatch_performed':True},0
 def worker(self,role,context,*args):
  self.calls.append((role,context))
  if context.get('task')=='candidate_content_review':return initial.accepted_content_review(context)
  if context.get('entry_mode')=='initial':
   round_no=len(context.get('decisions',{}))
   if round_no<4:
    q=existing.question('choice-'+str(round_no),['choice-'+str(round_no-1)] if round_no else [])
    q['affects']=['rule:value']
    return {'status':'needs_decision','summary':'Choose an unresolved policy','questions':[q]}
   value=copy.deepcopy(self.proposal);spec=initial.specification()
   spec['knowledge']={'sources':[],'concepts':[],'decisions':[],'open_questions':[]}
   for ident,record in context['decisions'].items():
    spec['knowledge']['sources'].append({'id':ident+'-answer','kind':'approval','reference':record['answer']['evidence'],'summary':'Explicit selected policy'})
    spec['knowledge']['decisions'].append({'id':ident,'status':'accepted','statement':'Use the existing value rule',
      'applies_to':['rule:value'],'source_refs':[ident+'-answer']})
   value['candidates']['specs/value.json']=json.dumps(spec);return value
  if role=='plan':
   return {'status':'plan','summary':'Implement the approved export','risk':'low',
    'spec_check':{'classification':'within_spec','inspected_paths':['specs/value.json'],
     'references':[{'path':'specs/value.json','pointer':'/rules/0'}],'explanation':'Use established rule'},
    'candidates':{'specs/value.json':None},'implementation_paths':['src/app.py'],
    'criteria':[{'id':'export','description':'Actual app exports two','checks':['unit'],'documents':['value'],'manual':None}]}
  return {'status':'implementation','summary':'Implement export','inspected_paths':['specs/value.json'],
   'edits':[{'path':'src/app.py','before_sha256':context['allowed_files']['src/app.py'],'content':'value=2\n'}]}
 def start_questions(self):
  w=workflow.Workflow(self.root,worker=self.worker,review=self.review);w.start('sequential','Create export service','user:request')
  return w,w.advance('sequential')
 def test_four_question_rounds_then_spec_approval_implementation_and_completion(self):
  w,r=self.start_questions()
  for n in range(4):
   self.assertEqual(r['phase'],'awaiting_decision',r);self.assertFalse((self.root/'src/app.py').exists())
   w.answer('sequential',r['interaction']['token'],[{'id':'choice-'+str(n),'option':'existing','text':''}],'user:answer-'+str(n))
   r=w.advance('sequential')
  self.assertEqual(r['phase'],'awaiting_registration',r)
  w.approve('sequential',r['interaction']['token'],'user:spec-approval',[])
  result=w.advance('sequential');self.assertEqual(result['phase'],'completed',result)
  self.assertEqual(self.cli('status','--change','sequential')['state'],'completed')
  spec=json.loads((self.root/'specs/value.json').read_text(encoding='utf-8'))
  self.assertEqual(len(spec['knowledge']['decisions']),4)
  self.assertEqual(w.load('sequential')['question_rounds'],4)
 def test_deferral_keeps_request_waiting_without_another_worker_or_writes(self):
  w,r=self.start_questions();calls=len(self.calls)
  r=w.answer('sequential',r['interaction']['token'],[{'id':'choice-0','option':'defer','text':'Need policy owner decision'}],'user:defer')
  self.assertEqual(r['phase'],'awaiting_decision');self.assertEqual(w.advance('sequential')['phase'],'awaiting_decision')
  self.assertEqual(len(self.calls),calls);self.assertFalse((self.root/'.sdd/config.json').exists())
 def test_round_limit_retains_unresolved_choices_and_never_implements(self):
  self.put('.sdd/config.json',json.dumps({'version':1,'documents':[],'checks':[],
    'workflow':{'limits':{'max_question_rounds':1}}}))
  w,r=self.start_questions();w.answer('sequential',r['interaction']['token'],[{'id':'choice-0','option':'existing','text':''}],'user:answer')
  r=w.advance('sequential');self.assertEqual(r['phase'],'blocked',r);self.assertIn('choice-1',r['pending_decisions'])
  self.assertFalse((self.root/'src/app.py').exists())
 def test_interrupted_registration_resumes_only_the_same_approved_files(self):
  w=workflow.Workflow(self.root,worker=initial.BootstrapTests.worker.__get__(self));w.start('interrupt','Create value','user:req');r=w.advance('interrupt')
  original=w.save;interrupted=[False]
  def save(job):
   original(job)
   if job['phase']=='registering' and job['registration_package'].get('installed') and not interrupted[0]:
    interrupted[0]=True;raise KeyboardInterrupt('simulated interruption after first install')
  w.save=save
  with self.assertRaises(KeyboardInterrupt):w.approve('interrupt',r['interaction']['token'],'user:approval',[])
  w.save=original
  # Finish establishment alone; the next normal planner has not run yet.
  job=w.load('interrupt');w.establish_registration(job)
  self.assertEqual(w.status('interrupt')['phase'],'planning');self.assertTrue((self.root/'specs/value.json').exists())
 def test_adapterless_spec_does_not_claim_an_application_check(self):
  w=workflow.Workflow(self.root,worker=initial.BootstrapTests.worker.__get__(self));w.start('no-adapter','Create policy','user:req');r=w.advance('no-adapter')
  w.approve('no-adapter',r['interaction']['token'],'user:approval',[])
  self.assertNotIn('sdd-ir:value',sdd.spec_integration.check_names(sdd.config(self.root)))
 def test_answered_policy_cannot_disappear_from_initial_canonical_knowledge(self):
  w,r=self.start_questions();w.answer('sequential',r['interaction']['token'],
    [{'id':'choice-0','option':'existing','text':''}],'user:explicit-policy')
  self.worker=lambda *args:copy.deepcopy(self.proposal);w.worker=self.worker
  r=w.advance('sequential');self.assertEqual(r['phase'],'blocked',r)
  self.assertFalse((self.root/'specs/value.json').exists())

class ExistingRegistrationScenario(unittest.TestCase):
 setUp=existing.WorkflowTests.setUp
 worker=existing.WorkflowTests.worker
 engine=existing.WorkflowTests.engine
 review=existing.WorkflowTests.review
 def test_new_owner_preserves_existing_policy_and_requires_its_own_approval(self):
  value=initial.registration();value['spec_check']=copy.deepcopy(self.plan['spec_check']);value['spec_check']['classification']='change_required'
  value['registration']['checks']=[];self.plan_fn=lambda ctx:copy.deepcopy(value)
  w=self.engine();w.start('new-owner','Add a distinct value policy','user:req');r=w.advance('new-owner')
  self.assertEqual(r['phase'],'awaiting_registration',r);self.assertFalse((self.root/'specs/value.json').exists())
  w.approve('new-owner',r['interaction']['token'],'user:approval',[])
  self.assertEqual((self.root/'policy.md').read_text(),'Retain records.')
  self.assertEqual(len(sdd.config(self.root)['documents']),3)
  self.assertTrue(w.status('new-owner')['policy_current'])
 def test_check_failure_policy_question_returns_typed_choices_and_can_resume(self):
  self.impl_value=3
  def plan(ctx):
   if ctx.get('feedback') and not ctx.get('decisions'):
    return {'status':'needs_decision','summary':'Choose the policy','questions':[existing.question()],
      'spec_check':{'classification':'needs_decision','inspected_paths':['policy.md','ui.md'],
       'references':[],'explanation':'The repair worker found an unsettled policy choice'}}
   return copy.deepcopy(self.plan)
  self.plan_fn=plan
  w=self.engine(lambda args,context:{'status':'needs_decision','summary':'Choose the intended value policy','edits':[]})
  w.start('check-choice','Implement the value','user:req');r=w.advance('check-choice')
  self.assertEqual(r['phase'],'awaiting_decision',r);self.assertEqual(r['interaction']['questions'][0]['id'],'scope')
  self.impl_value=2;w.answer('check-choice',r['interaction']['token'],[{'id':'scope','option':'existing','text':''}],'user:answer')
  self.assertEqual(w.advance('check-choice')['phase'],'completed')

if __name__=='__main__':unittest.main()
