import sys
from pathlib import Path
import unittest
import json
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class StructuredPilotBoundaries(unittest.TestCase):
    def test_live_model_transport_receives_phase_schema_and_normalizes(self):
        import structured_pilot as m
        import structured_protocol as p
        runner=object.__new__(m.Pilot)
        runner.args=SimpleNamespace(replay_from=None)
        runner.log=lambda message:None
        runner.calls=[]
        supplied=[]
        def cli(stage,role,prompt,response_schema=None):
            supplied.append(response_schema)
            return {'result':{'kind':'implementation','message':'Done','questions':[],
                              'files':{'service.py':'x=1','tests/test_service.py':'assert True'}}}
        runner.cli=cli
        response=runner.model(5,'implementation','request')
        self.assertEqual(supplied,[p.phase_contract('implementation')['schema']])
        self.assertEqual(set(p.validated_files(response,'implementation')),set(p.CODE_PATHS))

    def test_implementation_cannot_write_any_specification(self):
        import structured_protocol as p
        response = {'kind': 'implementation', 'files': [
            {'path': 'service.py', 'content': 'x=1'},
            {'path': 'specs/service.json', 'content': '{}'}]}
        with self.assertRaises(ValueError):
            p.validated_files(response, 'implementation')

    def test_proposal_requires_all_three_structured_sources(self):
        import structured_protocol as p
        response = {'kind': 'proposal', 'files': [{'path': 'contract.json', 'content': '{}'}]}
        with self.assertRaises(ValueError):
            p.validated_files(response, 'proposal')

    def test_phase_contract_drives_native_schema_and_required_files(self):
        import structured_protocol as p
        contract=p.phase_contract('implementation')
        self.assertEqual(contract['required_paths'],['service.py','tests/test_service.py'])
        edits=contract['schema']['properties']['result']['anyOf'][0]
        self.assertEqual(edits['properties']['files']['required'],contract['required_paths'])
        self.assertEqual(edits['properties']['files']['additionalProperties'],False)
        payload={'result':{'kind':'implementation','message':'Ready','questions':[],
                          'files':{'service.py':'value=1','tests/test_service.py':'assert True'}}}
        self.assertEqual(set(p.validated_files(payload,'implementation')),set(contract['required_paths']))
        del payload['result']['files']['tests/test_service.py']
        with self.assertRaises(ValueError):
            p.validated_files(payload,'implementation')

    def test_phase_question_branch_has_no_edits_and_repair_can_be_partial(self):
        import structured_protocol as p
        question={'result':{'kind':'questions','message':'Choose','questions':['A or B?'],'files':{}}}
        self.assertEqual(p.phase_response(question,'proposal')['files'],[])
        repair={'result':{'kind':'implementation','message':'Fixed','questions':[],
                         'files':{'service.py':None,'tests/test_service.py':'assert True'}}}
        self.assertEqual(p.validated_files(repair,'repair'),{'tests/test_service.py':'assert True'})

    def test_tests_only_repair_and_no_edit_decision(self):
        import structured_protocol as p
        self.assertEqual(list(p.validated_files({'kind':'implementation','files':[
            {'path':'tests/test_service.py','content':'x=1'}]}, 'repair')), ['tests/test_service.py'])
        with self.assertRaises(ValueError):
            p.validated_files({'kind':'needs_decision','files':[
                {'path':'service.py','content':'x=1'}]}, 'repair')

    def test_core_oracles_cover_stage_policy_and_preserve_fixed_input_meaning(self):
        import structured_protocol as p
        cases1=p.core_cases('payment', 1)
        cases2=p.core_cases('payment', 2)
        self.assertEqual(cases1[0]['inputs'], cases2[0]['inputs'])
        self.assertEqual(cases1[0]['expected']['fee'], 0)
        self.assertGreater(cases2[0]['expected']['fee'], 0)
        self.assertTrue(p.core_cases('inventory', 8))
        self.assertTrue(p.core_cases('collaboration', 8))

    def test_domain_results_accept_sdd_bounded_text_output(self):
        import structured_protocol as p
        value={'results':{'behavior':{'status':'pass'}}}
        self.assertEqual(p.domain_results({'text':json.dumps(value),'truncated':False}),value['results'])
        self.assertEqual(p.domain_results(json.dumps(value)),value['results'])
        with self.assertRaises(ValueError):
            p.domain_results({'text':json.dumps(value),'truncated':True})

    def test_final_activity_state_is_persisted_before_sdd_verification(self):
        import structured_pilot as module
        with tempfile.TemporaryDirectory() as name:
            runner=object.__new__(module.Pilot)
            runner.project=Path(name)/'project'
            runner.root=Path(name)
            runner.domain='payment'
            runner.project.mkdir()
            (runner.project/'data').mkdir()
            module.save(runner.project/'data/state.json',{})
            runner.assert_approved=lambda:None
            runner.tool=lambda *a,**k:{'exit_code':0,'result':{}}
            def verify(*a,**k):
                self.assertEqual(json.loads((runner.project/'data/state.json').read_text()),{'cash':1000})
                return {'exit_code':0,'result':{'results':[{'name':'domain-contract',
                    'stdout':json.dumps({'results':{'behavior':{'status':'pass'}}})}]}}
            runner.sdd=verify
            suite=SimpleNamespace(STAGES=[{'activities':[]}],evaluate=lambda *a:{'behavior':{'status':'pass'}})
            with patch.object(module.series,'suite',return_value=suite), patch.object(module.series,'invoke',
                    return_value={'state':{'cash':1000},'results':[{'ok':True,'value':{}}]}):
                result,after=runner.checks(1,{})
            self.assertTrue(result['passed'])
            self.assertEqual(after,{'cash':1000})

    def test_handoff_uses_native_schema_and_returns_checker_feedback_once(self):
        import structured_pilot as module
        import project_context
        import spec_ir
        # A self-contained fixture mirrors the observed scoped-reference failure.
        with tempfile.TemporaryDirectory() as name:
            root=Path(name); project=root/'project'; (project/'specs').mkdir(parents=True)
            sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'skills/spec-guided-development/tests'))
            from test_project_context import knowledge_spec
            spec=knowledge_spec()
            decision=spec['knowledge']['decisions'][0]
            decision['id']='stage-1'
            decision['applies_to'].append('concept:available-capacity')
            spec['knowledge']['concepts'][0]['id']='service-policy'
            decision['applies_to'][-1]='concept:service-policy'
            decision['rationale']=module.protocol.REASONS['inventory'][0]
            module.save(project/'specs/service.json',spec)
            packet=project_context.query(spec,'concept:service-policy',project)
            correct={'target':packet['target'],'spec_sha256':spec_ir.spec_hash(spec),'answer':'Recorded reason',
                'rule_ids':[],'decision_ids':['stage-1'],'source_ids':['approved-request'],
                'rationale':decision['rationale'],'unknown':False,'evidence_status':'declared',
                'can_implement':True,'citations':['#/knowledge/concepts/0','#/knowledge/decisions/0','#/knowledge/sources/0']}
            wrong={**correct,'rule_ids':['capacity']}
            runner=object.__new__(module.Pilot); runner.root=root;runner.project=project;runner.domain='inventory'
            received=[]
            def model(stage,role,prompt,response_schema=None):
                received.append((prompt,response_schema))
                return wrong if len(received)==1 else correct
            runner.model=model
            row={}
            runner.handoff(2,row)
            self.assertEqual(len(received),2)
            self.assertEqual(received[0][1],packet['answer_contract']['schema'])
            self.assertIn('allowed=[]',received[1][0])
            self.assertFalse(row['handoff']['attempts'][0]['check']['valid'])
            self.assertTrue(row['handoff']['check']['valid'])

    def test_handoff_stops_after_two_invalid_answers(self):
        # Reuse the observed no-knowledge shape; no actual model invocation.
        import structured_pilot as module
        with tempfile.TemporaryDirectory() as name:
            runner=object.__new__(module.Pilot); runner.root=Path(name);runner.project=Path(name)/'project';runner.domain='inventory'
            (runner.project/'specs').mkdir(parents=True)
            module.save(runner.project/'specs/service.json',{'version':1,'id':'sample','title':'Sample',
                'inputs':{},'rules':[{'id':'known','kind':'constraint','title':'Known','depends_on':[],'assert':True}],
                'knowledge':{'sources':[],'concepts':[{'id':'service-policy','title':'Unknown','status':'unresolved',
                'meaning':'Unknown policy','inputs':[],'source_refs':[]}],'decisions':[],'open_questions':[]}})
            calls=[]
            runner.model=lambda *a,**k:calls.append(k) or {}
            row={}
            with self.assertRaisesRegex(RuntimeError,'handoff failed'):
                runner.handoff(2,row)
            self.assertEqual(len(calls),2)
            self.assertEqual(len(row['handoff']['attempts']),2)

    def test_model_passes_handoff_schema_to_the_actual_cli_argument(self):
        import structured_pilot as module
        import argparse
        with tempfile.TemporaryDirectory() as name:
            runner=object.__new__(module.Pilot);runner.root=Path(name);runner.domain='inventory'
            runner.calls=[];runner.reused=set();runner.result={'calls':runner.calls}
            runner.args=argparse.Namespace(max_calls=2,max_tokens=0,timeout=10,replay_from=None,codex=Path('mock-codex'))
            schema={'type':'object','properties':{'ok':{'type':'boolean'}},'required':['ok'],'additionalProperties':False}
            seen=[]
            def invoke(argv,**kwargs):
                seen.append(json.loads(Path(argv[argv.index('--output-schema')+1]).read_text()))
                Path(argv[argv.index('-o')+1]).write_text('{"ok":true}')
                return SimpleNamespace(stdout='',stderr='',returncode=0)
            with patch.object(module.payment_pilot,'run',side_effect=invoke):
                answer=runner.model(2,'handoff','request',response_schema=schema)
            self.assertEqual(answer,{'ok':True})
            self.assertEqual(seen,[schema])

    def test_handoff_context_change_stops_without_retry(self):
        import structured_pilot as module
        with tempfile.TemporaryDirectory() as name:
            runner=object.__new__(module.Pilot);runner.root=Path(name);runner.project=Path(name)/'project';runner.domain='inventory'
            (runner.project/'specs').mkdir(parents=True)
            spec={'version':1,'id':'sample','title':'Before','inputs':{},
                'rules':[{'id':'known','kind':'constraint','title':'Known','depends_on':[],'assert':True}],
                'knowledge':{'sources':[],'concepts':[{'id':'service-policy','title':'Unknown','status':'unresolved',
                'meaning':'Unknown policy','inputs':[],'source_refs':[]}],'decisions':[],'open_questions':[]}}
            module.save(runner.project/'specs/service.json',spec)
            calls=[]
            def respond(*a,**k):
                calls.append(1);spec['title']='After';module.save(runner.project/'specs/service.json',spec);return {}
            runner.model=respond
            row={}
            with self.assertRaisesRegex(RuntimeError,'context changed'):
                runner.handoff(2,row)
            self.assertEqual(len(calls),1)
            self.assertTrue(row['handoff']['context_changed'])


if __name__ == '__main__':
    unittest.main()
