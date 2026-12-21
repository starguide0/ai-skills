# AI-to-AI Protocol, Provider Configuration & Verification Reference

## 1. User Provider Configuration (`~/.config/queen-orchestrator/providers.json`)

To customize which AI handles each role without modifying the installed skill repository, edit `~/.config/queen-orchestrator/providers.json`. On first run, `run_worker.py` copies [providers.default.json](../resources/providers.default.json) there automatically if absent.

- **Per-role routing**: Each key under `routing` (`analyst`, `implementer`, `reviewer`) is an ordered priority list of provider IDs.
- **Automatic skipping**:
  - Disabled providers (`enabled: false`) are skipped.
  - Providers whose `capabilities` do not include the requested `role` are skipped (e.g., stateless HTTP APIs are skipped for `implementer`).
  - HTTP providers with `api_key_env` set are skipped cleanly if that environment variable is unset.
  - Local providers with `health_url` are skipped within 1 second if the local server is not running.
  - CLI providers (`codex`, `opencode`) are skipped cleanly if the binary is not on `PATH`.
- **Guaranteed fallback**: Keep `"host-subagent"` at the end of every role list so the Queen always receives `status: "FALLBACK_HOST_SUBAGENT"` and delegates to its native lightweight subagent when no external provider is available.

## 2. Compact `TaskSpec` Format (Zero-File Direct)

Pass concise JSON via `--task-spec` or `--task-spec-b64` (UTF-8 Base64). Do **not** leave task or state files on disk.

```json
{
  "task_id": "T-001",
  "role": "implementer",
  "goal": "Add validation for empty config paths in loader.py",
  "scope_files": ["src/loader.py", "tests/test_loader.py"],
  "constraints": [
    "Do not modify public function signatures.",
    "Do not weaken existing test assertions.",
    "If requirements are ambiguous, stop and return status=NEED_INFO."
  ],
  "acceptance_criteria": [
    "Empty path raises ValueError with clear message.",
    "pytest tests/test_loader.py passes."
  ],
  "state_summary": {
    "decisions": ["Use ValueError instead of FileNotFoundError for blank string."],
    "changed_files": [],
    "last_error": ""
  }
}
```

### Mandatory Anti-Sycophancy Co-Assignment (External Workers & Native `host-subagent`)

- **External workers (`scripts/run_worker.py`)**: Automatically loads `# Anti-Sycophancy & Objective Reasoning` from `~/.gemini/config/GEMINI.md` (override via `QUEEN_ANTI_SYCOPHANCY_FILE`, host-agnostic fallback if absent), strips Queen-only `Diagram-First` rules that would break strict JSON output, and injects it into every worker prompt. Verify the active source anytime with `run_worker.py --status` (`anti_sycophancy_source`).
- **Native host subagents (`invoke_subagent`, Claude Code / OpenCode subagent)**: Whenever Queen delegates to a native subagent (primary or fallback), prepend this compact block to the subagent's `Prompt` / `SystemPrompt`:

```text
Mandatory Anti-Sycophancy & Objective Reasoning (apply inside JSON fields only; do NOT output prose or ASCII diagrams):
1. Challenge flawed premises first: If goal or questions[] has a factual error, logical gap, or flawed assumption, do NOT agree or force-fit it; report counter-evidence in verified_facts[] and open_issues[] (return status="NEED_INFO" or "BLOCKED" instead of implementing a flawed premise).
2. Accurate 5-way verdict: For evaluative or leading questions, state the exact verdict upfront in summary: Yes | Partially true | No | Abstain (Cannot determine) | Out of scope — no binary Y/N, "Yes, but..." hedging, or reflexive contrarianism.
3. Skip empty praise and habitual agreement.
4. Hold evidence-backed conclusions unless new counter-evidence exists.
5. Surface downsides, failure modes, edge cases, and viable alternatives in open_issues[].
6. State uncertainty plainly in assumptions[] / missing_facts[] instead of guessing.
```

## 3. Inline State Handoff (`state_summary`)

For multi-step tasks, embed `state_summary` inline inside the next `TaskSpec` instead of saving persistent `handoff-state.json` files. When a worker fails or backtracks:
1. Discard the stateless worker session (never resume a confused session).
2. Revert unintended workspace changes (`git checkout -- <file>` if needed).
3. Pass only the verified root error in `state_summary.last_error` and re-invoke cleanly.

## 4. Queen Business-Accuracy Checklist

Before translating worker JSON into a user-facing response:
1. **Status Gate**: On `FALLBACK_HOST_SUBAGENT`, delegate to the host's native lightweight subagent **with the Anti-Sycophancy block attached** so Brain/Hands separation and objective reasoning both stay intact. On `NEED_INFO`/`BLOCKED`, resolve missing facts before retrying.
2. **Scope Gate**: Run `git diff --stat` (0-token) to verify only `scope_files` changed and tests were not weakened.
3. **Criteria Gate**: Match each item in `acceptance_criteria` against `verified_facts` and `checks.passed`.
4. **Spot-Check**: Inspect only cited `file:line` ranges if a claim looks risky.
5. **Presentation Migration**: Rewrite into concise natural language + compact visual diagrams. Never dump raw JSON or bureaucratic boilerplate.
