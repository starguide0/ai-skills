# 공용 스킬 설치

설치 전용 브랜치를 얕은 복제로 가져온 뒤, 사용할 스킬 폴더만 에이전트의 스킬 경로에 연결합니다. 기본 브랜치의 벤치마크 소스와 로컬 실행 결과는 이 설치 경로에서 내려받지 않습니다.

아래 명령은 Codex 사용자 설치를 예로 듭니다. 사용하는 도구에 맞춰 등록 경로 `target`을 바꿉니다.

| 도구 | 등록 경로 |
| --- | --- |
| Codex | `$CODEX_HOME/skills` (기본값은 `~/.codex/skills`) |
| Cursor와 OpenCode | `~/.agents/skills` |
| Antigravity | [전용 안내](../../.antigravity/INSTALL.md)의 등록 경로 |

## macOS와 Linux

```bash
git clone --depth 1 --single-branch --branch skill-distribution https://github.com/starguide0/ai-skills.git "$HOME/.roy-skills"
skill=spec-guided-development
target="${CODEX_HOME:-$HOME/.codex}/skills"
mkdir -p "$target"
ln -s "$HOME/.roy-skills/skills/$skill" "$target/$skill"
```

다른 스킬을 등록하려면 복제 단계는 한 번만 실행하고 `skill`을 해당 스킬 폴더명으로 바꿉니다. 같은 이름의 링크나 폴더가 이미 있으면 기존 등록 대상을 확인합니다.

## Windows PowerShell

```powershell
$checkout = Join-Path $env:USERPROFILE '.roy-skills'
git clone --depth 1 --single-branch --branch skill-distribution https://github.com/starguide0/ai-skills.git $checkout
if ($LASTEXITCODE -ne 0) { throw 'Skill download failed' }

$skill = 'spec-guided-development'
$source = Join-Path $checkout "skills/$skill"
$codexHome = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE '.codex' }
$target = Join-Path $codexHome 'skills'
if (-not (Test-Path -LiteralPath (Join-Path $source 'SKILL.md'))) { throw 'Skill source missing' }
if (Test-Path -LiteralPath (Join-Path $target $skill)) { throw 'Skill already registered' }
New-Item -ItemType Directory -Force -Path $target | Out-Null
New-Item -ItemType Junction -Path (Join-Path $target $skill) -Target $source
```

## 업데이트와 해제

배포 브랜치 복제본에서 `git pull --ff-only`를 실행한 뒤 에이전트를 다시 시작합니다. 링크는 갱신된 스킬 폴더를 가리킵니다. 해제하려면 등록 항목이 링크나 정션인지 확인한 뒤 링크 자체를 제거합니다.

기본 브랜치의 로컬 복제본에 연결해 사용 중이라면, 위 설치에서 새 배포 브랜치를 복제한 뒤 확인된 기존 링크만 새 복제본으로 연결합니다. 기존 소스 복제본은 개발과 벤치마크에 사용할 수 있습니다.
