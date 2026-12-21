import hashlib,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import langgraph_pilot
import langgraph_verification as verification

class ProjectionInputs(unittest.TestCase):
 def fixture(self):
  temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup);root=Path(temporary.name)
  generated=root/'generated/api.py';generated.parent.mkdir();generated.write_bytes(b'def evaluate(inputs):\n    return {"results": {"policy": "chosen"}}\n')
  cfg={'documents':[{'structured':{'python':'generated/api.py'}}]}
  return root,generated,cfg
 def test_author_receives_generated_module_original_and_its_digest(self):
  root,path,cfg=self.fixture();rows=verification.projection_inputs(root,cfg)
  self.assertEqual(rows,[{'path':'generated/api.py','sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'content':path.read_text(encoding='utf-8')}])
 def test_original_is_checked_against_current_review_request_binding(self):
  root,path,cfg=self.fixture()
  with self.assertRaisesRegex(ValueError,'changed'):verification.projection_inputs(root,cfg,{'generated/api.py':'stale'})
 def test_missing_projection_is_reported_instead_of_inventing_interface(self):
  root,path,cfg=self.fixture();path.unlink()
  with self.assertRaises((ValueError,FileNotFoundError)):verification.projection_inputs(root,cfg)

if __name__=='__main__':unittest.main()
