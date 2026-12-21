# Project-configurable request-to-completion workflow

Approved scope: reuse current SDD preparation/approval, content audit, verification, structured reviewer and bounded repair. Add a Python entry point that controls pre-implementation specification assessment and every later stage. Do not install global hooks, modify benchmark oracles or start a full 24-stage model run.

## Design

- Keep the lifecycle fixed: request -> mandatory AI specification assessment/proposal -> optional user decision -> applicable approval/establishment -> implementation -> checks/review/repair -> optional completion confirmation -> completion.
- Project `.sdd/config.json.workflow` selects typed conditions over named facts, additional registered checks, human checkpoints, role models and execution limits. Conditions use a small validated expression vocabulary, never eval or arbitrary Python. They can add obligations; they cannot bypass current approval, specification assessment, source versions, tests or structured review.
- Freeze effective policy and executable controller versions per request. Configuration changes require a new run. AI workers return schema-bound data and cannot directly edit the project or approve their own changes.
- Require preflight evidence identifying inspected canonical sources and whether a specification change is needed. Validate it before dispatching implementation. Compute actual candidate changes in Python and reject inconsistent classifications.
- Reuse canonical registration and the core change record. Keep only request routing, policy version, worker-call references and interaction checkpoints in workflow runtime state. No new STATE.md.
- Explicit CLI and host event adapter enter before coding. Existing freshness events and opt-in Stop adapter remain compatible and do not become automatic development-request triggers.

## Tasks

1. Add `workflow_rules.py` and a shared defaults asset. Test condition validation, additional-check selection, mandatory gates, unknown conditions and policy changes.
2. Reuse/refactor pipeline batch validation so initial implementation can safely create declared source/test files while preserving protected paths, approval/version checks, syntax validation and bounded writes.
3. Add `workflow_worker.py`: readonly schema-bound planning/implementation transport with explicit role models, original source hashes and existing process cleanup. Preserve replies as evidence; expose a callable boundary for tests/other host adapters.
4. Add `workflow.py`: persistent Python coordinator, request deduplication, interaction tokens, exact approval/delta acknowledgement, implementation, failed-check repair, existing review pipeline, final confirmation/completion, status and host events. Check frozen policy before workers and writes. Wait without a watcher/daemon.
5. Test complete requests using controlled AI replies plus real core SDD commands/checks. Cover missing preflight, specification changes requiring approval before code, additional conditional tests, required confirmation, unknown/changed policies, concurrent edits, invalid/unsafe worker writes, failed checks, bounded repair and host request routing.
6. Update skill entry, phase contracts and Korean README/English operational manual with current flow, configuration, fixed/variable boundaries and actual host integration requirements.
7. Run focused tests, full SDD/benchmark regressions and an independent scoped review. Report actual orchestration tests separately from live model reliability and full-service benchmarks.

## Validation

Use independent fixed expectations and actual core validators. Controlled worker replies must not be called before preflight/approval gates. A temporary fixture's check independently asserts the expected implemented value. Preserve old failed benchmark records. Do not treat schema-valid AI responses as proof of semantic correctness.
