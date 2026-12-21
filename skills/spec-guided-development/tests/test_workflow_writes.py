import sys,unittest
from unittest.mock import patch
import test_sdd
sys.path.insert(0,str(test_sdd.SCRIPT.parent))
import pipeline,sdd

class InitialWriteTests(unittest.TestCase):
 def setUp(self):
  self.f=test_sdd.WorkflowTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
  self.f.prepare();self.f.approve();self.root=self.f.root.resolve()
 def context(self,paths):
  state,assessment,allowed=pipeline.implementation_context(self.root,'retention',paths)
  return {'snapshot':assessment['snapshot'],'binding':state['approval']['binding']},allowed
 def test_initial_batch_can_create_declared_source_and_test_files(self):
  paths=['src/app.py','tests/new_test.py'];base,allowed=self.context(paths)
  proposal={'status':'implementation','edits':[{'path':p,'before_sha256':allowed[p],'content':v} for p,v in zip(paths,['value=2\n','assert True\n'])]}
  self.assertEqual(pipeline.apply_implementation(self.root,'retention',base,paths,proposal),paths)
  self.assertTrue((self.root/paths[1]).is_file())
 def test_no_writes_when_one_new_file_has_invalid_syntax(self):
  paths=['src/app.py','tests/new_test.py'];base,allowed=self.context(paths)
  proposal={'status':'implementation','edits':[{'path':p,'before_sha256':allowed[p],'content':v} for p,v in zip(paths,['value=2\n','def ('])]}
  old=(self.root/'src/app.py').read_bytes()
  with self.assertRaisesRegex(ValueError,'syntax'):pipeline.apply_implementation(self.root,'retention',base,paths,proposal)
  self.assertEqual((self.root/'src/app.py').read_bytes(),old);self.assertFalse((self.root/paths[1]).exists())
 def test_external_edit_during_temp_preparation_is_not_overwritten(self):
  base,allowed=self.context(['src/app.py']);proposal={'status':'implementation','edits':[{'path':'src/app.py','before_sha256':allowed['src/app.py'],'content':'value=2\n'}]}
  original=pipeline.tempfile.NamedTemporaryFile
  def temp(*args,**kw):
   self.f.put('src/app.py','external=99\n');return original(*args,**kw)
  with patch.object(pipeline.tempfile,'NamedTemporaryFile',side_effect=temp):
   with self.assertRaises(ValueError):pipeline.apply_implementation(self.root,'retention',base,['src/app.py'],proposal)
  self.assertEqual((self.root/'src/app.py').read_text(),'external=99\n')
 def test_untracked_ignored_source_cannot_escape_review_inventory(self):
  self.f.put('.gitignore','src/ignored.py\n')
  with self.assertRaises(ValueError):self.context(['src/ignored.py'])
 def test_source_versions_and_protected_paths_cannot_be_bypassed(self):
  for path in ['policy.md','.sdd/config.json','AGENTS.md','outside.py','../escape.py']:
   with self.subTest(path=path),self.assertRaises(ValueError):self.context([path])
  base,allowed=self.context(['src/app.py']);self.f.put('src/app.py','external=1\n')
  proposal={'status':'implementation','edits':[{'path':'src/app.py','before_sha256':allowed['src/app.py'],'content':'value=2\n'}]}
  with self.assertRaises(ValueError):pipeline.apply_implementation(self.root,'retention',base,['src/app.py'],proposal)
  self.assertEqual((self.root/'src/app.py').read_text(),'external=1\n')

if __name__=='__main__':unittest.main()
