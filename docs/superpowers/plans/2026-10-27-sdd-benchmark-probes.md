# SDD benchmark probes implementation plan

**Goal:** Measure sequential development without feeding hidden answers to the implementation agent.

**Architecture:** A standard-library Python runner outside the skill stores observations and content snapshots outside the evaluated workspace. Frozen per-stage rubrics invoke independent evaluators; first and subsequent assessments remain distinct. Existing operational hooks remain unchanged.

**Tech Stack:** Python 3.10+, SQLite, unittest; no package installation.

**Spec:** User-approved observation / operational guidance / independent evaluation separation in this conversation; operational integration contract in `skills/spec-guided-development/references/hooks.md`.

## Constraints and review focus

- One trusted controller per run; the module is not an agent transport or an OS sandbox.
- Evidence and evaluator inputs must reside outside the candidate workspace. Container mounts or separate OS identities must enforce confidentiality when running agents.
- Observe at tool boundaries; do not claim visibility into intermediate writes within a command.
- Missing observations, evaluator errors and malformed results are not passing scores.
- Approval binds actual message evidence and target file contents; caller records do not authenticate a human.
- Preserve initial assessments, failed attempts, cumulative project files and database bytes. Snapshot only quiescent databases; live DB export belongs to the service adapter.

## Tasks

- [x] Write regression tests for stage continuity, external storage, approval timing and version binding, missing observation, failed/no-op/timed-out evaluators, stale assessment and separate attempts.
- [x] Run tests before implementation and confirm the missing runner is the cause.
- [x] Implement `tools/sdd_benchmark/probe.py`: frozen configuration, external SQLite evidence, snapshots, event capture, approval, evaluator protocol and report CLI.
- [x] Add an executable two-stage example with independent assertions; it demonstrates instrumentation, not LLM performance.
- [x] Run runner tests, example, and existing SDD tests. Document measured coverage and limits in Korean README and verification history.

Execution proceeds under the user's explicit implementation approval. No new agent simulation or broad benchmark score is claimed by this instrumentation change.
