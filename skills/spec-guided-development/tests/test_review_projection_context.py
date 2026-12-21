import json,sys,unittest
from pathlib import Path
import test_sdd
sys.path.insert(0,str(test_sdd.SCRIPT.parent))
import spec_artifacts

class ProjectionContextTests(unittest.TestCase):
 def test_registered_generated_python_is_supplied_even_for_unaffected_owner(self):
  f=test_sdd.WorkflowTests();f.setUp();self.addCleanup(f.doCleanups)
  spec={'version':1,'id':'architecture','title':'Architecture','inputs':{},'rules':[{'id':'boundary','title':'Local implementation',
        'kind':'review','description':'Implementation stays local','depends_on':[]}]}
  f.put('specs/architecture.json',json.dumps(spec));spec_artifacts.generate(f.root,spec,'docs/architecture.md','generated/architecture.py')
  f.config['documents'].append({'id':'architecture','path':'specs/architecture.json','kind':'architecture','depends_on':[],
   'code':['generated/architecture.py'],'tests':[],'structured':{'markdown':'docs/architecture.md','python':'generated/architecture.py'}})
  f.save_config();f.prepare();f.approve();f.cli('verify','--change','retention','--run')
  request=f.cli('request-review','--change','retention')['review_request']
  self.assertIn('generated/architecture.py',request['inputs'])
  self.assertNotIn('docs/architecture.md',request['inputs'])

if __name__=='__main__':unittest.main()
