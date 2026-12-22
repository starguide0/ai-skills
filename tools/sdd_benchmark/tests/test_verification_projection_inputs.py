import hashlib,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import langgraph_pilot
import langgraph_verification as verification

class CanonicalInputs(unittest.TestCase):
 def fixture(self):
  temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup);root=Path(temporary.name)
  generated=root/'specs/api.json';generated.parent.mkdir();generated.write_bytes(b'{"id":"api"}\n')
  cfg={'documents':[{'path':'specs/api.json','structured':{'markdown':'docs/api.md'}}]}
  return root,generated,cfg
 def test_author_receives_canonical_spec_original_and_its_digest(self):
  root,path,cfg=self.fixture();rows=verification.canonical_inputs(root,cfg)
  self.assertEqual(rows,[{'path':'specs/api.json','sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'content':path.read_text(encoding='utf-8')}])
 def test_original_is_checked_against_current_review_request_binding(self):
  root,path,cfg=self.fixture()
  with self.assertRaisesRegex(ValueError,'changed'):verification.canonical_inputs(root,cfg,{'specs/api.json':'stale'})
 def test_missing_spec_is_reported_instead_of_inventing_interface(self):
  root,path,cfg=self.fixture();path.unlink()
  with self.assertRaises((ValueError,FileNotFoundError)):verification.canonical_inputs(root,cfg)

if __name__=='__main__':unittest.main()
