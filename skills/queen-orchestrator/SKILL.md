---
name: queen-orchestrator
description: >-
  Host-agnostic Queen-Worker orchestrator skill enforcing strict Brain vs.
  Hands-and-Feet separation. The active host agent acts exclusively as Queen
  (human interface, dialogue, visuals/diagrams, intent/direction setting,
  orchestration, and business-accuracy verification), while delegating all
  AI-driven analysis, coding, refactoring, review, and AI-assisted testing to
  configured Worker backends (Codex CLI, OpenCode CLI, Ollama/LM Studio,
  OpenRouter, or native host subagents) using zero-file structured JSON.
---

# Queen Orchestrator (Brain vs. Hands-and-Feet Delegation)

Whichever agent loads this skill is **Queen** (**Brain + Human Interface ONLY**): owns user dialogue, diagrams, `queen_intent`, orchestration, business-accuracy verification, and 0-token deterministic CLI tools (`rg`, `git`, test/container CLI). Queen NEVER performs direct AI code/file edits (even 1–2 files) or unguided deep exploration. **Workers** (**Hands & Feet ONLY**) execute all AI analysis, edits, tests, and review within `queen_intent` and return strict JSON matching [worker-response.schema.json](./resources/worker-response.schema.json) (or custom `--output-schema`).

## 1. Cost Ladder, Division of Labor & External Workflow Coexistence

1. **Cost Ladder (Pick Cheapest Sufficient Tier)**:
   - **0-Token CLI (Queen direct)**: Simple lookups (`rg`, `git diff --stat`) or deterministic test/Docker commands needing no AI reasoning.
   - **Stateless Local / HTTP LLM (`local-ollama`, `local-lmstudio`, `openrouter-free`)**: Bounded summary, diff/checklist review, or `read-only-json` extraction within `max_context_chars`.
   - **Agentic CLI (`openai-codex`, `opencode-cli`, `codex-oss`, or `host-subagent`)**: Multi-file edits, builds/tests, or complex investigation (`implementer`, `analyst`, `reviewer`).
2. **External Workflow & Governance Coexistence**: When a project defines its own workflow or governance (e.g., SDD, release gates, or custom orchestrators), Queen MUST honor its user dialogue, approval gates, and write ownership. Delegate only bounded AI generation via `--mode read-only-json --output-schema <path>` (with `--prompt-file <path>` or `--task-spec-b64`), or inject spec file paths into `TaskSpec.scope_files` and `constraints`.

## 2. Routing, Capabilities & Data Boundary

Config lives in `~/.config/queen-orchestrator/providers.json` (initialized from [providers.default.json](./resources/providers.default.json)). Manage via `--status`, `--enable <id>`, `--disable <id>`, or `--set-route <role[:tier]|read-only-json[:tier]> <csv>`.

- **Agentic backends** (`analyst`, `implementer`, `reviewer`): `openai-codex`, `opencode-cli` (**strict read-only guard**: skipped on `read-only` unless `supports_read_only=true`), `codex-oss`, `host-subagent`.
- **Stateless HTTP backends** (`analyst`, `reviewer`, `read-only-json`): `local-ollama`, `local-lmstudio`, `openrouter-free` (`api_key_env` only, never keys in JSON). Auto-skipped for `implementer` file-edit tasks.
- **0-Token Context Packer & Data Boundary (HTTP backends)**: Auto-packs `scope_files` + repeatable `--context-file <path>` + optional `--include-diff` up to `--max-context-chars <int>` (`0` = provider `max_context_chars` or `60000`; `< 0` exits `2`). **Fail-closed**: never send `.env*`, keys/certs (`*.pem`, `*.key`, `*.p12`, `*.pfx`, `id_rsa*`, `id_ed25519*`), `*secret*`, `*credential*`, `*.sqlite*`, `*.db`, or outside-`work_dir` paths to external HTTP providers (`sensitive_context_blocked`). Never silently truncates: exceeding budget emits `context_budget_exceeded` and falls through to the next provider.

## 3. Zero-File Protocol & Anti-Sycophancy Co-Assignment

- **No orphan task/state files**: Pass compact JSON via `--task-spec`, `--task-spec-b64`, `stdin`, or raw `--prompt-file <path>`. Carry multi-step context in `TaskSpec.state_summary`.
- **Queen-Directed Intent**: Anchor workers with `queen_intent`, `questions[]`/`review_focus[]`, `do_not_decide[]`, `scope_files`, and `acceptance_criteria`. Workers MUST challenge factually flawed premises with evidence instead of agreeing.
- **Hybrid Language Policy**: Write technical rules and constraints in concise English; preserve domain terms, UI copy, and literal errors verbatim in quotes (`--task-spec-b64`). Queen replies in the user's language.
- **Mandatory Anti-Sycophancy Co-Assignment**: External workers receive built-in neutral rules 1–6 automatically via `run_worker.py` (optionally overridden via `QUEEN_ANTI_SYCOPHANCY_FILE` pointing to an external markdown file, excluding Queen-only diagram rules). Native `host-subagent` calls MUST prepend the Anti-Sycophancy block explicitly (see [protocol-and-state.md](./references/protocol-and-state.md)).

## 4. Dispatcher Execution, Custom Schemas & Gate Rules

1. **Invoke `scripts/run_worker.py`** (`python3` on macOS/Linux, `python` on Windows):
   ```bash
   python3 "<skill_dir>/scripts/run_worker.py" --role analyst --tier lite --work-dir "<project_root>" --task-spec-b64 "<utf8_base64_json>"
   ```
   - **Key flags**: `--mode direct-edit|read-only-json` (`read-only-json` enforces `read-only` sandbox and disables Codex hooks), `--output-schema <path>`, `--prompt-file <path>`, `--context-file <path>` (repeatable), `--include-diff`, `--max-context-chars <int>`, `--exclude-provider <ids>` (comma-separated or repeated), `--set-route <role[:tier]|read-only-json[:tier]> <csv>`.
   - **Custom `--output-schema` contract**: Prints **pure** schema-validated JSON on `stdout` (no `_dispatch` injected), emits `[queen-orchestrator] dispatch={...}` on `stderr`, and exits **`3` with empty `stdout`** when all providers fail (`FALLBACK_HOST_SUBAGENT`).
2. **Permission Escalation Gate (`--allow-host-env`)**: Start in default `read-only` / `workspace-write`. If a headless worker returns `BLOCKED` (or host/Docker/VM/network debugging is required), first check 0-token CLI; otherwise obtain explicit user approval before re-running with `--allow-host-env` (`danger-full-access`, `600s` default timeout, optional `--timeout <sec>`). Never enable silently.
3. **Stateless Recovery (`max_loops = 2`)**: Discard confused sessions, revert unintended edits via 0-token `git`, pass only verified errors in `state_summary`, and start fresh. Stop on `OK` + `checks.passed` (escalate at most once `standard` -> `heavy`).
4. **Cross-Provider Review (High-Risk Only)**: Trigger `reviewer` (`read-only`) on security/auth/secrets, DB/API contracts, concurrency/lifecycle, 3–4+ files, test changes/gaps, or user request. Pass `--exclude-provider <implementer_provider>` (or configure `reviewer:<tier>`) for independent cross-provider review.
5. **Host Fallback**: On `FALLBACK_HOST_SUBAGENT` (or exit `3` with custom schema), delegate the same `TaskSpec`/schema and Anti-Sycophancy block to the host native subagent; act directly only if no subagent tool exists.
6. **Maintenance & 1-Line Attribution**: [sync_models.py](./scripts/sync_models.py) syncs Codex models (7-day TTL). Surface `[Codex CLI Update Available]` / `[Model Registry]` notices as a 1-line note. Always translate worker JSON into concise user prose/diagrams and append one exact attribution line from `_dispatch` (or stderr `dispatch=`): e.g., `[Worker: openai-codex (gpt-6.2-sol/medium, implementer)]` or `[Worker: host-subagent (fallback; skipped: ...)]`. Never dump raw JSON.
