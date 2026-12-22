# SDD 확장 로드맵 — Governance Kernel + Pluggable Spec Adapters

> **기준일:** 2026-12-22  
> **관련 문서:** [ARCHITECTURE.md](ARCHITECTURE.md) · [SKILL.md](../../skills/spec-guided-development/SKILL.md) · [README.md](../../skills/spec-guided-development/README.md)

---

## 1. 핵심 아키텍처 원칙

SDD(Spec-Guided Development)는 모든 종류의 스펙(비즈니스 규칙, API 계약, 데이터 계약, 아키텍처, UI 디자인, 비기능·보안)을 **단일 거대 DSL(`sdd-ir/2`, `/3`…)로 직접 구현하지 않는다.** 대신 아래 2계층으로 역할을 분리해 비대화를 막고 **C · C++ · Rust · Go · TypeScript · JavaScript · Python 전 언어 범용성**을 확보한다.

```text
  +------------------------------------------------------------------------+
  | SDD Governance Kernel (언어 무관 · 7종 스펙 공통)                       |
  | - 정본 스펙 관리 & 구조적 diff   - 결정 근거(Why) · 출처 · 미결 질문    |
  | - HITL 승인 (<doc>:<change_id>) - 5분류 쓰기 가드 (4개 호스트 훅)      |
  | - A1 외부 신뢰 기준선           - A2 결정 잠금(required_decision)       |
  | - A3 보호 검증 입력 봉인        - 독립 Read-Only 리뷰 & 완료 봉인       |
  +----+-----------------+------------------+-----------------+------------+
       |                 |                  |                 |
       v                 v                  v                 v
  [Adapter 1]       [Adapter 2]        [Adapter 3]       [Adapter 4]
  business-rule     api-contract       data-contract     arch / design / NFR
  sdd-ir/1 +        OpenAPI /          SQL / Prisma +    AST·린터 / a11y /
  spec_tdd.py       Protobuf +         마이그레이션      성능·보안 스캔
  (+선택:GoRules)   oasdiff / buf      검증 (checks[])   (checks[])
```

### 전 언어 일관성 원칙 (Pre-Deployment Verification First)
- **운영 런타임 무침투:** SDD는 애플리케이션 프로덕션 코드 안에 언어별 생성 파일(`policy_generated.*`)을 강제로 끼워 넣지 않는다. 모든 언어(C/C++/Rust/Go/TS/JS/Python)의 앱은 고유 아키텍처와 타입으로 자유롭게 구현·배포한다.
- **개발·검증 시점 오라클 검수:** SDD의 Python 환경이 `specs/*.json`을 직접 평가(`spec_ir.evaluate`)해 정답 오라클로 삼고, **경계·분기 TDD 유추(`spec_tdd.py`) + 구현 전 Red 확인 + 차동 검증(Differential Testing) + 각 언어 네이티브 테스트(`checks[]`) + 독립 리뷰**로 사전에 품질을 보증한다.
- **저성능 로컬 LLM 보호막:** 추론력이 낮은 로컬 모델이 환각을 일으켜도, AI가 없는 100% 결정론적 규칙표·TDD 의무 목록·쓰기 가드·A3 보호 검증이 방어선 역할을 수행한다.

---

## 2. 7종 스펙 범주와 검증 매핑

SDD의 [content-policy.json](../../skills/spec-guided-development/assets/content-policy.json)에 정의된 스펙 범주와 실무 비기능 요구(NFR)를 각 영역에 맞는 검증 수단과 연결한다.

| 스펙 범주 | 다루는 내용 | 정본 포맷 | 검증 수단 (Adapter / Verifier) |
|---|---|---|---|
| **1. `business-rule` (순수 계산·분기·전이)** | 할인·수수료·권한·승인 조건·상태 전이 | `specs/*.json` (`sdd-ir/1`) | `spec_ir.evaluate` + `spec_tdd.py` (경계·차동·Red) + *(선택: GoRules JDM)* |
| **2. `business-rule` (상태·시간·트랜잭션)** | 선착순 수량, 24시간 누적 잠금, 결제 보상(Saga) | `specs/*.json` (`review` 규칙) | 앱 + DB/락 통합 테스트 (`checks[]` + A3 보호 검증) |
| **3. `api-contract`** | 공개 입출력·에러 코드·하위 호환성 | `openapi.yaml` / `*.proto` / JSON Schema | `oasdiff`, `buf breaking`, 계약 테스트 |
| **4. `data-contract`** | DB 스키마·필드 의미·마이그레이션 보존 | `migrations/*.sql` / `schema.prisma` | 마이그레이션 보존·역호환 테스트 (`checks[]`) |
| **5. `architecture`** | 계층 경계·허용 라이브러리·의존성 제약 | `specs/*-architecture.json` | AST·린터(`eslint`, `clippy`, `go vet`, `clang-tidy`) |
| **6. `design`** | UI 상태·인터랙션·접근성(a11y) | 디자인 계약 명세 | 컴포넌트 테스트 · Playwright · a11y 감사 |
| **7. NFR · 보안 · 운영** | 지연시간(SLA)·동시성·암호화·로그 마스킹 | NFR/보안 계약 명세 | 부하 테스트(k6) · SAST/비밀 스캔 · 독립 리뷰 |

---

## 3. 단계별 로드맵

### Phase 1 — 전 언어 사전 검증 통일 & SDD→TDD 코어 *(완료 — Option B)*

**목표:** Python 전용 코드 생성(`policy_generated.py`)을 완전히 제거해 C/C++/Rust/Go/TS/JS/Python 전 언어에서 100% 동일한 SDD 패턴을 확립하고, 스펙에서 TDD 테스트 의무와 차동 검증을 자동 유추한다.

- **1-1. `policy_generated.py` 완전 제거 (전 언어 100% 일관성)**
  - `structured` 스펙의 생성 산출물을 언어 무관 `markdown`(`docs/*.md`) 단일 뷰로 통일 (`spec_artifacts.py`, `spec_integration.py`, `sdd.py`, `workflow*.py`).
  - `spec_tool.py cases`가 Python 전용 `adapter.py`뿐 아니라 **임의 언어 실행 명령(`adapter_argv` — 예: `["node", "src/adapter.ts"]`, `["go", "run", "./adapter"]`, `["./build/adapter"]`)**을 stdin/stdout JSON 계약으로 직접 실행할 수 있도록 일반화.
  - 기존 예제(`examples/executable-booking/`), 단위 테스트, `tools/sdd_benchmark/` 3도메인 시나리오를 코드 생성 없는 순수 계약+검증 구조로 일괄 전환.
- **1-2. `scripts/spec_tdd.py` 신규 구현 (언어 무관 DDT · SDD → TDD)**
  - `derive`: `sdd-ir/1` 스펙에서 입력 경계·타입 오류 / 제약 경계 / 결정 분기 / 상태 전이 + 미일치 전이 테스트 의무를 **언어 중립 JSON(DDT)**으로 결정론적 추출.
  - **순환 검증 방지(Anti-Tautology):** 비즈니스 기대값은 `expected: null`(HITL 확정 대기)로 비워두고, `non_authoritative_spec_preview`를 참고용으로만 분리 표시. `kind: "review"` 규칙(DB·외부 API)은 `integration_test_obligations` 체크리스트로 분리 추출.
  - `--cases` 빈틈 진단: 기존 `tests/cases.json`과 대조해 미커버 의무(`uncovered_ids`)를 보고.
  - `diff-test`: `spec_ir.evaluate()` 오라클을 기준으로 경계값 + 스펙 규칙 상수 스케일을 반영한 시드 기반 무작위 입력 N건(+ 선택 `--include-invalid`)을 임의 언어 앱 프로세스(`--adapter-cmd`)에 대입해 1:1 차동 검증 수행.
  - `check-red`: 구현 전 테스트 명령(`--check-cmd`: `ctest`, `cargo test`, `go test`, `vitest`, `pytest` 등) 또는 `cases`+어댑터를 먼저 실행해 Python·TS·Go·Rust·CTest의 문법/빌드 오류가 아닌 **실제 계약 실패(Red)** 발생 여부를 확인.
- **1-3. 다중 언어 검증 완료**
  - 전체 회귀 테스트(SDD 362건 + 벤치마크 173건) 통과 + **Python · TypeScript(Node 26) · Go(Docker) · Rust(Docker)** 4개 런타임 E2E 통과 + TypeScript/Go 라이브 Codex E2E 및 11종 악의적 예외·변조 방어 확인(`.py` 생성 0개).

---

### Phase 2 — 표준 스펙 어댑터 · B-Lite TDD 게이트 · QA 확장 & 팀 CI 거버넌스

**목표:** `sdd-ir/1` 외의 표준 스펙(`api-contract`, `data-contract`, `architecture`, `design`, NFR)을 SDD 커널에 플러그인 형태로 통합하고, B-Lite TDD 게이트와 다단계 시나리오·CI 강제력을 확보한다.

- **2-1. B-Lite TDD 게이트 & 환경별 체크리스트 (언어 무관 강제, 코드 생성 제외)**
  - `workflow.py`에 선택적 Red→Green 강제 모드(`test_authoring → verify_red(A3 봉인) → implementing → verifying`) 추가.
  - `.sdd/config.json`의 앱 환경 프로파일(`http-api`, `sql-db`, `external-api`)에 따라 401/403·409·멱등성·원자적 롤백·타임아웃·재시도 통합 테스트 체크리스트 JSON을 자동 추출.
  - `sdd.py verify --run`에서 선택적으로 `spec_tdd.py diff-test`를 완료 게이트에 통합.
  - **명시적 제외:** 프레임워크별(`vitest`/`jest`/`pytest`/`gtest`/`go test`/`cargo test`) 테스트 소스코드 자동 생성기는 비대화·언어 종속 재발 방지를 위해 넣지 않고 LLM 작성 + Python Red/Green 검수로 분리 유지.
- **2-2. QA 테스트 기법 적용 기준 (DDT · KDT · Visual Regression · Record & Playback)**
  - **DDT (데이터 주도):** Phase 1 완료(`tests/cases.json` + `spec_tdd.py`). 추후 HITL 검토 편의를 위한 CSV/Markdown 표 변환만 선택 보강.
  - **KDT (키워드/시나리오 주도):** 단일 호출 DDT의 한계인 다단계 상태·통합 흐름(`step → assert` JSON 시나리오)을 표현하는 **선택적 시나리오 어댑터**로 도입(Step 구현은 각 앱 언어 테스트가 담당).
  - **Visual Regression (시각적 회귀):** `design`(UI) 스펙 프로젝트에서 Playwright/Percy/Chromatic 등을 외부 `checks[]`로 연결하고, **기준 스크린샷(Golden Snapshot)을 SDD A3 보호 검증 입력(`verification_protected`)으로 봉인**해 AI의 무단 스냅샷 덮어쓰기를 차단(SDD 코어에 이미지 비교기 직접 구현 안 함).
  - **Record & Playback (녹화 재생):** DOM 변경 취약성과 비즈니스 의도(스펙) 부재로 **SDD 도입 제외**(QA 초기 버그 재현 참고용으로만 외부 사용).
- **2-3. Spec Verifier Adapter 규격 & 교차 문서 `impact`**
  - `openapi.yaml`, `*.proto`, SQL/Prisma 스키마 등을 SDD 정본으로 등록하고 포맷 전용 diff/검증기(`oasdiff`, `buf breaking`, schema diff)와 사이드카 `knowledge`를 연결.
  - 단일 `specs/*.json` 내부에 한정된 `spec_tool.py impact`를 다중 문서 `depends_on` DAG 전체로 확장.
- **2-4. 팀 단위 CI 게이트 (`sdd ci-check`)**
  - 로컬 호스트 훅(AI 파일편집 도구 차단)의 범위 밖인 셸 리다이렉션·외부 IDE 수동 편집·PR 병합 단계를 검증하는 `sdd ci-check` CLI 추가 (외부 trust manifest 대조 + 승인 완료 영수증 검증 + 보호 검증 입력 무결성 확인).

---

### Phase 3 — 선택적 런타임 정책 어댑터 (GoRules JDM Export & Sidecar 패턴)

**목표:** 재배포 없는 실시간 정책 핫스왑이나 운영 중 매 요청 정책 강제가 실제로 필요한 프로젝트에 한해, **순수 `business-rule` 스펙을 GoRules JDM으로 내보내는 선택 플러그인**을 제공한다.

- **3-1. `scripts/spec_jdm.py` (선택적 Export 어댑터)**
  - 정본 `specs/*.json` (`sdd-ir/1` 중 순수 계산·분기 규칙)을 **GoRules JDM(`rules/<domain>.jdm.json`)**으로 결정론적 변환(파생 산출물 — 정본 대체 금지, `knowledge`·승인 해시는 `specs/*.json` 유지).
  - 변환 후 `spec_ir.evaluate()`와 `zen-engine` 출력이 경계·차동 입력 N건에서 100% 일치하는지 등가성 자동 검증.
- **3-2. 두 가지 선택적 런타임 소비 패턴**
  1. **인프로세스 임베디드 바인딩:** Rust · Node/TS/JS · Python · Go · Java · C#(.NET) 서비스에서 `zen-engine` 패키지로 `rules/*.jdm.json`을 직접 마이크로초 단위로 실행.
  2. **독립 Decision Service / Sidecar API (선택):** C/C++/브라우저 JS 등 네이티브 바인딩이 없거나 중앙 규칙 서비스가 필요한 경우, 경량 HTTP/gRPC 사이드카로 `rules/*.jdm.json`을 서빙.
- **3-3. Phase 3 필수 안전 가드 (운영 리스크 통제)**
  - **SDD 배포 경계 준수:** SDD 스킬은 승인된 `rules/*.jdm.json`을 Git 저장소에 생성·해시 봉인하고 로컬 개발용 GoRules 검증까지만 수행한다. 운영 GoRules 서버 반영은 반드시 별도 CI/CD 승인 파이프라인이 담당한다.
  - **버전 핀(Version Pinning):** 앱 요청과 규칙 파일 간 버전 스큐(Skew) 방지를 위해 `spec_sha256` / `rule_version` 명시를 강제한다.
  - **성능·장애 격리:** 초저지연·고빈도 루프(C/C++/Rust 핵심 경로)에는 사이드카 API 호출을 권장하지 않으며, 사이드카 장애 시 `fail-closed` vs `fail-open` 정책과 DB 트랜잭션(TOCTOU 방어)을 앱 아키텍처 계약에 명시한다.

---

## 4. 완료 기준 요약

| 단계 | 핵심 산출물 | 검증 기준 |
|---|---|---|
| **Phase 1 (완료)** | `policy_generated.py` 제거, 범용 `adapter_argv`, `scripts/spec_tdd.py` (DDT) | SDD 362 + 벤치마크 173 unittest + Python/TS/Go/Rust E2E + TS/Go 11종 방어 프로브 통과 |
| **Phase 2** | B-Lite TDD 게이트, KDT 시나리오 어댑터, Visual A3 패턴, 표준 스펙 어댑터, `sdd ci-check` | Red→Green 강제, 다단계 시나리오, 다중 포맷 승인·변경 추적 및 PR CI 변조 차단 통과 |
| **Phase 3** | `scripts/spec_jdm.py` (선택 플러그인), JDM 등가성 검증기 | `spec_ir.evaluate()` ↔ `zen-engine` 차동 등가성 100% 일치 + 버전 스큐 차단 확인 |
