import sys,unittest
from pathlib import Path
from unittest.mock import Mock
import test_workflow as base
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import workflow_worker

class VerificationOnlyTests(unittest.TestCase):
 setUp=base.WorkflowTests.setUp
 worker=base.WorkflowTests.worker
 engine=base.WorkflowTests.engine
 review=base.WorkflowTests.review
 def response(self,context):
  return {'status':'verification_only','summary':'Verify the existing implementation against approved criteria',
          'inspected_paths':['policy.md','ui.md'],'edits':[]}
 def test_existing_correct_implementation_runs_checks_and_review_without_edit(self):
  self.f.put('src/app.py','value = 2\n');self.impl_fn=self.response
  before=(self.root/'src/app.py').read_bytes();w=self.engine();w.start('check-current','Verify value two','user:request')
  result=w.advance('check-current')
  self.assertTrue(result['completion_current'],result);self.assertEqual((self.root/'src/app.py').read_bytes(),before)
  state=base.sdd.read_json(base.sdd.state_path(self.root,'check-current'))
  self.assertTrue(state['verification']['passed']);self.assertEqual(state['review_result']['verdict'],'pass')
 def test_verification_only_cannot_skip_failing_registered_check(self):
  self.impl_fn=self.response;repair=Mock(return_value={'status':'needs_decision','summary':'Cannot meet approved requirement'})
  w=self.engine(repair=repair);w.start('wrong-current','Verify value two','user:request');result=w.advance('wrong-current')
  self.assertFalse(result['completion_current']);repair.assert_called_once()
  state=self.f.cli('status','--change','wrong-current');self.assertFalse(state['mechanically_ready'])
  self.assertEqual((self.root/'src/app.py').read_text(),'value = 1\n')
 def test_uncreated_file_cannot_be_reported_as_already_implemented(self):
  self.plan['implementation_paths']=['src/new.py'];self.impl_fn=self.response
  w=self.engine();w.start('missing-current','Add a new implementation','user:request');result=w.advance('missing-current')
  self.assertEqual(result['phase'],'blocked');self.assertIn('existing',result['error'])
  self.assertFalse((self.root/'src/new.py').exists())

if __name__=='__main__':unittest.main()
