# SDD(Spec-Guided Development) 아키텍처 및 동작 원리 가이드

이 문서는 `skills/spec-guided-development/`의 **커널 + 3축 어댑터 아키텍처, 내부 제어 원리, 보안·무결성 경계, 상태 전이, 모듈 구조**를 정리한 기준 문서다.

> **관련 문서:**
> - 사용자 가이드: [README.md](../../skills/spec-guided-development/README.md)
> - 향후 확장 로드맵: [ROADMAP.md](ROADMAP.md)
> - 거버넌스·벤치마크 이력 기록: [P0-ALPHA-GOVERNANCE-2026-12-18.md](P0-ALPHA-GOVERNANCE-2026-12-18.md) · [B-ALPHA-GOVERNANCE-2026-12-18.md](B-ALPHA-GOVERNANCE-2026-12-18.md) · [BENCHMARK-SEPARATION-2026-11-19.md](BENCHMARK-SEPARATION-2026-11-19.md)

---

## 0. 전체 구조: 얇은 거버넌스 커널 + 3축 플러거블 어댑터

SDD는 특정 앱 언어의 코드 생성기나 테스트 프레임워크 생성기를 커널에 넣지 않는다. **언어·호스트 중립적인 거버넌스 커널**이 무결성·승인·쓰기 차단·리뷰를 통제하고, 스펙 형식·검증 실행·호스트 연동은 **3축 어댑터**로 분리한다.

```text
+-----------------------------------------------------------------------------+
|  [Governance Kernel]  sdd.py · workflow.py · workflow_graph.py              |
|                       write_guard.py · trust_baseline.py · sdd_ci.py        |
|  - 정본 해시/스냅샷 바인딩 · 지식/근거 추적 · HITL 승인 · 5분류 쓰기 차단    |
|  - A1(외부 기준선) · A2(결정 잠금) · A3(검증 자산 보호) · 독립 리뷰 · CI    |
+-------------------+-----------------------------+---------------------------+
                    |                             |
  +-----------------+----------+  +---------------+------------+  +-----------+----------------+
  | ① Spec Adapters            |  | ② Verification Adapters    |  | ③ Host Hook Adapters       |
  | - sdd-ir/1·2 (실행 규칙)    |  | - adapter_argv (전 언어)   |  | - codex_write_hook.py      |
  | - spec_adapters.py         |  | - spec_tdd.py (DDT/차동)   |  | - antigravity_write_hook.py|
  |   (OpenAPI / SQL / .proto) |  | - spec_kdt.py (KDT 러너)   |  | - claude_write_hook.py     |
  | - knowledge_file 사이드카   |  | - checks[] + PNG A3 보호   |  | - gemini_write_hook.py     |
  +----------------------------+  +----------------------------+  +----------------------------+
```

- **단일 파생 뷰 원칙:** 정본 `specs/*.json`에서는 사람용 `docs/*.md`만 파생 생성한다. 비즈니스 로직과 테스트 코드는 각 애플리케이션의 네이티브 언어(C/C++/Rust/Go/TypeScript/JavaScript/Python 등)로 구현하고, 표준 입출력 JSON 계약(`adapter_argv`, `spec_kdt.py`)으로 검증한다.
- **오프라인 로컬 완결:** 표준 라이브러리(선택적으로 LangGraph 체크포인트)만으로 로컬 개발과 팀 CI(`sdd_ci.py`)까지 완결된다. 중앙 허브·MSA 연합 인덱스·런타임 정책 엔진은 [ROADMAP.md](ROADMAP.md)의 선택 확장 트랙으로 분리한다.

---

## 1. 핵심 설계 철학: 3주체 권한 분리

SDD는 **"AI가 스스로 정책을 정하고, 자기 코드를 고치고, 시험지를 약화시켜 스스로 합격 판정을 내리는 문제"**를 막기 위해 권한을 세 주체로 엄격히 분리한다.

```text
+-----------------------------------------------------------------------------+
|                        SDD 3-Party Authority Model                          |
+-----------------------------------------------------------------------------+
|                                                                             |
|  [1] Human (HITL)                 [2] Python Controller (Deterministic)     |
|  - 최종 비즈니스 의도 결정        - 모든 파일 쓰기 독점 (원자적 교체)       |
|  - 미결 질문 답변 (answer)        - 상태 전이·예산·잠금 강제 (workflow.py)  |
|  - 정확한 변경 승인 (approve)     - 경로 5분류 차단 (write_guard.py)        |
|  - 외부 기준선 승격 (promote)     - 해시/스냅샷/요약 바인딩 검증 (sdd.py)   |
|             |                                     ^                         |
|             | (명시적 토큰 + ID + 근거)            | (읽기 전용 JSON 응답)   |
|             v                                     |                         |
|  +-----------------------------------------------------------------------+  |
|  | [3] AI Workers (Read-Only, Isolated Contexts)                         |  |
|  |  - Plan Worker       : 스펙 조사, 질문 생성, 후보 JSON/구현 범위 제안 |  |
|  |  - Content Reviewer  : 독립 읽기 전용 — 규칙 소유권·중복 사전 감사    |  |
|  |  - Verif. Reviewer   : 독립 읽기 전용 — 보호 테스트 수정 약화 감시    |  |
|  |  - Implement Worker  : 승인 범위 내 코드/일반 테스트 수정안 제출      |  |
|  |  - Repair Worker     : 실패 체크/리뷰에 대한 최소 보정 또는 중단      |  |
|  |  - Batch Reviewer    : 독립 읽기 전용 — 스펙·코드·원본 테스트 대조    |  |
|  +-----------------------------------------------------------------------+  |
|  * AI 워커는 직접 파일을 쓰거나, 승인하거나, 다음 단계를 선택할 수 없다.     |
+-----------------------------------------------------------------------------+
```

### 핵심 불변식 6가지
1. **단일 진실 원천(SSOT):** 서비스 규칙의 정본은 구조화 JSON(`specs/*.json`, `sdd-ir/1·2`)이며, Markdown(`docs/*.md`)은 사람이 읽는 파생 산출물일 뿐 규칙 입력이 아니다.
2. **읽기 전용 AI / 쓰기 독점 Python:** 모든 AI 워커는 읽기 전용 JSON 수정안만 반환하고, 실제 디스크 반영은 Python 컨트롤러가 해시·경로·구문을 검증한 뒤 수행한다.
3. **해시·스냅샷 전 구간 바인딩:** 제안, 승인, 설치, 구현, 검사, 독립 리뷰, 완료의 모든 경계에서 프로젝트 스냅샷과 승인 바인딩 해시를 재검증한다. 중간에 파일이 바뀌면 즉시 무효화된다.
4. **디스크 불신 원칙 (A1):** `user-baseline` 또는 `external-manifest`가 활성화된 프로젝트에서는 디스크의 스펙/설정 파일 자체를 승인된 원본으로 믿지 않고, 프로젝트 외부 기준선과 대조한다.
5. **시험지·공용 코드 격리 (A3 + B2-1):** 구현·수리 AI는 보호 검증 자산(`cases.json`, `adapter.py`, `evidence_files`, manifest 보호 테스트)과 공용 읽기 전용 파일(`shared_dependencies`)을 절대 수정할 수 없다.
6. **기계적 검증과 인간 판단의 분리:** Python은 구조·버전·범위·해시 일치를 100% 강제하고, 비즈니스 의미의 정당성 결정은 사람(HITL)과 독립 리뷰에 남긴다.

---

## 2. 전체 요청 수명주기 상태 머신 (`workflow.py` + `workflow_graph.py`)

요청 실행은 로컬 LangGraph(`workflow_graph.py`, 요청별 SQLite 체크포인트 `.sdd/runtime/workflows/<id>/graph.sqlite3`)가 허용 목록 기반 조건부 전이로 제어한다. 사용자 입력 대기(`awaiting_*`)는 상주 프로세스 없이 `interrupt()`로 안전하게 멈추며, 재개 시 반드시 SDD 정본 기록을 재검증한다.

```text
  [start] ---> trust_baseline 검증 + policy_hash 고정
     |
     v
  (planning) <-------------------------------------------------------------+
     |                                                                     |
     |-- 미결 정책 질문 존재 --------> [awaiting_decision] --(answer)------+
     |-- 신규 소유자/부트스트랩 -----> [awaiting_registration]             |
     |                                    |--(approve)--> (registering) ---+
     |                                    `--(--setup-codex)--> [setup_complete]
     |-- 스펙/검증/고위험 변경 ------> [awaiting_approval]                 |
     |                                 (approval-summary.md 해시 핀)       |
     |                                    `--(approve: <doc>:<cid>)        |
     |                                           |                         |
     `-- 기존 스펙 내 저위험 구현 ---------------+                         |
                                                 v                         |
                                          (establishing)                   |
                                          - record-approval (--expected-binding)
                                          - 승인 JSON/Markdown/A3 설치
                                          - installation_receipt 기록      |
                                                 |                         |
                             +-------------------+-------------------+     |
                             | (구현 파일 있음)     (구현 파일 없음) |     |
                             v                                       |     |
                       (implementing)                                |     |
                       |-- needs_decision ---------------------------+     |
                       |-- edits 적용 (배치 전체 검증 후 원자 교체)  |     |
                       `-- verification_only (편집 0건)              |     |
                             |                                       |     |
                             +-------------------+-------------------+     |
                                                 v                         |
                                            (verifying) <------------+     |
                                            - sdd.py verify --run    |     |
                                            - shared consumer checks |     |
                                            |-- 체크 실패 ---------> (repairing)
                                            |   - edits 제출 --------+     |
                                            |   - needs_decision -> [LOCK] +
                                            |-- 수동 기준 미완료 --> [awaiting_manual]
                                            |                        --(manual)--> (verifying)
                                            `-- 모두 통과                  |
                                                 |                         |
                                                 v                         |
                                            (reviewing)                    |
                                            - request-review (원본/이전본) |
                                            - 독립 read-only 리뷰어        |
                                            |-- changes_required -> (repairing)
                                            `-- pass                       |
                                                 |                         |
                                                 v                         |
                                            (completing)                   |
                                            |-- 추가 확인 필요 -> [awaiting_completion]
                                            `-- sdd.py complete (snapshot+binding 고정)
                                                 |
                                                 v
                                            [completed]
                                            (선택: trust_baseline.py promote)

  * 어느 단계에서든 무결성 오류/우회/예산 소진 발생 --> [blocked]
    (원인 점검 후 명시적 resume 또는 새 요청 시작; 정책 변경 시 기존 요청 재사용 불가)
```

| 단계 | 수행 주체 | 허용 쓰기 | 핵심 게이트 |
|---|---|---|---|
| `planning` | Plan AI + Content/Verif Reviewer | `.sdd/changes/<id>/` 후보만 | 전 스펙 구체적 JSON Pointer 인용, 소유권·검증 사전 리뷰 |
| `awaiting_approval` | Human (HITL) | 없음 (대기) | `approval-summary.md` SHA-256 + 재렌더 일치, `<doc_id>:<change_id>` |
| `establishing` | Python (`sdd.py`) | 승인된 정본·생성물·A3 대상 | 준비 시점 원본 해시 재확인, 동시 외부 편집 시 거부 |
| `implementing` | Implement AI → Python 적용 | 승인된 `managed_code`만 | 5분류 쓰기 가드, 원본 SHA-256 일치, 구문 검증, 0쓰기 원자 배치 |
| `verifying` | Python (`sdd.py verify --run`) | 없음 (`files_unchanged` 검사) | `sdd-ir:*` + 등록 검사 + `shared_dependencies` 필수 검사 강제 |
| `reviewing` | 독립 Read-Only Reviewer | 없음 | 해시 검증 원문 + `prior_tests` + `prior_implementation` + `criteria_results` + `generated_views_verification` |
| `completing` | Python (`sdd.py complete`) | `.sdd/runtime/<id>.json` 종결 | 최종 스냅샷·승인 바인딩·보호 입력 해시·정책 지문 영구 봉인 |

---

### 대형 파일 처리와 Windows 검사 명령

- `workflow_worker.py`와 `pipeline.py`가 구현·수리의 편집 스키마를 공유한다. `edits[].hunks`는 기존 파일에만 적용한다. 입력 합계 800,000바이트와 출력 합계 2,000,000바이트를 검사하고 각 치환의 단일 일치, 최종 변경, Python 구문, 승인 범위와 원본 해시를 확인한 뒤 파일별로 원자 교체한다.
- `codex_review.py`의 Diff-First 방식은 현재 원본 해시를 검증한 뒤 20,000자 초과 비 JSON 파일에서 이전 원문과의 차이만 전달한다. 동일한 파일은 `unchanged_from_baseline`으로 표시한다. 이전 원문이 없거나 차이가 더 크면 전체 본문을 전달한다.
- `process_runner.py`는 Windows의 확장자 없는 명령명(예: `pnpm`)을 실행 환경의 PATH에서 찾는다. 인자 배열과 `shell=False`를 유지하고 일시 정지 상태에서 Job Object에 연결한 뒤 재개한다. 시간 초과 시 해당 작업의 하위 프로세스도 종료한다.

## 3. 5단계 통합 쓰기 가드 (`write_guard.py`) 및 호스트별 직접편집 차단 훅

경로 분류가 모듈마다 다르면 우회 구멍이 생긴다. `scripts/write_guard.py`는 호스트별 직접편집 훅(Codex·Antigravity/IntelliJ Air·Claude Code·Gemini CLI), 계획, 구현, 수리 **4개 진입점 전체가 공유하는 단일 분류 엔진**이다.

```text
  Host Pre-Edit Hooks (4 thin adapters sharing write_guard.py)
  |-- Codex                    : codex_write_hook.py       (.codex/hooks.json, PreToolUse / apply_patch)
  |-- Antigravity/IntelliJ Air : antigravity_write_hook.py (.agents/hooks.json, PreToolUse / write_file|edit_file|...)
  |-- Claude Code              : claude_write_hook.py      (.claude/settings.json, PreToolUse / Edit|Write|MultiEdit|NotebookEdit)
  `-- Gemini CLI               : gemini_write_hook.py      (.gemini/settings.json, BeforeTool / write_file|replace)
       |
       v
  Raw Path (e.g. "src/../tests/cases.json", "SRC/ADAPTER.PY", "Move to: src/x.py")
       |
       v
  [1] Boundary & Alias Normalization
      - 프로젝트 루트 탈출 차단 (lexical + resolved 이중 검사)
      - 말단 및 중간 디렉터리 심볼릭 링크 전부 차단
      - Windows 대소문자 정규화 (casefold)
       |
       v
  [2] Priority Classification (위에서 아래로 우선 적용)
      1) dotfile / AGENTS.md / 정본 / 생성물 / 운영제어 --> canonical_or_control
      2) cases / adapter / evidence_files / manifest 보호 -> verification_protected
      3) .sdd/config.json shared_dependencies[] ----------> shared_readonly (code glob보다 우선!)
      4) 등록된 doc['code'] / doc['tests'] glob ----------> managed_code
      5) 그 외 -------------------------------------------> unmanaged
```

| 경로 분류 | 호스트 직접편집 차단 훅 (4종) | 계획·구현·수리 쓰기 | A3 `verification_candidates` |
|---|---|---|---|
| `canonical_or_control` (정본·생성물·`.sdd/*`·`AGENTS.md`) | **차단** | **차단** | **차단** |
| `verification_protected` (`cases`/`adapter`/`evidence_files`/manifest) | **차단** | **차단** | **허용 (A3 3중 관문)** |
| `shared_readonly` (`shared_dependencies`) | **차단** | **차단** | **차단** |
| `managed_code` (일반 등록 코드·테스트) | **차단** | **승인 범위 내 허용** | **차단** |
| `unmanaged` (미관리 로컬 메모 등) | 허용*(단, manifest 오류 시 fail-closed 차단)* | **차단** | **차단** |

- **신뢰 문맥 전파 & Fail-Closed:** 4개 어댑터 모두 동일한 CLI 인자(`--root`, `--trust-mode`, `--trust-manifest`, `--baselines-dir`, `--project-id`)를 지원한다. 필수 manifest가 누락·손상·타 프로젝트 불일치 상태이거나 stdin JSON·경로 파싱에 실패하면, 각 호스트가 요구하는 유효한 차단 JSON을 출력하고 exit 0으로 종료해 fail-open을 방지한다.
- **로컬 훅의 명시적 경계:** 각 호스트 어댑터는 해당 호스트의 AI 파일 편집 도구 호출을 제어한다. AI 셸 도구의 리다이렉션이나 외부 IDE 수동 편집은 로컬 파일편집 훅 범위 밖이며 별도 셸 승인 정책 또는 CI 게이트에서 강제해야 한다.

---

## 4. 외부·사용자 신뢰 기준선 메커니즘 (A1 — `trust_baseline.py`)

프로젝트 내부의 `.sdd/config.json`이나 `specs/*.json`만 읽으면 누군가 디스크의 스펙과 설정을 함께 고쳐 검사를 무력화할 수 있다. `trust_baseline.py`는 기준선 해시를 **프로젝트 바깥**에 분리 보관한다.

```text
  프로젝트 외부 기준선 (project root 바깥 필수)
  |-- user-baseline (T1-local) : ~/.sdd/baselines/<project-id>.json
  `-- external-manifest        : CI/읽기전용 경로의 외부 manifest JSON
                |
                v  (매 workflow.start / checked / prepare / record-approval / complete 검증)
  +-------------------------------------------------------------------+
  | 대조 항목: config_sha256 + 모든 정본 문서 해시 + 보호 검증 입력 해시 |
  +-------------------------------------------------------------------+
     |-- 디스크 스펙/설정 임의 수정 --------> 즉시 차단 (Trusted baseline mismatch)
     |-- .sdd/config.json에 trust_mode 삽입 -> 즉시 차단 (내부 다운그레이드 금지)
     `-- 일치 ------------------------------> 워크플로 진행
                                                   |
                                      (승인 설치 완료 시)
                                      workflow.py는 기준선을 절대 수정하지 않고
                                      `installation_receipt.target_digest`만 기록
                                                   |
                                                   v
                             사람이 별도 CLI 실행:
                             trust_baseline.py promote --from-change <id> --expect-target <digest>
                               |-- user-baseline     : 기준선 승격 완료 -> 다음 요청 시작 가능
                               `-- external-manifest : 로컬 promote 차단 (외부 CI/시스템만 갱신)
```

---

## 5. 충돌 해결 및 결정 잠금 메커니즘 (A2 — `required_decision` & JSON Pointer)

구현이나 검증 도중 스펙과 코드·테스트가 충돌하거나 정책이 불분명하면, AI가 임의로 정책을 추측해 진행하지 못하도록 **영구 잠금**과 **구체적 인용 규칙**을 강제한다.

```text
  [1] 사전 인용 게이트 (preflight / answer_resolution)
      - JSON 스펙 인용 시 pointer=""(빈 포인터) ---> 차단
      - 범위 초과 포인터 (/rules/9 등) -------------> 차단 + 유효 범위 안내 (rules count=N, valid indices=0..N-1)
      - 비-JSON(Markdown) 스펙 --------------------> pointer="" 유지

  [2] 영구 결정 잠금 (required_decision)
      check/review/chat repair --(needs_decision, edits=[])--> run.json에 `required_decision` 기록
                                                                       |
                +------------------------------------------------------+
                | (다음 planning 호출에서 AI 응답 판별)
                |-- status가 plan / registration / edits 포함 --> 즉시 [blocked] (재시도 기회 부여 안 함!)
                |-- 질문 형식 오류 (옵션 4개 등) ----------------> 잠금 유지한 채 max_plans 한도 내 재시도
                `-- 유효한 질문 (2~3개 선택지) -----------------> [awaiting_decision]
                                                                       |
                        |-- 사용자 `defer`(보류) 또는 일부 미응답 ----> 잠금 유지, 구현 차단
                        `-- 연결된 모든 question_ids 해결(settled) ---> 잠금 해제 -> planning 재진입
```

- **기본 예산 (`assets/workflow-defaults.json`):** `max_plans=3`, `max_question_rounds=8`, `max_repairs=1`, 질문 1회 최대 3문항(문항당 2~3개 결과별 선택지 + 자유입력/`defer`). 한도 소진 후 `resume`을 호출해도 소모된 예산과 `required_decision` 잠금은 초기화되지 않는다.

---

## 6. 문서별 승인 단위 및 결정론적 `approval-summary.md` (B3-1)

다중 스펙 프로젝트에서 서로 다른 두 문서가 동일한 구조 변경을 포함할 때 1개 ID로 동시 승인되는 오승인과, AI가 임의로 요약문을 축약·누락하는 위험을 동시에 차단한다.

```text
  old['structured_baselines'] (변경 전 불변 스냅샷)
         +
  후보 JSON (specs/*.json drafts)
         |
         v
  spec_changes.compare() ---> 문서별 구조 델타(added/removed/changed) + change_id
         |
         v
  approval-view.json -------> Python 결정론적 렌더러 (v1, AI 개입 0%)
                                 |
                                 v
                              approval-summary.md
                              - 문서별 추가/삭제/수정 건수 + 대기/기승인 구분
                              - 표시 번호 S-n / V-n (읽기 전용) + 정규 ID (<doc_id>:<change_id>)
                              - 값 생략 없음 (내부 백틱 길이에 맞춘 동적 코드 펜스)
                              - 구조 변경 0건인 루트 title 수정도 raw unified diff 노출
                                 |
                                 v
  awaiting_approval 토큰에 summary_file + summary_sha256 + proposal_binding 고정
         |
         v
  approve(--accept-change ...) 검증:
   1. approval-summary.md 존재 + SHA-256 일치 + approval-view.json 재렌더 바이트 일치 확인
   2. 표시 번호(S-1, V-1), 미등록 문서 ID, 혼용 중복(bare + scoped) 즉시 거부
   3. bare <change_id>는 전체 계획(기승인+미승인 포함)에서 정확히 1개 문서에만 유일할 때만 허용
   4. 대기 중인 모든 (doc_id, change_id) 쌍과 정확히 일치할 때만 설치 진행
```

---

## 7. 보호 검증 입력 3중 관문 (A3) vs 공용 읽기 전용 `shared_dependencies` (B2-1)

두 영역 모두 구현·수리 AI의 쓰기를 차단하지만, **정당한 변경 허용 여부**에서 명확히 구분된다.

```text
  [A3: verification_protected]                    [B2-1: shared_readonly]
  대상: cases, adapter, evidence_files,           대상: .sdd/config.json의
        manifest 보호 테스트                            shared_dependencies[]
                                                        (예: src/shared_money.py)
  - 구현/수리 쓰기: 차단 (혼입 시 0쓰기)          - 구현/수리 쓰기: 차단 (code glob보다 우선, 0쓰기)
  - A3 후보 경로  : 허용 (아래 3중 관문)          - A3 후보 경로  : 차단 (공용 코드 우회 수정 불가)
      1) verification_candidates[] 제출           - 영향 확장     : impact()가 consumers + 전이 의존 문서 확장
      2) 독립 verification_review `pass`          - 강제 검사     : 선언된 checks[]를 verify --run에 강제 추가
      3) 별도 --accept-verification <id>          - 바인딩·증거   : 승인/완료 해시 핀(외부 수정/삭제 시 승인 무효),
      -> 설치 전/후 해시를 승인·완료에 고정                         prepare 시 Git-ignore 차단 & 원문 baseline 캡처
      -> 사후 변조 시 completion_current=False    - 수정 필요 시  : AI는 편집 0건 needs_decision으로 중단 -> 사람 직접 처리
```

---

## 8. 4층 스펙 오류 차단 체계 (`sdd-ir/1·2` + 감사 + 검증)

의도적 또는 우발적 스펙 결함은 구현이나 완료에 도달하기 전 4개 층위에서 순차적으로 걸러진다.

```text
  스펙 후보 제출
     |
     +--> [Layer 1: IR 정적 검증 — spec_ir.py]
     |     단위/타입 불일치(seat vs 무단위), 규칙 순환 의존성, 미선언 입력·규칙 참조,
     |     중복 키, NaN/Infinity 상수, 미지원 연산자 --> 승인 전 즉시 차단
     |
     +--> [Layer 2: 내용 소유권·중복 감사 — spec_content.py + workflow_content_review.py]
     |     동일 컬렉션 중복 규칙, 참조 순환, 잘못된 소유권 카테고리 혼입
     |     (예: workflow 지침을 behavior 스펙에 삽입) --> 승인 전 즉시 차단
     |
     +--> [Layer 3: 보존·지식·근거 무결성 — spec_changes.py + sdd.py record-approval]
     |     기존 규칙 몰래 삭제(--accept-change 누락), 실행 규칙에 영향 주는
     |     미해결 open_question/concept 방치, 로컬 근거 파일 sha256/발췌 불일치 --> 설치 전 차단
     |
     `--> [Layer 4: 실행 일치성·독립 리뷰 — spec_integration.py + verify --run + codex_review.py]
           승인된 스펙이 고정 케이스/어댑터/구현과 모순(예: >= 를 > 로 변경),
           검사 중 파일 변조(files_unchanged_during_checks=false),
           수동 증빙 누락 또는 독립 리뷰 지적사항 --> 완료 차단 + A2 결정 잠금
```

---

## 9. 파일·디렉터리 데이터 흐름 및 핵심 모듈 맵

```text
<managed-project>/
|-- specs/
|   `-- booking.json               # [정본] sdd-ir/1·2 구조화 규칙 + 지식 + 근거
|-- docs/
|   `-- booking.md                 # [파생] 사람용 생성 Markdown (규칙 입력 아님)
|-- src/
|   |-- adapter.py                 # [A3 보호] 실제 서비스 관측 어댑터
|   |-- shared_constants.py        # [B2-1 읽기전용] shared_dependencies 등록 공용 파일
|   `-- service.py                 # [관리 코드] 승인 범위 내 구현·수리 대상
|-- tests/
|   |-- cases.json                 # [A3 보호] 고정 독립 테스트 케이스
|   `-- test_service.py            # [관리 테스트] 등록 단위 테스트
|-- .codex/
|   `-- hooks.json                 # [제어] Codex PreToolUse(apply_patch) 훅 설정
`-- .sdd/
    |-- config.json                # [제어] 문서·검사·shared_dependencies·workflow 규칙
    |-- freshness.json             # [제어] 정본 최신성 감시 루트
    |-- changes/<id>/              # [임시 후보] proposal/plan/candidate/preview/verification.json
    `-- runtime/
        |-- <id>.json              # [핵심 상태] 승인 바인딩, baseline, verification, review, closure
        |-- manual/                # [수동 증빙] 스냅샷·바인딩에 결합된 수동 점검 근거
        `-- workflows/<id>/        # [워크플로 상태]
            |-- run.json           #   phase, policy_hash, required_decision, interaction 토큰
            |-- graph.sqlite3      #   LangGraph 체크포인트 (라우팅 메타데이터)
            |-- approval-view.json #   승인 원본 데이터
            |-- approval-summary.md#   Python 생성 결정론적 승인 요약 (해시 핀)
            `-- calls/ & commands/ #   워커 입출력·명령 실행 원본 감사 로그

~/.sdd/baselines/<project-id>.json # [프로젝트 외부] T1-local user-baseline 기준선
```

### 주요 스크립트 책임표 (`skills/spec-guided-development/scripts/`)

| 모듈 | 핵심 책임 |
|---|---|
| `workflow.py` · `workflow_graph.py` | 전체 수명주기 오케스트레이션, LangGraph 상태 전이, A2 잠금, B3-1 승인·요약 핀 |
| `sdd.py` | 설정/인벤토리/영향 분석, `prepare`·`record-approval`·`verify`·`request-review`·`record-review`·`complete` |
| `write_guard.py` | 5단계 통합 경로 분류 및 심볼릭 링크·대소문자·경로 탈출 차단 |
| `trust_baseline.py` | 외부/사용자 기준선 검증(`verify`), 초기화(`init --confirm`), 명시적 승격(`promote`) |
| `spec_ir.py` · `spec_artifacts.py` · `spec_changes.py` | `sdd-ir/1·2` 문법·타입·단위 검사, Markdown 생성, 보존 기준 대비 구조 델타 계산 |
| `spec_integration.py` · `spec_content.py` | 구조화 문서 설치, A3 보호 검증 입력 집계·설치, 내용 중복·참조 감사 |
| `pipeline.py` · `codex_review.py` | 구현/수리 배치 검증·원자 교체, 독립 읽기 전용 리뷰 디스패치 |
| `workflow_worker.py` · `workflow_chat.py` | 엄격 JSON Schema 기반 워커/채팅 핸드오프 계약 |
| `host_write_hook.py` · `{codex,antigravity,claude,gemini}_write_hook.py` | 4개 호스트 직접편집 차단 어댑터(`--setup-host` 자동 설치 지원) |
| `spec_tdd.py` · `spec_kdt.py` · `spec_adapters.py` | 언어 무관 DDT/차동·KDT 시나리오·OpenAPI/SQL/Protobuf 구조 diff 요약 |
| `sdd_ci.py` · `hooks.py` · `freshness.py` | 팀 CI 게이트, 최신성 스캔·발행·읽음 영수증 |

> **운영 주의사항 (Python 검사 설정):** `.sdd/config.json`에 Python 검사 명령을 등록할 때는 `verify --run` 도중 `__pycache__/*.pyc`가 생성되어 `files_unchanged_during_checks=false`로 차단되지 않도록 `["python", "-B", ...]` 옵션을 사용하거나 `.gitignore`에 `__pycache__/`를 포함해야 한다.

---

## 10. 기계적 보증 범위 vs 구조적 한계

| 구분 | SDD가 보장하는 것 (기계적 강제) | SDD가 단독으로 보장할 수 없는 것 (외부/인간 경계) |
|---|---|---|
| **스펙·승인** | 승인 없는 스펙·코드 변경 차단, 요약 변조 차단, 다중 문서 오승인 차단, 미해결 질문·오래된 근거 차단 | 사람이 비즈니스 의도 자체가 틀린 스펙과 테스트를 모두 직접 확인하고 승인하는 오판 |
| **실행·쓰기** | 워크플로 내부 AI 및 4개 호스트 편집 훅의 보호 자산·정본 쓰기 차단, `sdd_ci.py check`로 CI 병합 전 관리 경로 우회 검출 | 로컬 셸 리다이렉션·외부 IDE 수동 편집 자체의 사전 물리 차단(→ CI 게이트 `sdd_ci.py check`로 사후 병합 차단) |
| **검증·리뷰** | 고정 케이스·등록 검사·차동 검증·공용 consumer 검사 강제 실행, 스냅샷·바인딩 일치 독립 리뷰 요구 | 테스트 케이스 자체가 다루지 않은 미정의 엣지 케이스, 프로그램 전체의 수학적 동치성 증명 |

## 로컬 검증과 팀 CI

표준 라이브러리 모드에서는 `run.json`의 단계와 승인 기록으로 재개한다. LangGraph가 설치된 환경은 기존 SQLite 체크포인트를 함께 사용한다. 두 경로가 같은 단계 처리기와 전이 한도를 사용하며 실행기 정보는 정책 해시에 포함된다.

- `workflow_rules.py`가 환경 목록과 선택 정책을 검증한다. B-Lite 혼합 계획은 `establishing → test_authoring → verify_red → implementing` 순으로 진행한다. 테스트와 코드 쓰기 범위를 나누고 Red 테스트의 해시를 보존한다. `verifying`에서 등록 검사가 통과하면 설정에 따라 전 문서의 어댑터를 차동 검증한다.
- `spec_kdt.py`는 시나리오별 프로세스에 키워드와 인자만 전달한다. 기대값 판정은 호출자가 맡는다. 화면 비교는 앱 검사에서 수행하고 PNG 기준 이미지는 A3 증거로 해시와 바이너리 표시를 남긴다.
- `spec_adapters.py`는 OpenAPI JSON·SQL·Protobuf 변경을 승인 원문 위에 요약한다. 비구조화 문서의 `knowledge_file`은 정본 입력이며 `project_context.py`는 `impact --cross-doc`에서 역방향 의존성과 공용 파일 소비자를 추적한다.
- `sdd_ci.py check`는 설정·내용·파생 뷰·신뢰 기준선을 검증한다. `--base-ref`가 있으면 Git 변경 경로를 `write_guard.classify`로 분류한다. 관리 경로 변경은 HEAD를 반영하는 현재 완료 기록이 필요하다. CI가 신뢰 기준선과 완료 기록의 출처를 통제한다.

## 언어 공통 검증 경계

`specs/*.json`이 정본이며 `docs/*.md`만 사람용 파생 뷰로 생성한다. 서비스는 업무 규칙을 각 언어로 구현한다. `spec_tool.py cases`는 프로젝트 루트에서 입력별로 프로세스를 실행하고 표준 입력과 출력으로 JSON을 주고받는다. `adapter_argv`가 있으면 해당 명령을 우선 실행한다. `adapter`에 등록한 소스와 `cases`는 A3가 해시로 보호한다. 명령 인자에만 포함한 파일은 자동 보호되지 않는다.

`spec_tdd.py derive`는 검증할 경계·분기·전이를 도출한다. 명세 미리보기와 독립 기대값을 분리하며, 검토 전용 규칙은 네이티브 통합 테스트 목록에 남긴다. 구현 전 `check-red`로 의도한 실패를 확인하고 구현 후 `diff-test`로 동일 입력에 대한 IR과 서비스의 결과를 대조한다. 고정 사례, 등록 검사, 독립 리뷰 및 완료 봉인은 기존 절차를 따른다.
