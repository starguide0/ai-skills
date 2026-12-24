---
name: spec-guided-development
description: Use when setting up SDD in a project, implementing or changing project behavior, resolving conflicting requirements, adopting specifications, or answering questions about business meaning, decision reasons and implementation evidence across sessions.
---

# Spec-guided development

Use the project's structured specifications as the authority for service meaning and rules. Generate only the human Markdown view from canonical JSON. Implement service behavior in the application language.

For C, C++, Rust, Go, TypeScript, JavaScript and Python use the [same TDD sequence](references/executable-specifications.md#language-independent-tdd) after approval. Run `spec_tdd.py derive`, review coverage gaps and establish independent expected values. Run `spec_tdd.py check-red` before implementation and confirm the failure concerns the intended behavior. After implementation run the fixed cases, `spec_tdd.py diff-test` and native checks. Pin adapter source with `adapter` and supply `adapter_argv` for custom execution. Cover review rules through native integration tests and independent review.

Use [workflow settings](references/workflow.md) for optional B-Lite `red_green`, `app_environments` and `diff_test`. Author only planned tests during `test_authoring`. Require `verify_red` before changing code and preserve sealed tests during repair. Use `spec_kdt.py` for stateful scenarios and register binary Golden Snapshots in check `evidence_files` under A3.

Inspect OpenAPI JSON, SQL and Protobuf summaries alongside raw diffs and any canonical `knowledge_file`. Use `spec_tool.py impact --cross-doc` to trace downstream consumers. Run `sdd_ci.py check` with the team's trust settings, base ref and completed change for managed diffs.

Keep implementation observations distinct from approved intent, and keep unknown reasons unknown.

## Operating inputs

Read [operating controls](assets/operating-policy.json) and the applicable phase in [phase contracts](assets/phase-contracts.json). These are the maintained operating requirements. The coordinator owns writes and phase transitions; implementation/review workers receive the approved baseline and project context in separate invocations.

Locate the project's registered canonical specifications and actual working copy. Preserve unrelated edits and inspect current records on resumption. When adopting existing prose, map its needed meanings, rules, decisions and evidence into structured owners and verify the transfer before retiring it. Do not automatically scaffold a project-wide documentation system or invent missing policies. Use [tooling](references/tooling.md) for registration/approval and [executable specifications](references/executable-specifications.md) for the language.

## Whole-request entry

For managed development requests, use the [Python workflow entry](references/workflow.md) before any application edit. The host passes the actual request and caller evidence. The local scheduler (stdlib or installed LangGraph) dispatches mandatory specification assessment, questions, applicable consent/establishment, implementation, checks, separate review and completion through fixed nodes and conditional routes. Existing Python functions enforce the gates. Workers return schema-bound results; they do not select the next phase or write project files.

When the workflow returns `awaiting_agent`, open its prompt, context and response schema. The current chat handles `agent=main` tasks and returns the requested JSON. For `agent=subagent`, delegate only the supplied task and evidence to a separate reviewer. Use the host's native subagent facility when available and submit the reviewer's own result with its actual agent reference. If a host cannot provide an independent reviewer, keep the review pending until one can return a result. Submit with `agent-result` and follow the next status. Neither the main agent nor the reviewer grants human consent or edits project files directly. The same handoff is used from tool-capable Codex, Claude and Gemini hosts.

Project `workflow` settings add registered checks and human checkpoints using typed conditions; they cannot remove fixed lifecycle gates. Meaning/risk assessment remains an AI task. Keep the effective project registration, policy and executing guards fixed per request. A pending interaction, stale source, missing result or exhausted budget is not completion. Report the returned phase and `completion_current` accurately. Ordinary questions and progress messages do not start a development workflow.

Use the configured Python environment with `requirements-workflow.txt` installed. If a runtime dependency is missing, identify the environment/packages and obtain user consent before installation; reuse explicit installation authorization already given. Graph checkpoints are local SQLite execution metadata; existing SDD records remain the approval/check authority. Resume signals are not consent. Never auto-replay an unresolved in-flight model call. Host registration is explicit. A skill instruction alone does not install a request hook or constrain edits performed outside this entry. Retain the existing approved-batch adapter for hosts that deliberately select that narrower mode; do not run both entry modes for the same request.

## Establish missing specifications and resolve decisions

For an explicit project setup request such as “이 프로젝트에 SDD를 설정해줘”, start the workflow with `--setup-host <codex|antigravity|claude|gemini>` (legacy `--setup-codex` aliases `--setup-host codex`). Present the exact registration preview, including managed code/test paths, checks and the host hook configuration, for user approval. Map directories expected to receive new files with scoped path patterns. For Python check commands in `.sdd/config.json`, include `-B` (e.g. `["python", "-B", ...]`) or ensure `__pycache__/` is listed in `.gitignore` so bytecode generation during `verify --run` does not trigger `files_unchanged_during_checks=false`. Use [the setup procedure](references/workflow.md#project-setup). At `setup_complete`, report the installed hook configuration and any host-specific activation or trust step (such as Codex's separate hook trust approval).

Use the same workflow entry for an explicit managed-development request in an unregistered or empty project. It stages initial structured specifications and their registration for user approval before canonical/application writes. Existing code is observation, not approved policy. In large or multi-domain repositories, do not ask the user to supply CLI flags: inspect the directory layout yourself, select the target domain folders matching the user's natural-language request (for example `src/billing/*` and `tests/billing/*`), and pass them internally via repeated `--scope <pattern>` on `workflow.py start`. If an unscoped bootstrap hits the file or `source_chars` limit, read the returned `directory_summary`, choose the relevant domain `--scope` patterns autonomously, and retry with a bounded request. During `awaiting_registration`, show the selected `discovery_scope` and `excluded_directories` from the preview so the user confirms the boundary once. For new independent owners in a registered project, propose registration additions; prefer updating an existing owner when the meaning belongs there.

Apply [discovery controls and source adaptations](assets/discovery-policy.json). Research available facts first. Ask only unsettled consequential choices, with stable IDs, 2–3 outcome-specific options, explicit user evidence and answered prerequisites; at most three questions per batch. A selected option records an explicit decision. A free-text reply needs a structured AI assessment tied to the latest user evidence and an exact quote. Python validates the assessment before recording resolution or presenting a follow-up under the same ID. Deferred decisions stay pending. A generic acknowledgement leaves the choice unresolved.

Use the workflow's typed answers and pending-decision gates. Initial canonical knowledge retains the resolved IDs and actual answer evidence; preserve chosen meaning and known reasons without copying the interview transcript. No application scaffolding or check execution during discovery. Review purpose, edge cases, impact and verification before candidate approval. Structured owners without existing cases/adapter receive no automatic application-check claim; use actual registered checks or approved manual criteria.

## Recover meaning before changing behavior

Run `spec_tool.py --root <project> context --spec <canonical-json> --target <rule-or-concept-id>` and inspect the cited JSON records. Targets are typed, such as `rule:capacity` or `concept:available-capacity`. Use `impact` for reverse consumers and inspect the relevant actual code/test/data contracts. Freshness and original evidence must be current; missing edges do not prove independence.

Answer from the current rule, its meaning and its applicable accepted decisions. Cite the specification path, record pointer and source reference. Separate recorded rationale from proposed/superseded decisions, observed behavior and unverified references. A hash proves bytes, not consent or the truth of a business claim. Do not manufacture a missing reason from code, database behavior or plausible benefits.

For a consequential question about a recorded decision's reason, use the context packet's `answer_contract` and run `check-answer` before reporting. Copy canonical pointers from its citation list; packet-local array locations are not source citations. Preserve the exact recorded rationale in the structured result and explain it separately for the user. This checks attribution/version; review the explanation's meaning too.

Use that current contract's `schema` directly as the model response schema when supported. `allowed_references` governs citable IDs/pointers; `affected_rules` only locates consumers. An empty allowed list requires an empty answer list. On answer-validation failure, return the actual errors, previous answer and unchanged contract to the answering agent for at most one correction. Preserve both attempts. If specifications or source evidence changed, refresh context before answering; do not retry a stale contract. Remaining errors stop the answer, without changing service policy or silently rewriting its references.

For consequential unresolved choices, first search current evidence, then show distinct feasible options and consequences with a free-text alternative. Reuse precise existing approval. Missing historical rationale alone does not authorize changing a settled rule. An unresolved meaning or policy affecting the requested behavior must be resolved before dependent implementation.

## Propose, establish, implement

Apply [content classification and ownership](assets/content-policy.json) before adding or moving a rule. Locate its canonical owner and compare subject, conditions, exceptions and outcomes with existing definitions; reuse a reference when it is the same rule. Review surviving clauses too. [Content audit](references/content-audit.md) explains deterministic duplicate/reference gates and the semantic review that remains.

The workflow dispatches a separate read-only content review for initial registrations and changed structured specifications before presenting consent. Every candidate rule receives a category and reason; Python checks complete coverage and compatibility with its registered owner. Semantic classification remains an AI judgment. Findings return to bounded replanning without canonical or application writes.

Make a concrete candidate structured delta with acceptance and preserved-behavior criteria. Generate the exact human preview, show changed meaning and impact, and obtain applicable approval. The coordinator's approval step installs the approved JSON and generated outputs before implementation. Recheck original target hashes and approval inputs; do not overwrite concurrent work.

Inspect the exact deltas against the preserved pre-change JSON before consent. Resolve accidental losses; record only intentional approved changes in the plan's `accepted_spec_changes` with their exact IDs and reasons. Do not bulk-acknowledge deletions to unblock a command. Existing rules, meanings, reasons, evidence and relationships are preserved unless their change is explicitly in scope. See [preservation procedure](references/tooling.md#preserve-existing-specification-obligations).

Implementation/repair workers modify only scoped surrounding source/tests. They do not edit canonical specifications, generated outputs, approval controls, structured adapters, fixed expected cases, explicitly protected verification inputs, or registered read-only `shared_dependencies` (classified uniformly by `scripts/write_guard.py` across host direct-edit hooks, planning, implementation, and repair). Protected verification updates must be proposed as `verification_candidates`, pass independent `verification_review`, and receive explicit `--accept-verification` approval before establishment; `shared_dependencies` cannot enter `verification_candidates`. Return a decision request with zero edits when the baseline, protected verification inputs, or shared dependencies must change; a repair `needs_decision` persists a `required_decision` lock that blocks non-decision plans until settled. Approve pending structured deltas using `<doc_id>:<change_id>` (bare `<change_id>` is accepted only when unique across the entire plan, never display codes `S-n`/`V-n`), reviewing the deterministic `approval-summary.md` pinned to the approval token. JSON specification citations require a concrete non-empty JSON Pointer (non-JSON sources keep `""`). When an external or user trust baseline (`trust_baseline.py`) is active, disk contents alone cannot establish an approved baseline; promote user baselines only via explicit `trust_baseline.py promote` outside `workflow.py`. Keep transient progress in runtime records. Use independently checked expectations and observe state after final mutations.

## Verify and hand off

At a completed implementation-batch boundary, run the meaningful checks and a separate read-only review using [review policy](assets/review-policy.json). Do not dispatch on individual saves. Return all findings together; bounded repairs require fresh checks/review. Follow [pipeline invocation](references/pipeline.md) when that adapter is selected.

For externally executed checks, register project-relative `evidence_files` on each check for the reviewable checker source, launcher and applicable provenance. The coordinator captures their pre-change bodies and hashes and supplies selected-check evidence to the reviewer. These files remain outside implementation mappings. Discovery excludes registered reviewer-only evidence; files with another explicitly mapped role are not automatically hidden in later project context. Copied evidence must be verified against the checker actually executed by its provider; a registered path alone does not establish that equivalence.

Before completion, reconcile the approved source, generated artifacts, actual implementation and current evidence. Report the inspected scope and unknowns. A successor must be able to find current meanings, decision reasons, evidence and open questions without the previous conversation. A tool pass does not prove requirement completeness or whole-program equivalence.

Review requests include bounded `prior_implementation` originals captured before application writes, alongside test baselines. Compare them with current sources when assessing preserved behavior and implementation scope. Missing/unreadable baseline bodies remain explicit evidence gaps. A pre-consent content-review pass requires an empty findings list at the response-schema boundary; positive observations belong in classification reasons.

## On-demand tool manuals

- [Freshness](references/freshness.md): on-demand hashes, session reading receipts and interrupted publication recovery.
- [Host events](references/hooks.md): explicit event delivery and implementation-ready signals; native registration requires actual host integration.

Technical diagrams, design explanations and user guidance may be generated or retained for their actual consumers. They do not override the registered rule authority. Completion grants no permission to commit, publish or deploy.
