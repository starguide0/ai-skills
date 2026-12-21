import copy,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import langgraph_pilot
import langgraph_verification as evidence

class EvidenceTests(unittest.TestCase):
 def test_additional_checks_preserve_existing_assertions_and_source_binding(self):
  old={'script':'assert original_condition','source_sha256':'code','canonical_hashes':{'spec.json':'spec'},'unresolved':[]}
  saved=copy.deepcopy(old);reply={'action':'append_checks','additional_script':'assert additional_condition',
    'reason':'Missing mixed-state failure coverage','criterion_ids':['preserve'],'unresolved':[]}
  result=evidence.append_assertions(old,reply,9)
  self.assertEqual(old,saved);self.assertEqual(result['script'],old['script'])
  self.assertEqual(result['source_sha256'],'code');self.assertEqual(result['canonical_hashes'],old['canonical_hashes'])
  self.assertEqual(result['extensions'][0]['script'],reply['additional_script'])
 def test_unknown_policy_does_not_turn_into_a_test_expectation(self):
  with self.assertRaises(ValueError):evidence.append_assertions({'script':'assert True'},
    {'action':'needs_policy','additional_script':'assert invented_rule','unresolved':['Missing actual policy']},1)
