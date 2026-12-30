# AI-to-AI Protocol, Provider Configuration & Verification Reference

## 1. User Provider Configuration (`~/.config/queen-orchestrator/providers.json`)

To customize routing without modifying the skill repo, edit `~/.config/queen-orchestrator/providers.json` (auto-copied from [providers.default.json](../resources/providers.default.json) on first run), or use `--status`, `--enable <id>`, `--disable <id>`, and `--set-route <role[:tier]|read-only-json[:tier]> <csv>`.

- **Tier-aware routing**: `routing` accepts `<role>:<tier>` and `read-only-json[:<tier>]` (tiers: `lite`, `standard`, `heavy`, `vision`), falling back to `<role>` / `read-only-json` and finally `host-subagent`. In `--mode read-only-json`, `read-only-json[:<tier>]` takes precedence over `<role>[:<tier>]`.
- **Automatic skipping & guards**:
  - Disabled providers (`enabled: false`), `--exclude-provider <ids>` matches, and unsupported `capabilities` are skipped. (In `--mode read-only-json`, `openai-compat-http` accepts `analyst`, `reviewer`, or `read-only-json`.)
  - `opencode-cli` **strict read-only guard**: skipped on `read-only` sandbox (`read_only_sandbox_unsupported`) unless `supports_read_only: true` is set in provider config.
  - HTTP providers skip cleanly if `api_key_env` is unset or `health_url` probe fails (`1.5s`), and CLI providers skip if binary is missing on `PATH`.
- **Guaranteed fallback**: Keep `"host-subagent"` at the end of every route so exhausted routes trigger `FALLBACK_HOST_SUBAGENT` (or exit `3` with custom `--output-schema`).

## 2. Dispatcher CLI Flags, Custom Schemas & 0-Token Context Packer

| Flag | Contract & Behavior |
|---|---|
| `--mode direct-edit\|read-only-json` | `direct-edit` (default): `workspace-write` for `implementer`, `read-only` otherwise. `read-only-json`: forces `read-only` sandbox and passes `--disable hooks` to Codex CLI/OSS. |
| `--output-schema <path>` | Default: `resources/worker-response.schema.json`. When a custom schema is supplied: prints **pure** schema-validated JSON on `stdout` (no `_dispatch` injected), emits `[queen-orchestrator] dispatch={...}` on `stderr`, and exits **`3` with empty `stdout`** if all providers fail (`status: "FALLBACK_HOST_SUBAGENT"` in stderr dispatch JSON). |
| `--prompt-file <path>` | Reads raw UTF-8 prompt without `build_prompt` wrapping (for external workflow/governance prompts, e.g., SDD). Combine with `--mode read-only-json --output-schema <path>`. |
| `--context-file <path>` | Repeatable. Adds `work_dir`-relative files to the 0-token Context Packer for `openai-compat-http` backends. |
| `--include-diff` | Includes unstaged `git diff` of non-binary, in-boundary files in HTTP packed context. |
| `--max-context-chars <int>` | Optional HTTP context budget override in characters (`0` default uses provider `max_context_chars` or `60000`; `< 0` exits `2`). |
| `--exclude-provider <ids>` | Repeatable or comma-separated provider IDs to skip (used for cross-provider review, e.g., `--exclude-provider openai-codex`). |
| `--set-route <route> <csv>` | Updates `providers.json` routing for `<role[:tier]\|read-only-json[:tier]>`. |
| `--timeout <sec>` | A positive value overrides all timeouts. With `0` (default), `--allow-host-env` uses `600s`, otherwise the provider's `timeout_sec` takes precedence over the built-in default. |

Codex CLI, Codex OSS, and OpenCode CLI default to `480s` for an implementer with an editable sandbox in `direct-edit` mode. For analysts, reviewers, and read-only runs, Codex CLI and Codex OSS default to `240s` and OpenCode CLI defaults to `180s`. On timeout, the dispatcher terminates the CLI process tree using a Windows Job Object or a POSIX process group, then reaps the CLI process.

**0-Token Context Packer & Data Boundary (`openai-compat-http` only)**:
- Automatically packs JSON `TaskSpec.scope_files` + `--context-file` (deduplicated) + optional `--include-diff`.
- **Data Boundary**: Rejects paths escaping `work_dir` (`context_path_outside_work_dir`), skips `.git`, `node_modules`, `dist`, `__pycache__`, `.venv` and non-UTF-8/binary files, and **blocks** `.env`, `.env.*`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `id_rsa*`, `id_ed25519*`, `*secret*`, `*credential*`, `*.sqlite*`, `*.db` (`sensitive_context_blocked`).
- **No silent truncation**: Exceeding `--max-context-chars` / `max_context_chars` raises `context_budget_exceeded` and falls through to the next provider in the route (e.g., agentic CLI or `host-subagent`).

## 3. Compact `TaskSpec` Format (Zero-File Direct, Queen-Directed)

Pass concise JSON via `--task-spec`, `--task-spec-b64` (UTF-8 Base64), or `stdin`. Do **not** leave task or state files on disk.
Every `TaskSpec` locks the Worker to Queen's intent (`queen_intent`, `questions[]` for `analyst`, `review_focus[]` for `reviewer`, and `do_not_decide[]`).
**Hybrid Language Policy**: Write technical rules in concise English; keep non-English domain terms, UI copy, and literal errors verbatim in quotes (`--task-spec-b64`).

### A. `implementer` Example
```json
{
  "task_id": "T-001",
  "role": "implementer",
  "queen_intent": "Reject blank config paths early at loader boundary without altering callers.",
  "goal": "Add validation for empty config paths in loader.py",
  "scope_files": ["src/loader.py", "tests/test_loader.py"],
  "do_not_decide": [
    "Do not change CLI exit codes or public function signatures.",
    "Do not refactor unrelated modules."
  ],
  "constraints": [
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

### B. `analyst` Example (Evidence Only Under Queen's Intent)
```json
{
  "task_id": "T-002",
  "role": "analyst",
  "queen_intent": "Determine whether token refresh races across concurrent API requests.",
  "questions": [
    "Where is the refresh mutex or single-flight guard implemented, if any?",
    "Which call sites trigger refresh on HTTP 401?"
  ],
  "scope_files": ["src/auth/"],
  "do_not_decide": [
    "Do not edit files or choose a new auth library."
  ],
  "state_summary": { "decisions": [], "changed_files": [], "last_error": "" }
}
```

### C. `reviewer` Example (Scoped High-Risk Audit & Cross-Provider Review)
```json
{
  "task_id": "T-003",
  "role": "reviewer",
  "queen_intent": "Audit token refresh concurrency fix before accepting the patch.",
  "scope_files": ["src/auth/refresh.py", "tests/test_refresh.py"],
  "review_focus": [
    "Verify single-flight lock prevents duplicate refresh calls and deadlocks.",
    "Check whether existing test assertions were weakened or bypassed.",
    "Confirm literal error message '세션이 만료되었습니다' is preserved on 401."
  ],
  "acceptance_criteria": [
    "No [HIGH] concurrency, security, or contract regressions."
  ],
  "do_not_decide": [
    "Do not edit files or suggest unrelated refactors."
  ],
  "state_summary": { "decisions": [], "changed_files": ["src/auth/refresh.py", "tests/test_refresh.py"], "last_error": "" }
}
```
Invoke with `--exclude-provider <implementer_provider>` when an independent backend should audit the patch.

### D. Mandatory Anti-Sycophancy Co-Assignment (External Workers & Native `host-subagent`)

- **External workers (`scripts/run_worker.py`)**: Automatically injects built-in neutral rules 1–6 into `build_prompt`, or loads `# Anti-Sycophancy...` from an external markdown file when `QUEEN_ANTI_SYCOPHANCY_FILE` is set and readable (stripping Queen-only `Diagram-First` rules; inspect active source via `run_worker.py --status`).
- **Native host subagents (`invoke_subagent`, Claude Code / OpenCode subagent)**: Prepend this compact block to `Prompt` / `SystemPrompt`:

```text
Mandatory Anti-Sycophancy & Objective Reasoning (apply inside JSON fields only; do NOT output prose or ASCII diagrams):
1. Challenge flawed premises first: If queen_intent, goal, or questions[] has a factual error, logical gap, or flawed assumption, do NOT agree or force-fit it; report counter-evidence in verified_facts[] and open_issues[] (return status="NEED_INFO" or "BLOCKED" instead of implementing a flawed premise).
2. Accurate 5-way verdict: For evaluative or leading questions, state the exact verdict upfront in summary: Yes | Partially true | No | Abstain (Cannot determine) | Out of scope — no binary Y/N, "Yes, but..." hedging, or reflexive contrarianism.
3. Skip empty praise and habitual agreement.
4. Hold evidence-backed conclusions unless new counter-evidence exists.
5. Surface downsides, failure modes, edge cases, and viable alternatives in open_issues[].
6. State uncertainty plainly in assumptions[] / missing_facts[] instead of guessing.
```

## 4. Execution Mode, External Workflow Coexistence & Permission Escalation Gate

| Situation | Who Executes | Dispatcher Flags |
|---|---|---|
| Deterministic lookup / `git diff --stat` / existing test or Docker command (no AI coding) | **Queen 0-token CLI** | N/A (0 reasoning tokens) |
| External workflow / governance AI generation (e.g., SDD; user dialogue & write ownership remain in Queen/workflow) | Worker (`read-only-json`) | `--mode read-only-json --output-schema <path> [--prompt-file <path>]` |
| AI codebase analysis or cross-provider review under Queen's intent | Worker (`analyst` / `reviewer`) | Default (`-s read-only`, Codex CLI/OSS timeout `240s`, OpenCode CLI timeout `180s`), optional `--exclude-provider` |
| ALL AI code edits, refactoring, unit tests, lint/build fixes | Worker (`implementer`) | Default (`-s workspace-write`, CLI timeout `480s`) |
| AI-assisted debugging inside **virtualized / external env tests** (Docker, VM, E2E, host network) | Worker (`implementer`) **only after user approval** | `--allow-host-env` (`-s danger-full-access`, `600s` default; optional `--timeout <sec>`) |

**Permission Escalation Sequence (No Silent `--allow-host-env`)**:
1. Start in default sandbox (`read-only` / `workspace-write`). Headless workers return `status: "BLOCKED"` with the blocked command/resource in `missing_facts[]`.
2. Queen first checks whether a 0-token CLI command can resolve the step directly.
3. If the Worker requires host/Docker/VM/network permissions, Queen obtains explicit user approval before re-invoking with `--allow-host-env`.

## 5. Inline State Handoff (`state_summary`) & Queen Business-Accuracy Checklist

For multi-step tasks, embed `state_summary` inline in the next `TaskSpec`. On failure or backtracking: discard the stateless worker session, revert unintended edits via 0-token `git`, pass only verified root errors in `state_summary.last_error`, and re-invoke cleanly.

Before replying to the user:
1. **Status Gate**: On `FALLBACK_HOST_SUBAGENT` (or exit `3` with custom schema), delegate to native `host-subagent` with the Anti-Sycophancy block attached. On `NEED_INFO` / `BLOCKED`, resolve facts or obtain `--allow-host-env` approval before retrying.
2. **Scope Gate**: Run 0-token `git diff --stat` to verify only `scope_files` changed and tests were not weakened.
3. **Criteria Gate**: Match `acceptance_criteria` / `questions[]` against `verified_facts` and `checks.passed`, spot-checking risky `file:line` citations.
4. **Presentation & 1-Line Attribution**: Translate into concise prose + diagrams with one attribution line sourced from `_dispatch` (or stderr `dispatch=`), e.g., `[Worker: openai-codex (gpt-6.2-sol/medium, analyst)]`. Never dump raw JSON.
