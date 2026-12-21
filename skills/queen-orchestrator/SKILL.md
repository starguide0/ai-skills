---
name: queen-orchestrator
description: >-
  Host-agnostic Queen-Worker orchestrator skill. The active host agent
  (Antigravity/Gemini, OpenCode, Claude Code, Cursor, or Codex) acts as Queen
  for task decomposition, business-accuracy verification, and clean user-facing
  presentation, while delegating execution and analysis via configurable
  role-based routing (OpenAI Codex CLI, OpenCode CLI, local Ollama/LM Studio,
  OpenRouter, or native host subagents) using zero-file structured JSON.
---

# Queen Orchestrator (Host-Agnostic Multi-AI Delegation)

Whichever agent loads this skill is the **Queen** (orchestrator, business-accuracy verifier, and presenter). Heavy execution, codebase analysis, refactoring, test generation, and log compression are delegated to **pluggable Worker backends** configured by role, with automatic fallback to the host's native subagent.

## 1. Division of Labor

| Role | Owner | Responsibilities | Does NOT Do |
|---|---|---|---|
| **0-Token Local** | Shell / Python / `rg` / `git` | Simple search, counts, `git diff --stat`, deterministic transforms | LLM calls |
| **Worker** | Configured Backend (`codex-cli`, `opencode-cli`, `openai-compat-http`, or `host-subagent`) | Scoped coding, code-level build/test/lint verification, deep analysis, strict JSON output | Human prose, apologies, diagrams, guessing on unclear premises |
| **Queen** | Active Host Agent (Gemini / Claude / OpenCode / Cursor / Codex) | Task decomposition, acceptance criteria, **business-accuracy review**, clean explanation & visual diagram migration | Re-reading entire repos already verified by a worker, dumping raw worker JSON or bureaucratic prose |

## 2. Role-Based Routing & Capabilities

Routing is driven by `~/.config/queen-orchestrator/providers.json` (auto-initialized from [providers.default.json](./resources/providers.default.json) on first run, keeping the skill repo clean). Inspect or update routing anytime without hand-editing JSON via `run_worker.py --status`, `--enable <id>`, `--disable <id>`, or `--set-route <role> <p1,p2,...>`.

- **Agentic backends** (`capabilities: ["analyst", "implementer", "reviewer"]`):
  - `openai-codex` (`codex exec --ephemeral --ignore-user-config --output-schema`)
  - `opencode-cli` (`opencode run`)
  - `codex-oss` (`codex exec --oss --local-provider ollama|lmstudio`)
  - `host-subagent` (zero-config fallback: e.g., Antigravity `invoke_subagent` with `flash_lite`/`flash`, Claude Code subagent, or OpenCode subagent)
- **Stateless HTTP backends** (`capabilities: ["analyst", "reviewer"]`):
  - `local-ollama`, `local-lmstudio`, `openrouter-free`, or any OpenAI-compatible `/v1/chat/completions` endpoint.
  - Automatically skipped for `implementer` tasks that require file edits or shell test execution.
  - API keys are NEVER stored in JSON; only `api_key_env` (environment variable name) is configured.

## 3. Zero-File Direct Communication Protocol

- **Do NOT create task or state files on disk.** Pass compact JSON directly via `--task-spec` or `--task-spec-b64` (UTF-8 Base64 for multiline/non-ASCII specs), or pipe via `stdin`.
- Carry multi-step context inline inside `state_summary` within the `TaskSpec` payload — never leave orphan `handoff-state.json` or `task_*.yaml` files behind.
- **Mandatory Anti-Sycophancy Co-Assignment**: Every Worker and native `host-subagent` MUST run with the global **Anti-Sycophancy & Objective Reasoning** rules (loaded from `~/.gemini/config/GEMINI.md` rules 1–6, with a host-agnostic fallback) while **excluding Queen-only presentation rules** (such as Diagram-First / ASCII diagrams) so strict JSON output is never broken.
  - External backends receive these rules automatically via `scripts/run_worker.py`.
  - Native host subagents (`invoke_subagent`, Claude Code / OpenCode subagents) MUST receive the compact Anti-Sycophancy block explicitly inside their `Prompt` or `SystemPrompt` (see [protocol-and-state.md](./references/protocol-and-state.md)).
- See [protocol-and-state.md](./references/protocol-and-state.md) for the exact `TaskSpec` and inline `state_summary` format.

## 4. Execution, Anti-Backtracking & Loop Termination

1. **Decide whether to delegate**: Use 0-token local tools for simple lookups; handle tiny 1–2 file edits directly in the Queen; delegate heavy coding, multi-file refactors, tests, or large-file analysis.
2. **Invoke the dispatcher** (Python 3 stdlib, cross-platform; resolve `scripts/run_worker.py` relative to this `SKILL.md`'s directory; use `python3` on macOS/Linux or `python` on Windows, as a single-line command):
   ```bash
   python3 "<skill_dir>/scripts/run_worker.py" --role analyst --tier lite --work-dir "<project_root>" --task-spec-b64 "<utf8_base64_json>"
   ```
   *(Note: `--tier` selects the model tier for `codex-cli`; fixed-model HTTP/CLI providers use their configured `model`. On Windows Antigravity, external CLI/network backends require unsandboxed execution; inner isolation is enforced by the worker's own sandbox flag.)*
3. **Prevent backtracking ("착각했습니다") spirals**:
   - Every worker run is stateless (`--ephemeral` for Codex) and constrained to [worker-response.schema.json](./resources/worker-response.schema.json).
   - Workers MUST stop without editing and return `status: "NEED_INFO"` or `"BLOCKED"` with `missing_facts[]` if any premise is missing.
   - Never resume a confused worker session: revert unintended edits if needed, pass only verified facts/errors in inline `state_summary`, and start a fresh call.
4. **Automatic fallback to `host-subagent` (or Queen direct)**:
   - If all configured external providers are unavailable, disabled, or hit quota/rate limits, `run_worker.py` returns `status: "FALLBACK_HOST_SUBAGENT"` in JSON.
   - If the active host supports native subagents (e.g., Antigravity `invoke_subagent` with `Model: "flash_lite"`/`"flash"`, Claude Code subagent, OpenCode subagent), the Queen delegates the same `TaskSpec`, strict JSON contract, **and** the global **Anti-Sycophancy & Objective Reasoning** rules (rules 1–6 from `~/.gemini/config/GEMINI.md`, excluding Queen-only Diagram-First rules).
   - If the active host has no native subagent tool (e.g., non-interactive Codex CLI or Cursor), the Queen executes the task directly while preserving the same verification criteria.
5. **Verification split & loop cap (`max_loops = 2`)**:
   - **Code-level verification (Worker)**: `implementer` runs build/test/lint inside its turn and populates `checks`.
   - **Business-accuracy verification (Queen)**: Check `git diff --stat` (no out-of-scope or weakened test edits), verify `checks.passed`, and spot-check 1–2 cited `verified_facts[].evidence` only if risky.
   - Stop immediately on `status == "OK"` + `checks.passed == true` + requirements met. Escalate at most once (`standard` → `heavy`); on 2nd failure or quota exhaustion, fall back to `host-subagent` or handle directly.
6. **Maintenance notices**:
   - [sync_models.py](./scripts/sync_models.py) runs automatically (0-token) on a 7-day TTL, CLI version change, or `~/.codex/models_cache.json` change, storing state in `~/.config/queen-orchestrator/model-registry.json`.
   - If `open_issues` contains `[Codex CLI Update Available]` or `[Model Registry]`, append a 1-line notice at the end of the Queen's final reply.
7. **Presentation migration**:
   - Never dump raw worker JSON or bureaucratic boilerplate. Translate `verified_facts`, `changed_files`, `checks`, and `open_issues` into clear, concise prose with compact visual diagrams.
