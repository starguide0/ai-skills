# Content classification and canonical ownership

Read [content-policy](../assets/content-policy.json) before proposing or reviewing normative content. It owns the category definitions and consolidation requirements. Classify by the rule's subject, reader and controlled decision; a category label does not establish correct meaning.

## Lifecycle

1. Locate the current definition and relevant consumers before drafting. Keep distinct subjects, conditions, exceptions and outcomes distinct. Resolve competing definitions before dependent work.
2. Run the candidate content audit before consent. Fix structural errors and review possible shared definitions. Present intentional consolidations, changed references and any changed meaning in the approval scope.
3. `sdd.py prepare` and `record-approval` audit the full registered JSON set with all proposed replacements installed in a virtual candidate view. They reject errors before canonical writes. Approval binds the report, auditor implementation and shared policy. Changes require a fresh approval.
4. The separate reviewer receives `content_audit` and the shared policy. Inspect actual clauses for placement and semantic duplication, including unlabelled prose and differently worded rules. Unresolved competing authorities cannot pass review.

The content tool does not modify, merge or delete project information. Do not suppress an error by deleting a rule without preserving its scope, reason, evidence and applicable approval.

## Normative collections

Default collections are `rules`, `invariants` and each operation's `constraints`. Decision history, evidence, examples, generated human views and ordered executable cases are not scanned as duplicate definitions. Custom project collections can be registered on the owning document:

```json
{"id":"stock-policy","path":"specs/stock-policy.json","kind":"behavior",
 "depends_on":[],"code":["src/*"],"tests":["tests/*"],
 "content_sections":["/requirements"]}
```

A collection can be an array or an object keyed by stable record IDs. Prefer stable named records for shared declarative definitions. `content_sections` contains JSON pointers to collections; it does not invent a new project-wide document structure. Create a separate owner only when it has independently maintained content.

Existing document kinds map to categories in content-policy. A custom kind may declare `content_categories` using that taxonomy. Workflow has a separate owner and cannot be mixed with service categories. A new declarative clause may declare its category:

```json
{"requirements":{"no-negative-stock":{
  "category":"business-rule","text":"Available stock cannot be negative."
}}}
```

These declarative records do not extend the strict executable `sdd-ir/1` rule schema. Use that language's existing rule IDs, expressions and `depends_on` for executable rules.

## Shared references

Consumers refer to a definition instead of restating it:

```json
{"operations":[{"id":"reserve","constraints":[
  {"$ref":"stock-policy.json#/requirements/no-negative-stock"}
]}]}
```

The URI is relative to the referring JSON file, with a JSON pointer fragment. The target must be a normative record in a registered JSON owner. The referring document declares the target's document ID in `depends_on` (a declared transitive dependency also covers it). Local references and reference chains are supported; cycles and references to unregistered files, human views, remote URLs or arbitrary notes reject. Workflow references cannot be used to insert workflow rules into service invariants. References contain only `$ref`; changed constraints get their own approved definition rather than overriding a shared reference invisibly.

Array pointers remain positional. If consolidation or reordering changes a target, update and inspect its consumers in the same proposed change. A valid pointer alone does not prove it still addresses the intended rule.

## Commands and result

```text
python <scripts>/spec_content.py --root <project>
python <scripts>/spec_content.py --root <project> --candidate specs/stock-policy.json=.sdd/changes/stock/draft.json
```

Repeat `--candidate` for simultaneous replacements. Candidate files are read under their canonical owner paths so references resolve against the proposed project, not the old disk version. The coordinator runs this; the user continues making natural-language requests.

- `errors`: exact duplicate definitions in one collection, incompatible declared categories, invalid targets, missing document dependencies or reference cycles. These block preparation/approval.
- `review_candidates`: identical text across scopes/owners, or nonidentical records containing the same text. Different scopes may be legitimate; inspect before sharing a definition. These are not automatic merge instructions.
- `mechanically_valid`: no errors detected by these structural checks. Exit code zero has the same limited meaning.
- `semantic_review_required`: always true. Untyped workflow sentences, paraphrases, hidden exceptions and completeness still require the proposal/review assessment.

Exact equality preserves whitespace and literals. Repeated references, source evidence, historical records and generated outputs do not become competing rule definitions. Category declarations and exact comparison are checked deterministically; semantic category selection and equivalence are AI/human judgments.
