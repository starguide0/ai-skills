# Skills Repository

이 저장소는 `superpowers` 패턴의 AI 에이전트 전용 기술(Skills) 모음입니다.
LLM 기반의 개발 도구(Claude Code, Cursor)에서 **플러그인 형태**로 직접 연동(Marketplace Plugin)하여 사용할 수 있습니다.

## 🚀 설치 및 사용 방법 (Installation)

사용자 설치는 `skill-distribution` 브랜치를 사용합니다. 이 브랜치에는 스킬 실행에 필요한 파일과 플러그인 설정이 들어갑니다.

### 1. Claude Code (via Plugin Marketplace)
Claude Code에서는 먼저 마켓플레이스를 추가한 뒤, **통합 번들** 또는 **원하는 개별 스킬**을 선택해 설치할 수 있습니다:

```bash
# 1) 배포 브랜치의 마켓플레이스 등록
/plugin marketplace add starguide0/ai-skills#skill-distribution

# 2-A) 통합 스킬 번들 전체 설치
/plugin install roy-skills@roy-skills-marketplace

# 2-B) 또는 필요한 개별 스킬만 선택 설치
/plugin install spec-guided-development@roy-skills-marketplace
/plugin install queen-orchestrator@roy-skills-marketplace
/plugin install e2e-test@roy-skills-marketplace
/plugin install refresh-architecture@roy-skills-marketplace
/plugin install incident@roy-skills-marketplace
/plugin install analyze-skill@roy-skills-marketplace
```

기존에 기본 브랜치의 마켓플레이스를 등록했다면 `/plugin marketplace remove roy-skills-marketplace`를 실행한 뒤 위 두 단계로 다시 설치합니다.

#### ✅ 플러그인 관리 명령어
설치가 완료되면 다음 명령어로 관리할 수 있습니다:
```bash
# 로드된 스킬 목록 조회
/plugin list

# 플러그인 업데이트
/plugin update 플러그인이름
# 예: /plugin update roy-skills
```

### 2. Cursor
개인 설치는 [공용 스킬 설치 안내](docs/plugin-packaging/INSTALL.md)의 `~/.agents/skills/` 경로를 사용합니다.
팀 마켓플레이스에서 GitHub를 연결하는 경우 `skill-distribution` 브랜치를 가져옵니다.

### 3. Codex
Codex에게 다음 명령을 내려 설치 문서를 읽고 자동으로 구성하게 합니다:
```bash
Fetch and follow instructions from https://raw.githubusercontent.com/starguide0/ai-skills/refs/heads/main/.codex/INSTALL.md
```

### 4. OpenCode
OpenCode에게 다음 명령을 내려 설치 문서를 읽고 자동으로 구성하게 합니다:
```bash
Fetch and follow instructions from https://raw.githubusercontent.com/starguide0/ai-skills/refs/heads/main/.opencode/INSTALL.md
```

### 5. Antigravity (Gemini Advanced Agentic Coding)
Antigravity에게 다음 명령을 내려 설치 문서를 읽고 자동으로 구성하게 합니다:

```bash
Fetch and follow instructions from https://raw.githubusercontent.com/starguide0/ai-skills/refs/heads/main/.antigravity/INSTALL.md
```

---

## 확장 방법

1. `skills/` 디렉토리 아래에 새로운 기능의 폴더를 생성합니다.
2. 폴더 내부에 `SKILL.md` 파일을 작성하고 상단에 YAML 프론트매터(`name`, `description` — 개별 스킬의 `version`은 사용하지 않음)를 추가합니다.

## 📦 버전 관리 및 배포 자동화 (CI/CD)

각 플러그인의 버전 분리 및 관리를 위해 GitHub Actions 기반의 자동 배포 시스템이 구축되어 있습니다. 
새로운 버전을 릴리스하려면, 터미널에서 다음 규칙에 따라 Git Tag를 생성 후 푸시하세요:

```bash
# 형식: v<major.minor.patch>
$ git tag v2.3.3
$ git push origin v2.3.3
```

Action 봇이 감지하여 아래 3개 문서의 버전 속성을 자동으로 최신화하고 커밋해줍니다.
- `.claude-plugin/plugin.json`
- `.cursor-plugin/plugin.json`
- `.claude-plugin/marketplace.json`의 마켓플레이스 및 플러그인 버전

버전 동기화 후 CI가 해당 커밋의 배포 파일만 골라 `skill-distribution` 브랜치에 발행합니다. 벤치마크 소스와 정답은 기본 브랜치의 `tools/sdd_benchmark/`에서 관리합니다. 로컬 실행 결과는 `.local/sdd/`에 저장합니다.

## 포함된 스킬

- **e2e_test**: 자동화된 테스트 계획·실행·보고. UI 테스트에 필요한 브라우저 실행 환경을 선택적으로 준비합니다.
- **refresh_architecture**: 프로젝트 아키텍처 메타데이터 자동 갱신 및 탐색
- **spec-guided-development**: 구조화 명세(`sdd-ir/1·2`) 기반 승인·검증, 언어 무관 DDT(`spec_tdd.py`)·KDT(`spec_kdt.py`)·선택적 B-Lite Red→Green 게이트, OpenAPI/SQL/Protobuf 구조 diff 요약, 팀 CI 게이트(`sdd_ci.py`), 대형 파일 부분 치환과 차이 중심 리뷰, Windows 명령 자동 탐색, 멀티 호스트 쓰기 보호 훅을 제공하는 로컬 SDD 스킬. [설치 및 사용 안내](skills/spec-guided-development/README.md)
- **queen-orchestrator**: 호스트 비종속 Queen-Worker 오케스트레이션 스킬. 롤별 다중 AI 백엔드(`codex-cli`, `opencode-cli`, 로컬 Ollama/LM Studio, OpenRouter 등) 라우팅, 0-파일 정형 JSON 통신, 7일 TTL 모델 자동 동기화 및 호스트 내장 서브에이전트 자동 폴백 지원.
- **incident**: 장애(Incident) 분석을 위한 5단계 워크플로우 및 상태 관리 스킬.
- **analyze-skill**: 스킬 품질을 AUTO/CUSTOM 프로토콜로 체계적으로 점검하는 감사 스킬.
