# Operational event runner

`scripts/hooks.py` accepts host events, scans the specification files, and returns structured JSON. Python computes, publishes, and compares hashes. Host-specific registration is not included. An adapter must invoke the runner and deliver its output to the active agent context for automatic execution.

## Invocation contract

Use Python 3.10+. Connect events after the project has selected managed specifications and configured `.sdd/freshness.json`. `<runner>` is the absolute path to hooks.py; `<root>` is the actual working-copy root. Use `CLAUDE_PROJECT_DIR` when supplied by the host; otherwise pass the project path confirmed by that host.

```text
python <runner> --root <root> --session <chat-id> --event request
python <runner> --root <root> --session <chat-id> --event completion --change <change-id>
```

| Event | Action |
|---|---|
| `start`, `resume` | Scan, publish, and compare; request rereading even when a receipt already exists. |
| `request`, `before-code` | Scan, publish, and compare to detect changes missed by earlier events. |
| `spec-begin` | Create this session's editing marker, then scan and compare. |
| `files-changed` | Scan, publish, and compare without clearing editing markers. |
| `spec-end` | Clear only this session's editing marker after successful publication. |
| `completion` | Scan and compare, then inspect approval, verification, and review for the explicit change ID. |

Every event scans file contents; it does not rely on an LLM deciding whether files changed or on modification timestamps. Measure the cost of two scans per request for large corpora. `spec-end` means the end of a coherent editing batch; do not automatically map it to an individual save or an ordinary chat response ending.

## Result delivery and state

- `status=error` or a nonzero exit means inspection failed. Do not treat it as current or successful.
- `publication.published=false` means this publication failed, with `retry_required=true`. Readers can use the last successful publication, but it does not certify current disk contents. Retry on a later event.
- `refresh_required=true` requests rereading and reconsidering earlier assumptions. It also covers start/resume, active editing markers, and failed publication, so it differs from `reread_required`.
- `completion.ready` is an observation. The runner neither blocks reading/work nor calls complete. Exit code zero does not mean readiness.
- Without `--change`, `completion.status=not_assessed` and `ready=false`. Projects using existing PR or other workflows need their corresponding verifier.

Reuse `.sdd/runtime/freshness/` and existing change JSON records. Do not create STATE.md or duplicate approvals. Supply the project root, session ID, and applicable change ID on each call rather than inferring a target. After reading the original specifications, the agent records the read version through existing `ack`. Hooks never acknowledge automatically or authenticate understanding/consent.

## Publication contention and recovery

Publishers serialize scanning and replacement using an OS file guard: msvcrt on Windows and flock on POSIX. If acquisition fails, return a retry result without waiting. Readers and specification editors are not locked. The OS releases the guard on process exit; do not infer ownership from the lock file's existence/age or delete it as recovery.

Publication requires two equal scans, but is not a transactional snapshot of all files. External writes can occur afterward. A hash of partial edits is an observation, not an approved requirement. An editing marker remains until that session is explicitly ended.

## Host adapter requirements

1. Apply only to projects that selected specification management. Do not silently initialize unconfigured projects.
2. Supply a trusted working-copy path and session ID from the host event. Do not assemble shell commands from prompt text.
3. Connect file-change events to specifications or relevant configuration. Filter `.sdd/runtime/` and generated indexes to prevent recursive invocation.
4. Keep request, resume, and before-code audits because external editors and shell commands can bypass file events.
5. Deliver JSON to the agent and preserve failures in bounded host logs. Do not duplicate results in a manually maintained state document.
6. Associate completion events with an explicit change. Do not interpret questions/progress reports as completion or create approval/review records automatically.
7. Verify the host's supported events, output injection, and time limits through integration tests. Passing CLI tests does not establish automatic activation in an app.

Databases, external services, and environment state are outside the specification hash. Verify migrations through project-specific evidence. These hooks do not automatically rebuild graphs, install packages, or execute tests.
