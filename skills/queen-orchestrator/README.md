# Queen Orchestrator

**어떤 AI 코딩 에이전트(Gemini/Antigravity, OpenCode, Claude Code, Cursor, Codex)에서도 동작하는 호스트 비종속 Queen–Worker 오케스트레이션 스킬**입니다.

현재 사용 중인 메인 AI가 **Queen(기획·분해·업무 정확도 검수·깔끔한 표현/시각화)**을 맡고, 토큰 소모가 큰 코딩·분석·리뷰·로그 압축 작업은 설정된 **Worker 백엔드(Codex CLI, OpenCode CLI, 로컬 Ollama/LM Studio, OpenRouter 등)**에 0-파일 정형 JSON으로 위임합니다. 외부 백엔드가 없거나 한도에 도달하면 **호스트 내장 경량 서브에이전트**(또는 Queen 직접 수행)로 자동 폴백합니다.

---

## 1. 핵심 컨셉과 전체 아키텍처

```mermaid
flowchart TD
    U["User Request"] --> Q["Queen Agent (Active Host: Gemini / OpenCode / Claude / Cursor / Codex)"]
    Q -->|"단순 검색·집계"| L["0-Token Local Tools (rg, git, Python)"]
    Q -->|"1~2파일 소규모 수정"| Q
    Q -->|"고출력 구현·분석·리뷰 (0-File TaskSpec JSON)"| D["Dispatcher (scripts/run_worker.py)"]

    D --> R{"Role-Based Routing (providers.json)"}
    R -->|"implementer / analyst / reviewer"| W1["Agentic CLI Workers (Codex CLI / OpenCode CLI / Codex OSS)"]
    R -->|"analyst / reviewer"| W2["OpenAI-Compat HTTP Workers (Ollama / LM Studio / OpenRouter)"]
    R -->|"모두 불가 / 쿼터 소진"| W3["Fallback: Host Native Subagent (or Queen Direct)"]

    W1 -->|"Strict JSON (verified_facts, checks)"| Q
    W2 -->|"Strict JSON (verified_facts, checks)"| Q
    W3 -->|"Strict JSON"| Q

    Q -->|"업무 정확도 검수 + 읽기 쉬운 설명·도식 마이그레이션"| OUT["Final User Response"]
```

### 왜 이 구조를 쓰는가?

| 문제 | `queen-orchestrator`의 해결 방식 |
|---|---|
| **메인 AI 토큰 과소비** | 긴 파일 읽기·다중 파일 구현·대량 로그 분석을 외부 워커나 경량 모델에 위임하고, Queen은 압축된 JSON 결과만 받아 처리 |
| **워커의 "착각했습니다" 루프** | 매 호출을 무상태(`--ephemeral`)로 실행하고, 전제가 불확실하면 즉시 수정 중단 + `status: "NEED_INFO"` 반환 강제 |
| **사무적 문체·글 많은 다이어그램** | 워커는 산문·사과·다이어그램을 아예 못 쓰게 `--output-schema`로 차단하고, Queen이 정형 데이터를 받아 깔끔하게 재구성 |
| **임시·상태 파일 방치** | `task_spec.yaml`이나 `handoff-state.json`을 디스크에 남기지 않는 **0-파일 직접 통신**(`--task-spec-b64`, 인라인 `state_summary`) |
| **모델·CLI 버전 노후화** | 7일 TTL + CLI 버전 변경 + `models_cache.json` 변경 3중 감지로 0-토큰 자동 모델 동기화 및 업데이트 1줄 알림 |

---

## 2. AI 간 0-파일 통신 및 검수 흐름

```mermaid
sequenceDiagram
    participant User
    participant Queen as Queen (Active Host AI)
    participant Disp as run_worker.py
    participant Worker as Worker Backend (e.g. Codex)

    User->>Queen: 자연어 작업 요청
    Queen->>Disp: --task-spec-b64 (role, goal, scope, acceptance, inline state_summary)
    Disp->>Disp: 0-토큰 모델 동기화 체크 (7일 TTL / 버전 / 캐시)
    Disp->>Worker: UTF-8 stdin 파이프 + --output-schema (임시파일 잔여물 0)
    alt 전제 불확실
        Worker-->>Disp: status="NEED_INFO", missing_facts[]
    else 작업 완료
        Worker->>Worker: 코드 수정 + 빌드/테스트 직접 검증 (코드 레벨 검수)
        Worker-->>Disp: status="OK", verified_facts(evidence), changed_files, checks
    end
    Disp-->>Queen: 검증된 Strict JSON
    Queen->>Queen: 업무 정확도 검수 (git diff --stat, 요구사항 1:1 대조)
    Queen->>User: 자연스러운 설명 + 깔끔한 도식으로 마이그레이션 응답
```

---

## 3. 롤(Role)별 라우팅과 자동 폴백

```mermaid
flowchart LR
    REQ["Task (Role + Tier)"] --> CHK1{"Provider Enabled?"}
    CHK1 -->|"No"| NEXT["Next Provider in Route"]
    CHK1 -->|"Yes"| CHK2{"Role in Capabilities?"}
    CHK2 -->|"No (e.g. HTTP API for implementer)"| NEXT
    CHK2 -->|"Yes"| CHK3{"Binary / Health / API Key Ready?"}
    CHK3 -->|"No (1.5s probe)"| NEXT
    CHK3 -->|"Yes"| RUN["Execute Worker"]
    RUN -->|"Success (Valid Schema JSON)"| DONE["Return JSON to Queen"]
    RUN -->|"Error / Quota Limit"| NEXT
    NEXT -->|"Route Exhausted"| FB["Return FALLBACK_HOST_SUBAGENT"]
```

- **Agentic 백엔드 (`analyst`, `implementer`, `reviewer`)**: 파일 수정과 테스트 실행이 가능한 `openai-codex`, `opencode-cli`, `codex-oss-ollama`, `host-subagent`.
- **Stateless HTTP 백엔드 (`analyst`, `reviewer`)**: 텍스트·로그·diff 분석에 특화된 `local-ollama`, `local-lmstudio`, `openrouter-free` 등 OpenAI 호환 API. (`implementer` 요청 시 자동으로 건너뜁니다.)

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

> 런타임 설정(`providers.json`)과 자동 동기화 캐시(`model-registry.json`)는 스킬 폴더가 아닌 **`~/.config/queen-orchestrator/`**에 자동 저장되므로, 스킬 저장소(`ai-skills`)가 절대 오염되지 않습니다.

---

## 5. 초간단 사용 방법

### A. 일상 사용 (명령어 입력 불필요)
설치만 되어 있으면 평소처럼 대화하시면 됩니다.
- **자동 활성화**: 다중 파일 구현, 리팩터링, 테스트 생성, 대량 로그·문서 분석 요청 시 Queen이 자동으로 위임합니다.
- **명시 호출**: `"queen-orchestrator로 진행해"`라고 지시하면 즉시 Queen–Worker 프로토콜로 동작합니다.

### B. 1줄 명령으로 상태 확인 및 프로바이더 설정 (JSON 수동 편집 불필요)

```bash
# 1) 현재 사용 가능한 AI 백엔드 및 롤별 라우팅 상태 확인
python3 "<skill_dir>/scripts/run_worker.py" --status

# 2) 프로바이더 켜기 / 끄기 (예: opencode-cli 켜기, local-ollama 끄기)
python3 "<skill_dir>/scripts/run_worker.py" --enable opencode-cli
python3 "<skill_dir>/scripts/run_worker.py" --disable local-ollama

# 3) 롤별 우선순위 한 줄로 변경 (예: 분석은 Ollama -> OpenRouter -> Codex -> 내장 폴백)
python3 "<skill_dir>/scripts/run_worker.py" --set-route analyst local-ollama,openrouter-free,openai-codex,host-subagent
```

*(Windows에서는 `python3` 대신 `python`을 사용합니다.)*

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

환경변수가 설정되어 있으면 `openrouter-free`가 자동으로 `READY` 상태가 되고, 설정되지 않았으면 에러 없이 자동으로 다음 백엔드로 넘어갑니다.

---

## 6. 패키지 구성

| 파일 | 역할 |
|---|---|
| `SKILL.md` | 호스트 AI(Queen)가 읽는 핵심 오케스트레이션·검수·표현 마이그레이션 지침 |
| `scripts/run_worker.py` | 멀티 프로바이더 라우터, 0-파일 통신, `--status` / `--enable` / `--disable` / `--set-route` CLI |
| `scripts/sync_models.py` | 7일 TTL + CLI 버전 + `models_cache.json` 3중 감지 모델 동기화 및 GitHub 최신 버전 조회 |
| `resources/providers.default.json` | 기본 프로바이더 및 롤별 라우팅 템플릿 (최초 실행 시 `~/.config/queen-orchestrator/providers.json`으로 복사) |
| `resources/worker-response.schema.json` | 워커의 산문·사과를 차단하고 근거(`evidence`)를 강제하는 엄격 JSON 스키마 |
| `references/protocol-and-state.md` | `TaskSpec` 포맷, 인라인 `state_summary`, 업무 정확도 검수 체크리스트 |
