# Executable specifications (sdd-ir/1 and sdd-ir/2)

Use structured sources for managed service rules. When adopting existing materials, transfer their needed meanings, rules, reasons and evidence into explicit owners and verify the transfer before retiring the old authority. Read authoritative JSON for rules; generated Markdown is a human projection, including approval previews. Existing executable domain contracts may be linked without rewriting their semantics.

## Ownership and boundaries

- The proposal agent edits candidate JSON and explains unresolved choices. Do not turn a free-text description into an executable rule without resolving its meaning.
- The coordinator creates the exact Markdown preview with `spec_tool.py preview`, presents it and obtains applicable human approval. The plan binds both candidate bytes and preview bytes. Approval records remain caller-supplied evidence, not authenticated consent.
- For structured documents `sdd.py record-approval` installs the approved JSON and generates Markdown **before implementation**. Prepare-time (or last approved) target digests are checked before writes to avoid overwriting concurrent changes. Writes are individually atomic, not a multi-file transaction or editor lock. An interrupted establishment requires inspecting current files and preparing a fresh change; do not bypass stale-original errors.
- Implementation and repair edit surrounding application code/tests, not canonical JSON, generated outputs, structured adapters, approved independent cases or explicitly protected verification inputs. A policy or protected-verification change returns to proposal, independent review and explicit approval (`--accept-verification`). The engine checks Markdown freshness and excludes this human view from the review evidence.
- Verification executes at the completed implementation-batch boundary. No watcher or per-save model call is installed.
- An implementation worker may return `verification_only` with `edits: []` when every scoped implementation file already exists and needs no change. The coordinator rechecks approved inputs, then executes the same registered checks and independent review. This response cannot create missing files or establish completion by itself.

## Language and semantics

The root has `version: 1` or `version: 2`, `id` (kebab-case), `title`, `inputs` (object), `rules` (nonempty array) and optional `knowledge`. Unknown fields and operators are errors. Source JSON, independent cases and CLI input records reject duplicate keys and non-finite JSON constants. Expressions cannot execute Python or access files, databases or network services.

Input names use `[A-Za-z][A-Za-z0-9_]*`. Every declared input is required; extra inputs are errors. A version 1 descriptor has `type` (`integer`, `boolean`, `string`) and optional `description`, `enum`; integers also support `minimum`, `maximum`, `unit`. Booleans are not integers. Floats, nulls, missing values, collections and implicit conversions are unsupported in version 1. Bounds are inclusive. String enums compare exactly; units have no automatic conversion.

Expressions:

| Form | Meaning |
|---|---|
| integer / boolean / string literal | Unitless literal |
| `{"value": 5, "unit": "minor"}` | Integer literal with named unit |
| `{"input": "amount"}` | Declared input |
| `{"rule": "fee"}` | Executable rule result; direct dependency must be declared |
| `{"op": "...", "args": [...]}` | Typed operator application |

Version 1 binary operators include `eq`, `ne`, `lt`, `lte`, `gt`, `gte`, `add`, `subtract`, `multiply`, `floor_divide`, `and`, `or`. Unary: `not`. Ternary: `if` with condition/then/else. `and`/`or`/`if` short-circuit. Ordered comparisons require integers; comparisons and addition/subtraction require identical types/units. Multiplication permits at most one unit-bearing operand. Division by a unitless value preserves the numerator's unit; division of identical units yields a unitless integer. Other unit combinations fail validation. `floor_divide` rounds toward negative infinity; zero divisor raises a ValueError. No unspecified rounding is inferred.

Rules have distinct stable `id`, `title`, `kind`, `depends_on`; optional `description`, `source_refs` and `concept_refs` provide explanation/provenance, not extra executable conditions. Dependencies are topologically ordered with stable ID tie-breaking. Unknown references/cycles fail. `depends_on` may express inspected dependencies beyond direct expression references; neither a missing graph edge nor successful evaluation proves full impact coverage.

| Kind | Required fields and result |
|---|---|
| `constraint` | `assert`: boolean expression. Result is boolean, not an implicit exception. False is an observed violated condition; downstream decisions must explicitly use it when appropriate. |
| `decision` | `output`: descriptor; `hit_policy`: `unique` or `first`; `cases`: ordered `{id, when, then}` array; `otherwise`: required fallback. `unique` rejects multiple matches on an evaluated input; `first` stops at the first match. Result is checked against its output descriptor. |
| `transition` | `state`, `event`: string expressions; `output`: string enum; `cases`: `{id, from, event, when, to}`; `on_unmatched`: `stay` or `reject`. Multiple active matches reject. Current and resulting states must satisfy the output descriptor. This computes a transition; the service must apply/persist it. |
| `review` | `description`: unsupported or manually inspected requirement. No executable result. It appears in generated Markdown and `review_required`; it prevents a fully mechanically verified result. Do not hide unsupported requirements in descriptive fields. |

`validate` checks syntax/types/references. It does not prove decision-table coverage, global non-overlap, satisfiability, or the completeness of requirements. Unique-hit violations are checked for actual evaluated inputs. `cases` checks all declared executable results on each normal case, not all branches or all inputs.

### sdd-ir/2

Set the root `version` to the integer `2` to enable the following extensions. Version 1 rejects these forms, including `nullable: false`. All input keys remain required. Inputs and decision outputs accept an optional boolean `nullable` (default `false`). Transition state and event reference non-null string enums and the transition output remains a string enum.

| Form | Constraints and wire format |
|---|---|
| `null` | JSON null literal. Use `is_null(x)` to produce a non-null boolean. |
| `{"decimal":"12.50","scale":2,"unit":"USD"}` | Descriptor `{"type":"decimal","scale":2,"unit":"USD"}`. Scale is an integer from 0 through 6. Unit is optional. Use plain decimal strings with optional minus, no leading zeros except zero itself, and at most scale fractional digits. Results have exactly scale digits after the point at positive scale. Negative zero becomes zero. |
| `{"date":"2024-02-29"}` | Descriptor `{"type":"date"}`. Use a valid Gregorian date in exact `YYYY-MM-DD` form without time or offset. |
| `{"array":[1,2],"items":{"type":"integer"}}` | Descriptor `{"type":"array","items":{"type":"integer"}}`. Optional inclusive `min_items` and `max_items` default to 0 and 1000, with 1000 as the hard limit. Boolean `unique_items` defaults to false. Items are non-null scalars with their own constraints. No nested arrays, objects, lambdas or general loops. |

Decimal and date descriptors accept inclusive `minimum`, `maximum` and nonempty `enum` in their wire format. All descriptors allow `description`. Decimal equality and uniqueness use numeric values. Adapter results must match canonical formatting, array order and element types exactly.

- `eq` and `ne` allow null. Non-null types must match, including unit, scale and array element type. `coalesce(x, fallback)` requires nullable x and evaluates the matching fallback only for null. Its nullability follows the fallback. The two result branches of `if` accept matching types or a null literal and propagate either branch's nullability. Only nullable decision outputs may receive nullable results in `then` or `otherwise`. All other operators, assertions and conditions require statically non-null operands.
- Ordered comparisons support matching integers, decimals and dates. Decimal `add` and `subtract` require equal scale and unit. `multiply` also accepts a decimal and an integer in either order. Multiplication permits at most one unit.
- `multiply_decimal(a,b,mode)` and `divide_decimal(a,b,mode)` take two decimals and a literal string from `HALF_UP`, `HALF_EVEN`, `DOWN` (toward zero) or `UP` (away from zero). Round once to the first operand's scale. A unitless divisor preserves the numerator unit. Equal units cancel. Other division units fail validation. Zero raises `divide_decimal by zero`.
- `days_between(start,end)` returns signed unitless days. `add_days(date,n)` shifts by a unitless integer.
- `len(a)` returns a unitless integer. `contains(a,x)` tests one matching scalar. `any_in(a,b)` and `all_in(a,b)` check membership of the first array's elements in the second. For an empty first array they return false and true respectively. `sum(a)` preserves integer or decimal unit and scale, including zero for empty arrays. `min_of(a)` and `max_of(a)` also accept dates and raise `min_of on empty array` or `max_of on empty array` on empty input. Aggregates make linear passes over bounded arrays.

This decision returns `"0.00"` for null or empty input and `"3.50"` for `{"prices":["1","2.5"]}`.

```json
{
  "version": 2, "id": "invoice", "title": "Invoice",
  "inputs": {
    "prices": {"type": "array", "items": {"type": "decimal", "scale": 2}, "nullable": true}
  },
  "rules": [{
    "id": "total", "kind": "decision", "title": "Total", "depends_on": [],
    "output": {"type": "decimal", "scale": 2}, "hit_policy": "first", "cases": [],
    "otherwise": {"op": "sum", "args": [
      {"op": "coalesce", "args": [
        {"input": "prices"}, {"array": [], "items": {"type": "decimal", "scale": 2}}
      ]}
    ]}
  }]
}
```

## Commands

`knowledge` has exactly four arrays: `sources`, `concepts`, `decisions`, `open_questions`. IDs are stable kebab-case in each typed namespace. A missing knowledge block or rationale is reported as unrecorded; it is not reconstructed from code.

| Record | Required content and meaning |
|---|---|
| source | `id`, `kind` (approval/requirement/observation/reference), `reference`, `summary`; optional local `path` plus `sha256`, and `excerpt`. Local evidence freshness/excerpt is checked; external/chat references remain declared. |
| concept | `id`, `title`, `status` (confirmed/unresolved), `meaning`, `inputs`, `source_refs`; optional `owner`. Confirmed meaning needs a requirement/approval basis. Inputs refer to declared inputs; additional rule `concept_refs` cover non-field meanings. |
| decision | `id`, `status` (accepted/proposed/superseded), `statement`, `applies_to`, `source_refs`; optional `rationale`, `supersedes`. Targets use `rule:<id>`, `input:<name>` or `concept:<id>`. Accepted decisions need a requirement/approval source; observation alone cannot establish intent. Missing reasons stay unknown. Superseded links must refer to historical records without cycles. |
| open question | `id`, `question`, `affects`, `impact`; optional `source_refs` and distinct `options` as `{id,label,consequence}`. This records unresolved choices, not a new automatic interview for every missing detail. |

`context --spec ... --target rule:<id>` returns the dependency closure, meaning records, decisions grouped by status, sources with freshness, unknowns, blockers and JSON-pointer citations. It does not read generated Markdown or search code to invent intent. Attribute a decision's reason only to its `applies_to` targets; nearby reasons do not automatically explain another rule. `impact --target concept:<id>` traces reverse consumers through declared dependencies and expression input references.

`record-approval` and current verification reject explicitly unresolved concepts/questions or stale local sources affecting executable rules. Unrelated unresolved concepts do not block unrelated rules. A declared source reference is not authenticated evidence; the context packet reports that distinction. Changes to locally referenced active evidence invalidate approval, review and structured completion. Missing historical rationale alone does not change a settled policy.

For scoped rationale answers, follow the context packet's `answer_contract`. `check-answer --spec ... --target rule:<id> --answer answer.json` verifies the current source version, record IDs, exact applicable recorded reason (or null), source freshness labels, copied canonical citations and unresolved-context implementation flags. Packet-local pointers are not accepted as specification citations. The free-text user explanation is still reviewed for meaning; this checker does not authenticate consent or prove arbitrary natural-language claims.

The query builds `answer_contract.allowed_references` and `schema` from the same supplied records used by `check-answer`. Set the model's native response schema to this schema, instead of putting answer JSON inside a generic message string. Nonempty ID lists use exact enums; empty allowed lists use `maxItems: 0`. Impact IDs in `affected_rules` cannot be cited unless their original records are included by the selected query. Query that rule explicitly if its original is needed. Schema checks constrain structure and reference choices; applicable rationale, evidence status and currentness still require `check-answer`.

Deliver actual checker errors and the unsuccessful answer to the same answering context for at most one answer-only correction. Store both attempts. Reread the specification and source evidence before accepting the response; changed context requires refresh, not correction against old references. A failed answer does not authorize service/specification edits or unbounded retries.

`<scripts>` is the absolute path to this skill's scripts directory. All file arguments are project-relative POSIX paths. Commands use Python 3.10+ and its standard library.

```text
python <scripts>/spec_tool.py --root <project> validate --spec specs/booking.json
python <scripts>/spec_tool.py --root <project> preview --spec .sdd/changes/booking/draft.json --markdown .sdd/changes/booking/preview.md
python <scripts>/spec_tool.py --root <project> generate --spec specs/booking.json --markdown docs/booking.md
python <scripts>/spec_tool.py --root <project> check --spec specs/booking.json --markdown docs/booking.md
python <scripts>/spec_tool.py --root <project> cases --spec specs/booking.json --cases tests/cases.json --adapter src/adapter.py
```

`generate` is an explicit coordinator operation, not implementation-worker permission to change policy. Normally structured approval establishes outputs automatically. `check` compares exact generated bytes, including language/generator fingerprints. Identical JSON object contents generate identical artifacts regardless of object-key order; ordered arrays retain their order. Application teams implement all behavior in their own language.

`evaluate --spec ... --inputs ...` evaluates reference semantics; false constraints/review-only rules produce a nonzero status. `compare --spec ... --inputs ... --observed ...` expects a complete observed rule-result map and checks exact scalar types and values. Matching a false constraint is a valid negative behavior observation, not a claim that the condition is satisfied.

## Independent cases and actual implementation

`tests/cases.json` is a nonempty array. Each entry has `inputs` and exactly one of:

- `expected`: every executable rule's scalar result; no extra/missing keys or bool/int substitutions.
- `expected_error`: exact ValueError message expected from the reference and application adapter. A crash, timeout, arbitrary nonzero exit or malformed JSON is not an expected rejection.

At least one non-error evaluation must exercise all executable rule results. Derive expected values independently from approved requirements. Expected errors and normal cases both remain in the approval binding.

The adapter is a reviewed command run once per case with JSON stdin. It returns `{"results": {"rule-id": scalar, ...}}` with exit 0, or exactly `{"error": "expected message"}` with exit 1 for a defined rejection. It must call the actual service and observe returned/persisted state after the final mutation. An adapter that merely echoes expected decisions cannot establish application conformance. Project code runs with the caller's permissions and a timeout/process-tree cleanup; use the project's container/sandbox for untrusted services.

The runnable `examples/executable-booking` uses a handwritten service and observation adapter. Its independent cases cover acceptance, exact capacity, insufficient capacity, a waiting event, repeated confirmation and invalid input. These are illustrative example policies, not universal service requirements.

## Language-independent TDD

Run these commands at the appropriate stage. Each command executes from the project root. The example includes a working Python service, so its Red check returns exit 1 until an unmet behavior is tested.

```sh
python -B <scripts>/spec_tdd.py --root <project> derive --spec specs/booking.json --cases tests/cases.json --output audit/booking.json
python -B <scripts>/spec_tdd.py --root <project> check-red --spec specs/booking.json --cases tests/cases.json --adapter src/adapter.py
python -B <scripts>/spec_tdd.py --root <project> check-red --spec specs/booking.json --check-cmd '["go","test","./..."]'
python -B <scripts>/spec_tdd.py --root <project> diff-test --spec specs/booking.json --adapter src/adapter.py --count 100 --seed 42
python -B <scripts>/spec_tool.py --root <project> cases --spec specs/booking.json --cases tests/cases.json --adapter-cmd '["node","src/adapter.ts"]'
```

- **Derive** inspects schema violations, valid boundaries, constraints, selected decision branches and state/event pairs. The optional coverage audit counts matching independent cases by activated obligation. Use the uncovered IDs to design tests. Bounded search can leave `manual_required` items. Keep `expected` null until independent review supplies business expectations. Never copy `non_authoritative_spec_preview` into fixed cases. Handle `integration_test_obligations` separately with native tests.
- **Check Red** succeeds only for a failing implementation against consistent cases, or a nonzero native command without a detected startup or syntax failure. Inspect native output to confirm the intended assertion failed. Exit codes alone cannot classify every build or environment failure.
- **Diff-test** compares concrete probes and seeded valid samples to the IR evaluator. A mismatch exits 1 and records up to 20 examples. Scalar types, keys and rejection messages must match. This supplements fixed cases and native tests.

For C, C++, Rust and Go run a compiled adapter directly. For JavaScript or TypeScript use a compatible runtime through `--adapter-cmd`. A Python `.py` path uses the current interpreter with `-B`. Commands use an argv array without shell expansion. Review commands before execution.

## Existing SDD integration

Register the JSON as one canonical document. Add:

```json
"structured": {
  "markdown": "docs/booking.md",
  "cases": "tests/cases.json",
  "adapter": "src/adapter.ts",
  "adapter_argv": ["node", "src/adapter.ts"],
  "timeout": 30
}
```

Only `markdown` is required. Either adapter setting requires `cases`. When both are present, `adapter_argv` selects the command and `adapter` pins the source file under A3. Command arguments alone do not pin files.

Map an adapter source as code and cases as tests. Keep generated Markdown outside code/test mappings and canonical document entries. Outputs must be distinct from canonical sources, adapters, cases and SDD control/proposal files. Configure freshness roots to include canonical structured inputs, not generated Markdown.

Each planned structured document includes `preview`, including an explicitly unchanged document:

```json
{"id": "booking", "draft": ".sdd/changes/booking/draft.json",
 "preview": ".sdd/changes/booking/preview.md", "criteria": ["booking-policy"]}
```

The scope must include canonical JSON and the generated Markdown path before approval can write them. Use `sdd-ir:booking` as an executable criterion check. The built-in check is selected for a planned structured document with registered cases, even if omitted from a criterion's list. It compares generated artifacts and runs the fixed cases against reference semantics and any configured service adapter. Ordinary registered regression checks and independent review still apply. Review-only rules stop automatic verification; resolve them or use a separately approved project verification workflow rather than relabeling them executable.

Changes to the language, runtime, generator, case checker or integration engine invalidate active approval and structured completion freshness. Completed records additionally retain digests of structured inputs, adapters, cases, protected verification inputs and generated files, even if Git ignores them. Generated files, adapters, fixed cases and explicitly protected verification inputs are excluded from automatic implementation and repair targets.

## Guarantee boundary

Deterministic interpretation starts after a requirement is correctly expressed in this language. JSON validity does not prove intent fidelity. Fixed examples and deliberate wrong implementations test the checker itself; agreement between reference and emitted code is additional evidence, not independent proof because they share primitive helpers. No claim is made about whole-program equivalence, unobserved DB/API effects, all possible inputs, or support for arbitrary service requirements. This is a bounded custom language, not a DMN, SCXML or FRET standards implementation.

## Method references

- [FRET / automated formalization of structured natural language requirements (2021)](https://doi.org/10.1016/j.infsof.2021.106590): defined meaning and mechanically composed formalizations.
- [nl2spec (CAV 2023)](https://arxiv.org/abs/2303.04864): trace natural-language fragments to formal specification fragments and correct interpretations interactively.
- [SynthTL (FMCAD 2024)](https://cs.stanford.edu/~trippel/pubs/mendoza_FMCAD24.pdf): decompose requirements, validate sub-translations and compose them mechanically.

These inform the approach; their published evaluations are not performance evidence for this implementation.
