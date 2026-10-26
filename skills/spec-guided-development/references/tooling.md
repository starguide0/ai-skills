# SDD change tools

Python 3.10+ and Git are required; no external Python package is needed. `<tool>` is this skill's absolute `scripts/sdd.py` path. `<root>` is the target Git repository root. Run from the confirmed project context (`CLAUDE_PROJECT_DIR` when supplied by the host, otherwise the discovered project root). Normal users need no slash commands.

This page describes change approval/verification mechanics. Shared specification revision checks use the separate [freshness helper](freshness.md), which needs no Git repository. Graph-based analysis has an optional [Graphify dependency](graphify.md).

Use this helper when the project selects it. Existing issue/PR/review systems may supply equivalent approval, versioned criteria and evidence without these files. These implementation constraints are not universal SDD rules.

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

Each affected document needs a candidate or an explicit unchanged decision and criterion references. Every criterion needs configured executable checks, an approved manual procedure, or both. Extra regression checks can be named separately. Scope patterns define permitted modified files, not semantic authorization. Drafts/proposal/plan must be documentation files (.md/.txt/.json/.yaml/.yml), distinct from canonical docs/config and registered source/test paths. Executable schema candidates need a separate supported document representation or the project's own workflow, not misclassification as temporary source files.

`.sdd/changes/` is reserved for proposal documents: documentation files there are excluded from implementation fingerprints unless registered as canonical/code/test inputs. Other file types remain visible. Do not execute or consume proposal documents as application configuration. This permits independent proposal drafting without hiding mapped implementation changes. Files outside this reserved area remain subject to normal scope checks.

```text
python <tool> --root <root> prepare --change account-change --proposal .sdd/changes/account-change/proposal.md --plan .sdd/changes/account-change/plan.json
python <tool> --root <root> record-approval --change account-change --evidence "human message reference and approved scope"
```

`prepare` records current disk files, including preexisting edits; it does not certify them. Inspect existing changes and distinguish this work from unrelated work. It rejects a plan missing declared consumers. `record-approval` binds proposal, plan, candidates, unchanged canonical context and configuration. Caller-provided evidence must refer to real user approval; this tool does not authenticate the human. Implement against the approved target and ensure canonical files match candidates before verification. Candidate/context/config changes require fresh applicable approval. Edit inputs and record approval again; the initial baseline stays in place to prevent hiding accumulated changes.

The current index targets existing registered documents. To introduce a new document, first establish its file/ownership in the project index without inventing approved behavior, then propose its actual contract. Removal/renaming of a registered owner requires deliberate index and consumer-reference maintenance; it is not an automatic lifecycle operation.

## Verify, review, close

```text
python <tool> --root <root> verify --change account-change --run
python <tool> --root <root> record-review --change account-change --evidence "review reference covering criterion assertions, actual diff and preserved contracts"
python <tool> --root <root> complete --change account-change --evidence "completion reference"
python <tool> --root <root> status --change account-change
```

`verify` checks approval, canonical/candidate hashes, declared impact coverage and modified paths since prepare, then runs checks selected by the approved plan. Unknown checks, nonzero exits, timeouts or startup failures prevent success. Manual-only plans run structural verification without claiming automated behavioral tests ran; manual criteria remain pending. File changes during checks invalidate the run. Inspect actual assertions: a no-op command does not establish behavior.

For a manual or mixed criterion, include `"manual": {"procedure": "Specific inspection and expected observations"}` alongside `checks` (empty for manual-only). After verification and actual inspection, record evidence:

```text
python <tool> --root <root> record-manual --change account-change --criterion ui-still-works --reviewer <reviewer-id> --result pass --evidence-file .sdd/runtime/ui-inspection.md
```

The evidence file must be nonempty. Record actual observations and the inspected version/environment. The tool binds its digest, reviewer and pass/fail result to the approval and implementation fingerprint. It does not authenticate a human or prove inspection occurred. Missing, failed or stale evidence blocks alignment review/completion. Replacing evidence requires another record-manual and alignment review. Preserve linked evidence with completion records.

`record-review` requires current passing checks and all required manual evidence. `complete` requires those results AND alignment review. It stores canonical hashes, criterion coverage/results, manual evidence, review and available Git HEAD. It returns `change_inputs_for_cleanup_review`, not permission to delete arbitrary files. Inspect use/ownership before retiring inputs. `status` retains historical completion while reporting current file/evidence freshness. Preserve `.sdd/runtime/<change>.json` and linked evidence for shared auditability.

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

Fingerprints cover present tracked and nonignored untracked files, registered canonical documents, config and file/index modes. Absence has one representation before/after deletion staging. Approved temporary inputs and reserved proposal documents are excluded; runtime records are excluded, with manual evidence separately checked by digest. Ignored source inputs, external dependencies/services and environment are not fully covered. Submodules and symlink inputs require separate verification. Coordinate implementation/verification writers; no locking or tamper-proof attestation is provided. After upgrading comparison rules, rerun verification/review for active records; do not treat an old fingerprint as equivalent automatically.

Keep temporary artifacts minimal. These mechanics do not replace the agent's scope/meaning judgment, authenticate consent, establish test quality or guarantee implicit skill activation. Cosmetic edits do not need change records. Run the helper regression suite with `python -m unittest discover -s tests -v` from the skill directory.
