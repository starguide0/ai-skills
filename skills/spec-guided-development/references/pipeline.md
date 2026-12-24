# Automatic implementation-batch pipeline

Use after an approved implementation batch is ready for review. Normal file saves and progress messages do not start the pipeline. Existing SDD configuration, change approval, freshness acknowledgement and executable checks remain prerequisites.

```text
python <skill>/scripts/pipeline.py --root <project> --session <host-session> --change <id> --event implementation-ready --codex <executable> --max-repairs 2 --timeout 240 --complete
```

The runner performs current checks and separate review, sends concrete findings to a repair worker, applies validated replacements, and requests a new review. `--complete` closes the existing change only after current checks and alignment review pass. Without it, return readiness for the project's own completion process. No additional approval is created by the runner.

## Repair boundary

Use [structured phase contracts](../assets/phase-contracts.json) for proposal, approval, implementation, review, repair and completion responsibilities, including host-owned initial implementation. The bounded runner below covers review and repair of an already approved batch.

The repair worker receives original source, approved requirements and actual findings. It returns full `content` or exact `edits[].hunks` for existing mapped source/test files within approved scope. Python checks the original hashes, approval binding, allowlist, duplicate paths and no-op edits before applying them. Canonical specifications, approval/configuration records, hidden paths and AGENTS.md are excluded. New files, deletion, policy changes and missing context require a separate decision or implementation step; do not broaden scope to get the loop to pass.

The worker uses read-only CLI execution with child hooks disabled. It proposes edits; Python applies the validated files. This does not prove semantic correctness of edits or tests, so the next check and separate review remain mandatory. Multiple file replacements are not a transaction against external editors; coordinate writers. A partial write failure leaves an incomplete run for inspection, never an automatic rollback of unrelated work.

## Stop conditions and records

Errors, timeouts, inconclusive results, failed initial checks, stale files/approval, no-op repair or exhausted repair budget stop the run as incomplete. Only concrete current `changes_required` findings can start automatic repair. Default repair budget is one. A failed post-repair check stops for inspection rather than asking the model to weaken tests.

Model selection is explicit: review uses `gpt-6.1-sol` with `medium` reasoning, repair uses `gpt-6-luna` with `high` reasoning. Override with `--review-model`, `--review-effort`, `--repair-model`, or `--repair-effort` on the dispatcher, pipeline, or Stop handler. Calls pass both model and effort to the CLI rather than inheriting the coordinator's chat model. There is no automatic escalation to Astra.

Each run records review results, repair proposals, applied paths and final status under `.sdd/runtime/pipelines/`. A per-change execution marker rejects overlapping runs. A crash can leave that marker behind: inspect its process and partial changes before explicitly removing it; do not infer safety from its age. Record files are audit data, not authentication of human approval.

Timed-out subprocesses are terminated with their owned descendants. Windows assigns each child to a Job Object before resuming it; POSIX uses an owned process group or descendant cleanup. If termination cannot be confirmed, `teardown_failed` propagates to the pipeline and its execution marker remains in place. Inspect surviving processes before retrying. Windows descendant termination is covered by live process tests; the POSIX cleanup path has not been execution-tested on this Windows host.

## Optional native Stop connection

`stop_hook.py` provides a one-shot adapter for the documented Codex Stop JSON protocol. Arm it only after the related implementation edits are finished:

```text
python <skill>/scripts/stop_hook.py --root <project> arm --session <actual-host-session> --change <id>
```

A configured synchronous Stop command runs:

```text
python <skill>/scripts/stop_hook.py --root <project> handle --codex <executable> --timeout 240 --max-repairs 2
```

The host supplies `hook_event_name`, `session_id` and `cwd` as JSON on stdin. A Stop without an armed signal is a no-op; other events never dispatch. The armed snapshot must still match. After the bounded pipeline, the signal is consumed and one continuation requests a user-facing report of the actual result; it does not request more repairs. A subsequent Stop does not rerun the batch. Interrupted running signals require inspection before rearming.

This adapter does not register/trust itself. Project hooks require project trust and review of the exact hook definition through the host. Do not bypass trust or install a global hook to make a test pass. The synchronous host timeout must cover the whole bounded sequence, including project checks and model calls; one model's timeout is not the total deadline. Native registration/delivery and simulated JSON invocation are different test claims. Where native integration is unavailable, use the explicit pipeline command as the supported entry point.

Official host contract: https://learn.chatgpt.com/docs/hooks . Stop continuation is not rollback and is not a complete enforcement boundary for arbitrary tool calls.


For request-to-completion control including mandatory pre-code assessment and project-specific conditions, use the [full workflow](workflow.md). This batch runner is reused by that coordinator after approval and implementation; its existing explicit-call and Stop contracts remain available for deliberately selected batch-only use.
