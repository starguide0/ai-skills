import json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import langgraph_pilot as p

class OriginalScenarioClarification(unittest.TestCase):
 def test_inventory_contract_is_clarified_without_changing_original_requests_or_answers(self):
  with tempfile.TemporaryDirectory() as temporary:
   root=Path(temporary)/'run';original=json.dumps(p.series.suite('inventory').STAGES,sort_keys=True);p.prepare(root)
   old=p.process_runner.run;self.addCleanup(setattr,p.process_runner,'run',old)
   b=p.Bridge(root,'inventory');stage=p.series.suite('inventory').STAGES[0];request=b.request(stage)
   self.assertIn(stage['request'],request);self.assertIn('nonnegative integer',request)
   self.assertNotIn('예약 여부(true/false)',request)
   self.assertEqual(json.dumps(p.series.suite('inventory').STAGES,sort_keys=True),original)
   self.assertEqual(b.freeze['parent_clarifications'],{})
   self.assertIn('benchmark-author',b.freeze['scenario_clarifications']['inventory']['reference'])

if __name__=='__main__':unittest.main()
