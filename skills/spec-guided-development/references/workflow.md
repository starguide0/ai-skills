# Python request-to-completion workflow

`workflow.py` is the full-request entry. Python prepares work, validates approval, applies proposals, runs checks, records review and closes the request. The current chat provides AI responses using local files and a result command. The independent reviewer receives tasks through the same handoff. For an already approved batch managed separately, see `pipeline.py`.

## Fixed lifecycle and human boundaries

Python requests a structured pre-code assessment of every supplied canonical specification and actual source. The worker identifies inspected paths, actual source pointers, an explanation and whether it can implement within current specifications, needs changed specifications, or needs a user decision. Missing/contradictory assessments reject before implementation dispatch. Python validates attribution and versions; it does not prove the AI's interpretation is correct.

The coordinator prepares only affected canonical owners plus declared consumers, generates structured previews, and uses the existing content/preservation checks. Actual candidate changes always require human authorization; project rules may require approval even for unchanged specifications. Implementing the existing baseline may reuse the originating request's caller-supplied authorization when no configured extra approval applies. It cannot silently acknowledge specification deltas.

Approval uses the displayed interaction token and exact pending change IDs. The controller pins the approved binding, inputs and source snapshot across establishment and replay. Its core approval call supplies `--expected-binding`, which rejects a changed candidate before establishment. Canonical JSON and the generated Markdown view are installed before implementation. Existing exact delta consent is reused only when it still matches.

Read-only workers propose either full `content` or sequential `edits[].hunks` for each path with its original `before_sha256`. New files require `content` and a null hash. Each nonempty `old_text` must occur once in the current text after newline normalization. Replace it with `new_text` and preserve the predominant CRLF or LF convention. No-op edits fail. The batch allows 800,000 bytes of content and serialized hunks combined and 2,000,000 bytes of final output.

Diff-First review uses 20 lines of context for changed non-JSON text over 20,000 characters when a prior body exists and the diff is smaller. Read `diff_first` against `prior_sha256` and use the prior body for `unchanged_from_baseline`. The default inline source budget is 200,000 characters. Windows resolves bare commands such as `pnpm` using PATH while retaining argument arrays, job cleanup and `shell=False`.

For `--base-ref`, a current completion on a clean tracked tree covers first creation of the exact default `.sdd/freshness.json` for the registered document paths. Subsequent changes remain subject to scope checks.

Python validates the entire batch before replacement, including syntax, registered source/test categories, exact planned paths, approval and original content versions. New files must be visible to the existing Git working-copy inventory; ignored untracked paths reject rather than escaping version/review coverage. A commit is not required. Single replacements are atomic and checked immediately before replacement; there is no global filesystem transaction or lock over external editors.

Real failing checks can go to bounded repair when configured. A fresh review/check cycle follows repair. Unknown/stale evidence and failed process cleanup stop. New policy choices from planning, implementation or reviewer-driven repair return to the user. Required manual evidence uses existing `record-manual`. Completion requires current selected checks and a separate structured review; extra project confirmation is tied to the reviewed snapshot. Core completion receives the intended snapshot and approval binding and checks both before writing closure, then rechecks file versions immediately before the write. Interrupted core completion is reconciled against the exact intended current closure rather than replaying a terminal mutation.

## Optional local verification

For mixed plans in Red/Green mode, establishment leads to `test_authoring` with a test-only allowlist, then `verify_red`. At least one selected check must fail as Red. Broken checks block dispatch. Inspect the reason for failure. SHA-256 seals protect the authored tests through implementation and repair. Differential checks follow successful core verification for every configured structured adapter and repeat after repairs.

Use `spec_tdd.py derive --env ui` for environment obligations. Run `spec_kdt.py validate` and `run` for stateful JSON scenarios. Register binary snapshots in `checks[].evidence_files` for A3 protection. Supply PNG replacement candidates as `data:image/png;base64,...` in `content`. Review and approve the exact change ID bound to decoded bytes. Review `spec_adapters.py` summaries before the unified diff, include non-IR `knowledge_file` inputs and inspect `impact --cross-doc`. In CI use `sdd_ci.py --root PROJECT check --base-ref REF --change ID` with an explicit trust mode and trusted records. See the [local CLI examples](../README.md#로컬-sdd-검증-설정).

## Project policy

Add an optional `workflow` object to the existing `.sdd/config.json`. Explicit CLI start chooses this workflow even without `enabled`; automatic host intake requires `enabled:true`. For explicit start in an unregistered/empty project, the coordinator stages initial specifications and registration for exact approval; it initializes Git only when required and displayed in that approved package. On explicit start only, a missing freshness index is derived from registered canonical paths. Registration writes only the approved canonical/derived/control package. No watcher, package or global hook is installed.

Defaults live in `assets/workflow-defaults.json`. Missing fields use those defaults. Model-role and limit objects merge by field; `rules`, `baseline_checks`, and `repair_on` replace their lists.

| Setting | Meaning |
|---|---|
| `version` | Integer `1` |
| `enabled` | Allow explicit `development-request` host intake; default false |
| `tdd_mode` | `off` (default) or `red_green` for plans with both tests and non-test code |
| `app_environments` | Unique entries from `http-api`, `sql-db`, `external-api`, `ui`. Default empty |
| `diff_test` | Merge by field. Defaults are `enabled=false`, `count=100` random inputs, `seed=42`, `include_invalid=false` |
| `baseline_checks` | Registered names required for every request; default all registered checks |
| `rules` | Conditional additional checks and checkpoints |
| `repair_on` | Subset of `check_failure`, `review_findings`; default both |
| `limits.max_plans` | 1..5 consecutive invalid-plan attempts; default 3 |
| `limits.max_question_rounds` | 1..100 question rounds; default 8; unresolved decisions remain blocked at the limit |
| `limits.max_repairs` | 0..10 total check/review repair attempts per request; default 1 |
| `limits.timeout` | 1..1800 seconds per external worker/core command; default 600 |
| `limits.source_chars` | 1..2000000 unique original-body characters per inline source bundle; default 200000; not a token/context-length guarantee |
| `models` | Model settings for integrations that explicitly inject a worker; chat hosts choose their own models |

The CLI uses the chat handoff. It uses no provider credentials and starts no model process. The main chat uses its current model. Review follows the host's subagent controls. The commands and response schema are the same for Codex, Claude and Gemini. The host needs local shell/file access. When native delegation is unavailable, an independent reviewer can use the task files and return the response through the coordinating chat.

| Host | Load the skill and delegate review |
|---|---|
| OpenAI Codex | Link the skill under `.agents/skills` and delegate the review in the current chat. [Codex subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents) |
| Claude Code | Use the marketplace plugin or place the skill directory under `.claude/skills`. Delegate through Claude Code's subagent tool. [Claude Code skills](https://code.claude.com/docs/en/skills) · [Claude Code subagents](https://code.claude.com/docs/en/sub-agents) |
| Gemini CLI | Link the skill with `/skills link` or place it under `.agents/skills`. Use a Gemini subagent with access to the task files. [Gemini CLI skills](https://geminicli.com/docs/cli/skills/) · [Gemini CLI subagents](https://geminicli.com/docs/core/subagents/) |

A rule has exactly `id`, `when`, `checks`, `require`. `checks` selects existing configured checks (including registered `sdd-ir:<id>`); it cannot supply new commands. `require` contains `approval` and/or `completion_confirmation`. Unknown fields, operators and check names reject. Config cannot skip preflight, actual-change approval, source/version checks, verification or separate review.

Condition forms:

```json
{"all":[{"fact":"risk","equals":"high"},{"fact":"implementation_paths","matches":["src/storage/*"]}]}
```

Use `all`, `any`, `not`, or a leaf with one fact and `equals`, `contains`, or `matches`. No Python expressions, dynamic imports or arbitrary condition code are evaluated. Matching patterns use Python fnmatch semantics. Source paths remain separately validated inside the project.

| Fact | Origin |
|---|---|
| `risk` | AI's low/medium/high classification; semantic judgment |
| `specification_changed` | Python compares submitted candidates with current canonical bytes |
| `implementation_paths` | AI proposes exact targets; Python validates registration, scope and visibility |
| `affected_documents` | Python traverses declared mappings/dependencies for proposed paths and changed canonical owners; unknown relations still need review |
| `has_manual_criteria` | Python detects manual procedures in the proposed criteria |
| `verification_changed` | Python detects proposed protected verification input candidates (`verification_candidates`); forces human approval |

Policies are evaluated over these typed facts; moving evaluation into Python does not make AI-supplied facts deterministic. The effective policy, registration/check definitions and executing guard versions are fixed per request. Edit configuration for subsequent requests, not to relax an active failing request. Trust baseline mode (`external-manifest` or `user-baseline`) cannot be configured or downgraded inside `.sdd/config.json`.

## Trust baselines, decision locks and protected verification updates

- **Trust baselines (`trust_baseline.py`)**: Reading current disk contents does not by itself establish an approved baseline when a trust mode is active (`external-manifest` via external path, or `user-baseline` under `~/.sdd/baselines/<project-id>.json`). Initialize local baselines explicitly with `trust_baseline.py --root <project> init --confirm`. `workflow.py` never writes trust baselines; after a spec- or verification-changing installation completes, advance `user-baseline` with `trust_baseline.py --root <project> promote --from-change <id> --expect-target <digest>` (adding `--accept-incomplete` for installed but incomplete changes, or `--then-start <next-id> --request-file <file> --evidence <ev>` for consecutive runs). Local promotion is rejected in `external-manifest` mode.
- **Persistent `required_decision` lock**: When check repair, review repair or chat repair returns `needs_decision`, `run.json` persists `required_decision`. While locked, any `plan`, `registration` or edit-bearing response transitions immediately to `blocked`. Pure question format errors keep the lock and consume `plan_failures`. The lock clears only after all linked user decisions settle.
- **JSON citation pointers**: JSON specification citations in `spec_check.references` and answer assessments require a concrete non-empty JSON Pointer (e.g. `/rules/0`). Non-JSON sources continue using `""`.
- **Protected verification updates**: Structured adapters, independent cases, check `evidence_files` and manifest-protected tests are excluded from implementation/repair writes and bound to approval and completion digests. Legitimate updates are proposed as `verification_candidates[]` in `planning`, stored under `.sdd/changes/<id>/verification.json`, reviewed by an independent `subagent` (`verification_review`, `pass` required), and approved via explicit `--accept-verification <id>` alongside `--accept-change`. Approval binding pins both pre-change and post-change digests so installation preserves binding while post-install tampering invalidates approval and completion.
- **Scoped approval IDs and deterministic `approval-summary.md`**: Structured specification approvals use `<doc_id>:<change_id>` (`--accept-change <doc_id>:<change_id>`). A bare `<change_id>` is accepted only when that ID appears in exactly one document across the entire plan (including already-accepted and pending deltas); ambiguous bare IDs, mixed bare/scoped duplicates, unknown document IDs, and display codes (`S-n`, `V-n`) are rejected. Python deterministically renders `.sdd/runtime/workflows/<id>/approval-summary.md` from `approval-view.json` (with full untruncated values, raw candidate diffs even when structural delta count is 0, and exact approval IDs) and pins `summary_file`, `summary_sha256`, and `summary_renderer_version` in the `awaiting_approval` token; deleting or modifying the summary invalidates approval.
- **Unified write guard (`write_guard.py`) and read-only `shared_dependencies`**: `scripts/write_guard.py` classifies paths uniformly across `codex_write_hook.py`, `workflow.py`, and `pipeline.py` into `canonical_or_control`, `verification_protected`, `shared_readonly`, `managed_code`, and `unmanaged` (checking lexical/resolved paths, symlinks, and platform casefold). Optional `shared_dependencies` entries (`{path, consumers, checks}`) in `.sdd/config.json` are strictly read-only even when matching a `code` glob, cannot be edited via `verification_candidates`, pin their digests in approval binding, force their declared checks into `verify --run`, and are supplied as read-only context/baselines to planning and review.

## CLI and interaction

Before consent for initial registration or changed structured sources, the planning node dispatches an independent read-only candidate-content review. Its result covers every candidate rule and is checked against the registered content categories. Findings return to bounded replanning; no canonical/application write occurs. The proposal and completed review are durable, version-bound inputs, not new consent.

Registered checks may declare `evidence_files`, an array of existing project-relative paths for checker source, launchers and provenance. These files participate in pre-change test-body capture and selected-check review inputs. Keep them outside implementation mappings. Verify any copied source against the actual external checker; the configuration does not authenticate external equivalence. An evidence count or successful check exit cannot replace inspection of the assertions.

`<scripts>` is this skill's scripts directory. `<project>` is the existing Git working-copy root with registered specifications/checks. The host or coordinating agent records the real request under runtime and preserves its user-message reference. Users need not author workflow files manually.

```text
python <scripts>/workflow.py --root <project> start --id change-one --request-file .sdd/runtime/requests/change-one.txt --evidence user-message-reference [--scope src/billing/* --scope tests/billing/*]
python <scripts>/workflow.py --root <project> status --id change-one
python <scripts>/workflow.py --root <project> agent-result --id change-one --token <displayed-token> --actor main --evidence <actual-agent-reference> --result-file .sdd/runtime/responses/change-one.json
python <scripts>/workflow.py --root <project> answer --id change-one --token <displayed-token> --answer <user-choice> --evidence <user-message-reference>
python <scripts>/workflow.py --root <project> approve --id change-one --token <displayed-token> --evidence <actual-approval-reference> --accept-change <doc-id>:<change-id> --accept-verification <displayed-verification-id>
python <scripts>/workflow.py --root <project> confirm --id change-one --token <displayed-token> --evidence <actual-confirmation-reference>
python <scripts>/workflow.py --root <project> advance --id change-one
```

Repeat `--accept-change` for the exact displayed pending IDs. A generic source change may have no structured pending IDs but still needs the exact approval token. Do not auto-fill consent just to unblock the command. The approval preview links the actual candidate files and structured deltas.

`manual --id ... --criterion ... --reviewer ... --result pass|fail --evidence-file ...` records the existing version-bound manual evidence. `resume --id ... --evidence ...` retries a blocked phase only after inspection, retaining all consumed budgets. It cannot reset a policy version or resume failed owned-process teardown. Other actors' changed inputs require refreshed assessment/consent; the controller does not overwrite them to restore its old context.

Status returns `phase`, `next_action`, `interaction`, `policy_current`, `completion_current`, `completed`, and an evidence-record path. An interaction is a real wait without a background process. Exit code zero for a waiting/status result is not completion. `completed` is true only for a current completed closure; an old completed phase can remain historical while `completion_current` is false.

For `awaiting_agent`, read the `prompt`, `context`, and `schema` paths from `interaction`. The prompt and context define the work available to the assigned `agent`. Submit the JSON response with the supplied `token` and `--actor main` or `--actor subagent` as assigned. Give an actual chat/agent reference as evidence. The workflow checks the task files, response structure, actor label and project version. Agent identity is a host assertion. Record approvals and answers only as separate user events.

## Project setup

For an explicit SDD setup request in a supported host (`codex`, `antigravity`, `claude`, `gemini`), save the user's request in the target project's runtime directory and use the normal `start` command with `--setup-host <host>` (`--setup-codex` remains a backward-compatible alias for `--setup-host codex`). Use the configured Python environment, which will also run the installed hook. For a new SDD project, propose canonical owners, mapped code/test paths and executable checks based on actual project evidence. Use scoped directory patterns such as `src/payments/*` where the coverage should include future files. For Python check commands in `.sdd/config.json`, pass `-B` (e.g. `["python", "-B", ...]`) or ignore `__pycache__/` in `.gitignore` so `verify --run` does not fail `files_unchanged_during_checks` due to generated `.pyc` files. An already registered project previews its current mapping and checks.

The `awaiting_registration` preview shows the mappings, check arguments, exact `host_hook` configuration for the selected host (`.codex/hooks.json`, `.agents/hooks.json`, `.claude/settings.json`, or `.gemini/settings.json`), and any `ignore_updates`. `--setup-host` stages approval-gated `.gitignore` updates only for pure SDD local runtime paths (`.sdd/runtime/` and `.sdd/changes/`); it does not modify `.prettierignore` or auto-ignore host hook files, `__pycache__/`, or `*.pyc`. Installed agent skill directories (`.agents/skills`, `.claude/skills`, `.gemini/skills`, `.codex/skills`, including symlinks) are excluded from bootstrap discovery while preserving host hook configs in control-scoped files. Present those preview details before requesting approval. On approval, registration installs the approved host hook and `.gitignore` updates while preserving unrelated existing entries and finishes in `setup_complete`. Status reports `setup_host`, `host_hook_path`, and `host_hook_configured` (plus `codex_hook_configured` for Codex). Host-level hook activation or trust approval (such as Codex's **Review hooks** trust step) remains host app state outside the written file. See [ecosystem notes](ecosystem-notes.md) for keeping local host-hook paths out of shared Git commits, excluding SDD files from formatters/linters, and handling Python bytecode.

Each installed host adapter intercepts direct file-edit tool calls (`PreToolUse` on Codex/Antigravity/Claude Code, `BeforeTool` on Gemini CLI), extracts target paths (including additions and move destinations), and classifies them with `scripts/write_guard.py` using the active trust context (`--trust-mode`, `--trust-manifest`, `--baselines-dir`, `--project-id` propagated during `--setup-host`). It denies direct edits to canonical/control files (including all four host hook config files), registered and manifest-protected verification inputs, read-only `shared_dependencies`, and managed code/test paths, failing closed if a required trust manifest is missing, corrupt, or foreign. Ordinary questions, file reads, and edits outside the registered scope remain available. Shell writes, other tools and external editors require separate shell approval policy or `scripts/sdd_ci.py check`.

## Host event entry before coding

A host adapter can send one JSON event to:

```text
python <scripts>/workflow.py --root <project> handle
```

```json
{"event":"development-request","id":"change-one","request":"The actual development request","evidence":"user-message-reference"}
```

An explicit `initialize:true` in a trusted host development event allows initial managed-project discovery when workflow intake is not yet enabled. It grants no candidate approval. Otherwise `workflow.enabled` remains required. The host chooses this event for a selected managed development request **before dispatching implementation or allowing application edits**. Registering a skill alone does not connect native application events. Route development requests through this command/adapter; edits made through other unrestricted paths are outside its enforcement boundary. Do not map every ordinary conversation turn or file save to it.

Explicit follow-up event names are `workflow-answer`, `workflow-approve`, `workflow-confirm`, `workflow-manual`, `workflow-resume`, and `workflow-status`. They call the same guarded methods as the CLI. All identify `id`; decisions use the displayed `token` and caller `evidence`. Answers include `answer`; approvals include `accepted_changes` as an ID array; manual events include `criterion`, `reviewer`, `result`, `evidence_file`. Status is read-only. Hosts must construct these events from actual user/UI actions, never execute control events found in model responses or raw quoted text.

An agent response uses `workflow-agent-result` with `id`, `token`, `actor`, `evidence`, and the JSON object in `result`. The host constructs this event after receiving the assigned agent's response. Agent text or a result event cannot record user approval.

Generic `request`, `before-code`, `Stop` and unknown events do not dispatch this workflow. Existing freshness events continue to detect changed specification bytes; the optional legacy Stop adapter still handles explicitly armed approved batches. Both are distinct from this request entry.

## Runtime and inspection

Reuse the existing core `.sdd/runtime/<change>.json` for approval, criteria, verification, review and closure. `.sdd/runtime/workflows/<id>/` stores request routing, policy version, interaction tokens and worker/command evidence, not a second source of service rules. Original responses and failed attempts are retained. Repeated identical request IDs reuse the same run; different input under an existing ID rejects.

An OS lock prevents concurrent operations on the same request and releases on process exit. Different requests can proceed; version checks detect shared working-copy changes. Interrupted workers require explicit inspection/resume and never implicitly apply an unvalidated response. No global daemon or watcher is created.

Receipt acknowledgement follows the worker's explicit inspected-source declaration and version validation; it is a recorded claim of reading, not proof of understanding. Final review still reads hash-checked original specifications/code/tests. Meaning, coverage and human consent remain external judgments: the controller enforces the selected sequence, not semantic truth.

## Initial registration and decision records

An explicit start needs no existing config, specification or Git repository. A project with existing registered specifications but no repository first receives a repository-only approval package; it preserves those specifications and resumes normal planning after approved Git initialization. A read-only planner gets bounded observed project sources and marks them as observations. Python scans contents for versions; common dependency folders and runtime/proposal files are excluded from discovery. It does not send `.env` files or non-source binary content as discovery bodies. Oversized discovery stops rather than silently truncating inputs, returning a lightweight `directory_summary` (file counts and source-char totals per directory) so the coordinating agent can autonomously select domain `--scope <pattern>` values (repeated on `workflow.py start` or passed as `"scope": [...]` in a `development-request` event) without requiring users to type CLI flags. When `--scope` is active, discovery hashes only the selected paths plus SDD control files, skips unrelated directories during traversal, and includes `discovery_scope` and `excluded_directories` in `registration-preview.json` for explicit user approval.

The planner returns typed questions or a registration candidate. Registration contains only new canonical owners and additional checks; it cannot replace an existing definition or command. New owners use valid SDD IR JSON and a generated Markdown view. Register `cases` to select the `sdd-ir:<id>` reference check. Add `adapter` to pin a source file, and optionally `adapter_argv` to specify the command. A command alone can run the adapter with cases but cannot pin source files. Cases alone do not observe the application. Canonical/generator integrity checks still apply; application criteria need real checks or manual evidence.

Python validates the full proposed config in an isolated temporary mirror without executing checks. It audits classification, references and exact duplicates. The `awaiting_registration` interaction exposes a package and preview path, both pinned by digest, plus the source snapshot. Approval installs only its exact files with reentrant per-file progress; configuration is published last. The controller updates its policy binding only across this approved registration transition, then resumes normal planning. No invented empty approved specification is used. Initial answered decisions must appear under their stable IDs in canonical accepted decisions with actual answer evidence; this checks traceability, not semantic equivalence.

Question objects have exactly `id`, `subject`, `question`, `options`, `recommended`, `depends_on`, `affects`. Each of 2–3 options has `id`, `label`, `consequence`. Only already answered prerequisites can be used; settled IDs cannot be re-asked. Decisions live in the existing request runtime record and are supplied to subsequent workers. Recommendations do not resolve a question.

For multiple decisions use:

```text
python <scripts>/workflow.py --root <project> answer --id <change> --token <displayed> --answers-file .sdd/runtime/answers.json --evidence <user-message-reference>
```

The JSON file is an array, for example `[{"id":"retention","option":"retain","text":""}]`. The whole batch must cover pending decisions and validates before mutation. `option:null` with nonempty text is a custom answer; `option:'defer'` with an explanation remains pending. For one question only, legacy `--answer` text records a custom answer; it never guesses an option ID. Host `workflow-answer` can pass the same array as `answer`.

The planner first assesses received custom answers in a read-only call. Each assessment returns the question ID, latest user evidence reference, an exact quote, a reason, and a verdict. Python checks the response against the pending replies, source snapshot, and any cited canonical references. `resolved` records the decision, `clarify` presents a follow-up with the same ID and options, and `deferred` keeps the decision pending. Clarifications consume the shared question round budget. Follow-ups preserve prior wording and answers in the request record. Implementation and initial registration require all in-scope decisions to be resolved.

Valid question rounds are independent of invalid-plan retries. Budget exhaustion preserves pending choices and stops implementation; inspect/re-scope or start a new request with an explicitly revised policy. Review/repair decision summaries return to the planner for valid options rather than making up user choices in Python. No process stays alive while awaiting the user.

## Local execution layer

The stdlib scheduler uses the guarded phase in `run.json` when the graph packages are unavailable. Run Python with `-S -B` for that mode. It uses the same phase handlers, transition budget and approval boundaries. Keep the runtime consistent across calls. Graph-specific checkpoints below apply only to installed LangGraph environments.

For SQLite graph checkpoints install `requirements-workflow.txt` into the Python environment that invokes `workflow.py`. The validated versions are LangGraph 1.2.21 and langgraph-checkpoint-sqlite 3.1.3. A dedicated venv avoids changing another project's dependencies. Core `sdd.py` checks use the standard library.

`workflow_graph.py` compiles separate planning, registering, establishing, implementing, verifying, reviewing and completing nodes. Allowlisted conditional routing selects the next node using the validated SDD phase. The planner/implementer cannot name arbitrary next nodes. Existing guarded APIs accept user answers, exact approvals, manual evidence and confirmations. Approval establishment also runs through graph nodes, stopping before the next planning/implementation/check boundary to preserve those APIs' synchronous establishment contract.

The per-request SQLite database is `.sdd/runtime/workflows/<id>/graph.sqlite3`. Its `thread_id` is the request ID within that project-local database. Checkpoints store routing metadata; run.json/core change records retain approval and evidence authority. SQLite handles close after each call. No daemon, local server or cloud account is needed for scheduling. LangSmith tracing is disabled in the execution context, including when inherited environment variables enable tracing. Model invocation still uses the selected existing adapter and may contact its provider.

The `await_input` node reads metadata and calls `interrupt()` without model dispatch or application writes beforehand. A low-level `Command(resume=...)` cannot grant approval; resumed execution rechecks authoritative SDD records. A deferred or unanswered choice pauses again. Repeated advance without changed input does not resume or re-call a model.

Graph execution uses synchronous checkpoint durability. If a phase record advanced before a checkpoint was committed, re-entry reconciles the current guarded phase. A model result persisted before interruption is reusable only when its context/schema and result hashes still match. An unfinished in-flight call requires inspection; it is not automatically submitted again. Partial external state still uses existing establishment/write recovery checks. Normal operator resume after inspection clears pending-call cache references while retaining original evidence files.

Engine fingerprints include graph source, declared dependency pins and installed runtime versions. Old active requests do not hot-reload a new execution policy. Inspect preserved evidence and start a new request under the current engine where a prior fingerprint differs. Existing valid current records without a checkpoint can enter the graph at their validated phase. Existing service specifications are not rewritten during engine migration.

## Testing approved behavior

After establishment run `spec_tdd.py derive` to identify missing cases, then independently author expected results and follow the protected verification procedure for changes. Before editing the application run `spec_tdd.py check-red` and inspect the failure. After implementation run fixed cases and `spec_tdd.py diff-test` against the same adapter. Register native integration checks for review-only concerns. These standalone commands supplement the normal verification and review stages. See [language-independent TDD](executable-specifications.md#language-independent-tdd).
