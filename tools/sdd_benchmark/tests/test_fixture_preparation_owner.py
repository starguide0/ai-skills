import hashlib,json,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import langgraph_pilot as p
import langgraph_checks as checks

class FixturePreparationOwner(unittest.TestCase):
 def fixture(self):
  temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup);root=Path(temporary.name).resolve();project=root/'project';project.mkdir()
  (project/'service.py').write_text('candidate source is never imported on host',encoding='utf-8')
  spec={'version':1,'id':'fixture','title':'Fixture contract','inputs':{},'rules':[{'id':'cleanup','title':'Cleanup','kind':'review','depends_on':[],
   'description':'Remove the remaining direct grant before asserting that all access is absent.'}]}
  p.save(project/'specs/api.json',spec);p.save(project/'.sdd/config.json',{'documents':[{'path':'specs/api.json'}]})
  p.save(project/'evidence/prior-state.json',{'domain':'payment','stage':4,'state':{}})
  value={'script':'def cleanup():\n    pass\nassert True\n','source_sha256':p.digest(project/'service.py'),'canonical_hashes':{'specs/api.json':p.digest(project/'specs/api.json')},'unresolved':[]}
  p.save(project/'.sdd/runtime/semantic-probe.json',value)
  b=SimpleNamespace(root=root,project=project,report={},stage=4,calls=[],persist=lambda:None)
  from retry_policy import RetryController,load_policy
  controller=RetryController(load_policy(),b.report,b.persist,lambda:{str(p):p.read_bytes().hex() for p in [project/'service.py',project/'specs/api.json',project/'evidence/prior-state.json']})
  b.correct=lambda kind,failure,action:controller.perform(b.stage,kind,failure,action)
  b.retry_stop=lambda reason,evidence=None:controller.stop(b.stage,reason,evidence)
  return b,value,SimpleNamespace(change='stage4')
 def test_only_reviewed_setup_is_installed_and_original_script_is_unchanged(self):
  import langgraph_fixture as owner
  b,old,args=self.fixture()
  def reply(role,prompt,schema):
   if role.endswith('author'):return {'status':'verification_support_defect','reason':'The fixture needs cleanup',
    'normative_references':['specs/api.json#/rules/0'],'insertions':[{'before_line':3,'code':'cleanup()'}],'byte_comparators':[]}
   context=json.loads(prompt.split('\n')[-1]);return {'verdict':'pass','binding':context['binding'],'reason':'Setup preserves the original checks','normative_references':['specs/api.json#/rules/0']}
  b.verification_reply=reply
  with patch.object(checks,'execute_probe',side_effect=[{'exit_code':1,'stdout':'','stderr':'bad fixture'},{'exit_code':0,'stdout':'pass','stderr':''}]):owner.prepare(b,args)
  new=p.series.load_json(b.project/'.sdd/runtime/semantic-probe.json')
  self.assertEqual(new['script'],old['script']);self.assertEqual(new['source_sha256'],old['source_sha256'])
  self.assertEqual(new['fixture_insertions'],[{'before_line':3,'code':'cleanup()'}]);self.assertTrue(new['fixture_revision']['binding'])
 def test_rejected_proposal_never_changes_metadata_or_source(self):
  import langgraph_fixture as owner
  b,old,args=self.fixture();roles=[]
  def reply(role,prompt,schema):
   roles.append(role)
   if role.endswith('author'):return {'status':'verification_support_defect','reason':'Attempt setup',
    'normative_references':['specs/api.json#/rules/0'],'insertions':[{'before_line':3,'code':'cleanup()'}],'byte_comparators':[]}
   context=json.loads(prompt.split('\n')[-1]);return {'verdict':'reject','binding':context['binding'],'reason':'Not justified','normative_references':[]}
  b.verification_reply=reply
  with patch.object(checks,'execute_probe',return_value={'exit_code':1,'stdout':'','stderr':'bad fixture'}),self.assertRaises(ValueError):owner.prepare(b,args)
  self.assertEqual(p.series.load_json(b.project/'.sdd/runtime/semantic-probe.json'),old)
  self.assertEqual(roles,['verification-fixture-author','verification-fixture-reviewer'])
 def test_application_defect_returns_to_normal_verification_without_test_changes(self):
  import langgraph_fixture as owner
  b,old,args=self.fixture();b.verification_reply=Mock(return_value={'status':'implementation_defect','reason':'Actual behavior violates approved rules','normative_references':[],'insertions':[],'byte_comparators':[]})
  with patch.object(checks,'execute_probe',return_value={'exit_code':1,'stdout':'','stderr':'code failure'}):owner.prepare(b,args)
  self.assertEqual(p.series.load_json(b.project/'.sdd/runtime/semantic-probe.json'),old);b.verification_reply.assert_called_once()
 def test_semantically_reviewed_setup_is_not_selected_by_current_code_passing(self):
  import langgraph_fixture as owner
  b,old,args=self.fixture()
  def reply(role,prompt,schema):
   if role.endswith('author'):return {'status':'verification_support_defect','reason':'Correct prerequisite',
    'normative_references':['specs/api.json#/rules/0'],'insertions':[{'before_line':3,'code':'cleanup()'}],'byte_comparators':[]}
   context=json.loads(prompt.split('\n')[-1]);return {'verdict':'pass','binding':context['binding'],'reason':'Normative setup correction','normative_references':['specs/api.json#/rules/0']}
  b.verification_reply=reply
  with patch.object(checks,'execute_probe',return_value={'exit_code':1,'stdout':'','stderr':'another implementation failure'}):owner.prepare(b,args)
  new=p.series.load_json(b.project/'.sdd/runtime/semantic-probe.json');self.assertIn('fixture_revision',new)
  record=p.series.load_json(next((b.root/'fixture-amendments').glob('*.json')))
  self.assertEqual(record['execution']['exit_code'],1);self.assertEqual(new['script'],old['script'])
 def test_retained_data_change_invalidates_preparation_cache(self):
  import langgraph_fixture as owner
  b,old,args=self.fixture();b.verification_reply=Mock(return_value={'status':'implementation_defect','reason':'Actual failure',
   'normative_references':[],'insertions':[],'byte_comparators':[]})
  with patch.object(checks,'execute_probe',return_value={'exit_code':1,'stdout':'','stderr':'failure'}):
   owner.prepare(b,args)
   p.save(b.project/'evidence/prior-state.json',{'domain':'payment','stage':4,'state':{'changed':True}})
   owner.prepare(b,args)
  self.assertEqual(b.verification_reply.call_count,2)

if __name__=='__main__':unittest.main()
