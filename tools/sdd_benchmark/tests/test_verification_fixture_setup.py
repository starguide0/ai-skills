import hashlib,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import langgraph_checks as checks
import langgraph_pilot

class FixtureSetup(unittest.TestCase):
 def test_setup_can_be_added_without_changing_any_original_assertion(self):
  source="state = {'direct': True, 'team': True}\ndef member(value):\n    state['team'] = value\ndef revoke():\n    state['direct'] = False\ndef permitted():\n    return state['direct'] or state['team']\nmember(False)\nassert not permitted()\n"
  saved=source
  with self.assertRaises(AssertionError):exec(source,{}) # Trusted unit fixture, never candidate application code.
  rendered=checks.fixture_script({'script':source,'fixture_insertions':[{'before_line':9,'code':'assert permitted()\nrevoke()\n'}]})
  namespace={};exec(rendered,namespace)
  self.assertEqual(source,saved);self.assertFalse(namespace['state']['direct'])
  self.assertIn('assert not permitted()',rendered)
 def test_insertions_cannot_replace_helpers_or_skip_original_assertions(self):
  source='def valid():\n    return True\nassert valid()\n'
  for code in ('valid = lambda: True','def valid():\n    return True','raise SystemExit(0)','exit(0)','exec("pass")','assert (valid := lambda: True)'):
   with self.subTest(code=code),self.assertRaises(ValueError):checks.fixture_script({'script':source,'fixture_insertions':[{'before_line':3,'code':code}]})
 def test_insertions_must_use_original_top_level_locations(self):
  source='def valid():\n    return True\nassert valid()\n'
  for line in (2,0,999,True):
   with self.subTest(line=line),self.assertRaises(ValueError):checks.fixture_script({'script':source,'fixture_insertions':[{'before_line':line,'code':'assert valid()'}]})
 def test_failure_diagnostics_do_not_repeat_registered_script_source(self):
  with tempfile.TemporaryDirectory() as temporary:
   root=Path(temporary);(root/'service.py').write_text('raise RuntimeError("never import on host")',encoding='utf-8')
   langgraph_pilot.save(root/'.sdd/config.json',{'documents':[]})
   langgraph_pilot.save(root/'.sdd/runtime/semantic-probe.json',{'source_sha256':langgraph_pilot.digest(root/'service.py'),
    'canonical_hashes':{},'unresolved':[],'script':'# source already present in registered metadata\n'*1000+'assert False'})
   with patch.object(checks,'execute_probe',return_value={'exit_code':1,'stdout':'','stderr':'ASSERTION_FAILURE_LOCATION'}):value=checks.semantic_probe(root)
   encoded=json.dumps(value);self.assertLess(len(encoded),16384)
   self.assertIn('ASSERTION_FAILURE_LOCATION',encoded);self.assertNotIn('# source already present',encoded)
 def test_byte_artifact_comparison_support_preserves_json_type_checks(self):
  helper='import json\ndef expect(actual, expected):\n    assert json.dumps(actual, sort_keys=True, allow_nan=False) == json.dumps(expected, sort_keys=True, allow_nan=False), (actual, expected)\n'
  self.assertEqual(checks.comparison_helpers(helper),['expect'])
  source=helper+'expect(b"original", b"original")\n'
  with self.assertRaises(TypeError):exec(source,{})
  code=checks.fixture_script({'script':source,'byte_comparators':['expect']});exec(code,{})
  self.assertIn(helper.splitlines()[2],code)
  for tail in ('expect(True, 1)','expect(b"changed", b"original")'):
   code=checks.fixture_script({'script':helper+tail,'byte_comparators':['expect']})
   with self.assertRaises(AssertionError):exec(code,{})
 def test_byte_support_cannot_replace_arbitrary_test_functions(self):
  source='def assert_business(actual, expected):\n    assert actual > expected\nassert_business(2,1)\n'
  with self.assertRaises(ValueError):checks.fixture_script({'script':source,'byte_comparators':['assert_business']})
 def test_failure_location_keeps_call_site_and_final_assertion(self):
  import subprocess
  source='\n'.join('line_'+str(i) for i in range(1,11))
  stderr='File "<string>", line 9, in <module>\nFile "<string>", line 4, in helper\nFile "<string>", line 3, in expect\nAssertionError: bad\n'
  with patch.object(checks.subprocess,'run',return_value=subprocess.CompletedProcess([],1,'',stderr)):
   result=checks.execute_probe(Path('.'),source)
  self.assertEqual([x['line'] for x in result['failure_source']],[9,3])

if __name__=='__main__':unittest.main()
