# Executable specification implementation plan

**Goal:** Add an opt-in authoritative structured specification with deterministic interpretation, Markdown/Python generation and integration into the existing approval/check/review pipeline.

**Architecture:** A small versioned JSON expression language describes scalar data constraints, decision tables, state transitions and explicit review-only requirements. A typed validator and reference evaluator define its semantics. A separate emitter produces a self-contained Python policy module and a Korean Markdown projection. Existing projects keep their conventions; structured-mode projects register only the JSON as the rule source.

**Tech stack:** Python 3.10+ standard library, existing SDD scripts and unittest. No external packages, global hooks or background process.

**Approved scope:** User-approved plan in this chat, including Markdown as a human-only projection. No automatic wholesale conversion of existing project documents or new business-policy decisions.

## Constraints and review focus

- Strict grammar, typed inputs, integer arithmetic with explicit floor division, boolean/string values; no floats, implicit coercion, eval, arbitrary functions or unrecognized fields.
- Stable rule IDs, explicit dependencies, cycles/unknown references rejected. Units checked in integer expressions; no automatic currency conversion.
- Decision tables use explicit unique/first hit policies and an explicit fallback. Transition matches are unique; unmatched events explicitly reject or stay.
- Review-only rules remain visible and prevent a fully mechanically verified claim. Language limitations must not be hidden by moving requirements into descriptions.
- Generator outputs are deterministic and version-bound; unsupported or malformed input fails before writing. Generated Python/Markdown cannot be repair-agent targets or canonical specifications.
- Approval binds the candidate JSON and its exact generated human preview. Canonical installation and output generation happen before implementation; verification requires exact generated artifacts.
- Compare against fixed expected cases, not only generated tests. Reference and generated code may share primitive helpers, so differential agreement alone is insufficient.
- Preserve unrelated dirty work and existing Markdown-mode workflows. Work in place because this implementation depends on existing uncommitted SDD code; do not create a checkout that omits it. No commit/push.

## Implementation tasks

1. Add failing unit tests for typed grammar, dependencies, decisions, transitions, units and unsupported rules.
2. Implement `scripts/spec_runtime.py` (primitive contracts) and `scripts/spec_ir.py` (grammar/type checking/reference evaluation).
3. Add failing artifact/CLI tests; implement `scripts/spec_artifacts.py` and `scripts/spec_tool.py` for rendering, deterministic Python emission and case/observation checking.
4. Add failing SDD integration tests; extend structured-document configuration, approval preview binding, artifact checks, reviewer inputs and repair exclusions.
5. Add a runnable reservation example with independently specified expected cases and an application adapter; test sequential changes and deliberately broken implementations.
6. Update SKILL.md, English reference, Korean README and phase contracts; explain source ownership, generation and actual verification limits.
7. Run new tests and relevant existing SDD regression suites; review edge cases and fix defects without altering independent expectations. Save a concise Korean verification report.

Full three-service live-model repeats are a later evaluation, not part of the first-version completion claim.

## Completion evidence

All seven implementation tasks completed for the bounded first version. See `docs/spec-guided-development/EXECUTABLE-SPECIFICATION-2026-11-04.md` for exact test counts, independent review, example hashes and remaining scope. No live-model three-service repeats, commits or external publishing were performed.
