# P0-Alpha 거버넌스 설계 명세 — 2026-12-18

## 개요

이 문서는 Gemini와 Codex(`gpt-6.3-astra`, `high` 추론) 간 5라운드 비판적 기술 토론을 통해 확정한 `skills/spec-guided-development/`의 **P0-Alpha** 구현 명세다.

핵심 전제는 다음 두 가지다.

1. SDD의 본질은 **엄격한 명세 강제를 통한 개발 방향성 통제**다.
2. **명세의 수정사항이나 충돌이 발생하면 반드시 HITL(Human-In-The-Loop)을 통해 방향성을 허락받아야 한다.**

## 위협 모델과 보장 경계

| 계층 | 방어 대상 | 책임 주체 | 보장 범위 |
|---|---|---|---|
| **T1** | 워크플로우 계약(`workflow.py` / `awaiting_agent`) 안에서 발생하는 절차적 우회, 승인 전 외부 드리프트 편입, 결정 요청 소거, 보호 검증 입력 변조 | SDD 스킬 본체 (`P0-Alpha`) | 구조화 입력·상태 전이·코디네이터 쓰기의 결정론적 차단. 단, 제출된 구현 코드가 검증 실행 중 일으키는 악의적 부작용까지 단독 차단하지 못함 |
| **T2** | 동일 OS 권한으로 임의 셸 명령 실행·검증기 교체·설정 변조가 가능한 악의적 에이전트 또는 손상된 로컬 환경 | 별도 인프라 (격리 CI, 보호 브랜치, 외부 서명/키 관리, 실행 샌드박스) | PR 실행 환경과 승인·병합 권한의 분리 |

## P0-Alpha 확정 구현 범위 (A1 · A2 · A3)

### A1. 외부 승인 기준선 및 드리프트 차단

**불변조건:** 현재 디스크의 명세를 읽었다는 사실만으로 승인 기준선이 성립하지 않는다.

#### 운용 모드 (신뢰 모드는 `.sdd/config.json` 및 AI 응답 외부에서 결정)

| 항목 | `external-manifest` | `user-baseline` |
|---|---|---|
| 관리 주체 | 외부 신뢰 체계 (CI·외부 승인 저장소) | 로컬 사용자 |
| 저장 위치 | 프로젝트 외부 지정 경로 | `~/.sdd/baselines/<project-id>.json` (환경변수로 기준 디렉터리 재정의 가능) |
| 갱신 수단 | 외부 승인 절차만 허용 (로컬 CLI·워크플로 쓰기 금지) | 별도 CLI `trust_baseline.py`의 명시적 사용자 실행만 허용 |
| 신뢰 수준 | 외부 집행 환경에 의존 | T1 전용 |
| 누락·불일치 | `blocked` | `blocked` |

#### 기준선 manifest 스키마 및 승격 계약

- 구성 필드: `version`, `project_id`, `mode`, `parent_digest`, `target_digest`, `config_sha256`, `documents` (`{doc_id: {path, sha256}}`), `verification` (`{required_checks, protected_inputs: {path: sha256}}`), `source_change`, `approval_binding`, `completion_ref`, `outstanding_obligations`.
- 최초 등록은 `trust_baseline.py init --root <proj> --confirm`으로만 수행하며, `prepare`·`workflow.py`의 자동 기준선 생성·승격을 금지한다.
- 시작·재개·계획 확정·승인 적용·구현·수리·완료 시점에 기준선을 재검증한다.
- 동일 요청(`change_id` + `approval_binding`)이 정상 설치(`establishing`)를 마친 뒤 같은 요청의 `implementing`/`verifying`/`completing`을 진행할 때는 이전 기준선과 승인된 설치 목표를 함께 인정한다.
- 연속 요청의 기준선 갱신은 `workflow.py`가 아닌 `trust_baseline.py promote`로만 수행한다:
  - 완료 후 승격: `trust_baseline.py promote --root <proj> --from-change <id> --expect-target <digest>`
  - 설치 완료 후 `blocked`/`discarded`된 미완료 명세 인수: `--accept-incomplete` 필수, `outstanding_obligations`에 미완료 검증 의무를 기록해 후속 무관 요청의 완료로 소멸하지 않도록 보존
  - 연속 요청 편의: `--then-start <next-id> --request-file <file> --evidence <evidence>` (승격 성공 후 고정된 `workflow.py start`만 호출)
- 승격 시 프로젝트 단위 잠금 + `parent_digest` 비교(CAS) + 전체 설치 완료 영수증과 현재 디스크 해시의 정확 일치를 검증한다.

---

### A2. 결정 요청의 영속적 잠금 및 빈 JSON 포인터 차단

- **결함 근거:** `workflow.py:739-744, 790-798, 862-865`에서 수리 AI가 `needs_decision`을 반환해도 `decisions` 원장이 아닌 `plan_feedback`으로 전달되어, 다음 계획 AI가 일반 `plan`이나 `within_spec`으로 우회할 수 있었다.
- **영속 잠금 (`required_decision`):** 수리 단계에서 `needs_decision`이 발생하면 `run.json`에 `required_decision` (`source_phase`, `summary`, `snapshot`, `question_ids`)를 저장한다.
- **잠금 중 강제 규칙 (`registration` 분기보다 선행, 채팅·재사용·`resume` 공통 적용):**
  - `plan`, `registration` 반환 또는 `needs_decision`에 편집·상충 분류 혼입 → **즉시 `blocked`** (재시도 불허)
  - `needs_decision` 반환 + 순수 질문 포맷/스키마 오류 → 잠금 유지, 기존 `plan_failures` 예산에서 차감 (채팅 경로의 스키마 거절도 예산 집계에 포함)
  - 유효한 질문 제출 → `decisions` 등록과 `awaiting_decision` 전환을 단일 영속 저장에 포함, `question_ids` 연결 (질문 생성만으로 잠금 해제 불가)
  - `defer` 또는 미해결 자유 응답 → 잠금 유지
  - 연결된 모든 결정이 `settled` 상태가 된 경우에만 잠금 해제 후 재계획 허용
- **빈 JSON 포인터 차단:** `spec_content.py`의 범용 RFC 6901 포인터 해석기와 비JSON 문서의 `""` 계약(`workflow.py:266, 347`)은 유지하되, **JSON 명세 인용(`spec_check.references`) 및 답변 근거 검증에서 `""`를 거절**하고 실제 존재하는 하위 경로만 허용한다.

---

### A3. 검증 입력 쓰기 권한 분리 및 합법적 갱신 경로

- **결함 근거:** `spec_integration.py:28-29, 74-82`가 `adapter`를 보호 대상과 승인 해시에서 제외하고 있으며, `tests/test_structured_sdd.py:98`이 어댑터 자동 수리를 계약으로 허용하고 있었다. 또한 보호 입력을 쓰기 금지할 경우 정당한 스펙 변경 시 검증 입력을 합법 갱신할 경로가 없어 교착 상태가 발생한다.
- **권한 분리:** 정본·생성물·승인 기록·**독립 케이스·어댑터·명시적 보호 테스트/검증 스크립트**를 구현·수리 AI의 쓰기 대상에서 전면 제외한다. 보호 경로가 하나라도 포함된 편집 배치는 쓰기 전에 전체 거절한다.
- **합법적 갱신 경로 (계획 하나, 승인 명령 하나, 독립 승인 집합 두 개):**
  - 작업자 계획 응답에 닫힌 배열 `verification_candidates[]` (`path`, `content`, `reason`, `spec_refs`) 추가.
  - `DOCUMENT_SUFFIXES` 제한을 완화하지 않고 `.sdd/changes/<id>/verification.json`에 후보 원문·근거·참조·원본/목표 해시를 JSON 문자열로 저장.
  - 검증 후보가 존재하면 `specification_changed == False`여도 반드시 인간 HITL 승인 강제 (`verification_changed`를 `workflow.py` 변경 판정과 `obligations['approval']`에 포함).
  - 기존 `candidate_content_review`와 분리된 독립 `verification_review` (`subagent`, `pass` 필수)가 기존/후보 원문과 명세 델타를 대조. 명세 변경 없는 검증 수정에서 기존 사례 삭제·기대값 완화·assertion 제거는 기본 거부.
  - 승인 명령은 `--accept-change`와 별도로 `--accept-verification <id>`를 정확 일치(누락·중복·초과·와일드카드 금지)로 요구. 검증 변경 ID는 컨트롤러가 `owner + path + before_sha256 + after_sha256 + spec_delta_digest`로 산출.
  - **binding과 디스크 검증 분리:** `binding = H(기존 승인 입력, 검증 before_hash, 검증 after_hash)`로 고정하고, 설치 전 `disk == before_hash`, 설치 후 `disk == after_hash`를 `assess()`에서 검증.
  - **최초 `cases + adapter` 등록:** `workflow_registration.py`에서 신규 owner 또는 기존 owner의 미등록 `cases + adapter` 쌍 최초 추가를 허용하되, 임시 mirror 검증 후 파일 선설치 → config 마지막 게시 순서를 강제.
  - 구현·수리 도중 검증 결함 발견 시 `needs_decision`(구현 AI는 `edits` 생략, 수리 AI는 `edits=[]`) → A2 잠금 → 인간 승인 경로로 회귀.

---

### 수정 대상 파일 (`skills/spec-guided-development/` 기준)

| 범위 | 파일 |
|---|---|
| A1 기준선 | **신규** `scripts/trust_baseline.py`, `scripts/workflow.py`, `scripts/sdd.py`, `scripts/workflow_rules.py`, `scripts/workflow_registration.py` |
| A2 결정 잠금·인용 | `scripts/workflow.py`, `scripts/workflow_chat.py`, `scripts/workflow_worker.py`, `scripts/workflow_questions.py` |
| A3 보호 입력·갱신 | `scripts/spec_integration.py`, `scripts/pipeline.py`, `scripts/sdd.py`, `scripts/workflow.py`, `scripts/workflow_registration.py`, `scripts/workflow_worker.py`, `scripts/workflow_chat.py` |
| 정책·문서·예제 | `assets/operating-policy.json`, `assets/phase-contracts.json`, `SKILL.md`, `references/workflow.md`, `references/executable-specifications.md`, `examples/executable-booking/` (도구 해시 반영 재생성) |
| 회귀·적대적 테스트 | **신규** `tests/test_trust_baseline.py`, 기존 `tests/test_workflow*.py`, `tests/test_answer_resolution.py`, `tests/test_structured_sdd.py`, `tests/test_pipeline.py` |

### 필수 적대적 검증 항목 (36개)

- **A1 (13개):** `A1-01~05` (실행 전 드리프트 차단, manifest 누락/타 프로젝트 재사용 차단, 설정 기반 신뢰 강등 거절, 대기/재개 중 기준선 교체 무효화, 정상 승인+명시 갱신), `A1-R5-01~08` (무승격 Stage 2 차단, 부분 설치 승격 거부, `blocked`/`discarded` 명시적 미완료 인수, 사후 변조 편입 거부, 동시 승격/과거 영수증 CAS 거부, 미완료 의무 계승, 동일 요청 설치 직후 A1 허용, `external-manifest` 로컬 쓰기 거부)
- **A2 (8개):** `A2-01~08` (검사/리뷰/채팅 수리 결정 요청 후 `plan`/`registration`/편집 우회 즉시 차단, 질문 포맷 오류 재시도+잠금 유지, 반복 오류·재시작·캐시 재사용 예산 우회 차단, `defer`/미해결 자유응답/무관 ID 구현 차단, JSON `""`·존재하지 않는 포인터·잘못된 인덱스 거절, 유효 JSON 포인터 및 비JSON `""` 통과)
- **A3 (15개):** `A3-01~06` (구현·수리에서 어댑터/케이스 교체 배치 거절, 정상 수정+보호 테스트 약화 혼합 시 전 파일 원본 유지, 경로 별칭·대소문자·심볼릭 링크 우회 거절, 승인 후/완료 후 보호 입력 변경 시 `approval_current`/`completion_current` 무효화, 비보호 구현·테스트 정상 통과), `A3-R5-01~09` (명세 무변경 검증 후보 인간 승인 강제, 검증 ID 누락 거부, 무관한 기대값 완화 독립 검토 차단, 경로 별칭/중복/미등록 후보 거부, 최초 어댑터 등록 중단 복구, 설치 후 binding 유지 및 사후 변조 차단, 구현·수리 검증 결함 시 A2 잠금, 직접 `record-approval` 우회 거부, 검증 전용 실패 시 인간 결정 진입)

---

### 명시적 보류·절삭 (Beta 및 B건 이관)

- **Beta:** 서명된 annotated Git tag 기반 자동 갱신, `git merge-base --all` 기반 독립 병합 파생 승인, `spec_changes`+`project_context.impact()` 규칙 영향 집합, 규칙별 반례 리뷰 계약, `(document_id, change_id)` 식별, 필드별 카나리아 관측 검증.
- **B건 (A 완료 후 별도 토론):** 멀티 호스트 쓰기 차단 훅(Claude/Gemini/IDE), Brownfield 부분 관리 공용 모듈 경계, 실제 인간 대상 HITL 요약 UX 및 피로도 실측.
- **절삭:** 영구 `rule_id ↔ 파일/함수` 매핑, 모든 규칙의 매번 AI 보존 설명, 별도 `conflicts` 원장, `insufficient_evidence` 신규 워크플로 상태·자동 조사 루프, 자동 기준선 승격, 모든 테스트 일괄 쓰기 금지.
- **벤치마크 분리:** 시나리오·fixture·45초 타임아웃 조정은 `tools/sdd_benchmark/`에서 독립 관리.
