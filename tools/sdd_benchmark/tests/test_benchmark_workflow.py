import json,sys,unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.append(str(Path(__file__).resolve().parents[3]/'skills/spec-guided-development/tests'))
import test_workflow as base
sys.path.insert(0,str(base.test_sdd.SCRIPT.parent))
import workflow
from langgraph_workflow import BenchmarkWorkflow

class VerificationPreparation(unittest.TestCase):
 setUp=base.WorkflowTests.setUp
 worker=base.WorkflowTests.worker
 review=base.WorkflowTests.review
 def configure(self):
  self.f.put('.sdd/runtime/fixture.json','{"ready":false}')
  self.f.config['checks'][0]['argv']=[sys.executable,'-c',"import json,runpy; assert runpy.run_path('src/app.py')['value']==2; assert json.load(open('.sdd/runtime/fixture.json'))['ready']"]
  self.f.save_config()
 def test_preparation_runs_at_batch_boundary_before_real_checks(self):
  self.configure();seen=[]
  def prepare(args):
   seen.append((self.root/'src/app.py').read_text());self.f.put('.sdd/runtime/fixture.json','{"ready":true}')
  w=BenchmarkWorkflow(self.root,worker=self.worker,review=self.review,prepare_verification=prepare)
  w.start('prepared','Implement value two','fixture:request');result=w.advance('prepared')
  self.assertTrue(result['completion_current'],result);self.assertEqual(seen,['value=2\n'])
 def test_preparation_cannot_modify_source_or_canonical_inputs(self):
  def prepare(args):self.f.put('policy.md','An unapproved changed policy')
  w=BenchmarkWorkflow(self.root,worker=self.worker,review=self.review,prepare_verification=prepare)
  w.start('bad-prepare','Implement value two','fixture:request');result=w.advance('bad-prepare')
  self.assertEqual(result['phase'],'blocked');self.assertIn('protected',result['error'])
 def test_preparer_result_cannot_substitute_for_passing_checks(self):
  self.configure();repair=Mock(return_value={'status':'needs_decision','summary':'A real check still failed'})
  w=BenchmarkWorkflow(self.root,worker=self.worker,review=self.review,repair=repair,prepare_verification=lambda args:{'passed':True})
  w.start('no-shortcut','Implement value two','fixture:request');result=w.advance('no-shortcut')
  self.assertFalse(result['completion_current']);repair.assert_called_once()
 def test_core_workflow_excludes_benchmark_preparation(self):
  with self.assertRaises(TypeError):
   workflow.Workflow(self.root,prepare_verification=Mock())

if __name__=='__main__':unittest.main()
