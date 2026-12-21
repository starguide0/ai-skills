# Structured SDD lifecycle tools

Use Python 3.10+ and Git. `<scripts>` is this skill's absolute scripts directory; `<project>` is the actual Git working-copy root. All project file arguments use relative POSIX paths. The user describes work naturally; the coordinator runs these commands.

Use the [full Python workflow](workflow.md) for managed requests that need lifecycle orchestration from pre-code specification assessment. The commands below remain the reused core mechanics.

## Project registration

Register canonical structured sources and map their source/test consumers in `.sdd/config.json`. Register existing executable API/schema contracts where needed; a generated human view is not canonical rule input. Do not create a document category without independently maintained information.

When adding an owner, establish its file and index entry without inventing approved behavior, then propose its contract. Removing or renaming an owner requires updating the index and surviving consumer references together.

```json
{
  "version": 1,
  "documents": [{
    "id": "booking", "path": "specs/booking.json", "kind": "behavior",
    "depends_on": [], "code": ["src/*"], "tests": ["tests/*"],
    "structured": {
      "markdown": "docs/booking.md", "python": "src/policy_generated.py",
      "cases": "tests/cases.json", "adapter": "src/adapter.py"
    }
  }],
  "checks": []
}
```

The built-in `sdd-ir:booking` check compares generated artifacts, fixed independent cases, actual adapter results and unresolved/stale knowledge. Register additional meaningful commands under `checks` as `{name, argv, timeout}`. Inspect assertions/discovery, including zero-test runs. Never substitute a no-op command for missing evidence.

Document IDs are unique kebab-case. Paths must exist, resolve inside the project and use canonical relative spelling. `depends_on` goes consumer to provider. Registered dependency cycles reject. Code/test patterns use Python fnmatch; `*` crosses `/`. File-level relationships and structured context edges assist impact inspection but do not establish complete coverage.

Optional `shared_dependencies` entries (`[{"path": "src/shared/money.py", "consumers": ["booking"], "checks": ["sdd-ir:booking"]}]`) declare brownfield read-only shared files. Each `path` must be an existing, non-ignored, non-symlink file inside the project (no globs, no duplicates/aliases, no overlap with canonical/generated/verification/control paths); `consumers` and `checks` must be non-empty unique registered IDs/check names. Read-only protection overrides overlapping `code` globs, pins file digests in approval/closure bindings, expands `impact` to declared consumers and transitive dependents, and forces declared `checks` into `verify --run`.

```text
python <scripts>/sdd.py --root <project> validate
python <scripts>/sdd.py --root <project> impact --path src/service.py
python <scripts>/spec_tool.py --root <project> context --spec specs/booking.json --target rule:capacity
python <scripts>/spec_tool.py --root <project> impact --spec specs/booking.json --target concept:available-capacity
```

Git base-to-worktree inspection includes staged/unstaged/nonignored untracked changes. Current disk state is the implementation basis; Git provides history. An unborn HEAD treats index/worktree inputs as new. Inspect unmapped changes. Ignored canonical inputs still participate in explicit source fingerprints.

Run the [content audit](content-audit.md) on proposed normative changes before consent. Preparation and approval also run it and bind the result; the separate reviewer receives its cross-scope candidates. A structural pass leaves classification and semantic-equivalence review pending.

## Candidate, preview and plan

Keep candidate inputs under `.sdd/changes/<change>/`. They are not executable application inputs. Each affected consumer needs a candidate or explicit unchanged decision and linked acceptance/regression criteria. The plan binds exact bytes, unchanged source context, configuration, operating policy and relevant local evidence. Scope is a file boundary, not semantic permission.

```json
{
  "version": 1,
  "documents": [{
    "id": "booking", "draft": ".sdd/changes/booking/draft.json",
    "preview": ".sdd/changes/booking/preview.md", "criteria": ["booking-policy"]
  }],
  "scope": ["specs/*", "docs/*", "src/*", "tests/*"],
  "criteria": [{"id": "booking-policy", "description": "Approved reservation behavior and preserved cases", "checks": ["sdd-ir:booking"]}],
  "regression_checks": []
}
```

An unchanged structured entry uses `unchanged: true` instead of `draft`, with its exact current generated `preview`. A criterion needs registered executable checks, a current approved manual procedure, or both. Manual procedures use `manual: {procedure: ...}`; unresolved executable requirements are not automatic passes merely because manual evidence is added.

```text
python <scripts>/spec_tool.py --root <project> preview --spec .sdd/changes/booking/draft.json --markdown .sdd/changes/booking/preview.md
python <scripts>/sdd.py --root <project> prepare --change booking --proposal .sdd/changes/booking/proposal.json --plan .sdd/changes/booking/plan.json
python <scripts>/sdd.py --root <project> record-approval --change booking --evidence "actual human approval reference and exact scope"
```

The proposal summarizes requested meaning, decisions, changed targets and acceptance criteria. It is temporary approval input, not a competing rule source. `prepare` captures current files, preexisting edits and available UTF-8 test originals; it does not certify unrelated work. At most 200,000 bytes per test and 2,000,000 total are retained; oversized/non-UTF-8 baselines need separate evidence. An unreadable changed test cannot silently pass review.

Test capture includes registered test patterns in tracked or non-ignored Git inventory. Ignored or unregistered tests outside that inventory need separate evidence. Runtime records contain original test source and must receive the same access protection as project source.

### Preserve existing specification obligations

`prepare` also saves the structured specifications as an immutable comparison baseline and returns `spec_changes` and `pending_spec_changes` by document ID. Root display-title edits, record reordering and ordering of set-like enum/reference lists are excluded; ordered decision/transition cases remain ordered. All other structural additions, removals and changes are listed with exact before/after values and a `change_id`. Delta paths use record IDs for stable comparison; they are logical paths, not numeric-array JSON pointers for citations. This flags possible policy changes without claiming to understand their business effect.

Before consent, show the person the generated candidate preview, exact deltas and affected acceptance/regression criteria. Investigate an unexpected deletion and restore it. For an intentional change, record each approved delta in the corresponding plan document entry:

```json
"accepted_spec_changes": [
  {"change_id": "<exact change_id from prepare>", "reason": "<approved scope and rationale or its exact evidence reference>"}
]
```

Never automatically fill this list merely to make approval pass. The person approves the proposed meaning; the list records that scope. `record-approval` rejects missing, duplicate, unknown or stale acknowledgements before writing any structured targets. Changed candidate content requires reviewing the new exact deltas. The original preservation baseline survives establishment and reapproval; it is not replaced by the newly installed source. Legacy active records without a structured preservation baseline require a fresh change. These records are evidence supplied by the caller, not authentication of human consent.

For inspection before preparation:

```text
python <scripts>/spec_tool.py --root <project> diff --previous specs/booking.json --spec .sdd/changes/booking/draft.json
```

Compare fixed tests against preserved and intentionally changed contracts, including bounds, allowed values, state transitions and final stored state. A structural delta or a passing fixed case set alone does not prove that the requested business meaning is complete.

Before `record-approval`, present the generated preview and actual delta. The command records caller-supplied consent evidence, establishes structured sources/outputs before implementation and rejects changed originals. Do not treat an AI-authored approval claim as human consent. Relevant unresolved concepts/questions or stale local evidence stop establishment. Changing candidates, fixed expectations, context or operating policy invalidates previous approval. Preserve the initial baseline when reapproving.

## Verify, review and complete

```text
python <scripts>/sdd.py --root <project> verify --change booking --run
python <scripts>/sdd.py --root <project> request-review --change booking
python <scripts>/sdd.py --root <project> record-review --change booking --result-file .sdd/runtime/review-result.json
python <scripts>/sdd.py --root <project> complete --change booking --evidence "current check and review references"
```

`--run` executes actual project checks and the approved observation adapter. Use the project's sandbox/container for untrusted code. Test subprocesses have timeouts and owned-process cleanup, not a security boundary. Inspection failure, unexpected mutation, stale approval or any failing selected check prevents readiness.

`request-review` includes approved JSON, typed project context, local source evidence, actual code/test files, prior tests, criteria and check results. Generated Markdown/preview bodies are excluded. The dispatcher reads [structured review policy](../assets/review-policy.json). Its result must cover each criterion and mandatory path and match request ID/snapshot/binding. `changes_required`/`inconclusive` preserve findings and refuse completion. A pending structured request cannot be bypassed by an evidence-only assertion.

The dispatcher builds the model response schema from the current review request: request ID, snapshot and approval binding are literal enum values, and path/criterion identifiers use that request's allowed sets. Python still checks freshness, exact criterion coverage and mandatory inspected paths after generation; a schema-valid response is not automatically a passing review.

Inline source transmission retains every original path and hash. A `same_content_as` row shares an earlier body only after both raw bytes and SHA-256 match. Every path is checked independently before dispatch and again when recording review. The 200,000-character limit counts unique bodies; exceeding it stops dispatch and requires an explicit scope split. Bodies are never silently truncated or replaced with summaries.

For manual criteria use `record-manual --change <id> --criterion <id> --reviewer <identity> --result pass|fail --evidence-file <path>`. Evidence must be nonempty, current and version-bound; it cannot override failing automated checks. Evidence-only review remains an API for an existing sufficient project review system; it does not authenticate inspection or replace a selected separate reviewer.

`complete` records current criteria/evidence/review and available Git HEAD. It does not commit or deploy. Terminal records remain historical; `status` separately checks currentness, including ignored structured inputs, source evidence, generated files and engine/policy versions. Cleanup candidates are information for an ownership review, not delete permission.

`status` is inspection: a readable incomplete record can return exit code zero. Do not use that exit code alone as a CI completion gate. Inspect the intended state/currentness fields and use `verify`/`complete` prerequisites with trusted approval/review evidence.

## Resume and temporary state

`status`, `pause --evidence`, `resume --evidence` and `discard --evidence` use the same change record. Pause preserves files; discard cancels workflow without reverting code. Terminal records are immutable. Stale/missing proposal or context requires reconciliation and applicable approval, not deleting evidence to reset success.

`.sdd/runtime/` stores progress and evidence. It is excluded from ordinary implementation fingerprints to avoid self-invalidation; explicitly referenced source/manual evidence is still bound. Keep durable rules and reasons in structured owners, and shared audit evidence in the project's normal review/versioning system. [Freshness](freshness.md) and [host events](hooks.md) publish/check content revisions; publication is separate from approval and completion.
