# SDD knowledge and instruction migration

Approved in this chat: combine old SDD migration/cleanup with preserving business meaning, decisions, evidence and uncertainty for a successor agent.

## Scope

- Add optional typed knowledge records to the executable specification: concepts, intent sources, decisions and open questions. Preserve executable version-1 behavior and expose missing knowledge honestly.
- Add graph-based deterministic context/impact queries with JSON pointers and source freshness. Do not infer intent or reasons from observed implementation.
- Block affected execution when an explicitly unresolved concept/question or stale local evidence affects its rules. Keep unrecorded rationale distinct from an explicitly blocking undecided policy.
- Migrate operating controls/phase boundaries/reviewer policy from overlapping Markdown into maintained JSON assets and consume the review policy in the dispatcher.
- Make the structured workflow the active skill entry; retain necessary tool manuals. Retire superseded Markdown after a section-level migration map and verified backup.
- Test a fresh agent's retrieval, missing-grounding behavior and influence tracing, plus existing regressions. Do not claim whole-service semantic proof.

## Backup

The complete pre-edit skill (48 files, excluding pycache) is archived with exact SHA-256 entries. Location and archive hash: `work/sdd-knowledge-migration-backup.json`. Original tracked and untracked data are preserved. No commit/push.

## Tasks

1. Write failing knowledge/context tests; implement `project_context.py` and IR integration.
2. Write failing evidence/blocker tests; integrate approval bindings, checks, review input and Markdown projection.
3. Migrate current controls into JSON assets and a validated loader; switch dispatcher, rewrite active instructions, remove retired references with preserved archive.
4. Add traceable example knowledge and fixed handoff fixtures; verify successor-agent responses using only a context packet.
5. Run targeted/full regressions, independently inspect safety and losslessness, update Korean README and migration report, update SWPLAB-30 with actual results.

## Completion

Implementation/migration and the limited context-only handoff checks are complete. Full SDD regression: 158 passed; benchmark tooling regression: 90 passed; booking observation cases: 6 passed. See `docs/spec-guided-development/KNOWLEDGE-MIGRATION-2026-11-04.md` and the section-level migration map for exact scope, archive and initial handoff failures. The user's subsequent proposal to redefine scenario design and scoring is a separate evaluation-design decision; these unit/smoke checks are not a score for the project-steward role.
