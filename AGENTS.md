# Repository Instructions

이 문서는 `ai-skills` 저장소에서 작업하는 모든 AI 에이전트가 준수해야 할 규칙을 정의합니다. 배포 브랜치(`skill-distribution`)에는 포함되지 않으며, 이 저장소의 개발·유지보수 시에만 적용됩니다.

## 1. 지시사항 분리 및 의도 확인 (Instruction Decoupling)

- **지시사항 전이 방지 (Anti-Instruction Bleeding):** 이전 요청의 '수정/실행' 상태를 현재의 '파악/분석/질문' 요청에 투영하지 마십시오. 새로운 요청이 파악·분석·조사·질문일 경우 코드나 문서를 자동 수정하지 말고 분석 보고만 수행하십시오.
- **분석 vs 수정 명확화:** 사용자가 명시적으로 수정을 지시하지 않은 요청은 읽기 전용(Read-Only)으로 간주합니다.

## 2. 버전 관리 및 배포 규칙 (Version Management)

- **단일 버전 모델 (Single Suite Versioning):** 개별 스킬(`skills/<name>/SKILL.md`)에는 `version` 필드를 두지 않으며, 배포 패키지 단위의 단일 버전을 따릅니다.
- **릴리즈 자동화:** `v<major.minor.patch>` Git 태그를 푸시하면 GitHub Actions(`.github/workflows/release-plugin-version.yml`)가 아래 매니페스트의 버전을 동기화하고, 각 스킬의 `skills/<name>/CHANGELOG.md`를 갱신한 뒤 `tools/build_skill_distribution.py`로 `skill-distribution` 브랜치를 발행합니다.
  - `.claude-plugin/plugin.json`
  - `.claude-plugin/marketplace.json`
  - `.cursor-plugin/plugin.json`
- **수동 개발 이력:** 설계 배경·아키텍처 결정·미해결 과제는 `docs/<skill_name>/` 아래 문서(예: `ARCHITECTURE.md`, `ROADMAP.md`, `UPGRADE_HISTORY.md`)에 기록합니다.
- **버전 Numbering 원칙:** Major(`x.0.0`) 하위 호환성 단절, Minor(`0.x.0`) 새 스킬 또는 대규모 기능 개선, Patch(`0.0.x`) 버그 수정·미세 조정.

## 3. 플랫폼 중립성 (Platform Neutrality)

- `SKILL.md` 작성 시 특정 호스트에 종속된 도구명 대신 플랫폼 독립적인 표현(예: "시스템 명령 실행 도구")을 우선 사용하십시오.
- 호스트별 훅·플러그인 설정이 필요한 경우 공통 코어와 호스트 어댑터를 분리해 유지합니다.

## 4. 작업 완료 체크리스트 및 커밋 규칙

변경 작업 후 커밋·푸시 전 아래 항목을 확인합니다.

- [ ] 수정된 스킬의 변경 사항이 해당 스킬의 `README.md`, `SKILL.md`, `docs/<skill_name>/` 및 루트 `README.md`와 모순되지 않는가?
- [ ] 수동으로 버전을 바꾼 경우 `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `.cursor-plugin/plugin.json`의 버전이 일치하는가?
- [ ] 관련 테스트와 `git diff --check`를 통과했는가?

### Conventional Commits

```text
<type>(<scope>): <subject>

<body> (선택 사항)

<footer> (선택 사항: BREAKING CHANGE 등)
```

- **Type:** `feat`, `fix`, `chore`, `refactor`, `style`, `test`, `perf`, `docs`
- **Scope (필수):** 변경된 스킬 또는 컴포넌트명(예: `sdd`, `e2e_test`, `refresh`, `ci`, `docs`, `repo`).

## 5. 언어 및 응답 스타일

- 모든 설명과 답변은 **한국어**로 작성하고, 근거 기반의 객관적·간결한 어조를 유지하십시오.

## 6. SDD Maintenance (`skills/spec-guided-development/` · `tools/sdd_benchmark/` 작업 시 적용)

Before modifying `skills/spec-guided-development/`, report the observed problem and evidence, why the skill itself needs to change, the affected behavior and files, and the planned verification. Distinguish a defect in the SDD implementation from a defect in a benchmark, scenario input, or test fixture. Give this report before editing, including when the user has already authorized the proposed repair; reuse that authorization rather than requesting it again.

Keep scenario orchestration, fixture correction, and benchmark-specific policies under `tools/sdd_benchmark/`. Those tools may depend on the skill; the skill must not depend on them. A request to run a scenario does not by itself authorize changing the SDD implementation or its acceptance rules. Report any newly required SDD change and resolve authorization before proceeding outside the approved scope.

Place SDD-generated run outputs, temporary environments, and local evidence under `.local/sdd/`. Keep reusable benchmark sources and expected results with `tools/sdd_benchmark/`. Apply this layout to SDD work in this repository.
