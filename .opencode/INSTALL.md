# OpenCode 설치

[공용 스킬 설치 안내](../docs/plugin-packaging/INSTALL.md)에 따라 `skill-distribution` 브랜치를 복제하고, 사용할 스킬을 `~/.agents/skills/`에 등록합니다. Codex나 Cursor에서 이미 같은 위치에 등록했다면 OpenCode가 해당 스킬을 탐색합니다.

OpenCode 전용으로 설치하려면 안내의 등록 경로를 `~/.config/opencode/skills/`로 바꿉니다.
OpenCode의 이름 규칙 `^[a-z0-9]+(-[a-z0-9]+)*$`에 따라 `spec-guided-development`, `analyze-skill`, `incident`를 사용할 수 있습니다. `e2e_test`, `refresh_architecture`는 기존 이름에 밑줄이 있습니다.

OpenCode를 다시 시작하고 `skill` 도구에서 설치한 스킬을 확인합니다.

[OpenCode 스킬 공식 문서](https://opencode.ai/docs/skills/)
