import json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import langgraph_checks as checks
import langgraph_pilot as pilot
from unittest.mock import patch,MagicMock

class BridgeTests(unittest.TestCase):
 def test_domain_supplements_are_required_only_in_their_prepared_benchmarks(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp)/'bench';pilot.prepare(root)
   for domain in pilot.DOMAINS:
    cfg=pilot.series.load_json(root/domain/'initial-config.json')
    for owner, name, filename in (
     ('payment','payment-invalid-requests','payment_request_regression.py'),
     ('payment','payment-later-stage-regression','payment_later_regression.py'),
     ('collaboration','collaboration-lifecycle-regression','collaboration_lifecycle_regression.py'),
    ):
     matching=[check for check in cfg['checks'] if check['name']==name]
     self.assertEqual(len(matching),int(domain==owner))
     self.assertEqual(name in cfg['workflow']['baseline_checks'],domain==owner)
     if matching:
      checker=Path(matching[0]['argv'][1])
      captured=root/domain/'project'/'.sdd/review-evidence'/filename
      self.assertEqual(captured.read_bytes(),checker.read_bytes())

 def test_activity_commit_writes_stage_path_and_only_then_advances_state(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);pilot.save(root/'state.json',{'before':True})
   payload={'state':{'after':True},'results':[]}
   with patch.object(pilot,'save',side_effect=OSError('No stage evidence write')):
    with self.assertRaises(OSError):pilot.commit_activity(root,1,payload)
   self.assertEqual(pilot.series.load_json(root/'state.json'),{'before':True})
   pilot.commit_activity(root,1,payload)
   self.assertEqual(pilot.series.load_json(root/'states/1.json'),payload)
   self.assertEqual(pilot.series.load_json(root/'state.json'),{'after':True})
 def test_policy_values_are_observed_from_ir_not_expected_answers(self):
  spec={'version':1,'id':'p','title':'Policy','inputs':{},'rules':[{'id':'policy-fee-policy','kind':'decision',
   'title':'Fee','depends_on':[],'output':{'type':'string'},'cases':[],'hit_policy':'unique','otherwise':'none'}]}
  self.assertEqual(checks.policy_values([spec],['fee_policy']),{'fee_policy':'none'})
  spec['rules'][0]['otherwise']='changed'
  self.assertEqual(checks.policy_values([spec],['fee_policy']),{'fee_policy':'changed'})
 def test_duplicate_policy_authorities_are_rejected(self):
  spec={'inputs':{},'rules':[{'id':'policy-fee-policy','kind':'review'}]}
  with self.assertRaises(ValueError):checks.policy_values([spec,spec],['fee_policy'])
 def test_frozen_inputs_detect_controller_mutation(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp)/'source.py';p.write_text('one');manifest=pilot.manifest([p]);pilot.require_manifest(manifest)
   p.write_text('two')
   with self.assertRaisesRegex(RuntimeError,'changed'):pilot.require_manifest(manifest)
 def test_repair_keeps_assertions_when_approved_spec_is_unchanged(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp)/'bench';pilot.prepare(root);old=pilot.process_runner.run;self.addCleanup(setattr,pilot.process_runner,'run',old)
   b=pilot.Bridge(root,'payment');b.stage=1
   value={'stage':1,'canonical_hashes':{},'script':'assert 1 == 1','unresolved':[],'source_sha256':'old'}
   pilot.save(b.project/'.sdd/runtime/semantic-probe.json',value)
   b.ensure_probe('new proposed source')
   result=pilot.series.load_json(b.project/'.sdd/runtime/semantic-probe.json')
   self.assertEqual(result['script'],value['script']);self.assertNotEqual(result['source_sha256'],'old');self.assertEqual(b.calls,[])
 def test_probe_checks_bind_to_actual_source_before_container_execution(self):
  import hashlib
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);source='raise RuntimeError("must never import on host")\n';(root/'service.py').write_text(source,encoding='utf-8')
   pilot.save(root/'.sdd/config.json',{'documents':[]})
   pilot.save(root/'.sdd/runtime/semantic-probe.json',{'canonical_hashes':{},'source_sha256':pilot.digest(root/'service.py'),
     'script':'assert True','unresolved':[]})
   with patch.object(checks,'execute_probe',return_value={'exit_code':0,'stdout':'','stderr':''}) as execute:
    self.assertEqual(checks.semantic_probe(root)['results']['AI-authored-assertions']['status'],'pass');execute.assert_called_once()
   (root/'service.py').write_text('changed',encoding='utf-8')
   with patch.object(checks,'execute_probe') as execute:
    with self.assertRaisesRegex(ValueError,'stale'):checks.semantic_probe(root)
    execute.assert_not_called()
 def test_verification_author_receives_parent_execution_authorization(self):
  import subprocess
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp)/'bench';pilot.prepare(root);old=pilot.process_runner.run;self.addCleanup(setattr,pilot.process_runner,'run',old)
   b=pilot.Bridge(root,'payment');b.stage=1;pilot.save(b.project/'evidence/prior-state.json',{'domain':'payment','stage':1,'state':{}})
   def native(argv,**kwargs):
    self.assertIn(pilot.EXECUTION_AUTHORIZATION,kwargs['input'])
    self.assertIn('총 24단계',kwargs['input'])
    pilot.save(Path(argv[argv.index('--output-last-message')+1]),{'result':{'script':'assert True','scope':'wire fixture only',
      'changes_from_previous':'No prior fixture','unresolved':[]}})
    return subprocess.CompletedProcess(argv,0,'','')
   with patch.object(pilot.process_runner,'run',side_effect=native):b.ensure_probe('candidate source remains a string')
   self.assertFalse((b.project/'service.py').exists())
 def test_schedule_is_original_three_services_eight_stages(self):
  self.assertEqual(pilot.DOMAINS,('payment','inventory','collaboration'))
  self.assertEqual([len(pilot.series.suite(d).STAGES) for d in pilot.DOMAINS],[8,8,8])
 def test_repair_does_not_receive_reviewer_only_future_sources(self):
  context={'request':{'prior_tests':{'.sdd/review-evidence/suite.py':{'content':'FUTURE'},'tests/a.py':{'content':'NOW'}}},
   'originals':[{'path':'.sdd/review-evidence/suite.py','content':'FUTURE'},{'path':'service.py','content':'CURRENT'}]}
  result=pilot.repair_context(context)
  self.assertNotIn('FUTURE',json.dumps(result));self.assertIn('CURRENT',json.dumps(result))
 def test_controller_never_allows_observation_or_spec_paths_as_implementation(self):
  pilot.require_writable([]) # A canonical-only correction is a valid SDD plan.
  pilot.require_writable(['service.py'])
  for name in ['evidence/prior-state.json','specs/service.json','docs/current.md','../service.py']:
   with self.assertRaises(ValueError):pilot.require_writable([name])
 def test_spec_only_approval_refreshes_checks_without_implementation_submission(self):
  from types import SimpleNamespace
  with tempfile.TemporaryDirectory() as tmp:
   b=object.__new__(pilot.Bridge);b.project=Path(tmp);b.domain='payment';b.stage=1;b.freeze={'parent_clarifications':{}}
   (b.project/'service.py').write_text('unchanged source',encoding='utf-8')
   job={'phase':'awaiting_approval','paths':[],'interaction':{'token':'t','pending_changes':{}}}
   b.engine=lambda:SimpleNamespace(load=lambda ident:job);b.candidate=lambda job:[]
   b.operation=MagicMock(return_value={'phase':'verifying'});b.probe=lambda:{};b.persist=lambda:None;b.ensure_probe=MagicMock()
   result=b.approve('spec-only',{'expected_contract':{},'required_question':False},{'questions':[]})
   self.assertEqual(result['phase'],'verifying');b.ensure_probe.assert_called_once_with('unchanged source','spec-only')
   self.assertEqual((b.project/'service.py').read_text(),'unchanged source')
 def test_actual_langgraph_entry_establishes_spec_before_implementation_and_waits_for_consent(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp)/'bench';pilot.prepare(root)
   old=pilot.process_runner.run
   self.addCleanup(setattr,pilot.process_runner,'run',old)
   b=pilot.Bridge(root,'payment');b.stage=1
   pilot.save(b.project/'evidence/prior-state.json',{'domain':'payment','stage':1,'state':{}})
   stage=pilot.series.suite('payment').STAGES[0]
   spec={'version':1,'id':'service','title':'Current policy','inputs':{},'rules':[
    {'id':checks.policy_id(k),'kind':'decision','title':k,'depends_on':[],'output':{'type':'string'},
     'cases':[],'hit_policy':'unique','otherwise':v} for k,v in stage['expected_contract'].items()]}
   def worker(role,context,*args):
    self.assertEqual(context['benchmark_observation']['content']['state'],{})
    if context.get('task')=='candidate_content_review':
     return {'verdict':'pass','findings':[],'classifications':[{'path':'specs/service.json','rule_id':r['id'],
      'category':'business-rule','reason':'Public fixed policy'} for r in spec['rules']]}
    if context.get('entry_mode')=='initial':
     return {'status':'registration','summary':'Initial policy','registration':{'documents':[{'id':'service',
      'path':'specs/service.json','kind':'api-contract','depends_on':[],'code':['service.py','generated/*'],'tests':[],
      'structured':{'markdown':'docs/current.md','python':'generated/policy.py'}}],'checks':[]},
      'candidates':{'specs/service.json':json.dumps(spec)},'design_review':{'purpose':'Requested policy','edge_cases':'Empty state','verification':'Frozen domain suite'}}
    return {'status':'plan','summary':'Implement approved policy','risk':'low','spec_check':{
     'classification':'within_spec','inspected_paths':['specs/service.json'],'references':[{'path':'specs/service.json','pointer':'/rules/0'}],
     'explanation':'Existing approved policy'},'candidates':{'specs/service.json':None},'implementation_paths':['service.py'],
     'criteria':[{'id':'domain','description':'Current behavior','checks':['domain-suite'],'documents':['service'],'manual':None}]}
   b.native=worker;b.operation('start','initial',b.request(stage),'simulated-user:test')
   status=b.operation('advance','initial');self.assertEqual(status['phase'],'awaiting_registration',status)
   self.assertFalse((b.project/'service.py').exists());self.assertFalse((b.project/'specs/service.json').exists())
   b.approve('initial',stage,{'questions':[]});self.assertTrue((b.project/'specs/service.json').exists())
   self.assertFalse((b.project/'service.py').exists())
   status=b.operation('advance','initial');self.assertEqual(status['phase'],'awaiting_approval',status)
   self.assertFalse((b.project/'service.py').exists());self.assertTrue((b.project/'.sdd/runtime/workflows/initial/graph.sqlite3').exists())
 def test_blocked_stage_never_commits_activity_state(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp)/'bench';pilot.prepare(root);old=pilot.process_runner.run;self.addCleanup(setattr,pilot.process_runner,'run',old)
   b=pilot.Bridge(root,'payment');b.operation=lambda *a:{'phase':'blocked','error':'fixed failure'}
   with patch.object(checks,'activities') as activities:
    b.run();activities.assert_not_called()
   self.assertEqual(pilot.series.load_json(b.root/'state.json'),{})
   self.assertEqual(b.report['stages'][0]['status'],'blocked');self.assertEqual(b.report['stages'][1]['status'],'not_reached')
   with self.assertRaisesRegex(RuntimeError,'already started'):b.run()

if __name__=='__main__':unittest.main()
