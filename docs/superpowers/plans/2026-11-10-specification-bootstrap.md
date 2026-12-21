# Initial Specification and Decision Records Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans for the coordinator and the focused decision-record worker for its isolated module. Each task has a failing-test and passing-test boundary.

**Goal:** Support unregistered/empty projects and explicitly approved new specification owners before coding, with typed, attributable user decisions and selected Matt/gstack review principles.

**Architecture:** Keep the existing request coordinator and approval/check/review suffix. A registration preparation module stages structured specification candidates and a proposed registration before canonical writes; approval installs only the displayed package. Decision records are distinct from service rules, and unanswered/deferred choices prevent implementation. AI determines business meaning; Python checks shape, prerequisites, versions, authorization and progress conditions.

**Tech Stack:** Python stdlib, existing SDD IR validators, Git, Codex read-only worker transport, unittest.

**Spec:** Approved design in this conversation: initial specification discovery/questions/approval/registration; existing-feature questions limited to unsettled consequential choices; source-attributed README; scenario verification.

## Global Constraints

- Preserve unrelated working-copy changes; no commit, global hook installation, package installation, or external publication.
- New canonical sources are structured JSON. Markdown is a generated human view, not an independent source.
- Do not fabricate an empty approved baseline to satisfy current core validators.
- Approval must bind registration, exact specification contents, generated preview and current project version. Only canonical/derived/control files in that package may be installed.
- Do not scaffold application files or run proposed check commands before approval. Registration does not count as completed implementation.
- Keep questions and operational records in runtime; copy only accepted meanings/reasons into service specifications.
- Separate question-round budget from invalid-plan retry budget. A budget pause never authorizes unanswered choices.
- Full-service live model benchmarking and actual app hook registration are not part of this feature's automated scenario claim.

## Review Focus

- Brand-new directory, no Git/config/specification: questions and approval can happen before initialization.
- Existing source without specification: observed behavior is evidence, not user authorization.
- Approval interrupted partway through registration: retry must not accept changed candidates or overwrite external edits.
- More than three rounds of valid user decisions: do not consume invalid-response retry budget; defer must keep implementation blocked.
- Existing valid rules and lightweight presentation changes: avoid manufacturing new policies or owners.

## Tasks

- [x] 1. Add strict decision records and schemas with atomic batch answers, prerequisites and defer behavior. Test invalid/replayed choices before implementation.
- [x] 2. Add registration preparation/validation/versioned installation for missing specifications and new owners. Validate structured syntax, content ownership, paths, required sources, registry compatibility and exact user preview. Tests must fail before implementation.
- [x] 3. Integrate both routes into workflow/worker schemas and events. Preserve old explicit string-answer CLI compatibility only for one unambiguous pending decision; native worker output uses typed questions. Keep approval and implementation separated.
- [x] 4. Add selected question/modeling/design-review instructions and source attribution. Explain initial setup, existing rules, changed rules, optional document ownership and deterministic/AI boundaries in README.
- [x] 5. Run independent scenario review plus real Python integration scenarios, full skill/tool regression suites, and report actual scope/counts. Do not label fixture replies as live AI performance.
