import sys,unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import workflow

class EventTests(unittest.TestCase):
 def test_explicit_answer_and_approval_events_use_guarded_controller_methods(self):
  for event,method,args in [
   ({'event':'workflow-answer','id':'task','token':'t','answer':'A','evidence':'user:1'},'answer',('task','t','A','user:1')),
   ({'event':'workflow-approve','id':'task','token':'t','evidence':'user:2','accepted_changes':['c']},'approve',('task','t','user:2',['c'])),
   ({'event':'workflow-confirm','id':'task','token':'t','evidence':'user:3'},'confirm',('task','t','user:3'))]:
   engine=Mock();engine.advance.return_value={'phase':'running'}
   self.assertEqual(workflow.handle_event(engine,event),{'phase':'running'})
   getattr(engine,method).assert_called_once_with(*args);engine.advance.assert_called_once_with('task')
 def test_plain_request_and_unrecognised_events_do_not_dispatch_workers(self):
  for name in ['request','Stop','PreToolUse','approve','unexpected']:
   engine=Mock();self.assertEqual(workflow.handle_event(engine,{'event':name})['next_action'],'ignored_event')
   self.assertFalse(engine.method_calls)

if __name__=='__main__':unittest.main()
