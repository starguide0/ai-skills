# B-Alpha 거버넌스 설계 명세 — 2026-12-18

## 개요

이 문서는 P0-Alpha 구현 완료 이후 Gemini와 Codex(`gpt-6.3-astra`, `high` 추론) 간 Track B(B1·B2·B3) 2라운드 비판적 기술 토론을 통해 확정한 `skills/spec-guided-development/`의 **B-Alpha** 구현 명세다.

기존 `.sdd/config.json` `version: 1`과 기존 322개 테스트의 하위 호환성을 유지하면서, **승인 대상·보호 대상·관측 의존성 대상이 동일한 범위를 가리키도록** 3개 코어 항목(`B3-1`, `B1-1`, `B2-1`)을 구현한다.

---

## B-Alpha 확정 구현 범위 (B3-1 · B1-1 · B2-1)

### 1. B3-1 — 문서별 승인 단위 및 결정론적 `approval-summary.md`

- **결함 근거:** `spec_changes.py:25-47`의 `change_id`에 문서 ID가 없고 `workflow.py:852-864`가 여러 문서의 미승인 ID를 단일 집합으로 합쳐, 서로 다른 두 문서의 동일 구조 변경이 1개 ID로 동시 승인되는 문제가 재현됨.
- **정규 승인 계약:**
  - 표준 승인 인자: `--accept-change <doc_id>:<change_id>` (기존 `spec_changes.py`의 변경 해시와 문서 내부 `accepted_spec_changes` 저장 형식 유지).
  - 하위 호환: `<doc_id>:` 없는 bare `<change_id>`는 **현재 계획의 전체 구조 변경(기승인+미승인 포함)에서 정확히 1개 문서에만 유일하게 존재할 때만** 허용. 2개 이상 문서에 중복 존재하거나 bare ID와 정규 ID를 혼용 중복 제출하면 거부.
  - 표시 번호 `S-n`/`V-n` 직접 승인, 미등록 문서 ID, 누락·초과·오래된 ID 전부 거부.
- **결정론적 `approval-summary.md`:**
  - Python이 `approval-view.json`에서 AI 개입 없이 결정론적 Markdown 요약을 생성하고, `awaiting_approval` 상호작용 토큰과 `summary_sha256`에 바인딩.
  - 포함 내용: 문서별 추가·삭제·변경 건수, `S-n` 및 정규 ID(`<doc_id>:<change_id>`), JSON 논리 경로, 생략 없는 전후 값, 검증 변경(`V-n`, 소유자, 경로, 전후 해시, 전체 diff), 비구조화 문서 변경 diff, 기승인/대기 구분, 원본 `approval-view.json` 경로. 구조 변경 0건이어도 제목 변경 등 실제 후보 변경을 누락 없이 표시.
  - 승인 전 요약 파일 삭제·변조·교체 또는 오래된 토큰 재사용은 실패 처리.

### 2. B1-1 — 공통 쓰기 가드 (`scripts/write_guard.py`) 및 A3 보호 일치

- **결함 근거:** `codex_write_hook.py:68-94`가 `trust_baseline.protected_paths(root)`를 반영하지 않아, 외부/사용자 manifest에만 등록된 보호 검증 입력을 `pipeline.py`는 차단하지만 Codex 훅은 통과시키는 불일치가 재현됨. 또한 훅 등록 명령이 `--root`만 전달해 외부 신뢰 문맥이 훅 프로세스에 전달되지 않음.
- **공통 경로 분류 엔진 (`write_guard.py`):**

| 경로 분류 | 직접 편집 훅 | 구현·수리 | A3 검증 후보 |
|---|---|---|---|
| 정본·생성물·운영 제어 파일 | 차단 | 차단 | 차단 |
| 등록 검증 입력·manifest 보호 입력 | 차단 | 차단 | 기존 A3 절차 |
| 공용 읽기 전용 파일 (`shared_dependencies`) | 차단 | 차단 | 차단 |
| 일반 등록 코드·테스트 | 차단 | 승인 범위 내 허용 | 차단 |
| 미관리 파일 | 기존 동작 유지 | 차단 | 차단 |

- 원래 경로·해석된 경로·Windows 대소문자·심볼릭 링크·이동(`Move to:`) 원본/목적지를 모두 검사.
- `codex_write_hook.py`는 신뢰 문맥(`--trust-mode`, `--trust-manifest`, `--baselines-dir`, `--project-id` 또는 환경변수)을 전달받고, 필수 manifest 누락·오염·타 프로젝트 불일치 시 fail-closed 차단.
- `workflow.py`, `pipeline.py`, `codex_write_hook.py`가 모두 `write_guard.py`의 동일 분류기를 사용.

### 3. B2-1 — Brownfield 읽기 전용 `shared_dependencies`

- **스키마 (`.sdd/config.json` `version: 1` 선택 필드, 생략 시 `[]`):**
  ```json
  {
    "shared_dependencies": [
      {
        "path": "src/shared/money.py",
        "consumers": ["booking", "refund"],
        "checks": ["booking-unit", "refund-unit"]
      }
    ]
  }
  ```
- **설정 검증 규칙:**
  - `path`: 프로젝트 내부의 실재하는 정규 파일 경로만 허용 (glob·심볼릭 링크·경로 별칭·중복·Git ignore 누락 거부).
  - `consumers`: 비어 있지 않은 중복 없는 등록 문서 ID 배열.
  - `checks`: 비어 있지 않은 중복 없는 등록 검사 이름 배열.
  - 정본·생성물·검증 입력·운영 제어 경로와 중복 금지. 기존 `code` glob과 겹치면 **읽기 전용 규칙이 무조건 우선**.
  - `verification_protected_paths()`에 합치지 않음(A3 `verification_candidates`를 통한 공용 프로덕션 코드 우회 수정 차단).
- **수명주기 동작:**
  - `packet()`: 관련 공용 파일 원문·해시를 작업자 입력에 포함.
  - `prepare`: `baseline_implementation`에 공용 원문 캡처(크기 제한·비UTF-8 등으로 누락 시 불완전한 증거로 통과 금지).
  - `plan_data()`: 관련 공용 파일 해시를 승인 바인딩에 포함하고 관련 `checks`를 필수 검사에 강제 추가. 승인 후 외부 변경·삭제 시 기존 승인 무효화.
  - `impact()`: 공용 경로 변경 시 등록 `consumers`와 역방향 의존 문서까지 확장하고 필수 검사 목록 반환.
  - `verify --run`: 필수 검사를 기존 선택 검사에 합쳐 중복 없이 실행.
  - `review_request()`: 공용 파일 현재 원문과 `prior_implementation` 포함.
  - 구현·수리: 공용 수정이 필요하면 편집 0건 `needs_decision`으로 중단(일반 파일 편집 혼입 시 전체 쓰기 0건 거부).
  - `workflow_registration.py`: 신규 소유자 등록 시 기존 `shared_dependencies` 설정·원본 보존 및 임시 mirror 검증 유지.

---

## 수정·신규 대상 파일 (`skills/spec-guided-development/` 기준)

| 범위 | 파일 |
|---|---|
| B1-1 쓰기 가드 | **신규** `scripts/write_guard.py`, `scripts/codex_write_hook.py`, `scripts/workflow.py`, `scripts/pipeline.py`, `scripts/workflow_rules.py` |
| B3-1 승인·요약 | `scripts/workflow.py` (`spec_changes.py` 해시 호환 유지) |
| B2-1 공용 의존성 | `scripts/sdd.py`, `scripts/workflow.py`, `scripts/workflow_worker.py`, `scripts/workflow_registration.py` |
| 문서·매뉴얼 | `SKILL.md`, `references/workflow.md`, `references/hooks.md`, `references/tooling.md` |
| 적대적 테스트 | **신규** `tests/test_b_alpha_guards.py` (19개 시나리오: `B3-T1~T7`, `B1-T1~T4`, `B2-T1~T8`) |

## 보류·절삭 경계 (B-Beta 및 범위 밖)

- **B-Beta:** Claude Code(`PreToolUse`)·Gemini CLI(`BeforeTool`) 어댑터, 통합 `sdd ci-check`(`--base`/`--cached` 인덱스 실체화), `tools/sdd_benchmark/` 인간 HITL A/B 비교 실험.
- **실측 후 재검토:** B2 공용 쓰기 2단 승인 게이트, HITL 실험군 C(고위험 결과 확인).
- **절삭:** 셸 쓰기 휴리스틱, 어댑터 줄 수 제한, 경로만 승인(`boundary_edits`), 계획 AI의 프로덕션 공용 코드 선설치, B2 내 DB 마이그레이션 자동화, 별도 로컬 pre-commit 인벤토리 엔진.
