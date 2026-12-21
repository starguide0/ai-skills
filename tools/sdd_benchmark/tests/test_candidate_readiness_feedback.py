import copy,json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import langgraph_pilot as p

class CandidateReadinessFeedback(unittest.TestCase):
 def test_candidate_correction_obeys_the_shared_budget(self):
  from retry_policy import load_policy,RetryStopped
  with tempfile.TemporaryDirectory() as temporary:
   root=Path(temporary)/'run';p.prepare(root);old=p.process_runner.run;self.addCleanup(setattr,p.process_runner,'run',old)
   b=p.Bridge(root,'payment');b.stage=1;b.freeze['retry_policy']={**load_policy(),'max_retries_per_stage':0}
   p.save(b.project/'evidence/prior-state.json',{'state':{}})
   candidate={'knowledge':{'decisions':[{'status':'proposed','applies_to':['rule:policy-x']}]}}
   calls=[]
   def native(*args):calls.append(args);return {'status':'plan','candidates':{'spec.json':json.dumps(candidate)}}
   b.native=native
   with self.assertRaises(RetryStopped):b.worker('plan',{}, {},{},root/'worker')
   self.assertEqual(len(calls),1)
 def test_proposal_ai_refines_unready_decision_before_core_staging(self):
  with tempfile.TemporaryDirectory() as temporary:
   root=Path(temporary)/'run';p.prepare(root);old=p.process_runner.run;self.addCleanup(setattr,p.process_runner,'run',old)
   b=p.Bridge(root,'payment');b.stage=6;p.save(b.project/'evidence/prior-state.json',{'domain':'payment','stage':6,'state':{}})
   directory=root/'worker';directory.mkdir()
   candidate={'version':1,'knowledge':{'decisions':[{'id':'legacy','status':'proposed','applies_to':['rule:policy-legacy-policy']}]}}
   first={'status':'plan','candidates':{'specs/api.json':json.dumps(candidate)}};saved=copy.deepcopy(first);contexts=[]
   def native(role,context,*args):
    contexts.append(copy.deepcopy(context))
    if len(contexts)==1:return copy.deepcopy(first)
    self.assertIn('candidate_validation',context);self.assertIn('/knowledge/decisions/0/status',str(context))
    corrected=copy.deepcopy(candidate);corrected['knowledge']['decisions'][0]['status']='accepted'
    return {'status':'plan','candidates':{'specs/api.json':json.dumps(corrected)}}
   b.native=native;value=b.worker('plan',{'request':'The legacy policy is settled'}, {},{},directory)
   self.assertEqual(len(contexts),2);self.assertEqual(first,saved)
   self.assertEqual(json.loads(value['candidates']['specs/api.json'])['knowledge']['decisions'][0]['status'],'accepted')
   self.assertFalse((b.project/'specs/api.json').exists());self.assertFalse((b.project/'service.py').exists())
 def test_future_proposed_decisions_are_not_automatically_accepted(self):
  value={'status':'plan','candidates':{'spec.json':json.dumps({'knowledge':{'decisions':[{'status':'proposed','applies_to':['rule:future-idea']}]}})}}
  self.assertEqual(p.candidate_readiness_findings(value),[])
 def test_invalid_ir_is_left_to_the_existing_canonical_validator(self):
  for body in ('[]','{"knowledge":null}','{"knowledge":{"decisions":[null]}}'):
   self.assertEqual(p.candidate_readiness_findings({'candidates':{'spec.json':body}}),[])

if __name__=='__main__':unittest.main()
