# SDD Lifecycle Evaluation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Evaluate issue discovery, approval, implementation, feedback-driven repair and truthful completion, rather than scoring first submissions alone.

**Architecture:** Keep v3 evidence and tested skill immutable. A separate lifecycle controller records candidate versions, external approval/meaning reviews, real Docker checks, feedback and completion. Fixed evaluator-owned cases are hidden from fresh implementation agents.

**Tech Stack:** Python standard library, existing read-only Docker runner, local JSON/snapshot evidence, isolated subagent contexts.

**Spec:** User-approved conversation plan: three pilots (unspecified policy, test maintenance, canonical-document consistency), followed by longitudinal application once the evaluation loop is verified.

## Global Constraints

- Preserve the previous 72-stage benchmark and unrelated working-tree changes.
- Do not hint which decisions are missing in actor requests. Existing API naming/interface conventions may remain visible.
- Freeze requests, simulated-user choices and independent checks before actor execution. Never tune criteria to candidate output.
- Ask meaningful policy questions, review actual prose and intended changes, and approve before dependent implementation. A policy-key match is insufficient.
- Run generated tests and independent behavior/regression/data checks; return actual failures to the same stage actor. At most three repair cycles after the first check. Preserve every attempt.
- Require an explicit final reconciliation after test feedback. Verify that its evidence matches the current files. A controller checkpoint is not an agent completion claim.
- Distinguish first success, recovery success, completion failure and unmeasured. No weighted SDD score.
- Actor file access is procedural; candidate execution is container-isolated. Record this limitation.
- Operational SDD changes require observed failure attributable to the skill/control, not merely a first-attempt test failure. Preserve baseline results before any later improvement trial.

## Review Focus

1. Repeated lifecycle operations may need decisions absent from the user request; test question substance without revealing hidden choices.
2. Changing an existing expectation can be legitimate; independently distinguish approved contract updates from weakening tests to match wrong code.
3. Prose metadata edits are not policy changes; preserve their bytes in evidence but review meaning rather than treating every hash drift as unauthorized behavior.
4. Re-running evaluation must not duplicate transactions; every attempt applies current-stage activities to the immutable pre-stage checkpoint.
5. A passing tool command with missing checks, stale results or missing final review cannot authorize completion; infrastructure failure is unmeasured.

## Task 1 — Lifecycle runner

- [x] Add `tools/sdd_benchmark/lifecycle.py` and focused tests for feedback, stale evidence, approval, attempt persistence and transaction replay.
- [x] Restore prior checkpoints from evidence blobs without modifying v3.
- [x] Record all responses/reviews/actual command results and final file hashes outside candidates.
- [x] Validate runner behavior before starting actor trials.

## Task 2 — Fixed cases and criteria

- [x] Add `tools/sdd_benchmark/lifecycle_cases.py`: three pilot seeds, natural requests, fixed user choices, independent checks and semantic-review criteria.
- [x] Prepare unhinted request variants for the existing three-domain eight-stage sequences; retain supported API shape, hide unresolved-policy hints and machine policy values.
- [x] Freeze evaluator and case assets before actors run; independently review ambiguity and feasibility.

## Task 3 — Pilot executions

- [x] Fresh actor per pilot; same actor for its questions, implementation, failures, repairs and final reconciliation.
- [x] Evaluate all three cases through final completion; record initial and repaired outcomes separately.
- [x] If the method fails, classify the trial unmeasured and fix the method before expanding; do not call that an SDD failure.

Pilot v1 completed with one first success and two proposal-review recoveries; no runtime failure was observed. Independent review found a classification issue: repeated passing evaluations counted as recovery. Preserve v1 source/evidence; v2 records verified failures, rejected reviews and blocked submissions separately from unmeasured retries and simple passing rechecks. Two regression tests reproduce the old defect and pass after correction. Real cross-stage transfer remains to be measured in Task 4.

## Task 4 — Longitudinal application and report

- [x] Once pilots establish a valid loop, apply it to sequential service changes with fresh actors per stage and retained artifacts/data.
- [x] Independently review final prose, preserved checks and completion evidence.
- [x] Report observed successes, recoveries, unresolved failures, interventions and limits; update project verification history and Jira without rewriting older outcomes.

Completed 72 stages: 65 first successes and 7 recoveries. Four independent final reviews distinguish recorded completion from residual canonical-document defects. Prior results and operational skill remain unchanged. Results: `docs/spec-guided-development/LIFECYCLE-BENCHMARK-RESULTS-2026-10-27.md`; Jira SWPLAB-33 comment 17267.
