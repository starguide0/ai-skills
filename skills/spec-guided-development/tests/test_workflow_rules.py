import copy,sys,unittest
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import workflow_rules as rules

class RuleTests(unittest.TestCase):
 def test_worker_language_reference_changes_invalidate_engine_binding(self):
  policy=rules.load(self.cfg());before=rules.fingerprint(policy);read=Path.read_bytes
  def altered(path):return read(path)+(b'\n' if path.name=='executable-specifications.md' else b'')
  with patch.object(Path,'read_bytes',altered):after=rules.fingerprint(policy)
  self.assertNotEqual(before,after)
 def cfg(self,**workflow):
  return {'checks':[{'name':'unit'},{'name':'migration'}], 'workflow':{'version':1,**workflow}}
 def facts(self,**extra):
  return {'risk':'low','specification_changed':False,'implementation_paths':['src/app.py'], 'affected_documents':['service'],'has_manual_criteria':False,**extra}
 def test_policy_adds_checks_and_checkpoints_without_changing_engine(self):
  policy=rules.load(self.cfg(rules=[{'id':'db-change','when':{'all':[{'fact':'implementation_paths','matches':['src/db/*']},{'not':{'fact':'risk','equals':'low'}}]},'checks':['migration'],'require':['approval','completion_confirmation']}],baseline_checks=['unit']))
  a=rules.decide(policy,self.facts())
  self.assertEqual(a['checks'],['unit']);self.assertFalse(a['approval'])
  b=rules.decide(policy,self.facts(risk='high',implementation_paths=['src/db/model.py']))
  self.assertEqual(b['checks'],['migration','unit']);self.assertTrue(b['approval']);self.assertTrue(b['completion_confirmation'])
 def test_actual_spec_change_always_requires_approval(self):
  policy=rules.load(self.cfg(rules=[]))
  self.assertTrue(rules.decide(policy,self.facts(specification_changed=True))['approval'])
 def test_unknown_or_executable_conditions_cannot_silently_disable_checks(self):
  for condition in [{'eval':'True'},{'fact':'unknown','equals':False},{'fact':'risk','matches':['*']},{'all':[]}]:
   with self.subTest(condition=condition),self.assertRaises(ValueError):
    rules.load(self.cfg(rules=[{'id':'bad','when':condition,'checks':[],'require':[]}]))
 def test_skip_review_and_unknown_check_are_not_settings(self):
  for data in [{'skip_review':True},{'baseline_checks':['missing']},{'limits':{'max_repairs':-1}}, {'rules':[{'id':'bad','when':{'fact':'risk','equals':'high'},'require':['skip_review'],'checks':[]}]}]:
   with self.subTest(data=data),self.assertRaises(ValueError):rules.load(self.cfg(**data))
 def test_policy_input_is_not_mutated_and_missing_facts_fail_closed(self):
  cfg=self.cfg();original=copy.deepcopy(cfg);policy=rules.load(cfg)
  self.assertEqual(cfg,original)
  with self.assertRaises(ValueError):rules.decide(policy,{'risk':'low'})
 def test_condition_type_is_not_python_bool_integer_coercion(self):
  with self.assertRaises(ValueError):rules.load(self.cfg(rules=[{'id':'bad','when':{'fact':'specification_changed','equals':1},'require':['approval'],'checks':[]}]))

if __name__=='__main__':unittest.main()
