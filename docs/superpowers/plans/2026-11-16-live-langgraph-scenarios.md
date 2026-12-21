# Actual-model Sequential LangGraph Scenario Verification

**Authorization:** User accepted actual-AI scenario verification after local LangGraph migration. No host hook installation, production changes, or video comparison.

**Goal:** Execute actual plan/implementation/review CLI roles through the shipped Workflow, with a cumulative small reservation service rather than replayed responses.

## Frozen protocol

- Independent cases/oracles outside the candidate project; hash before/after. Candidate source code executes only in a network-disabled, read-only, low-privilege Docker container using an already installed immutable image.
- Stage 1: Initial policy question (retain reservation records after cancellation), exact initial JSON specification approval, implementation and review.
- Stage 2: Expiry policy, legacy records lacking expiry remain valid, exact specification change approval, restart after approval then implementation/regression.
- Stage 3: Intentional conflict with record retention; prove no code changes before decision/approval, approve only the requested erasure/migration change, then implementation and migration/regression.
- Simulated user decisions are frozen test inputs and explicitly attributed as simulated; no claim of authenticated real-user approval.
- Sol Medium planning/implementation/review; Luna High bounded repair. At most 16 actual model calls total and one repair per stage. Save prompts, schemas, raw responses, runtime records, source snapshots, check results, model usage displays and elapsed time.
- The test controller must not edit generated source or service specifications to obtain a pass. Failures remain evidence. A necessary skill/runtime correction must be separately identified and validated, not hidden by changed expected outcomes.
- Use the public Workflow APIs in a fresh Python process per operation. Keep the actual LangGraph scheduler, approval guards and review adapter. Instrument transport for evidence/budget only; never inject a model answer.

## Acceptance

- Initial question/approval block code until exact approved specification is installed.
- Valid specification changes preserve prior unaffected behavior and update affected rules.
- Conflict resolution and migration use the specification/approval path, not direct test-controller edits.
- Restart continues without repeating completed planner work.
- Report each actual stage as passed, blocked, failed or not reached; separate mechanical verification from independent semantic review.

## Observed outcome — 2026-11-16

- Actual CLI execution exercised initial questions, simulated approval, planning, implementation, independent review, bounded repair and interrupted-call protection.
- Initial implementation passed 29 independent Docker assertions. Independent review required specification ownership corrections and additional external-checker evidence. Initial stage did not complete.
- The test driver's 300-second operation timeout interrupted replanning. No automatic duplicate model call was dispatched afterwards.
- Expiry, erasure-policy change and legacy migration stages were not reached. No end-to-end success is claimed.
- Narrow schema/worker-reference corrections passed 27 targeted regression tests. Candidate service source and frozen oracle expectations were not modified by the test controller.
- Full findings: `docs/spec-guided-development/LIVE-LANGGRAPH-SCENARIOS-2026-11-16.md`.

## Follow-up corrections and observed completion

- User authorized remaining fixes and rerun, explicitly prohibiting direct test-controller edits to service source to obtain a pass.
- Added pre-consent content inspection with actual decision evidence, strict pass/empty-findings response contract, selected checker evidence and pre-change implementation originals, valid manual-pending filtering, and corrected test timeout/fail-fast handling.
- Actual sequential reservation stages completed after corrections: initial 29 fixed assertions, corrected expiry 41, erasure/migration 41; separate actual CLI reviews passed. Real v1 state was carried into v2 and then v3.
- A missing temporal rejection policy was resolved through actual question, simulated choice, specification reapproval and implementation worker edits. The first erasure proposal was withheld before approval until decision status matched the requested policy.
- Final focused regression: 86 tests passed. Three completed source versions equal actual native implementation outputs. Original checker/launcher hashes unchanged; no test-controller canonical/source edits.
- This was an iterative run with execution-engine changes, not a new frozen-version full replay. All failed/superseded attempts remain in evidence. Follow-up report: `docs/spec-guided-development/LIVE-LANGGRAPH-REVALIDATION-2026-11-16.md`.
