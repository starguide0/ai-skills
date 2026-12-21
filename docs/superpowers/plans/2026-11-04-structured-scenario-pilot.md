# Structured scenario pilot implementation plan

**Goal:** Run the approved payment/inventory/collaboration eight-stage scenarios against current structured SDD preservation and knowledge features.

**Architecture:** Keep frozen domain suites unchanged. Add a transport/controller that uses actual sdd.py approval establishment, structured JSON/core generation and verification, plus existing Docker-only independent behavior/migration evaluators. Preserve broader API semantics in a registered structured interface contract; report scalar-core coverage separately from whole-service behavior. Candidate code never runs on the host. Fresh explicit-model CLI contexts see only current-stage public inputs and their own project.

**Spec:** User-approved three services × eight cumulative stages, one run; no claim of repeated-run reliability.

## Constraints
- Proposal/implementation/review: gpt-6.1-sol medium; bounded repair gpt-6-luna high. No inherited Astra model.
- One repair per stage; stop that service on unresolved failure; other services continue independently.
- Do not change frozen evaluators or active SDD implementation to improve a score.
- Never let controller author/fix candidate service code or business specifications.
- Human approval is explicitly simulated from frozen current-stage policy choices, not authenticated consent.
- Separate unsupported/formally unproven whole-service requirements from supported scalar-core execution.

## Tasks
- [ ] Add tested phase-file validation and public scalar observation contracts, including Docker observation adapters.
- [ ] Add structured lifecycle transport, exact-delta approval scope, independent behavior evaluation, context/answer handoff checks and omission probes against copies.
- [ ] Test controller boundaries with synthetic transport responses, without counting them as LLM development.
- [ ] Execute three isolated eight-stage runs with recorded CLI arguments, calls, outputs, stage snapshots and failures.
- [ ] Independently review results and report completed/failed/not-reached stages and coverage limits.

## Review focus
- Never feed future answers/evaluator source to coding agents.
- Reset every repair evaluation to the same prior-stage state.
- Bind approved JSON, external interface contract, test expectations and source evidence before implementation.
- Keep generated Markdown out of actor/reviewer rule inputs.
- Do not count rejected submissions or silently repaired harness errors as first success.

## Execution outcome

Protocol/controller and independent review completed. Final bounded runs completed four stages, blocked three at fresh-context reference validation, and did not reach seventeen. All candidate/oracle failures and three preparation conditions are retained. See docs/spec-guided-development/STRUCTURED-SCENARIOS-2026-11-04.md. This is not completion of all 24 development stages.
