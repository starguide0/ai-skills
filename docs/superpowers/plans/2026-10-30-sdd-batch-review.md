# SDD batch review implementation plan

Goal: Review one coherent implementation batch, never every file save. Reuse existing change approval, verification and completion records.

Approved design: user confirmed a reviewer capability test first, followed by implementation-ready hook integration and a repair/review cycle. Python owns orchestration and freshness, the implementing agent owns edits, and a separate reviewer reads source evidence. No Laya dependency or background watcher.

Tasks:
- Define a reusable reviewer instruction with clear, changes-required and insufficient-evidence outcomes.
- Run blind reviewer trials on erroneous, correct and incomplete raw service artifacts; preserve observations separately from expected answers.
- Extend existing change commands with version-bound review requests/results. Require current automatic/manual evidence, reject stale and incomplete results, preserve compatibility for existing workflows.
- Add an explicit implementation-ready event. Ordinary file events must never dispatch reviews. Test the adapter contract locally; do not equate it with a native host integration.
- Update English operational references and Korean usage guide. Run existing and new tests and independent code review.

Validation: seeded defects must be reported with real file evidence; a correct case must not receive an invented blocking defect; missing source must be reported as insufficient. Deterministic tests cover stale results, failed checks, malformed review output, repeated saves, repair and completion. These fixtures establish limited capability, not general SDD accuracy.

Host integration boundary: no native adapter is installed until event support and dispatch/return semantics are verified. This implementation exposes a host-neutral request contract and tests it; unsupported host automation must remain explicitly unverified.
