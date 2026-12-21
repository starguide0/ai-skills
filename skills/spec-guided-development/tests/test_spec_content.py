import json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import spec_content as content

class ContentTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
 def doc(self,name,value,kind='api-contract',deps=(),**extra):
  p=self.root/('specs/'+name+'.json');p.parent.mkdir(exist_ok=True);p.write_text(json.dumps(value),encoding='utf-8')
  return {'id':name,'path':'specs/'+name+'.json','kind':kind,'depends_on':list(deps),**extra}
 def audit(self,*docs,**kw): return content.audit(self.root,{'documents':list(docs)},**kw)
 def test_exact_same_scope_duplicate_blocks_but_literal_whitespace_is_preserved(self):
  d=self.doc('a',{'invariants':['A  B','A B','A  B']})
  r=self.audit(d);self.assertEqual([e['code'] for e in r['errors']],['duplicate-definition'])
 def test_cross_scope_copies_require_review_and_are_not_automatically_merged(self):
  d=self.doc('a',{'invariants':['Never lose stock'],'operations':[{'id':'ship','constraints':['Never lose stock']}]})
  r=self.audit(d);self.assertFalse(r['errors']);self.assertEqual(len(r['review_candidates']),1)
 def test_workflow_classification_is_rejected_in_behavior_owner(self):
  d=self.doc('a',{'invariants':[{'category':'workflow','text':'Require an approval before editing'}]},kind='behavior')
  self.assertIn('misclassified-content',[e['code'] for e in self.audit(d)['errors']])
 def test_valid_workflow_owner_and_business_reference(self):
  w=self.doc('workflow',{'invariants':[{'category':'workflow','text':'Ask before deployment'}]},kind='workflow')
  a=self.doc('a',{'invariants':['Keep stock nonnegative']})
  b=self.doc('b',{'invariants':[{'$ref':'a.json#/invariants/0'}]},deps=['a'])
  self.assertFalse(self.audit(w,a,b)['errors'])
 def test_reference_requires_registered_normative_target_and_dependency(self):
  a=self.doc('a',{'invariants':['Keep stock nonnegative'],'note':'not authority'})
  for ref,code in [('a.json#/invariants/0','undeclared-dependency'),('a.json#/note','non-normative-target'),
                   ('missing.json#/invariants/0','unknown-reference'),('https://example.test/x','invalid-reference')]:
   b=self.doc('b',{'invariants':[{'$ref':ref}]})
   self.assertIn(code,[e['code'] for e in self.audit(a,b)['errors']])
 def test_reference_cycles_and_workflow_reference_cannot_bypass_classification(self):
  a=self.doc('a',{'invariants':[{'$ref':'#/invariants/1'},{'$ref':'#/invariants/0'}]})
  self.assertIn('reference-cycle',[e['code'] for e in self.audit(a)['errors']])
  w=self.doc('w',{'invariants':['Ask before editing']},kind='workflow')
  b=self.doc('b',{'invariants':[{'$ref':'w.json#/invariants/0'}]},deps=['w'])
  self.assertIn('misclassified-reference',[e['code'] for e in self.audit(w,b)['errors']])
 def test_candidate_references_resolve_to_other_candidate_not_old_canonical(self):
  a=self.doc('a',{'invariants':['Keep stock nonnegative']})
  b=self.doc('b',{'invariants':[{'$ref':'a.json#/invariants/0'}]},deps=['a'])
  (self.root/'draft.json').write_text(json.dumps({'invariants':[]}),encoding='utf-8')
  r=self.audit(a,b,overrides={'specs/a.json':'draft.json'})
  self.assertIn('non-normative-target',[e['code'] for e in r['errors']])
 def test_history_and_generated_projections_are_not_duplicate_definitions(self):
  a=self.doc('a',{'invariants':['Keep stock nonnegative'],'knowledge':{'decisions':[{'statement':'Keep stock nonnegative'}]}})
  r=self.audit(a);self.assertFalse(r['errors']);self.assertFalse(r['review_candidates'])
 def test_named_definitions_allow_stable_pointer_and_repeated_references(self):
  a=self.doc('a',{'requirements':{'no-negative':{'category':'business-rule','text':'Keep stock nonnegative'}}},
             kind='behavior',content_sections=['/requirements'])
  b=self.doc('b',{'invariants':[{'$ref':'a.json#/requirements/no-negative'}]*2},deps=['a'])
  self.assertFalse(self.audit(a,b)['errors'])
 def test_known_owner_cannot_override_its_category_to_workflow(self):
  a=self.doc('a',{'invariants':[{'category':'workflow','text':'Ask before editing'}]},content_categories=['workflow'])
  with self.assertRaises(ValueError): self.audit(a)
 def test_invalid_explicit_category_is_not_treated_as_unlabelled(self):
  a=self.doc('a',{'invariants':[{'category':None,'text':'Keep stock nonnegative'}]})
  self.assertIn('misclassified-content',[e['code'] for e in self.audit(a)['errors']])
 def test_in_memory_proposal_matches_file_candidate_checks(self):
  a=self.doc('a',{'invariants':['Keep stock nonnegative']})
  r=self.audit(a,candidate_values={a['path']:{'invariants':['Keep stock nonnegative']*2}})
  self.assertIn('duplicate-definition',[e['code'] for e in r['errors']])
 def test_unlabelled_prose_still_requires_semantic_review(self):
  a=self.doc('a',{'invariants':['Follow the release approval procedure']})
  r=self.audit(a);self.assertTrue(r['mechanically_valid'])
  self.assertTrue(r['semantic_review_required']);self.assertEqual(r['explicitly_classified_units'],0)
 def test_custom_section_and_scope_are_not_guessed_from_arbitrary_strings(self):
  a=self.doc('a',{'requirements':['Same','Same'],'notes':['Same','Same']},content_sections=['/requirements'])
  r=self.audit(a);self.assertEqual(len(r['errors']),1)

if __name__=='__main__':unittest.main()
