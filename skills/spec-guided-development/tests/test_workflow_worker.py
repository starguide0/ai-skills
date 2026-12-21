import json,sys,tempfile,subprocess,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import workflow_worker as worker

class WorkerTests(unittest.TestCase):
 def test_native_cli_schema_does_not_send_unsupported_unique_items(self):
  for schema in (worker.bootstrap_schema(),worker.plan_schema({'documents':[{'path':'spec.json','id':'service'}],'checks':[{'name':'unit'}]})):
   self.assertNotIn('uniqueItems',json.dumps(schema))
 def test_plan_contract_requires_front_specification_assessment(self):
  schema=worker.plan_schema({'documents':[{'path':'spec.json','id':'service'}],'checks':[{'name':'unit'}]})
  plan=schema['properties']['result']['anyOf'][0]
  self.assertIn('spec_check',plan['required'])
  self.assertEqual(plan['properties']['spec_check']['properties']['inspected_paths']['items']['enum'],['spec.json'])
 def test_transport_uses_readonly_explicit_model_and_shared_policy(self):
  with tempfile.TemporaryDirectory() as name:
   root=Path(name)
   def run(argv,**kw):
    self.assertFalse(kw['shell']);self.assertIn('read-only',argv);self.assertIn('gpt-6.1-sol',argv)
    self.assertIn('content_policy',kw['input']);self.assertIn('mandatory specification assessment',kw['input'])
    self.assertIn('specification_language_reference',kw['input'])
    self.assertIn('registration contains additions only',kw['input'])
    Path(argv[argv.index('--output-last-message')+1]).write_text(json.dumps({'result':{'status':'needs_decision','summary':'Need policy','questions':['Choose A or B']}}),encoding='utf-8')
    return subprocess.CompletedProcess(argv,0,'','')
   result=worker.CodexWorker('codex',run)('plan',{}, {'type':'object'}, {'model':'gpt-6.1-sol','effort':'medium','timeout':20},root)
   self.assertEqual(result['status'],'needs_decision')

 def test_strict_structured_output_schemas_require_all_properties(self):
  import codex_review, pipeline, workflow_content_review
  cfg={'documents':[{'path':'spec.json','id':'service'}],'checks':[{'name':'unit'}]}
  schemas=[
   worker.bootstrap_schema(),
   worker.plan_schema(cfg),
   worker.implementation_schema({'src/app.py':'0'*64},['spec.json']),
   worker.verification_review_schema(),
   worker.answer_resolution_schema(['q1']),
   workflow_content_review.schema(),
   codex_review.result_schema(),
   pipeline.repair_schema(),
  ]
  def check(node,loc):
   if isinstance(node,dict):
    if node.get('type')=='object' and 'properties' in node:
     self.assertEqual(set(node.get('required',[])),set(node['properties']),loc)
     self.assertIs(node.get('additionalProperties'),False,loc)
    for k,v in node.items():check(v,loc+'.'+k)
   elif isinstance(node,list):
    for i,v in enumerate(node):check(v,loc+'['+str(i)+']')
  for idx,s in enumerate(schemas):check(s,'schema['+str(idx)+']')

if __name__=='__main__':unittest.main()
