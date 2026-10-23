# SDD change tools

Python 3.10+ and Git are required; no external Python package is needed. `<tool>` is this skill's absolute `scripts/sdd.py` path. `<root>` is the target Git repository root. Run from the confirmed project context (`CLAUDE_PROJECT_DIR` when supplied by the host, otherwise the discovered project root). Normal users need no slash commands.

This page describes change approval/verification mechanics. Shared specification revision checks use the separate [freshness helper](freshness.md), which needs no Git repository. Graph-based analysis has an optional [Graphify dependency](graphify.md).

## Project configuration

Create `.sdd/config.json` by indexing actual authoritative files, not a compulsory document taxonomy:

```json
{
  "version": 1,
  "documents": [
    {"id": "accounts", "path": "docs/accounts.md", "kind": "behavior",
     "depends_on": [], "code": ["src/accounts/*"], "tests": ["tests/accounts/*"]},
    {"id": "account-ui", "path": "docs/account-ui.md", "kind": "design",
     "depends_on": ["accounts"], "code": ["src/ui/*"], "tests": ["tests/ui/*"]}
  ],
  "checks": [
    {"name": "accounts", "argv": ["python", "-m", "unittest", "discover", "-s", "tests/accounts"], "timeout": 300},
    {"name": "ui-regression", "argv": ["python", "-m", "unittest", "discover", "-s", "tests/ui"], "timeout": 300}
  ]
}
```

Use actual existing commands and interpreters. The example is not evidence that these commands test a particular project. Review their assertions and discovery behavior, including the zero-tests case.

`depends_on` goes from consumer to provider. IDs are unique, stable kebab-case. Paths are canonical project-relative POSIX paths without `..`, `./` or backslashes. Code/test patterns use Python fnmatch: `*` crosses `/`, so `src/*` includes nested paths. Registered paths must exist. Cyclic registered dependencies are rejected; this is an index constraint, not a claim about all software architecture. The tool does not parse every Markdown link.

```text
python <tool> --root <root> validate
python <tool> --root <root> impact --path src/accounts/service.py
python <tool> --root <root> impact --base HEAD
```

Impact uses declared mappings and reverse dependencies. Base-to-worktree changes include staged/unstaged and nonignored untracked files; renames appear as deletion/addition. An unborn HEAD treats all index/untracked paths as new. Inspect unmapped paths. Gitignored canonical docs participate in fingerprints, but pass their paths explicitly for Git-based impact inspection.

## Change inputs

For a material change, prepare a proposal describing the meaning and a candidate full file for each changed specification. The plan links document decisions to criteria and executable checks:

```json
{
  "version": 1,
  "documents": [
    {"id": "accounts", "draft": ".sdd/changes/account-change/accounts.md", "criteria": ["cancel-preserves-records"]},
    {"id": "account-ui", "unchanged": true, "criteria": ["ui-still-works"]}
  ],
  "scope": ["docs/accounts.md", "src/accounts/*", "tests/accounts/*"],
  "criteria": [
    {"id": "cancel-preserves-records", "description": "Cancellation preserves the required records", "checks": ["accounts"]},
    {"id": "ui-still-works", "description": "Existing account UI remains compatible", "checks": ["ui-regression"]}
  ],
  "regression_checks": []
}
```

Each affected document needs a candidate or an explicit unchanged decision and criterion references. Every criterion needs at least one configured executable check. Extra regression checks can be named separately. Manual-only criteria are not supported as automatically complete: do not manufacture a passing command. Scope patterns define permitted modified files, not semantic authorization. Drafts/proposal/plan must be distinct from canonical docs and config and must contain only temporary change material.

```text
python <tool> --root <root> prepare --change account-change --proposal .sdd/changes/account-change/proposal.md --plan .sdd/changes/account-change/plan.json
python <tool> --root <root> record-approval --change account-change --evidence "human message reference and approved scope"
```

`prepare` records the starting files. It rejects a plan missing declared consumers. `record-approval` binds hashes of proposal, plan, candidates, unchanged canonical context and configuration. Caller-provided evidence must refer to real user approval; this tool does not authenticate the human. Apply approved candidate contents to canonical files, then implement. Candidate/context/config changes require fresh applicable approval. Edit the existing input files and record approval again; the initial worktree baseline stays in place to prevent hiding accumulated changes.

The current index targets existing registered documents. To introduce a new document, first establish its file/ownership in the project index without inventing approved behavior, then propose its actual contract. Removal/renaming of a registered owner requires deliberate index and consumer-reference maintenance; it is not an automatic lifecycle operation.

## Verify, review, close

```text
python <tool> --root <root> verify --change account-change --run
python <tool> --root <root> record-review --change account-change --evidence "review reference covering criterion assertions, actual diff and preserved contracts"
python <tool> --root <root> complete --change account-change --evidence "completion reference"
python <tool> --root <root> status --change account-change
```

`verify` first checks current approval, exact canonical/candidate content hashes, declared impact coverage and modified paths since prepare. It then runs only checks named by the approved criteria/regression plan, storing per-check exit codes and per-criterion outcomes. No checks, unknown checks, any nonzero exit, timeout or startup failure prevents success. File changes during checks invalidate the run; run formatters beforehand. A semantic review is still required: a no-op command can exit zero, and the tool cannot prove a test tests the right behavior.

`record-review` requires current passing checks and records the review assertion against the same approval/files. Subsequent edits invalidate it. `complete` requires current checks AND that review. It stores canonical hashes, criterion coverage/results, review evidence and available Git HEAD. It does not commit, merge, deploy or delete files. After completion, proposal/plan/candidates may be retired; `status` retains the completion record and reports `completion_current` against non-temporary project files. Later work may make it false without erasing historical completion. Preserve `.sdd/runtime/<change>.json` if shared auditability is required.

`status` is an inspection command and exits zero when the record is readable, including incomplete states. Do not use its exit code alone as a CI gate. `verify`/`complete` reject unmet prerequisites with nonzero exits; a CI caller must inspect the intended output/state and use trusted review/approval evidence.

## Pause, resume, discard

```text
python <tool> --root <root> pause --change account-change --evidence "user requested pause"
python <tool> --root <root> resume --change account-change --evidence "user requested resume"
python <tool> --root <root> discard --change account-change --evidence "reason for cancellation"
```

Pause clears verification/review readiness; resume reassesses approval. Discard preserves worktree files and records that no rollback was performed. Resolve residual edits before reusing them. Completed/discarded records are terminal; new work uses a new ID. Records require schema version 2; a legacy record cannot be silently upgraded into verified evidence.

## Execution limits

Commands execute without a shell, from the project root, with configured timeout (default 300 seconds). Review them before `--run`; they are not sandboxed. Outputs are captured but not persisted; inspect failing commands through the normal terminal when diagnostics are needed. A timeout terminates the direct process; descendant cleanup is OS-dependent.

Fingerprints cover tracked and nonignored untracked files, registered canonical documents, config and file/index modes. Temporary inputs are bound by approval and excluded from completion fingerprints; runtime records are excluded. Ignored source inputs, external dependencies/services and environment are not fully covered. Submodules are rejected rather than silently verified. One writer per repository/change is required; no cross-process locking or tamper-proof attestation is provided.

Keep temporary artifacts minimal. These mechanics do not replace the agent's scope/meaning judgment, authenticate consent, establish test quality or guarantee implicit skill activation. Cosmetic edits do not need change records. Run the helper regression suite with `python -m unittest discover -s tests -v` from the skill directory.
