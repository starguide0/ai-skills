# Queen Orchestrator

**어떤 AI 코딩 에이전트(Gemini/Antigravity, OpenCode, Claude Code, Cursor, Codex)에서도 동작하는 호스트 비종속 Queen(뇌)–Worker(손발) 오케스트레이션 스킬**입니다.

현재 사용 중인 메인 AI는 **Queen(사람 인터페이스·대화·그림/시각화·의도 및 방향 설정·오케스트레이션·업무 정확도 검수)** 역할만 맡고, 토큰 소모가 없는 결정적 CLI/툴 조작(`rg`, `git`, 단순 테스트·컨테이너 실행)은 툴로 직접 호출합니다. 그 외 모든 AI 기반 분석·코드 수정·리뷰·AI 디버깅/테스트 작성은 통합 디스패처(`scripts/run_worker.py`)를 통해 설정된 **Worker 백엔드(Codex CLI, OpenCode CLI, 로컬 Ollama/LM Studio, OpenRouter 등)**에 0-파일 정형 JSON으로 위임하며, 외부 백엔드 불가 시 **호스트 내장 경량 서브에이전트**로 자동 폴백합니다.

---

## 1. 핵심 컨셉과 전체 아키텍처

```mermaid
flowchart TD
    U["User Request"] --> Q["Queen Agent (뇌 & 사람 인터페이스: 대화 / 도식 / 의도·지시 / 검수)"]
    Q -->|"0-Token 결정적 CLI (조회, git diff, 단순 테스트·가상화 명령)"| L["Deterministic Tools / CLI (rg, git, test/docker CLI)"]
    Q -->|"direct-edit 또는 read-only-json (TaskSpec / --prompt-file + --output-schema)"| D["Unified Dispatcher (scripts/run_worker.py)"]

    D --> R{"Tier-Aware Routing & Guard"}
    R -->|"direct-edit / analyst / reviewer (+ --allow-host-env)"| W1["Agentic CLI (Codex CLI / OpenCode CLI* / Codex OSS)"]
    R -->|"analyst / reviewer / read-only-json"| CP["0-Token Context Packer (Data Boundary + Budget Check)"]
    CP -->|"안전·예산 통과"| W2["Stateless HTTP (Ollama / LM Studio / OpenRouter)"]
    CP -->|"민감파일 차단 / 예산 초과"| NEXT["Next Provider in Route"]
    R -->|"모두 불가 / 제외 / 쿼터 소진"| W3["Fallback: Host Native Subagent (custom schema 시 exit 3)"]

    W1 -->|"Strict JSON (stdout)"| Q
    W2 -->|"Strict JSON (stdout)"| Q
    W3 -->|"FALLBACK_HOST_SUBAGENT / exit 3"| Q

    Q -->|"업무 정확도 검수 + 사람 친화적 설명·그림/도식 + 1줄 Worker 표기"| OUT["Final User Response"]
```

*\* `opencode-cli`는 `supports_read_only: true`가 설정되지 않은 한 `read-only` 샌드박스에서 자동 건너뜁니다.*

### 왜 이 구조를 쓰는가?

| 문제 | `queen-orchestrator`의 해결 방식 |
|---|---|
| **메인 AI 토큰 과소비** | 긴 파일 읽기·다중 파일 구현·대량 로그 분석을 비용 사다리(0-토큰 CLI → 로컬 LLM → Agentic CLI)에 맞게 위임하고, Queen은 압축 JSON만 수신 |
| **워커의 "착각했습니다" 루프** | 매 호출을 무상태(`--ephemeral`)로 실행하고, 전제가 불확실하거나 flawed premise 발견 시 수정 중단 + `NEED_INFO` 반환 |
| **사무적 문체·글 많은 다이어그램** | 워커는 산문·사과·다이어그램을 쓰지 못하도록 `--output-schema`로 차단하고, Queen이 정형 데이터를 받아 재구성 |
| **임시·상태 파일 방치** | `task_spec.yaml`·`handoff-state.json`을 디스크에 남기지 않는 **0-파일 직접 통신**(`--task-spec-b64`, 인라인 `state_summary`) |
| **외부 워크플로우·거버넌스 충돌** | 프로젝트 자체 워크플로우·거버넌스(예: SDD)가 대화·승인·파일 쓰기 소유권을 유지한 채 AI 생성 단계만 `--mode read-only-json --output-schema`로 안전하게 위임 |
| **HTTP 백엔드 컨텍스트·보안 사고** | 0-토큰 Context Packer가 `.env*`·키·DB를 차단(Data Boundary)하고, `max_context_chars` 초과 시 임의 절삭 없이 다음 백엔드로 폴백 |

---

## 2. AI 간 0-파일 통신 및 `read-only-json` 검수 흐름

```mermaid
sequenceDiagram
    participant User
    participant Queen as Queen (Active Host AI / Workflow)
    participant Disp as run_worker.py
    participant Worker as Worker Backend (CLI / HTTP)

    User->>Queen: 자연어 작업 요청
    Queen->>Disp: --mode direct-edit|read-only-json + --task-spec-b64 (또는 --prompt-file) + --output-schema
    Disp->>Disp: 0-토큰 모델 동기화 체크 + HTTP 시 Context Packer (Data Boundary / Budget)
    Disp->>Worker: UTF-8 stdin + 스키마 강제 (read-only-json은 read-only & hooks 비활성화)
    alt 모든 외부 프로바이더 실패
        Disp-->>Queen: 기본 스키마: FALLBACK_HOST_SUBAGENT JSON / 커스텀 스키마: stderr dispatch + exit 3 (stdout 공백)
    else 작업 완료
        Worker-->>Disp: 스키마 검증 통과 JSON
        Disp-->>Queen: stdout 순수 JSON (+ 커스텀 스키마 시 stderr dispatch JSON)
    end
    Queen->>Queen: 업무 정확도 검수 (git diff --stat, 요구사항 대조)
    Queen->>User: 자연스러운 설명 + 도식 + 1줄 Worker 출처 표기
```

---

## 3. 티어별 라우팅과 자동 폴백

```mermaid
flowchart LR
    REQ["Task (Mode + Role + Tier)"] --> EXC{"--exclude-provider / Enabled?"}
    EXC -->|"Excluded / Disabled"| NEXT["Next Provider in Route"]
    EXC -->|"Active"| CAP{"Role or read-only-json Capable?"}
    CAP -->|"No"| NEXT
    CAP -->|"Yes"| GRD{"Read-Only Guard / Binary / Key / Context Packer OK?"}
    GRD -->|"Blocked / Exceeded / Offline"| NEXT
    GRD -->|"Ready"| RUN["Execute Worker"]
    RUN -->|"Valid Schema JSON"| DONE["Return stdout JSON (+ stderr dispatch)"]
    RUN -->|"Error / Invalid JSON"| NEXT
    NEXT -->|"Route Exhausted"| FB["Host Subagent Fallback (or exit 3 if custom schema)"]
```

- **Agentic 백엔드 (`analyst`, `implementer`, `reviewer`)**: 파일 수정과 테스트 실행이 가능한 `openai-codex`, `opencode-cli` (`read-only` 시 `supports_read_only=true` 필요), `codex-oss-ollama`, `host-subagent`.
- **Stateless HTTP 백엔드 (`analyst`, `reviewer`, `read-only-json`)**: 텍스트·로그·diff·구조화 추출에 특화된 `local-ollama`, `local-lmstudio`, `openrouter-free` 등 OpenAI 호환 API. (`implementer` 요청 시 자동 스킵.)
- **티어·모드 라우팅 키**: `providers.json`의 `routing`에 `<role>:<tier>`, `read-only-json[:<tier>]`를 지정해 작업 난이도·모드별로 다른 우선순위를 둘 수 있으며, `--exclude-provider`로 구현 모델과 다른 백엔드에 교차 리뷰를 맡길 수 있습니다.

---

## 4. 설치 방법 (멀티 플랫폼)

`queen-orchestrator`는 **순수 Python 3 표준 라이브러리**만 사용하므로 `pip install` 없이 Windows·macOS·Linux에서 바로 동작합니다.

| 호스트 도구 | 전역 설치 경로 |
|---|---|
| **Antigravity (Gemini)** | `~/.gemini/config/skills/queen-orchestrator/` |
| **OpenCode** | `~/.config/opencode/skill/queen-orchestrator/` |
| **Claude Code** | `~/.claude/skills/queen-orchestrator/` (또는 플러그인 마켓플레이스) |
| **Cursor** | `~/.agents/skills/queen-orchestrator/` |
| **Codex CLI** | `~/.codex/skills/queen-orchestrator/` |

> 런타임 설정(`providers.json`)과 자동 동기화 캐시(`model-registry.json`)는 스킬 폴더가 아닌 **`~/.config/queen-orchestrator/`**에 저장되므로, 스킬 저장소가 오염되지 않습니다.

---

## 5. 초간단 사용 방법 & 주요 CLI 플래그

### A. 일상 사용 (명령어 입력 불필요)
설치만 되어 있으면 평소처럼 대화하시면 됩니다.
- **뇌(Queen) vs 손발(Worker)**: 대화·도식·의도 설정·최종 검수와 0-토큰 결정적 CLI 조작(`rg`, `git`, 단순 테스트 실행)은 Queen이 처리하고, 모든 AI 기반 코드 수정·분석·리뷰·AI 디버깅은 Worker에 위임합니다.
- **명시 호출**: `"queen-orchestrator로 진행해"`라고 지시하면 즉시 Queen–Worker 프로토콜로 동작합니다.

### B. 상태 확인, 티어 라우팅, 컨텍스트 패킹, 가상화 테스트 권한 위임

```bash
# 1) 현재 사용 가능한 AI 백엔드, anti-sycophancy 소스 및 라우팅 확인
python3 "<skill_dir>/scripts/run_worker.py" --status

# 2) 프로바이더 켜기 / 끄기
python3 "<skill_dir>/scripts/run_worker.py" --enable opencode-cli
python3 "<skill_dir>/scripts/run_worker.py" --disable local-ollama

# 3) 역할·티어·모드별 우선순위 변경 (<role[:tier]|read-only-json[:tier]> <csv>)
python3 "<skill_dir>/scripts/run_worker.py" --set-route analyst:lite local-ollama,openrouter-free,openai-codex,host-subagent
python3 "<skill_dir>/scripts/run_worker.py" --set-route read-only-json:standard openai-codex,local-ollama,openrouter-free,host-subagent

# 4) HTTP 백엔드용 컨텍스트 파일·diff 첨부 및 예산 지정 + 특정 프로바이더 제외 교차 리뷰
python3 "<skill_dir>/scripts/run_worker.py" --role reviewer --exclude-provider openai-codex --context-file src/auth.py --include-diff --max-context-chars 40000 --work-dir "<project_root>" --task-spec-b64 "<b64>"

# 5) 외부 워크플로우·거버넌스 연동(예: SDD): 읽기 전용 순수 JSON 생성 (커스텀 스키마 실패 시 exit 3 + 빈 stdout)
python3 "<skill_dir>/scripts/run_worker.py" --mode read-only-json --output-schema "<schema_path>" --prompt-file "<prompt_path>" --work-dir "<project_root>"

# 6) Docker/VM/E2E 등 가상화 테스트에서 AI 디버깅이 필요할 때만 호스트 환경 권한 허용 (기본 timeout 600s)
python3 "<skill_dir>/scripts/run_worker.py" --role implementer --allow-host-env --timeout 900 --work-dir "<project_root>" --task-spec-b64 "<b64>"
```

*(Windows에서는 `python3` 대신 `python`을 사용합니다. Anti-Sycophancy 규칙은 호스트 비종속 내장 기본값 1–6(`builtin-fallback`)을 사용하며, `QUEEN_ANTI_SYCOPHANCY_FILE` 환경변수로 외부 마크다운 파일을 지정할 수 있습니다.)*

### C. OpenRouter 무료 모델 연결 (선택)
API 키는 보안상 JSON 파일에 저장하지 않고 **환경변수**만 읽습니다.

```powershell
# Windows PowerShell
$env:OPENROUTER_API_KEY = "sk-or-..."
```

```bash
# macOS / Linux
export OPENROUTER_API_KEY="sk-or-..."
```

---

## 6. 사용 시 주의사항 (토큰·품질 역전 방지)

1. **모호한 설계·고난도 리팩터링을 저추론/로컬 모델에 맡기지 마세요**:
   - 전제나 아키텍처가 열려 있는 문제를 저추론(`lite`)·소형 로컬 모델에 넘기면, 불완전한 수정 → Queen 재해석 → 재호출 루프가 반복되어 오히려 토큰·시간이 역전됩니다.
   - 하위 티어와 로컬 HTTP 백엔드는 **범위(`scope_files`)·기준(`acceptance_criteria`)이 명확히 닫힌** 요약, diff/체크리스트 리뷰, 단순 추출 작업에만 사용하고, 모호한 설계는 Queen이 먼저 정리하거나 `standard`/`heavy` Agentic CLI를 사용하세요.
2. **1~2줄 조회·단순 확인에 외부 워커를 기동하지 마세요**:
   - 파일 경로 검색, 심볼 조회, `git status`, `git diff --stat`, 이미 정의된 단위 테스트 실행은 외부 AI 워커를 띄울 필요가 없는 **0-토큰 결정적 CLI** 영역입니다. Queen이 직접 도구로 실행해 불필요한 워커 기동 오버헤드를 없애세요.
3. **민감 파일(`.env`, 키, 운영 DB)을 외부 HTTP 프로바이더로 전송하지 마세요 (Data Boundary)**:
   - Context Packer는 `work_dir` 탈출 경로와 `.env`, `.env.*`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `id_rsa*`, `id_ed25519*`, `*secret*`, `*credential*`, `*.sqlite*`, `*.db`를 자동 차단(`sensitive_context_blocked`)하며, 예산(`--max-context-chars`, 기본 `0`→프로바이더 설정 또는 `60000`) 초과 시 임의로 잘라내지 않고 `context_budget_exceeded`로 다음 백엔드로 넘깁니다. 그래도 비밀값·운영 데이터가 포함된 작업은 외부 클라우드 HTTP API(`openrouter-free` 등) 라우트에서 제외(`--exclude-provider`)하세요.
4. **외부 워크플로우·거버넌스 결합 시 `--mode read-only-json`을 사용하세요**:
   - 프로젝트 자체의 워크플로우·거버넌스 스크립트(예: SDD)가 사용자 대화, 승인 게이트, 파일 쓰기 소유권을 관리한다면 워커에게 파일 쓰기(`direct-edit`)를 맡기지 마세요.
   - 아래와 같이 `--mode read-only-json`으로 `read-only` 샌드박스(및 Codex hooks 비활성화)를 강제하고, `--output-schema`와 `--prompt-file`(또는 `--task-spec-b64`)로 순수 JSON만 받아 외부 워크플로우가 직접 검증·기록하도록 결합하세요:
     ```bash
     python3 "<skill_dir>/scripts/run_worker.py" --mode read-only-json --output-schema "./sdd-spec.schema.json" --prompt-file "./sdd-prompt.txt" --work-dir "<project_root>"
     ```
     *(성공 시 `stdout`에 순수 JSON, `stderr`에 `[queen-orchestrator] dispatch={...}`가 출력되며, 모든 프로바이더 실패 시 `stdout`은 비워 두고 종료 코드 `3`을 반환합니다.)*

---

## 7. 패키지 구성

| 파일 | 역할 |
|---|---|
| `SKILL.md` | 호스트 AI(Queen)가 읽는 핵심 오케스트레이션·비용 사다리·외부 워크플로우 공존·검수 지침 |
| `scripts/run_worker.py` | 통합 멀티 프로바이더 라우터, Context Packer, `read-only-json`/커스텀 스키마, CLI 관리 |
| `scripts/sync_models.py` | 7일 TTL + CLI 버전 + `models_cache.json` 3중 감지 모델 동기화 및 GitHub 최신 버전 조회 |
| `resources/providers.default.json` | 기본 프로바이더, `read-only-json` 및 역할·티어별 라우팅 템플릿 |
| `resources/worker-response.schema.json` | 워커의 산문·사과를 차단하고 근거(`evidence`)를 강제하는 엄격 JSON 스키마 |
| `references/protocol-and-state.md` | CLI 플래그 명세, Context Packer/Data Boundary, `TaskSpec`, `state_summary`, 검수 체크리스트 |
