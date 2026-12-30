# 명세 기반 개발 — spec-guided-development

**업무 의미와 승인된 규칙을 구조화해 보존하고, 그 규칙으로 구현과 검증을 이어가는 에이전트 스킬**입니다. 다음 AI가 이전 대화 없이도 현재 규칙, 결정 이유, 검증 근거와 미결정 사항을 구분해 찾는 것을 목표로 합니다.

사용자는 자연어로 요청합니다. 에이전트는 현재 명세와 코드를 확인하고, 결과를 바꾸는 미결정 사항만 선택지로 묻습니다. 승인된 규칙은 정본 JSON에 반영하며, Markdown은 사람이 읽는 파생 문서로만 생성합니다.

## 아키텍처 철학: 얇은 거버넌스 커널 + 3축 어댑터

SDD는 특정 프로그래밍 언어, 테스트 프레임워크, AI 호스트에 종속되지 않도록 **결정론적 거버넌스 커널**과 **3축 플러거블 어댑터**로 분리해 설계했습니다.

```text
+---------------------------------------------------------------------------+
|  [거버넌스 커널]  sdd.py · workflow.py · write_guard.py · sdd_ci.py        |
|  정본 해시 고정 · 지식/근거 추적 · HITL 승인 · 5분류 쓰기 차단 · A1~A3     |
|  독립 읽기 전용 리뷰 · 완료 봉인 · 팀 CI 게이트 (표준 라이브러리 완결)      |
+-----------------+---------------------------+-----------------------------+
                  |                           |
   +--------------+------------+  +-----------+---------------+  +----------+------------------+
   | ① 스펙 어댑터              |  | ② 실행·검증 어댑터         |  | ③ 호스트 훅 어댑터         |
   | - sdd-ir/1·2 (실행 규칙)   |  | - adapter_argv (전 언어)  |  | - Codex (.codex/hooks.json) |
   | - OpenAPI / SQL / .proto  |  | - spec_tdd.py (DDT/차동)  |  | - Antigravity/Air (.agents) |
   |   (구조 diff 요약)         |  | - spec_kdt.py (KDT 러너)  |  | - Claude Code (.claude)     |
   | - knowledge_file 사이드카  |  | - checks[] + PNG A3 보호  |  | - Gemini CLI (.gemini)      |
   +---------------------------+  +---------------------------+  +-----------------------------+
```

- **앱 언어 코드 생성기를 두지 않는 이유:** 특정 언어용 정책 코드(`policy_generated.*`)나 프레임워크별 테스트 코드를 자동 생성하면 앱이 SDD에 강결합되고 언어별 일관성이 무너집니다. 대신 SDD는 **정본 JSON → 사람용 Markdown 뷰**만 생성하고, 실제 검증은 **표준 입출력 JSON 계약(`adapter_argv` · `spec_kdt.py`)**으로 C/C++/Rust/Go/TypeScript/JavaScript/Python을 동일하게 검증합니다.
- **로컬 오프라인 완결:** 모든 핵심 기능은 외부 서버·DB 없이 로컬 Git 저장소와 Python 표준 라이브러리만으로 동작합니다. (운영용 중앙 Spec Hub, MSA 연합 인덱스, 런타임 정책 엔진 같은 선택 확장 방향은 원본 저장소의 `docs/spec-guided-development/ROADMAP.md`에 정리되어 있습니다.)

## 요청에서 결과까지

```mermaid
flowchart TD
    A[자연어 개발 요청] --> P[로컬 LangGraph: 단계 실행·대기·재개]
    P --> B[AI: 목적·명세·관련 코드 조사]
    B --> C{이번 구현을 결정할 기준이 충분한가?}
    C -->|미정 사항| Q[Matt 원칙: 선행 결정에 맞춰 선택지 질문]
    Q --> U[Python: 질문 ID에 사용자 답변 기록]
    U -->|보류·미응답| W[사용자 답변 대기]
    U -->|선택지 명시| B
    U -->|자유 입력| QA[제안 AI: 결정 가능 여부와 답변 근거 반환]
    QA --> QV[Python: 질문 ID·답변 인용·명세 참조 검증]
    QV -->|결정 확정| B
    QV -->|미결| QF[같은 ID로 후속 질문]
    QV -->|보류| W
    QF --> U
    C -->|초기 명세·새 관리 대상 필요| N[구조화 명세와 등록 후보 작성]
    C -->|기존 명세 변경 필요| D[기존 정의와 영향 범위에 맞춘 변경안]
    N --> E[gstack 원칙: 목적·예외·검증 계획 검토]
    D --> E
    E --> V[Python: 구조·참조·중복·원본 버전 검사]
    V --> R[별도 검토 AI: 후보 규칙별 의미·담당 영역 분류]
    R --> K{Python: 모든 규칙 분류·허용 범위 확인}
    K -->|수정 필요| B
    K -->|통과| H[사용자: 정확한 후보 승인]
    H --> F[Python: 승인 명세 저장·필요한 등록 반영]
    F --> I[구현 AI: 승인 기준으로 수정안 제출]
    C -->|기존 명세로 충분| I
    I --> G[Python: 허용 경로·원본 버전·구문 검사 후 반영]
    G --> T[실제 검사·별도 리뷰·한도 내 보정]
    T --> O[현재 버전 완료 결과 또는 중단 사유 전달]
```

이미 정확한 변경을 승인했다면 재사용합니다. 과거 결정 이유가 기록되지 않았다는 사실만으로 현재 정책을 새로 정하지 않습니다. 요청한 동작에 영향을 주는 의미나 정책이 미정이면 관련 구현 전에 해결합니다.

후보 규칙의 분류는 승인 전에 별도 AI 호출로 검토합니다. Python은 모든 후보 규칙에 분류 결과가 있는지, 분류가 등록된 명세 담당 영역과 맞는지 확인합니다. 규칙의 의미를 올바르게 해석했는지는 AI 판단으로 남습니다. 검토 결과와 후보·입력 버전을 저장하므로 완료된 검토 뒤에 실행이 중단돼도 같은 후보의 검토를 반복 호출하지 않습니다.

외부 검사기를 실행한다면 검사 등록의 `evidence_files`에 검증 AI가 읽을 프로젝트 내부의 검사 코드·실행기·출처 근거를 지정합니다. Python은 변경 전 본문과 해시를 보관하고 선택된 검사의 자료를 검증 AI에게 전달합니다. 이 자료는 구현 AI의 수정 대상에 넣지 않습니다. 외부 원본의 복사본을 등록할 때는 실제 실행 파일과 동일한지도 별도로 확인해야 합니다.

검증 AI에게는 등록된 구현 파일의 변경 전 본문도 `prior_implementation`으로 전달합니다. 새 파일은 이전 파일이 없었다고 표시하며, 크기·인코딩 때문에 본문을 보관할 수 없으면 그 이유를 남깁니다. 따라서 “변경 전 코드가 없다”는 상태를 “변경이 없었다”로 해석하지 않습니다. 검토 응답의 `pass`는 지적사항 빈 목록과 함께만 반환할 수 있도록 JSON Schema로 제한합니다.

후보 명세서는 승인 후 적용할 목표 상태입니다. 후보의 결정 상태와 이미 설치된 정식 명세서의 상태를 혼동하지 않도록 제안 AI와 후보 내용 검토 AI에 같은 단계 계약을 전달합니다. 실제 승인과 설치 근거는 실행기가 별도로 관리하며, 서비스 명세서에 에이전트 승인 절차를 반복해서 적지 않습니다.

## 초기 명세와 질문 기록

명세가 없는 프로젝트에서는 실행기가 먼저 자료를 조사하고 필요한 업무 결정을 질문합니다. 기존 소스가 있어도 현재 동작을 관찰한 사실과 사용자가 정한 정책을 구분합니다. 충분한 요구가 이미 있으면 반복 질문하지 않고 초기 후보를 만듭니다.

초기 후보에는 구조화 JSON, 사람이 확인할 미리보기, 명세별 관리 범위, 실행할 검사와 필요한 Git 초기화 여부가 들어갑니다. 승인 전에는 정식 명세·프로젝트 설정·애플리케이션 코드를 생성하지 않습니다. 승인 후 명세와 등록을 반영하고 정상 계획·구현·검증으로 이어집니다. 새로운 명세 관리 대상 추가도 같은 후보 승인 경로를 사용합니다.

기능마다 새 파일을 만들지는 않습니다. 같은 규칙을 관리하는 기존 명세가 있으면 그 소유자를 수정합니다. 별도로 유지할 의미·정책이 있을 때만 새 관리 대상을 제안합니다. 디자인·스키마·테스트 가이드 등 모든 종류를 초기부터 만들지 않습니다.

질문은 최대 3개씩 제시합니다. 각 결정에 ID, 질문 대상, 2~3개 선택지와 결과, 선행 결정, 영향 대상을 기록합니다. 사용자가 선택지를 명시하면 그 선택을 기록합니다. 자유 입력을 받으면 제안 AI가 결정 가능 여부를 판단하고 답변 원문 인용과 판단 근거를 반환합니다. Python은 질문 ID, 최신 답변 인용과 근거, 등록된 명세 참조를 검사합니다. 결정이 미결이면 같은 ID와 선택지를 유지하고 후속 질문을 제시합니다. 답이 미결이거나 보류된 동안 구현을 기다립니다. 초기 명세의 확정된 결정은 실제 사용자 답변 근거와 연결합니다.

질문 왕복 한도는 기본 8회이며 잘못된 계획 응답의 재시도 한도 3회와 분리됩니다. 질문 한도에 도달해도 미정 사항을 임의로 확정하지 않습니다. 남은 결정과 중단 이유를 보존합니다. 대기 중 상주 프로세스는 필요하지 않습니다.

## 참고 스킬의 적용 위치

아래 자료의 질문·검토 원칙을 선별해 내부 [탐색 정책](assets/discovery-policy.json)에 통합했습니다. 외부 스킬 실행·설치 의존성은 추가하지 않습니다.

| 원본 | 적용 위치 | 채택·조정한 부분 |
|---|---|---|
| Matt [grilling](https://github.com/mattpocock/skills/blob/main/skills/productivity/grilling/SKILL.md) | 초기 명세·기능 변경의 미정 사항 질문 | 결정의 선후관계와 사실 조사 분리. 한 번에 최대 3개, 명시적 선택·직접 답변·보류 지원 |
| Matt [domain-modeling](https://github.com/mattpocock/skills/blob/main/skills/engineering/domain-modeling/SKILL.md) | 질문과 명세 후보 작성 | 용어 경계·예외·결정 근거를 구조화 명세의 기존 소유자에 연결 |
| gstack [office-hours](https://github.com/garrytan/gstack/blob/main/office-hours/SKILL.md.tmpl) | 목적이 불명확한 요청의 조사 | 해결책에 앞서 실제 문제 확인. 이미 제공된 목적은 다시 묻지 않음 |
| gstack [설계 검토](https://github.com/garrytan/gstack/blob/main/plan-eng-review/sections/review-sections.md.tmpl) | 후보 작성 후 사용자 승인 전 | 영향·예외·검증 계획을 변경 규모에 맞게 검토하고 기존 승인 재사용 |

위 원칙은 AI의 판단 기준입니다. Python은 고정된 상태 전이와 질문·승인·파일 버전 조건을 실행합니다. 질문의 충분성, 업무 의미와 영향 범위의 정확성은 AI 판단으로 남습니다.

## 로컬 실행기와 프로젝트 설정

`workflow.py`는 요청과 사용자 결정을 받는 진입점입니다. `workflow_graph.py`의 로컬 실행기가 사전 명세 검토부터 승인·구현·검사·리뷰·완료까지 등록된 노드와 조건부 연결로 진행합니다. 구현 AI는 파일을 직접 쓰지 않고 수정안을 제출하며, Python이 허용된 경로와 원본 버전을 검사해 반영합니다. 필요한 사전 검토나 명세 승인이 없으면 구현 AI를 호출하지 않습니다.

표준 라이브러리만 있는 환경에서는 같은 단계와 승인 검사를 `run.json`에 기록하며 진행합니다. 패키지 없이 실행하려면 모든 워크플로 호출에 `python -S -B`를 사용합니다. 한 요청 동안 실행 환경을 유지하세요. 설치된 실행기 버전과 정책이 달라지면 기존 요청 재개가 차단됩니다.

LangGraph를 사용하면 실행 위치와 사용자 입력 대기는 요청별 `.sdd/runtime/workflows/<id>/graph.sqlite3`에 저장합니다. 승인·검사·완료 근거는 기존 SDD 실행 기록을 그대로 사용합니다. LangGraph의 재개 신호만으로 사용자가 승인했다고 처리하지 않습니다. 검증된 사용자 답변·승인이 기존 API에 반영된 뒤 그래프가 진행합니다.

대기 시 프로세스는 종료할 수 있으며, 다음 호출에서 SQLite 체크포인트로 재개합니다. 이미 저장된 AI 응답은 같은 입력·스키마·원본 버전에서만 재사용하고, 호출 도중 중단되어 완료 여부를 모르면 자동 재호출하지 않습니다. 로컬 서버·상주 감시기 없이 동작하며 LangSmith 추적은 실행 중 비활성화합니다.

LangGraph 체크포인트를 사용하려면 [고정된 실행 의존성](requirements-workflow.txt)이 필요합니다. 전용 가상환경에서 다음과 같이 설치합니다. 추가 설치가 필요하면 대상 환경과 패키지를 제시하고 사용자 확인을 받습니다. 이미 승인된 설치는 재확인하지 않습니다. 설치와 앱별 훅 연결은 서로 다른 작업입니다.

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r "<skill>\requirements-workflow.txt"
.venv\Scripts\python.exe "<skill>\scripts\workflow.py" --root "<project>" start --id "<request-id>" --request-file "<request-file>" --evidence "<user-message-reference>"
```

기존 `sdd.py`, 내용 분류·중복 검사, 리뷰·보정 실행기는 재사용합니다. `Stop`을 기다렸다가 처음 검사하는 방식이 아닙니다. 기존 `Stop` 어댑터는 이미 승인된 구현 묶음을 검사하는 별도 진입 방식으로 유지합니다.

| 고정된 보호 조건 | 프로젝트가 설정할 수 있는 조건 |
|---|---|
| 사전 명세 검토와 실제 참조 확인 | 어떤 조건에 추가 승인·완료 확인이 필요한지 |
| 명세 변경 시 실제 후보에 대한 승인 | 어떤 등록된 검사를 추가 실행할지 |
| 원본 파일·승인·정책 버전 확인 | 조건에 사용할 선언된 파일·문서 범위와 AI 위험 분류 |
| 필수 검사와 별도 리뷰 후 완료 | 계획·보정 한도, 모델·추론 수준, 원문 전달량 |

예를 들어 기존 `.sdd/config.json`에 다음 `workflow` 항목을 추가할 수 있습니다. `unit`, `migration`은 같은 프로젝트에 이미 등록된 검사 이름이어야 합니다.

```json
"workflow": {
  "version": 1,
  "enabled": true,
  "baseline_checks": ["unit"],
  "limits": {"max_repairs": 2},
  "rules": [{
    "id": "storage-change",
    "when": {"fact": "implementation_paths", "matches": ["src/storage/*"]},
    "checks": ["migration"],
    "require": ["approval", "completion_confirmation"]
  }]
}
```

이 설정은 저장소 코드 변경에 이관 검사와 사용자 확인을 추가합니다. 명세 변경 승인이나 리뷰를 해제하는 설정은 제공하지 않습니다. `rules`는 프로젝트의 전체 추가 조건 목록이며, 기본 위험도 조건을 유지하려면 함께 기재합니다. 설정·검사 명령·등록 관계·실행 코드가 진행 중에 바뀌면 기존 요청이 새 정책을 자동 적용하지 않으며, 새 요청에서 적용합니다.

### 특정 핵심 폴더만 지정해 점진 도입하기

저장소 전체를 한 번에 SDD로 묶을 필요는 없습니다. **Git 프로젝트 루트에 `.sdd/config.json` 1개만 두고**, `documents[].code`와 `documents[].tests`에 핵심 비즈니스 로직 폴더 패턴만 지정하면 그 폴더만 SDD 관리 대상이 됩니다. 폴더마다 별도 `.sdd/` 설정을 중첩해 둘 필요는 없습니다.

```json
{
  "version": 1,
  "documents": [
    {
      "id": "billing",
      "path": "specs/billing.json",
      "kind": "behavior",
      "depends_on": [],
      "code": ["src/billing/*"],
      "tests": ["tests/billing/*"],
      "structured": {
        "markdown": "docs/billing.md",
        "cases": "tests/billing/cases.json",
        "adapter": "src/billing/adapter.py"
      }
    }
  ],
  "checks": [
    {
      "name": "billing-unit",
      "argv": ["python", "-B", "-m", "unittest", "discover", "-s", "tests/billing"]
    }
  ]
}
```

- **관리 대상 (`managed_code` 등):** `specs/billing.json`, `docs/billing.md`, `src/billing/*`, `tests/billing/*`(앞으로 새로 추가될 파일 포함)는 직접편집 훅이 차단하고 SDD 승인·검증 파이프라인을 거칩니다.
- **관리 범위 밖 (`unmanaged`):** `src/ui/*`, `scripts/dev/*`, 일반 문서 등 등록하지 않은 폴더는 기존 바이브코딩 방식으로 자유롭게 직접 편집할 수 있습니다.
- 이후 보호가 필요한 도메인이 늘어나면 같은 `.sdd/config.json`의 `documents` 배열에 도메인 문서와 폴더 패턴만 추가해 점진적으로 확장합니다.

### 프로젝트에 SDD 초기 설정하기

지원하는 호스트(`codex`, `antigravity`, `claude`, `gemini`) 어디서나 같은 절차로 프로젝트에 SDD를 연결할 수 있습니다.

1. 대상 프로젝트를 사용 중인 호스트에서 열고 **“이 프로젝트에 SDD를 설정해줘”**라고 요청합니다. 에이전트는 내부적으로 `workflow.py start --setup-host <codex|antigravity|claude|gemini>`를 실행합니다. (`--setup-codex`는 `--setup-host codex`의 하위 호환 별칭입니다.)
2. 등록 미리보기(`awaiting_registration`)에서 관리할 명세·코드·테스트 경로, 실행할 검사 명령, 호스트 훅 설정(`host_hook`), `.gitignore`에 추가될 SDD 로컬 런타임 경로(`.sdd/runtime/`, `.sdd/changes/`)를 확인하고 승인합니다. 같은 디렉터리에 추가될 새 파일도 관리하려면 `src/payments/*`처럼 경로 패턴이 범위에 포함됐는지 확인합니다. Python 검사 명령을 등록할 때는 `verify --run` 중 `.pyc` 생성으로 `files_unchanged_during_checks=false` 오탐이 나지 않도록 `argv`에 `-B` 옵션(예: `["python", "-B", ...]`)을 넣거나 `.gitignore`에 `__pycache__/`를 포함합니다.
3. 승인하면 실행기가 기존 설정을 보존하면서 해당 호스트의 훅 설정 파일(`.codex/hooks.json`, `.agents/hooks.json`, `.claude/settings.json`, `.gemini/settings.json`)과 `.gitignore`의 `.sdd/runtime/`, `.sdd/changes/` 항목을 설치하고 `setup_complete`로 종료합니다. `.prettierignore`나 호스트 훅 경로·`__pycache__`는 자동으로 추가하지 않으므로, 팀 공유 저장소의 절대 경로 분리나 포매터 제외 설정은 [생태계별 설정 안내](references/ecosystem-notes.md)를 참고하세요. 호스트별 별도 신뢰 승인이 필요한 경우(예: Codex의 **Review hooks** / **Settings → Hooks**) 호스트 앱에서 등록된 훅을 활성화합니다. [설정 상세 절차](references/workflow.md#project-setup)

```mermaid
flowchart TD
    A["호스트 AI 작업"] --> B{"파일 편집 도구 호출인가?"}
    B -- "단순 질문·읽기" --> C["평소대로 진행"]
    B -- "편집" --> D["호스트 쓰기 전 훅 → write_guard.py 판별"]
    D -- "관리 범위 밖 (unmanaged)" --> E["직접 편집 진행"]
    D -- "관리 범위 안 · 새 파일 포함" --> F["직접 편집 차단 · SDD 실행 안내"]
    F --> G["SDD가 명세와 수정 범위를 검토"]
    G --> H["필요한 승인 후 Python이 변경 반영"]
    H --> I["등록 검사와 별도 검토를 거쳐 완료"]
```

### 호스트별 직접편집 차단 훅 연결

모든 호스트 어댑터는 단일 경로 분류 엔진인 `scripts/write_guard.py`를 공유하며, 각 호스트의 도구 이름과 입출력 JSON 규격만 얇게 변환합니다. 외부 신뢰 기준선(`--trust-mode`, `--trust-manifest`, `--baselines-dir`, `--project-id`)을 함께 넘기면 기준선 누락·손상 시 fail-closed로 차단합니다.

| 호스트 | 프로젝트 설정 파일 | 이벤트 | 대상 도구 매처 | 어댑터 스크립트 |
|---|---|---|---|---|
| **Codex** | `.codex/hooks.json` | `PreToolUse` | `^apply_patch$` | `scripts/codex_write_hook.py` |
| **Antigravity / IntelliJ Air** | `.agents/hooks.json` | `PreToolUse` | `write_file\|edit_file\|write_to_file\|replace_file_content\|multi_replace_file_content` | `scripts/antigravity_write_hook.py` |
| **Claude Code** | `.claude/settings.json` | `PreToolUse` | `Edit\|Write\|MultiEdit\|NotebookEdit` | `scripts/claude_write_hook.py` |
| **Gemini CLI** | `.gemini/settings.json` | `BeforeTool` | `write_file\|replace` | `scripts/gemini_write_hook.py` |

- **Antigravity / IntelliJ Air (`.agents/hooks.json`):**

```json
{
  "sdd-write-guard": {
    "PreToolUse": [
      {
        "matcher": "write_file|edit_file|write_to_file|replace_file_content|multi_replace_file_content",
        "hooks": [
          {
            "type": "command",
            "command": "python -B \"<skill>/scripts/antigravity_write_hook.py\" --root \"<project>\""
          }
        ]
      }
    ]
  }
}
```

- **Claude Code (`.claude/settings.json`):**

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Edit|Write|MultiEdit|NotebookEdit",
        "hooks": [
          {
            "type": "command",
            "command": "python -B \"<skill>/scripts/claude_write_hook.py\" --root \"<project>\""
          }
        ]
      }
    ]
  }
}
```

- **Gemini CLI (`.gemini/settings.json`):**

```json
{
  "hooks": {
    "BeforeTool": [
      {
        "matcher": "write_file|replace",
        "hooks": [
          {
            "type": "command",
            "command": "python -B \"<skill>/scripts/gemini_write_hook.py\" --root \"<project>\""
          }
        ]
      }
    ]
  }
}
```

훅은 `.sdd/config.json`의 관리 경로와 파일 편집 도구의 대상 경로를 비교합니다. 이후 생성되는 파일도 승인된 경로 패턴에 해당하면 첫 직접 편집부터 차단합니다. 적용 범위는 각 호스트의 AI 파일 편집 도구 호출이며, AI 셸 도구를 통한 파일 덮어쓰기나 외부 편집기 수동 수정에는 별도의 셸 승인 정책이나 CI 게이트가 필요합니다.

### 호스트 이벤트 연결

호스트가 개발 요청을 `development-request` 이벤트로 전달하거나 명시적 시작 명령을 호출해야 합니다. 일반 `request`, `before-code`, `Stop` 이벤트를 자동으로 개발 요청으로 해석하지 않습니다. 앱별 훅을 전역 설치하거나 상주 감시 프로세스를 만들지 않습니다. 요청 대기 중에는 별도 프로세스가 계속 실행되지 않습니다.

[전체 실행기 사용법·설정·호스트 이벤트](references/workflow.md)를 확인합니다. 같은 요청의 중복 실행만 잠그며, 다른 요청의 파일 변경은 버전 검사로 감지합니다. 외부 편집기 전체를 잠그거나 여러 파일을 하나의 원자적 트랜잭션으로 바꾸는 기능은 아닙니다.

실행기가 `awaiting_agent`를 반환하면 현재 채팅의 AI가 작업 파일과 응답 스키마를 읽습니다. 계획·답변 판단·구현안·보정안은 주 에이전트가 작성하고, 명세 후보와 구현 결과는 별도 에이전트가 검토합니다. Codex·Claude·Gemini의 호스트는 같은 응답 형식을 사용합니다. Python은 결과와 입력 버전을 검사한 뒤 진행하며, 사용자의 승인도 별도로 확인합니다. 이 흐름에서 Python이 별도 모델 CLI를 띄우지 않습니다.

## 결정론적 검사와 AI 판단의 경계

**스크립트는 정해진 비교를 반복해서 수행하고, AI는 요청의 업무 의미와 필요한 검증을 판단합니다.** JSON으로 바꿨다고 사용자의 의도가 자동으로 정확히 기록되는 것은 아닙니다.

```mermaid
flowchart TD
    R[사용자의 개발 요청] --> A[AI 판단: 기존 정책·업무 의미·영향 조사]
    A --> B[AI 판단: 변경 후보와 검증 기준 작성]
    B --> D[스크립트: 이전 JSON과 후보의 정확한 차이 계산]
    D --> E[사람: 미리보기·삭제·변경·영향 확인 후 승인]
    E --> F[에이전트: 승인 범위의 변경 ID와 근거 기록]
    F --> G{스크립트: 모든 변경 ID가 명시됐는가?}
    G -->|누락·오래된 ID| B
    G -->|일치| H[스크립트: 원본 해시 확인·JSON 및 생성 결과 반영]
    H --> I[AI 판단: 승인 기준에 따라 서비스 연결 코드 구현]
    I --> J[스크립트: 현재 승인·생성 파일·고정 사례·실제 결과 검사]
    J -->|실패| K[AI 판단: 원인 분석·허용 범위 보정]
    K --> I
    J -->|통과| L[별도 검토 AI: 업무 의미·기존 계약·검증 누락 검토]
    L -->|새 정책 결정 필요| B
    L -->|구현 보정 필요| K
    L -->|통과| M[스크립트: 검사·검토 버전 확인 후 완료 기록]
    M --> N[사용자에게 구현 결과·검증 범위 전달]
```

| 구간 | 결정론적으로 확인하는 내용 | AI·사람이 판단하는 내용 |
|---|---|---|
| 명세 작성 | 필수 키·타입·단위·명시적 참조의 유효성 | 사용자 의도가 빠짐없이 표현됐는가 |
| 변경 승인 | 이전/새 JSON의 정확한 차이, 변경 ID·근거 기재 여부, 버전 일치 | 변경이 필요한가, 삭제·완화의 영향은 무엇인가, 실제로 승인했는가 |
| 명세 확정 | 원본 해시, 승인 후보·생성 결과의 일치 | 업무적으로 올바른 규칙인가 |
| 구현 검사 | 실행 결과와 기대값 비교, 고정 사례 통과, 변경 중 파일 일치 | 기대값·테스트·관측 어댑터가 충분하고 타당한가 |
| 최종 검토 | 검토 요청·결과·검사 버전의 연결 | 코드·업무 의미·남은 예외가 서로 맞는가 |

테스트 실행은 같은 환경·입력·상태를 전제로 정해진 결과를 비교합니다. **테스트를 만들 때 빠뜨린 요구까지 찾아준다는 뜻은 아닙니다.** AI가 작성한 테스트도 실행 결과는 기계로 검사할 수 있지만, 테스트의 적절성은 별도 검토가 필요합니다. 변경 ID에 승인 범위를 기록했는지도 기계로 확인하며, 그 기록이 진짜 사용자 승인인지는 인증하지 않습니다.

## 명세 내용 분류와 중복 정의 검사

에이전트는 규칙을 추가하기 전에 기존 정의와 관리 위치를 찾습니다. 서비스 동작을 정하는 규칙과 AI의 승인·수정·재시도 절차는 별도로 관리합니다. 같은 규칙은 한 곳에서 정의하고, 소비하는 명세에서는 규칙 ID나 명시적 참조를 사용합니다.

```mermaid
flowchart TD
    A[명세 변경 요청] --> B[AI: 내용 분류·기존 정의·적용 범위 비교]
    B --> C[새 정의 또는 기존 정의를 참조하는 수정안]
    C --> D[스크립트: 중복 정의·범주·참조·의존관계 검사]
    D -->|오류| C
    D -->|구조 검사 통과| E[AI·사람: 의미 중복·예외·관리 위치 검토]
    E -->|정리 필요| C
    E -->|확정| F[사람 승인·버전 연결 후 구현]
    F --> G[별도 리뷰: 남은 규칙과 참조까지 재확인]
```

| 검사 | 처리 |
|---|---|
| 같은 범위에 완전히 같은 정의가 반복됨 | 스크립트가 승인 전에 차단 |
| 참조 대상 누락·순환·의존관계 누락 | 스크립트가 승인 전에 차단 |
| 서비스 명세에 작업 절차 범주라고 명시한 항목이 들어감 | 스크립트가 범주 불일치로 차단 |
| 다른 범위에 같은 문구가 있음 | 검토 후보로 제시하고 AI가 공통 규칙인지 판단 |
| 표현은 다르지만 같은 의미이거나, 범주를 표시하지 않은 작업 절차임 | 제안·리뷰 AI가 실제 내용을 판단 |

기계 검사를 통과해도 의미 분류가 끝난 것은 아닙니다. 스크립트는 규칙을 자동 삭제하거나 합치지 않습니다. 기존 정의를 합칠 때는 의미·예외·결정 이유를 보존하고 참조하는 곳까지 갱신한 수정안을 승인받습니다. [범주와 관리 기준](assets/content-policy.json), [검사 명령·공통 참조 방법](references/content-audit.md)을 따릅니다.

## 기존 스펙의 누락을 막는 방법

`prepare`는 수정 전 JSON을 비교 기준으로 보존합니다. 규칙·입력 제한뿐 아니라 업무 의미, 결정 이유, 근거와 관계의 추가·수정·삭제도 변경 목록으로 보여줍니다. 에이전트는 의도하지 않은 삭제를 복구하고, 의도한 변경은 사람에게 확인받은 뒤 해당 변경 ID와 이유를 계획에 기록합니다. 기록이 빠지면 `record-approval`이 JSON·Markdown 반영 전에 중단합니다.

예를 들어 최소 요청 인원 조건을 삭제했다면, 기존 정상 예약 테스트가 모두 통과해도 그 삭제가 승인 범위에 없으면 진행하지 못합니다. 재승인할 때도 최초 비교 기준을 유지합니다. 이미 채택한 지식을 보존하는 기능이며, 처음부터 기록되지 않은 지식은 AI와 사람이 확인해야 합니다. 프로젝트에 필요한 정보 범위는 먼저 합의하고 필요한 소유 파일만 만듭니다.

## 정보별 기준 원본

| 정보 | 관리 위치 | AI의 사용 |
|---|---|---|
| 현재 서비스 동작 | 중간 명세의 실행 규칙 | 구현·검증의 기준 |
| 업무 개념·값·관계의 의미 | `knowledge.concepts` | 현재 입력·상태가 무엇을 뜻하는지 확인 |
| 결정 내용·이유·적용 범위 | `knowledge.decisions` | 해당 대상에만 이유를 연결 |
| 요구·승인·관측·참고 출처 | `knowledge.sources` | 근거 종류와 파일 최신성을 구분 |
| 미정 사항과 영향·선택지 | `knowledge.open_questions` | 영향을 받는 규칙의 구현을 보류 |
| 실제 구현 상태와 검사 결과 | 소스·검사·변경 기록 | 승인된 의도와 구분해 대조 |
| 사람이 읽는 서비스 명세서 | 중간 명세에서 생성한 Markdown | 구현·검증 에이전트의 규칙 입력에서 제외 |
| 에이전트의 공통 운영 규칙 | `assets/operating-policy.json` 등 | 현재 단계의 실행 지침 |

결정의 상태는 `accepted`, `proposed`, `superseded`로 구분합니다. 이유가 빠졌으면 `unrecorded`, 출처를 참조로만 기록했으면 `declared`로 반환합니다. 로컬 출처 파일을 연결하면 내용 해시와 선택적 인용문을 검사합니다. 해시는 내용의 일치 여부를 확인하며 사람의 승인이나 주장 자체의 진실성을 인증하지는 않습니다.

## 규칙과 이유를 찾는 방법

에이전트는 내부 도구를 호출해 필요한 맥락을 받습니다. 사용자가 명령을 매번 입력할 필요는 없습니다.

```text
python <scripts>/spec_tool.py --root <project> context --spec specs/booking.json --target rule:capacity
python <scripts>/spec_tool.py --root <project> impact --spec specs/booking.json --target concept:available-capacity
```

`context`는 대상 규칙, 의존 규칙, 연결된 업무 의미, 상태별 결정, 출처, 미확인 내용과 JSON 포인터를 반환합니다. 다른 규칙의 이유를 현재 질문의 이유로 확대하지 않도록 적용 대상도 함께 제공합니다. `impact`는 선언된 관계와 표현식의 입력 참조에서 역방향 소비자를 찾습니다. 빠진 관계까지 자동으로 알아내지는 못합니다.

답변에 인용할 수 있는 규칙·결정·출처는 조회 결과의 `answer_contract.allowed_references`에 정의합니다. 같은 목록으로 모델의 JSON 출력 스키마와 Python 답변 검사 조건을 만듭니다. 영향 목록인 `affected_rules`는 관련 규칙을 찾는 용도입니다. 원문이 조회되지 않은 규칙은 인용 목록에 넣지 않습니다.

```mermaid
flowchart TD
    A[현재 명세에서 질문에 필요한 원문 조회] --> B[공통 인용 범위와 답변 스키마 생성]
    B --> C[AI가 해당 스키마로 답변 작성]
    B --> D[Python이 같은 인용 범위로 검사]
    C --> D
    D -->|통과| E[검증한 답변 전달]
    D -->|첫 검사 오류| F[실제 오류와 첫 답변을 AI에게 반환]
    F --> G[파일 수정 없이 한 번 답변 보정]
    G --> D
    D -->|보정 후 검사 오류| H[실패 기록 보존·답변 중단]
```

답변 도중 명세나 출처가 바뀌면 현재 자료를 다시 조회합니다. 검증 오류를 해결하려고 검사 기준을 넓히거나 인용 근거를 임의로 교체하지 않습니다. 이 절차는 답변의 근거와 버전을 검사하며, 설명의 업무상 의미는 별도 검토합니다.

예를 들어 코드가 특정 값을 조회에서 제외한다고 해도, 그것은 현재 동작의 증거입니다. 업무적으로 제외하기로 결정했다는 근거와 같지 않습니다. 답변에는 현재 규칙, 관측한 동작, 결정 근거 또는 그 근거가 없다는 사실을 나누어 표시합니다.

## 실행 가능한 규칙

정본 JSON의 `version`이 실행 문법을 결정합니다. `sdd-ir/1`과 `sdd-ir/2`는 다음 규칙을 지원합니다.

| 종류 | 내용 |
|---|---|
| 공통 데이터 | 정수·불리언·문자열, 범위·허용값·단위 |
| 버전 2 데이터 | 명시적 `nullable`, 고정소수점 `decimal`, 달력 날짜 `date`, 최대 1,000개의 스칼라를 담는 `array` |
| 버전 2 연산 | null 검사·기본값, 소수 반올림, 날짜 차이·이동, 배열 길이·포함 여부·합계·최솟값·최댓값 |
| 제약 조건 | 불리언 조건의 성립 여부 |
| 업무 결정 | 조건별 결과, 기본값, 유일 일치 또는 첫 일치 |
| 상태 전이 | 현재 상태·이벤트·조건·다음 상태, 미일치 처리 |
| 별도 검토 | 기계로 검사하지 못하는 요구를 명시하고 자동 완료에서 제외 |

`version: 1`에서는 버전 2 전용 문법과 JSON `null`을 거부합니다. `version: 2`에서도 입력 필드는 모두 필요합니다. 값이 없을 수 있는 필드에만 `"nullable": true`를 선언하고 계산 전에 `coalesce`로 기본값을 지정하세요. 소수는 JSON 문자열로 주고받으며 결과는 선언한 소수 자릿수를 유지합니다. [문법과 집계 예시](references/executable-specifications.md#sdd-ir2)를 참고하세요.

SDD는 정본 JSON에서 사람이 읽는 Markdown만 생성합니다. 애플리케이션은 선택한 언어로 업무 규칙과 DB·외부 API·화면 연결을 구현합니다. 관측 어댑터는 실제 서비스의 반환값과 처리 후 상태를 읽어 명세의 결과와 대조해야 합니다. 기대 결과를 그대로 반환하는 어댑터는 서비스 검증의 근거가 되지 않습니다.

## 언어별 구현의 공통 검증 절차

`structured.markdown`은 필수입니다. `cases`를 등록하면 독립 기대값과 명세를 대조합니다. 실제 구현도 검증할 때는 `adapter`에 보호할 소스 경로를 넣고, 실행 방법이 다르면 `adapter_argv`에 예를 들어 `["node", "src/adapter.ts"]` 또는 `["./build/adapter"]`를 지정합니다. 명령만 등록하면 해당 소스가 자동으로 A3 보호 대상에 들어가지는 않습니다.

1. `spec_tdd.py derive --cases ...`로 누락된 경계·분기·전이를 찾습니다. 업무 기대값은 승인된 요구에서 독립적으로 확정하고, 미리보기는 참고만 합니다.
2. 구현 전에 `spec_tdd.py check-red`로 새 테스트가 의도한 이유로 실패하는지 확인합니다. 이미 정상인 예제에서는 Red 확인이 실패하는 것이 정상입니다.
3. 구현 후 고정 사례와 `spec_tdd.py diff-test`로 결과를 대조합니다. 동시성·재시도·롤백 등은 각 언어의 통합 테스트로 검증합니다. [CLI 사용법](references/executable-specifications.md#language-independent-tdd)을 참고하세요.

### 로컬 SDD 검증 설정 (전부 선택적 opt-in)

데이터 주도 테스트(DDT)는 `sdd-ir/1·2` 정본에서 경계·분기·전이와 잘못된 입력을 도출합니다. 파생 파일은 사람이 읽는 Markdown뿐이며, 서비스 코드와 테스트 코드는 각 앱의 언어와 프레임워크로 작성합니다. 아래 고급 검증·보호 기능은 **전부 기본 비활성(opt-in)**이며, 프로젝트 `.sdd/config.json`에 등록하지 않으면 실행되지 않습니다.

| 기능 | `.sdd/config.json` 활성화 위치 | 기본값 (미설정 시) |
|---|---|---|
| B-Lite Red → Green 게이트 | `workflow.tdd_mode: "red_green"` | `"off"` |
| 앱 환경 체크리스트 | `workflow.app_environments: [...]` | `[]` |
| 자동 차동 검증 | `workflow.diff_test.enabled: true` | `false` |
| 다단계 시나리오 (KDT) | `checks[]` 명령에 `spec_kdt.py run` 연결 | 미실행 |
| 화면 회귀 보호 (Visual Regression) | `checks[].evidence_files`에 `.png` 등록 | 미보호 |
| 비구조화 문서 지식 연결 | `documents[].knowledge_file` 지정 | 미사용 |
| 문서 간 역방향 영향 추적 | `documents[].depends_on` / `shared_dependencies` 선언 | 단일 문서만 조회 |

필요한 항목만 골라 `.sdd/config.json`에 추가합니다.

```json
{
  "workflow": {
    "tdd_mode": "red_green",
    "app_environments": ["http-api", "sql-db", "external-api", "ui"],
    "diff_test": {"enabled": true, "count": 100, "seed": 42, "include_invalid": false}
  },
  "documents": [
    {
      "id": "api-contract",
      "path": "specs/openapi.json",
      "knowledge_file": "specs/api.notes.json",
      "depends_on": ["specs/booking.json"]
    }
  ],
  "checks": [
    {
      "id": "visual-regression",
      "command": ["npx", "playwright", "test", "tests/visual.spec.ts"],
      "evidence_files": ["tests/snapshots/home.png"]
    }
  ]
}
```

- **B-Lite Red → Green**의 기본값은 `off`입니다. `red_green`에서 승인된 경로에 테스트와 일반 코드가 모두 있으면 먼저 테스트 파일만 작성합니다. 선택된 명령 또는 사례와 어댑터에서 Red가 확인돼야 구현으로 넘어갑니다. 이미 통과하거나 명령을 찾지 못하거나 구문 오류가 나면 중단합니다. 실패가 의도한 동작과 관련되는지는 진단 출력을 검토하세요. 확인한 테스트의 SHA-256을 고정하고 구현과 수리에서 제외합니다.
- **환경 체크리스트**의 기본값은 빈 배열입니다. `derive`에 `--env`를 반복하면 HTTP 상태 코드와 멱등성, DB 롤백·마이그레이션·동시 쓰기, 외부 API 시간 초과·재시도·보상, 화면과 접근성 검사를 얻습니다. 워크플로 설정은 계획과 구현 입력에도 전달됩니다.
- **차동 검증**은 기본적으로 꺼져 있습니다. 켜면 등록 검사를 통과한 뒤 어댑터가 있는 모든 구조화 문서에서 고정 경계 입력과 시드 기반 임의 입력을 대조합니다. `count`는 임의 입력 수이고 `include_invalid`는 잘못된 입력 포함 여부입니다. 불일치가 있으면 설정된 수리 한도 안에서 재검증하거나 중단합니다.

아래 PowerShell 예제에서 `$scripts`는 스킬의 scripts 절대 경로이고 `$project`는 대상 Git 루트입니다. 파일 경로는 프로젝트 기준입니다.

```powershell
python -B "$scripts/spec_tdd.py" --root $project derive --spec specs/booking.json --cases tests/cases.json --env http-api --env sql-db
python -B "$scripts/spec_tool.py" --root $project impact --spec specs/booking.json --target rule:capacity --cross-doc
python -B "$scripts/spec_kdt.py" --root $project validate --scenario tests/checkout.json
python -B "$scripts/spec_kdt.py" --root $project run --scenario tests/checkout.json --runner-cmd '["node","tests/runner.ts"]' --timeout 30
python -B "$scripts/sdd_ci.py" --root $project check --change checkout --base-ref origin/main --trust-mode external-manifest --trust-manifest $manifest --project-id checkout
```

### 다단계 시나리오와 화면 회귀 검사

키워드 주도 테스트(KDT)는 시나리오마다 실행기 프로세스를 한 번 호출하므로 여러 단계가 상태를 공유할 수 있습니다. 예를 들어 `tests/checkout.json`에 다음과 같이 작성합니다.

```json
{"version":1,"id":"checkout","scenarios":[{"name":"rollback","steps":[
  {"keyword":"reserve","args":{"qty":2},"expect":{"ok":true}},
  {"keyword":"charge","args":{"fail":true},"expect_error":"declined"},
  {"keyword":"stock","args":{},"expect":{"available":10}}
]}]}
```

실행기는 표준 입력에서 `scenario`와 각 단계의 `keyword`, `args`만 받습니다. 표준 출력의 `results` 배열에는 순서대로 `{"ok":true,"value":...}` 또는 `{"ok":false,"error":"declined"}`를 반환합니다. 결과 개수와 중첩 값까지 일치해야 하며 `true`와 `1`은 다릅니다. 앱의 테스트 명령에서 실행하거나 등록 검사로 연결하세요.

Visual Regression은 앱의 화면 비교 명령에 `"evidence_files":["tests/snapshots/home.png"]`를 등록합니다. Golden Snapshot은 A3의 `verification_protected`로 분류되어 직접 편집이 차단됩니다. 리뷰에는 SHA-256과 바이너리 표시가 전달됩니다. 픽셀 비교는 앱 검사에서 수행하고 보호 입력 변경에는 사유·독립 검토·명시적 승인이 필요합니다. PNG 교체 후보의 `content`는 `data:image/png;base64,...` 형식입니다. 디코딩한 바이트의 해시를 승인에 연결하고 해당 변경 ID로 승인한 뒤에만 교체합니다. PNG 서명 확인과 실제 화면 비교는 별개입니다.

### 정본 변경 요약과 팀 CI

`spec_adapters.py`는 OpenAPI JSON의 메서드·경로와 스키마, SQL의 테이블·인덱스 선언, Protobuf의 메시지·서비스·RPC·열거형 변경을 `approval-summary.md` 원문 차이 위에 표시합니다. 요약은 검토 보조용이며 호환성 판정은 등록 검사에서 수행합니다. 비구조화 문서에 `"knowledge_file":"specs/api.notes.json"`을 추가하면 `{"sources":[],"decisions":[],"open_questions":[]}` 형식의 지식 파일도 정본으로 보호하고 승인과 리뷰에 포함합니다. 각 배열에는 비어 있지 않은 문자열이나 객체를 넣습니다.

`impact --cross-doc`은 `.sdd/config.json`을 읽습니다. 다른 등록 파일은 `--config`로 지정합니다. `cross_document_impact`에는 의존 순서의 하위 문서, 코드·테스트 경로와 관련 공용 파일별 소비자 목록이 들어갑니다.

`sdd_ci.py check`는 설정, 정본과 내용 감사, Markdown 동기화, 신뢰 기준선을 검사합니다. 신뢰 기준선을 강제하려면 CI에서 모드와 저장소 외부 경로를 지정하세요. 사용자 기준선은 `--trust-mode user-baseline --baselines-dir <dir>`로 선택합니다. 필수 매니페스트가 없거나 손상되거나 프로젝트·해시가 다르면 실패합니다. `--change`는 해당 완료 기록이 현재 상태와 일치해야 하므로 CI에 신뢰할 수 있는 완료 기록을 공급해야 합니다. `--base-ref`는 병합 기준점부터 HEAD까지 관리 파일이 바뀌면 변경 경로를 승인 범위에 포함한 현재 완료 기록과 깨끗한 추적 파일 상태를 요구합니다. 결과 JSON의 `passed`, `checks`, `violations`를 확인하세요. 성공은 종료 코드 0, 검증 실패는 1입니다.

## 대형 저장소에서 구현하고 검토하기

기존 파일의 일부만 바꿀 때는 `edits[].hunks`에 치환할 구간을 순서대로 넣습니다. 아래 예시의 `before_sha256`은 작업 요청에 담긴 실제 해시로 바꿉니다.

```json
{"path":"src/app.py","before_sha256":"<SHA-256>","hunks":[{"old_text":"limit = 6","new_text":"limit = 7"}]}
```

각 `old_text`는 앞선 치환을 적용한 본문에서 정확히 한 번 일치해야 합니다. 줄바꿈은 비교할 때 통일하고 저장할 때 기존 파일의 주된 LF 또는 CRLF를 유지합니다. 전체 교체와 새 파일에는 `content`를 사용합니다. 두 형식을 한 파일에 함께 지정할 수 없습니다.

Diff-First 리뷰는 이전 원문이 있는 20,000자 초과 파일을 변경 구간과 앞뒤 20줄로 전달합니다. 변경이 없으면 기준본을 참조합니다. JSON과 이전 원문이 없는 파일은 전체 본문을 사용합니다.

Windows에서는 검사 명령을 `["pnpm", "test"]`처럼 인자 배열로 등록하면 실행 환경의 `PATH`에서 실행 파일을 찾습니다. 자동 탐색한 배치 파일에는 명령 해석에 쓰이는 특수 문자를 인자로 전달할 수 없습니다.

## 예약 예제로 실행하기

저장소 루트의 PowerShell에서 실행합니다. Python 3.10 이상과 표준 라이브러리를 사용합니다.

```powershell
$specExample = (Resolve-Path 'skills/spec-guided-development/examples/executable-booking').Path
$specTool = (Resolve-Path 'skills/spec-guided-development/scripts/spec_tool.py').Path
python $specTool --root $specExample validate --spec specs/booking.json
python $specTool --root $specExample context --spec specs/booking.json --target rule:capacity
python $specTool --root $specExample generate --spec specs/booking.json --markdown docs/booking.md
python $specTool --root $specExample check --spec specs/booking.json --markdown docs/booking.md
python $specTool --root $specExample cases --spec specs/booking.json --cases tests/cases.json --adapter src/adapter.py
$tdd = (Resolve-Path 'skills/spec-guided-development/scripts/spec_tdd.py').Path
python -B $tdd --root $specExample derive --spec specs/booking.json --cases tests/cases.json
python -B $tdd --root $specExample diff-test --spec specs/booking.json --adapter src/adapter.py --count 100 --seed 42
```

예제는 요구·이유를 담은 명시적인 예제 자료와 연결됩니다. 정상 예약·잔여 인원 경계·인원 부족·대기·재확인·잘못된 타입과 인원 0·음수·알 수 없는 상태를 독립 기대값으로 검사합니다. 이 예제 정책은 실제 프로젝트에 승인된 정책이 아닙니다.

## 승인과 단계별 책임

단계별 입력·수정 권한은 [단계 계약](assets/phase-contracts.json), 검토 기준은 [검토 정책](assets/review-policy.json), 공통 통제는 [운영 정책](assets/operating-policy.json)에 정의합니다.

| 단계 | 주요 책임 |
|---|---|
| 제안 | 현재 맥락을 조사하고 후보 명세·질문·검증 기준 작성 |
| 승인·기준 확정 | 정확한 미리보기와 승인을 연결하고 JSON·생성 결과를 구현 전에 반영 |
| 구현 | 승인된 명세에 맞춰 주변 코드·테스트 수정 |
| 검토 | 원본·이전 테스트·최종 검사·결정 근거를 읽고 판정 |
| 보정 | 허용된 소스·테스트만 수정하고 새 정책은 제안 단계로 반환 |
| 완료 | 현재 승인·검사·검토가 일치할 때 결과 기록 |

코디네이터가 파일을 씁니다. 생성 파일·기준 명세·고정 기대값은 구현/보정 에이전트의 수정 대상이 아닙니다. 다른 채팅이 대상 파일을 바꾸면 원본 해시 대조로 중단합니다. 여러 파일 전체를 잠그는 트랜잭션은 아니므로 중첩 작업은 조정해야 합니다.

## 다중 채팅과 도구 연결

상주 감시 프로그램 대신 요청·재개·코드 수정 전·완료 시점에 파일을 스캔하고 대표 해시를 확인합니다. 다른 채팅의 변경을 확인하면 현재 JSON과 맥락을 다시 읽습니다. 읽음 기록과 승인 기록은 별개입니다.

검증 AI는 파일 저장마다 호출하지 않습니다. 관련 구현을 마친 시점의 `implementation-ready` 이벤트로 검사와 별도 검토를 실행합니다. 네이티브 훅의 설치·신뢰·결과 전달은 호스트 연결과 실제 확인이 필요합니다. 스킬 파일이 있다는 이유만으로 자동 실행을 주장하지 않습니다.

## 상세 사용 안내

- [명세 문법·생성·관측 계약](references/executable-specifications.md)
- [프로젝트 등록·승인·검증 명령](references/tooling.md)
- [대표 해시와 세션별 최신성](references/freshness.md)
- [호스트 이벤트 연결](references/hooks.md)
- [검토·보정 실행기](references/pipeline.md)
- [생태계별 설정·포매터·훅 공유 안내](references/ecosystem-notes.md)

기계 검사는 선언된 규칙과 실행한 사례를 대상으로 합니다. 사용자 의도가 모두 기록됐는지, 어댑터가 실제 상태를 관측하는지, 모든 분기·관계를 포함했는지는 별도 검토 대상입니다. 다음 AI에게는 확인된 근거와 이 불확실성을 함께 전달합니다.
