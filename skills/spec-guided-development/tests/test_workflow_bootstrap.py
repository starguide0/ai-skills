import copy,json,sys,tempfile,unittest
import subprocess
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import workflow
from unittest.mock import patch

def specification():
 return {'version':1,'id':'value','title':'Approved value policy','inputs':{},'rules':[
  {'id':'value','title':'Exported value is two','kind':'decision','depends_on':[],
   'output':{'type':'integer'},'hit_policy':'unique','cases':[],'otherwise':2}]}

def registration():
 return {'status':'registration','summary':'Establish value policy','registration':{
  'documents':[{'id':'value','path':'specs/value.json','kind':'behavior','depends_on':[],
   'code':['src/*'],'tests':['tests/*'],'structured':{'markdown':'docs/value.md','python':'src/value_generated.py'}}],
  'checks':[{'name':'unit','argv':[sys.executable,'-c',"import runpy; assert runpy.run_path('src/app.py')['value']==2"]}]},
  'candidates':{'specs/value.json':json.dumps(specification())},
  'design_review':{'purpose':'Provide the requested export','edge_cases':'No additional states in scope',
                   'verification':'The fixed unit check observes the actual application'}}

def accepted_content_review(context):
 return {'verdict':'pass','findings':[],'classifications':[
  {'path':name,'rule_id':rule['id'],'category':'business-rule','reason':'Fixed test business rule'}
  for name,text in context['candidates'].items() for rule in json.loads(text)['rules']]}

class BootstrapTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name).resolve();self.calls=[]
  self.proposal=registration()
 def worker(self,role,context,*args):
  self.calls.append((role,context))
  if context.get('task')=='candidate_content_review':return accepted_content_review(context)
  return copy.deepcopy(self.proposal)
 def engine(self):return workflow.Workflow(self.root,worker=self.worker)
 def test_blank_project_waits_for_exact_initial_approval_without_scaffolding(self):
  w=self.engine();w.start('initial','Create an exported value','fixture:request');r=w.advance('initial')
  self.assertEqual(r['phase'],'awaiting_registration',r)
  for path in ('.sdd/config.json','specs/value.json','src/value_generated.py','.git'):
   self.assertFalse((self.root/path).exists(),path)
  w.approve('initial',r['interaction']['token'],'fixture:approval',[])
  self.assertEqual(json.loads((self.root/'specs/value.json').read_text()),specification())
  self.assertTrue((self.root/'docs/value.md').is_file());self.assertTrue((self.root/'.git').is_dir())
  self.assertEqual(self.calls[0][1]['entry_mode'],'initial')
  self.assertEqual(w.load('initial')['phase'],'planning');self.assertFalse((self.root/'src/app.py').exists())
 def test_misclassified_candidate_is_rejected_before_approval_and_can_be_replanned(self):
  worker=self.worker
  def reject(role,context,*args):
   if context.get('task')=='candidate_content_review':
    result=accepted_content_review(context);result['classifications'][0]['category']='architecture';return result
   return worker(role,context,*args)
  w=workflow.Workflow(self.root,worker=reject);w.start('classification','Create export','fixture:req');result=w.advance('classification')
  self.assertEqual(result['phase'],'blocked',result)
  self.assertIn('different owner',w.load('classification')['plan_feedback']);self.assertFalse((self.root/'specs/value.json').exists())
 def test_restart_after_content_review_reuses_saved_proposal_and_review(self):
  w=self.engine();w.start('review-restart','Create export','fixture:req');publish=w.publish_registration
  def interrupt(*args):raise KeyboardInterrupt('Stop after read-only review before approval preview')
  w.publish_registration=interrupt
  with self.assertRaises(KeyboardInterrupt):w.advance('review-restart')
  calls=len(self.calls);w.publish_registration=publish
  result=w.advance('review-restart')
  self.assertEqual(result['phase'],'awaiting_registration',result);self.assertEqual(len(self.calls),calls)
  self.assertFalse((self.root/'specs/value.json').exists())
 def test_initial_candidate_modified_after_preview_cannot_be_approved(self):
  w=self.engine();w.start('changed','Create value','fixture:request');r=w.advance('changed')
  package=self.root/r['interaction']['package'];value=json.loads(package.read_text(encoding='utf-8'));value['targets']['specs/value.json']='{}';package.write_text(json.dumps(value),encoding='utf-8')
  with self.assertRaises(ValueError):w.approve('changed',r['interaction']['token'],'fixture:approval',[])
  self.assertFalse((self.root/'specs/value.json').exists())
 def test_existing_code_is_observed_without_becoming_approved_policy(self):
  (self.root/'src').mkdir();(self.root/'src/app.py').write_text('value=1\n')
  w=self.engine();w.start('adopt','Define value policy','fixture:request');r=w.advance('adopt')
  self.assertEqual(r['phase'],'awaiting_registration');ctx=self.calls[0][1]
  self.assertIn('src/app.py',json.dumps(ctx));self.assertEqual((self.root/'src/app.py').read_text(),'value=1\n')
 def test_non_json_or_unstructured_owner_is_rejected(self):
  self.proposal['registration']['documents'][0].pop('structured')
  w=self.engine();w.start('invalid','Define policy','fixture:request');r=w.advance('invalid')
  self.assertEqual(r['phase'],'blocked',r);self.assertFalse((self.root/'.sdd/config.json').exists())
 def test_missing_review_and_policy_contents_are_not_silently_initialized(self):
  self.proposal['design_review']['verification']=''
  w=self.engine();w.start('review','Define policy','fixture:request');r=w.advance('review')
  self.assertEqual(r['phase'],'blocked',r)
 def test_external_source_change_invalidates_initial_approval(self):
  w=self.engine();w.start('concurrent','Define policy','fixture:request');r=w.advance('concurrent')
  (self.root/'outside.txt').write_text('Another chat changed the project')
  with self.assertRaises(ValueError):w.approve('concurrent',r['interaction']['token'],'fixture:approval',[])
  self.assertFalse((self.root/'.sdd/config.json').exists())
 def test_approval_cannot_authorize_a_package_read_after_its_digest_check(self):
  w=self.engine();w.start('race','Create value','user:req');r=w.advance('race')
  path=self.root/r['interaction']['package'];original=workflow.sdd.read_json;captured=[]
  def read(target):
   value=original(target)
   if Path(target)==path:value['targets']['specs/value.json']='UNREVIEWED replacement'
   return value
  establish=w.establish_registration
  def capture(job):
   captured.append(copy.deepcopy(job['registration_package']));establish(job)
  w.establish_registration=capture
  with patch.object(workflow.sdd,'read_json',side_effect=read):w.approve('race',r['interaction']['token'],'user:approval',[])
  self.assertNotEqual(captured[0]['targets']['specs/value.json'],'UNREVIEWED replacement')
 def test_preconfigured_project_without_git_requests_repository_approval(self):
  self.root.joinpath('specs').mkdir();(self.root/'specs/value.json').write_text(json.dumps(specification()),encoding='utf-8')
  cfg=registration()['registration'];cfg['version']=1
  self.root.joinpath('.sdd').mkdir();(self.root/'.sdd/config.json').write_text(json.dumps(cfg),encoding='utf-8')
  w=self.engine();r=w.start('repository','Implement current policy','user:req')
  self.assertEqual(r['phase'],'awaiting_registration',r);self.assertFalse((self.root/'.git').exists())
  w.approve('repository',r['interaction']['token'],'user:git-approval',[])
  self.assertTrue((self.root/'.git').exists());self.assertEqual(w.status('repository')['phase'],'planning')
 def test_source_change_after_preview_validation_is_not_blessed_as_new_baseline(self):
  w=self.engine();w.start('source-race','Create value','user:req');r=w.advance('source-race');original=w.validate_interaction
  def validate(*args):
   job=original(*args);(self.root/'outside.txt').write_text('Changed after preview check');return job
  w.validate_interaction=validate;w.establish_registration=lambda job:None
  with self.assertRaises(ValueError):w.approve('source-race',r['interaction']['token'],'user:approval',[])
  self.assertEqual(w.load('source-race')['phase'],'awaiting_registration')
 def test_approved_configuration_remains_resumable_after_git_initialization_failure(self):
  w=self.engine();w.start('retry','Create value','user:req');r=w.advance('retry');original=workflow.process_runner.run
  def run(argv,**kwargs):
   if argv[-1]=='init':return subprocess.CompletedProcess(argv,1,'','temporary git failure')
   return original(argv,**kwargs)
  with patch.object(workflow.process_runner,'run',side_effect=run):
   with self.assertRaises(ValueError):w.approve('retry',r['interaction']['token'],'user:approval',[])
   self.assertEqual(w.advance('retry')['phase'],'blocked')
  self.assertEqual(w.resume('retry','user:inspected')['phase'],'registering')
  w.establish_registration(w.load('retry'));self.assertEqual(w.status('retry')['phase'],'planning')

if __name__=='__main__':unittest.main()
