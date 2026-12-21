# Local LangGraph Execution Layer Plan

**Goal:** Replace the custom phase loop with local LangGraph nodes, deterministic conditional edges and durable SQLite checkpoints while reusing all SDD verification/consent functions.

**Approved scope:** LangGraph conversion only. Video comparison excluded at the user's request.

**Architecture:** `workflow.py` keeps existing guarded public API, phase actions and authoritative SDD records. `workflow_graph.py` owns the actual graph, allowed phase routes, human interrupt node and per-request SQLite checkpointer. Checkpoints do not supply approval or replace canonical SDD records. Current records can start a fresh graph at their validated phase. No local server, watcher or tracing service is required.

## Requirements and checks

- Preserve initial registration, typed decisions, exact approval/version guards, project conditions, fixed checks and separate review.
- Replace the loop, do not wrap it inside a graph node or keep a silent legacy fallback.
- Use fixed per-phase nodes and allowlisted conditional routes. No AI-returned arbitrary next-node authority.
- Human interrupt nodes perform no model calls or file mutations before suspension. Resume only observes decisions already validated by guarded public APIs.
- Never replay an interrupted model call or write solely because LangGraph re-executes a node. Preserve in-flight inspection requirements and reconcile already advanced records.
- Local SQLite closes after invocation; waiting creates no running process. Disable LangSmith tracing around execution.
- Pin dependencies and include execution-layer/version changes in the existing engine fingerprint.
- Keep `.sdd/runtime` as SDD evidence; graph state stores only routing metadata. Reject checkpoint/request mismatch or invalid phases.

## Implementation steps

- [x] Add failing graph tests for phase topology, real interrupt/checkpoint persistence, separate-instance answer resume, no model replay, stale approvals and mid-node crash handling.
- [x] Extract a single-phase dispatcher and planner action; replace `advance` with graph invocation using existing request guard.
- [x] Implement local graph/SQLite routing, semantic gate preservation, trace disabling and bounded transitions.
- [x] Update dependency/setup documentation, README diagram and execution-layer references.
- [x] Run existing workflow scenarios, new graph crash/restart tests, full skill/tool regressions and independent code review. Distinguish controlled workers from live model execution.

**Review focus:** Pending inputs must not be treated as approved by `Command(resume=...)`; checkpoint-ahead and record-ahead recovery; authoritative state changes on separate CLI calls; no duplicate model dispatch after interrupted writes; preserve current version checks and cleanup boundaries.
