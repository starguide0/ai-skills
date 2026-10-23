---
name: spec-guided-development
description: Use when implementing or changing project behavior, resolving conflicting requirements, adopting existing specifications, or reconciling specifications with code and tests during natural-language development. Small UI requests may change service contracts; ordinary presentation edits receive proportionate handling.
---

# Spec-guided development

Keep approved intent, implementation and verification aligned across changes and sessions.

## Choose project adoption scope

Reuse an existing project decision. If none exists, inspect the project and briefly explain which persistent facts need owners, the proposed documents and maintenance cost. Offer choices: use existing contracts without adding a documentation system; manage the minimum necessary specifications; or manage specifications with Graphify search and relationship analysis. Let the user choose before scaffolding. Ordinary implementation requests do not authorize a project-wide documentation migration. Existing contracts still apply in every mode.

Create planning, design, architecture, schema or verification documents only when a concrete consumer and independently maintained facts justify them. Reuse executable schemas and existing documents. Present missing behavior as unresolved rather than inventing it to populate a template. Record the chosen mode in an existing project guidance/config location and revisit only when project needs change. A choice of documentation mode does not approve unspecified functional changes.

For managed specifications, use [shared freshness](references/freshness.md): audit on adoption/resumption and before dependent edits, check the published hash before spec-dependent responses, reread on change, and acknowledge per chat. Begin/end markers are advisory and never block other readers. Publication does not approve a specification or prove implementation. Use the current disk contents when reconciling changes; Git is history, not a freshness boundary.

For graph-backed management, load the upstream **graphify** skill as described in [Graphify dependency](references/graphify.md). Validate corpus coverage and index freshness before using relationships. Do not require Graphify for basic edits or treat inferred relationships as authoritative constraints.

Before installing Graphify or changing its installed version, explain the package/version, isolated destination, purpose and network download, and obtain explicit user approval for that installation. Choosing graph-backed management alone is not installation consent. Reuse approval for the same stated installation; never invent approval evidence. If declined or deferred, continue with source-document search and basic SDD without installing.

## Determine the relevant contract

Read project instructions, authoritative specifications, affected code and tests. Use an existing index or `.sdd/config.json`. Start with the requested behavior and trace its consumers, state transitions, data and permissions when their contract may change. Record gaps in coverage rather than claiming the whole project was checked.

| Request meaning | Response |
|---|---|
| Idea or exploration | Discuss without treating it as implementation approval. |
| Existing specified behavior | Implement the approved contract; reuse prior decisions. |
| New behavior or conflicting/undecided contract | Resolve the decision with choices and obtain approval for a concrete delta before implementation. |
| Presentation only | Update the UI and its existing design/content owner where applicable. |
| Internal refactoring | Preserve contracts; record only meaningful lasting design decisions. |

Classify the behavioral meaning, not the number of lines or type of UI element. Existing code shows implemented behavior, not necessarily approved intent. Do not derive unspecified state transitions or data handling from a single related constraint. For document ownership and adoption, read [document boundaries](references/document-boundaries.md).

## Resolve only the missing decisions

Find answers in existing material before asking. Present the relevant rule and its source, then two or three feasible directions with distinct consequences. Recommend only with a project-based reason; allow a free-text alternative. Say which important decisions remain after the choice. Socratic questions should expose an unresolved assumption, not create a recurring interview stage.

Show the concrete current → proposed behavior, affected contracts and acceptance criteria. Implement only after the human approves that meaning; a prior instruction approving the same precise delta counts. A direction choice does not approve unspecified details. Ask again only when meaning changes. Silence and AI-created records are not consent.

## Prepare a reviewable change

In existing-contracts-only mode, resolve material changes with a concrete in-chat delta and applicable existing project artifacts; do not scaffold the managed lifecycle below. Recommend managed adoption when persistent unresolved contracts justify it, but preserve the user's choice.

In managed modes, for material contract changes, prepare a short proposal and candidate contents for changed canonical documents. Keep candidates separate until approval. Include affected consumers even when their contracts remain unchanged, linking each to acceptance or regression criteria. Reuse the project's existing change artifacts; do not add a second PRD/history layer.

Use [tooling](references/tooling.md) to bind the approved proposal, document candidates, affected-document decisions and validation commands. Commands are for the agent/CI; users can continue in natural language. Cosmetic edits can use ordinary project checks without this change protocol.

Record genuine user approval, then apply the approved specification candidates before dependent code. An approved specification is the target contract; it is not proof of implementation. Preserve the active change record and implementation diff so a later session can distinguish proposed, approved/in-progress, paused and completed work. Do not describe target behavior as implemented until completion is verified.

## Implement and verify the approved change

Trace impacts through declared dependencies and inspect unmapped changes. Extend a plan and obtain applicable approval when new scope or meaning is discovered. Never hide a source file among temporary proposal artifacts to exclude it from verification.

Run checks selected by acceptance criteria and preserved contracts. Review actual test definitions and assertions: an exit code of zero alone does not establish that the right tests ran. Where a criterion cannot be checked automatically, leave it unresolved in this automated workflow and explain the missing verification; do not substitute a no-op command or fabricate success.

The tool rejects canonical contents that differ from approved candidates, uncovered affected documents and out-of-scope changes. A passing run records criterion/check results for the current files. The agent must then inspect the actual spec/code/test diff against each criterion, including preserved behavior and unresolved questions. Record this alignment review with a retrievable evidence reference. The record is an assertion by the reviewer, not an independent proof.

Fix code that violates an approved specification. If the specification is wrong, return to the decision instead of weakening it or its tests to manufacture a pass. Changes after verification require fresh checks and review. Complete only when the current plan, results and review agree.

## Resume and close

On resumption, read active state, canonical documents and Git changes before trusting conversational memory. If multiple changes match, offer a target choice. Pausing preserves work and clears completion readiness. Discarding closes the change record without reverting files; inspect and resolve residual edits before starting other work.

Completion preserves approved document hashes, criterion results and review evidence. Temporary proposal/candidate files may then be retired through the project's Git workflow. Keep current facts in canonical documents and history in Git; retain rationale only where it supports future decisions. Historical completion stays recorded even when later work makes it no longer current.

Serialize implementation and verification in a shared worktree; reconcile competing edits before verification. Advisory specification freshness supports multiple readers but does not make concurrent code writes safe. Other skills may supply implementation techniques but must not create a second approval workflow or source of truth. Report what changed, what was verified and what remains unresolved. Completion does not grant permission to commit, publish or deploy.
