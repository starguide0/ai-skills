import json,subprocess,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import langgraph_pilot as pilot

class RerunGuards(unittest.TestCase):
 def fixture(self):
  temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
  root=Path(temporary.name)/'run';pilot.prepare(root)
  old=pilot.process_runner.run;self.addCleanup(setattr,pilot.process_runner,'run',old)
  bridge=pilot.Bridge(root,'payment');bridge.stage=1
  bridge.freeze['parent_clarifications']={'inventory':{'reference':'unit-parent-selection','statement':'주문 reserved는 예약 여부(true/false)이다.'}}
  pilot.save(bridge.project/'evidence/prior-state.json',{'domain':'payment','stage':1,'state':{}})
  bridge.engine=lambda:SimpleNamespace(snapshot=lambda:'same-inputs')
  directory=root/'native';directory.mkdir();schema=directory/'schema.json';pilot.save(schema,{'type':'object'})
  target=directory/'response.json'
  argv=[str(pilot.CODEX),'exec','--sandbox','read-only','--output-schema',str(schema),'--output-last-message',str(target),'-']
  return bridge,argv,target
 def test_timeout_keeps_partial_events_and_retries_only_fresh_result(self):
  b,argv,target=self.fixture();calls=[]
  def native(args,**kw):
   calls.append(args)
   if len(calls)==1:
    target.write_text('incomplete response',encoding='utf-8')
    raise subprocess.TimeoutExpired(args,600,output=b'{"type":"turn.started"}\n',stderr=b'Reconnecting')
   Path(args[args.index('--output-last-message')+1]).write_text('{"result":{"status":"needs_decision"}}',encoding='utf-8')
   return subprocess.CompletedProcess(args,0,'{"type":"turn.completed","usage":{"input_tokens":10,"output_tokens":2}}\n','')
  b.original_run=native;b.audit(argv,input='unchanged prompt',timeout=600)
  self.assertEqual(len(calls),2);self.assertEqual(len(b.calls),2)
  self.assertEqual((b.root/'calls/001/stdout.txt').read_text(),'{"type":"turn.started"}\n')
  self.assertEqual((b.root/'calls/001/response.json').read_text(),'incomplete response')
  self.assertEqual(json.loads(target.read_text())['result']['status'],'needs_decision')
  self.assertEqual(b.calls[0]['status'],'interrupted');self.assertEqual(b.calls[1]['status'],'returned')
 def test_uncertain_cleanup_never_retries(self):
  from retry_policy import RetryStopped
  b,argv,target=self.fixture();b.original_run=Mock(side_effect=pilot.process_runner.ProcessTreeTerminationError(argv,600))
  with self.assertRaisesRegex(RetryStopped,'process_cleanup_unconfirmed'):b.audit(argv,input='request',timeout=600)
  self.assertEqual(b.original_run.call_count,1)
 def test_changed_inputs_never_retry_a_timeout(self):
  b,argv,target=self.fixture();snapshots=iter(['before','after']);b.engine=lambda:SimpleNamespace(snapshot=lambda:next(snapshots))
  b.original_run=Mock(side_effect=subprocess.TimeoutExpired(argv,600))
  with self.assertRaisesRegex(RuntimeError,'changed'):b.audit(argv,input='request',timeout=600)
  self.assertEqual(b.original_run.call_count,1)
 def test_probe_runtime_does_not_repeat_canonical_bodies(self):
  b,argv,target=self.fixture()
  old={'stage':1,'canonical_hashes':{},'script':'assert True','unresolved':[],
       'canonical_specifications':[{'title':'large authoring context'}],'source_sha256':'old'}
  pilot.save(b.project/'.sdd/runtime/semantic-probe.json',old)
  b.ensure_probe('candidate source')
  runtime=pilot.series.load_json(b.project/'.sdd/runtime/semantic-probe.json')
  self.assertNotIn('canonical_specifications',runtime)
  self.assertEqual(runtime['script'],'assert True')
 def test_actual_parent_policy_is_separate_from_frozen_answer(self):
  b,_,_=self.fixture();b.domain='inventory'
  stage=pilot.series.suite('inventory').STAGES[0];before=json.dumps(stage,sort_keys=True)
  request=b.request(stage)
  self.assertIn('예약 여부(true/false)',request)
  self.assertEqual(json.dumps(stage,sort_keys=True),before)
 def test_parent_decision_requires_an_explicit_acceptance_criterion_before_approval(self):
  b,_,_=self.fixture();b.domain='inventory';b.engine=lambda:SimpleNamespace(load=lambda ident:{'phase':'awaiting_approval','plan':{'criteria':[]}})
  b.candidate=lambda job:[];b.operation=Mock()
  with self.assertRaisesRegex(ValueError,'bound acceptance criterion'):b.approve('missing-parent-criterion',{'expected_contract':{},'required_question':False},{})
  b.operation.assert_not_called()
 def test_author_gets_check_ownership_and_previous_canonical_without_runtime_duplicates(self):
  b,_,_=self.fixture();contexts=[]
  def native(args,**kw):
   context=json.loads(kw['input'].split('\n')[-1]);contexts.append(context)
   Path(args[args.index('--output-last-message')+1]).write_text(json.dumps({'result':{
    'script':'assert True','scope':'unit transport fixture','changes_from_previous':'none','unresolved':[]}}),encoding='utf-8')
   return subprocess.CompletedProcess(args,0,'','')
  b.original_run=native;b.ensure_probe('unit fixture')
  self.assertIn('directly from canonical IR',contexts[0]['verification_ownership']['domain-suite'])
  self.assertEqual(contexts[0]['canonical'],[])
  previous=pilot.series.load_json(b.project/'.sdd/runtime/semantic-probe.json')
  pilot.save(b.project/'.sdd/review-evidence/probe-baseline.json',previous)
  b.stage=2;b.ensure_probe('unit fixture')
  self.assertIn('canonical_specifications',contexts[1]['previous_assertions'])
  self.assertNotIn('canonical_specifications',pilot.series.load_json(b.project/'.sdd/runtime/semantic-probe.json'))
  latest=pilot.series.load_json(b.project/'.sdd/runtime/semantic-probe.json')
  record=b.root/'assertion-records'/(str(latest['generation_call'])+'.json');modified=pilot.series.load_json(record)
  modified['canonical_specifications']=[{'unapproved':'replacement'}];pilot.save(record,modified)
  b.stage=3
  with self.assertRaisesRegex(ValueError,'canonical context changed'):b.ensure_probe('unit fixture')

if __name__=='__main__':unittest.main()
