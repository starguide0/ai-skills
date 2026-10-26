---
name: spec-guided-development
description: Use when implementing or changing project behavior, resolving conflicting requirements, adopting existing specifications, or reconciling specifications with code and tests during natural-language development. Distinguish contract changes from presentation-only edits and scale documentation to the project.
---

# Spec-guided development

Keep approved intent, implementation and verification aligned across changes and sessions.

## Establish project conventions

Read project instructions, authoritative specifications, affected code and tests. Reuse established document ownership, approval, review and release procedures. Identify only the missing controls; do not introduce a parallel proposal system or status ledger when the project already supplies equivalent evidence.

If documentation scope has not been decided and the task warrants establishing it, explain what lasting information needs an owner and its maintenance cost. Offer using existing contracts without a new documentation system, or managing the minimum necessary specifications. Obtain the user's choice before scaffolding. Reuse that choice in later tasks. Ordinary implementation requests do not authorize a project-wide documentation migration.

Consider graph search separately from documentation scope, when relationships or search needs justify it. Use the optional upstream **graphify** skill according to [Graphify integration](references/graphify.md). Check for a compatible installation first. Before installation or a version change, disclose the package/version, destination, purpose and download, and obtain explicit user consent. Graph usage is not installation consent. Reuse the same applicable approval; if declined, continue with source-document search.

Create planning, design, architecture, schema or verification documents only when actual consumers and independently maintained information justify them. Reuse existing documents and executable schemas. Do not fill templates with invented requirements. Explain proposed document ownership before creation. See [document boundaries](references/document-boundaries.md).

## Refresh the relevant evidence

When the host supports event integration, use the [deterministic event runner](references/hooks.md) for disk audits and revision comparison. An adapter must invoke it and deliver its JSON output; the skill alone does not install hooks. Do not infer freshness from an event's successful exit or automatically acknowledge reading. Treat retry/error results as unverified and preserve nonblocking reads.

For managed local specifications, use [shared freshness](references/freshness.md), or an existing equivalent revision mechanism. Audit on adoption/resumption and before dependent edits. Check the published revision before spec-dependent responses; reread on change and acknowledge per chat. Editing markers inform readers without blocking them. Publication is neither approval nor implementation evidence. Current disk contents determine what exists; Git supplies history.

Start with the requested behavior and trace consumers, state transitions, data and permissions whose contracts could change. Use the existing index, graph or `.sdd/config.json`. Validate graph freshness and original evidence before relying on relationships. Missing edges mean unknown coverage, not independence. Report the scope actually inspected.

| Request meaning | Response |
|---|---|
| Idea or exploration | Discuss without treating it as implementation approval. |
| Existing specified behavior | Implement the approved contract; reuse prior decisions. |
| New or conflicting/undecided behavior | Resolve consequential decisions and obtain approval for a concrete delta before dependent implementation. |
| Presentation only | Update the UI and the existing design/content owner where applicable. |
| Internal refactoring | Preserve contracts; record only lasting design decisions that matter. |

Classify behavioral meaning, not line count or UI element type. Existing code is evidence of implementation, not necessarily approved intent. Do not infer unspecified state transitions or data handling from one related constraint.

## Resolve missing decisions

Find answers in existing material first. For unresolved choices, show the relevant rule and source, then feasible options with distinct consequences and a free-text alternative. Recommend with project-based reasons; do not manufacture alternatives when only one valid path exists. State important remaining decisions. Questions should expose assumptions rather than create a recurring interview stage.

Show current → proposed behavior, affected contracts and acceptance criteria. Implement after the human approves that meaning; an earlier instruction approving the same precise delta counts. A broad direction does not approve unspecified details. Ask again only when required meaning changes. Silence and AI-created records are not consent.

## Express and implement the approved change

Use the project's existing change representation: a reviewed diff, issue, proposal or other durable evidence. In a lightweight project, an explicit in-chat delta and existing artifacts may suffice. In a managed project, preserve the approved target, affected consumers and acceptance/regression criteria. Include consumers that must remain unchanged. Add documents or tracking only where evidence would otherwise be lost.

Approval must establish the target before dependent implementation. Follow the project's branch/merge convention for when that target becomes canonical. A candidate may remain separate until code and specs merge together; a project may instead publish an approved target before implementation. In either case, distinguish intended behavior from implemented behavior and make unfinished work discoverable.

The bundled [change helper](references/tooling.md) is one implementation of these controls, not a mandatory SDD methodology. Use it when selected for the project and its constraints fit. It requires canonical candidate contents at verification time, but does not require replacing canonical documents before starting code. Do not duplicate a sufficient project workflow just to run it.

When new scope or meaning appears, extend the affected plan and obtain the applicable approval. Fix code that violates an approved specification. If the specification is wrong, revisit that decision rather than weakening requirements or tests to manufacture success.

## Verify and finish

Map acceptance and preserved behavior to suitable evidence. Run appropriate automated checks and inspect their assertions; a zero exit code does not prove the right behavior was tested. Use manual inspection where automation cannot establish the criterion. Record the approved procedure, actual result, reviewer, evidence and inspected version. A planned inspection or user request to finish is not a passing result. Never substitute a no-op command for missing evidence.

Review the actual specification/code/test changes against every criterion, including preserved behavior and unresolved questions. Use existing review records when sufficient. The bundled helper supports automated, manual and mixed criteria; its records are caller assertions, not authenticated proof that a person performed the review. Changes to the target or inspected implementation require checking evidence freshness again.

On resumption, inspect current specifications, implementation and active work records before trusting conversation memory. Reuse applicable approvals. If multiple changes match, resolve the target. Preserve paused work, and distinguish cancellation of a work record from reversal of file edits.

Finish only when approved scope, implementation and current verification evidence agree. State what was verified and what remains unresolved. Keep current facts in their authoritative owners and history in version control; preserve rationale when it helps future decisions. Review temporary inputs before removing them. Existing helper limitations are documented in its reference and must not be generalized into project rules.

Coordinate overlapping work before verification. Advisory freshness does not make concurrent code writes safe. Other skills may supply implementation techniques without creating competing approvals or sources of truth. Completion does not grant permission to commit, publish or deploy.
