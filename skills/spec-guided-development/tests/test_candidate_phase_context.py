import json,subprocess,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import workflow_worker

class CandidatePhaseContext(unittest.TestCase):
 def test_specialized_candidate_reviewer_receives_shared_phase_semantics(self):
  with tempfile.TemporaryDirectory() as temporary:
   def native(argv,**kwargs):
    prompt=kwargs['input'];policy=json.loads(prompt.split('\nPOLICY:\n',1)[1].split('\nCONTEXT:\n',1)[0])
    self.assertIn('phase',policy);self.assertIn('candidate_semantics',policy)
    self.assertIn('post-approval',str(policy['candidate_semantics']))
    Path(argv[argv.index('--output-last-message')+1]).write_text(json.dumps({'result':{'verdict':'pass','classifications':[],'findings':[]}}),encoding='utf-8')
    return subprocess.CompletedProcess(argv,0,'','')
   workflow_worker.CodexWorker('codex',native)('plan',{'task':'candidate_content_review'},
     {'type':'object'},{'model':'gpt-6.1-sol','effort':'medium','timeout':10},Path(temporary))

if __name__=='__main__':unittest.main()
