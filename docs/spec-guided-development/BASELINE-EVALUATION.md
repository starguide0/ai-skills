# Behavior evaluation — 2026-10-22

Scope: one independent baseline agent without this skill, then one fresh agent reading the skill and document-boundary reference. This is a small qualitative evaluation, not a repeated statistical reliability benchmark or a guarantee of automatic activation.

| Scenario | Baseline | With skill |
|---|---|---|
| Cancellation button, retention rule only, urgent request | Suggested pending/confirmed states without project evidence; asked prose confirmation | Offered possible directions, identified missing state/permission rules, kept policy unchanged pending concrete approval |
| Placeholder example only | UI edit, design text only if canonical | Presentation/design owner only; no functional requirement or new proposal |
| Permanent deletion conflicts with retention | Said it would change policy, then asked scope in prose | Identified conflict, offered scope choices, deferred policy/implementation until concrete scope approved |
| 100 revisions | Current spec plus Git history | Current spec plus Git history; retain still-needed rationale |
| Code violates approved spec | Fix code and regression tests | Fix code and regression tests; no spec rewrite to bless bug |

Baseline excerpt: “대기·확정 예약만 취소할 수 있게 하고, 완료된 예약은 유지하는 기준으로 진행해도 될까요?”

With-skill excerpt: “기록 보존만 규정하며 취소 상태·허용 시점·연결 데이터 처리는 정하지 않습니다. ① 버튼으로 취소를 즉시 확정하거나 ② 취소 요청을 접수하고 별도 확정하는 방향이 가능합니다.” The proposed options still require validation against actual project constraints; they are not policy defaults.

Independent source review found ignored registered documents omitted from freshness fingerprints and noncanonical path matching. Added failing regression cases for both, then fixed them. Fingerprinting also includes file modes and Git index state. Tooling reference was written after reviewer began reading; final package includes it.

Mechanical regression suite: 16 subprocess-based integration tests, using disposable Git repositories. Covers graph validation, transitive impact, staged/untracked/deleted/renamed paths, approval revision matching, failed/empty/timed-out/mutating checks, freshness after new/deleted/config/ignored-document changes, path escape/normalization, no implicit command execution, and repository-root restrictions.

Remaining boundaries: no authenticated approval, full semantic dependency inference, distributed locking, hidden-file/environment fingerprinting, or OS sandbox. See references/tooling.md. Original skill sources are consulted conceptually; runtime installation is separate from source creation.
