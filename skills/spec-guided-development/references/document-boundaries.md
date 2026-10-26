# Document ownership and change state

Choose an authoritative owner by the fact's meaning, consumer and change cadence. Reuse existing artifacts; split only when an independent consumer or maintenance boundary requires it.

| Fact | Owner |
|---|---|
| Behavior, policy, constraints, acceptance criteria | Current behavior/domain specification |
| Wording, layout, visual states | Existing design/content source |
| Durable technical responsibilities and decisions | Architecture/design document; decision record when rationale matters |
| API/data types and machine-enforced constraints | Executable schema or API definition |
| Executable expectations | Tests linked to the behavior they check |
| Verification strategy and execution environment | Project testing configuration/guide |
| Proposed contract delta and candidate document contents | Temporary change inputs |
| Implementation/verification progress | Change record plus Git diff |
| Prior versions | Git history |

Avoid separate requirements documents when the behavior spec already states the requirements. Do not repeat executable schemas in prose. A cosmetic example value needs no functional requirement unless it changes the accepted input contract. Do not create a design document simply to log a label edit.

Before adoption, inspect competing sources and resolve their ownership with the user where intent is unclear. Code is evidence, not authority to override a policy. Read the relevant workflow end to end when a responsibility moves: entry points, setup, execution, failure handling and documentation may all depend on it.

For every added paragraph, identify the decision or action it supports for a reader without this conversation. Keep necessary rationale and context. Omit authoring-process explanations and obsolete names that do not affect current use; put migration instructions only where readers actually need to act on them.

## State interpretation

| State | Meaning |
|---|---|
| proposed | Change inputs exist; canonical baseline has not been approved for replacement |
| approved | Target contents and validation plan approved; implementation may be incomplete |
| paused | Work retained; not ready to complete; resume explicitly |
| completed | Matching specification contents, selected checks and alignment review recorded |
| discarded | Workflow abandoned; files were not automatically reverted |

These states describe the bundled helper; reuse equivalent project states rather than creating a second ledger. Depending on project merge conventions, approved targets may live in candidates or canonical documents. Read work state and current files to distinguish intent from implementation. Do not embed repeated progress logs in canonical specs. Preserve verification evidence through the project's normal workflow, and review ownership before retiring temporary inputs; an ignored local record alone is not a shared audit trail.

The index is file-level. Fine-grained requirement IDs and arbitrary prose links are not automatically validated. Declared dependencies assist impact analysis; they cannot prove completeness of semantic relationships.
