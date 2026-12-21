# 선택적 브라우저 지원

브라우저 검증이 필요한 테스트 케이스(TC)에 적용한다.
Playwright 패키지와 브라우저 바이너리는 테스트 대상 프로젝트에서 필요할 때만 준비한다.
호스트의 도구 사용 제한과 사용자의 기존 설치 권한 범위를 우선한다.

## 준비 시점과 상태

초기화에서는 도구와 설정을 읽기 전용으로 발견한다. 실행 대상 TC가 정해진 뒤,
브라우저가 필요한 TC를 실행하기 직전에 이 절차를 수행한다.

| 조건 | 처리 | ctx.browser.status |
|---|---|---|
| 계획/데이터 준비만 요청 또는 API·CLI·DB TC만 존재 | 브라우저 설치·실행 생략 | NOT_REQUIRED |
| 브라우저 필요 여부가 아직 불명확 | 범위 확정까지 준비 연기 | DEFERRED |
| 기존 허용된 도구가 필요한 기능과 실행 검사를 통과 | 재사용 | READY |
| 패키지/브라우저가 없거나 실행에 실패 | 원인·필요 조치 기록 | NOT_READY |

ctx.browser에는 provider(native/python/node), runtime(인터프리터 또는 로컬 실행 파일),
version, browser, status, reason, affected_tc_ids를 기록한다. 값은 실제 확인한 것만 채운다.
패키지 버전 조회 성공만으로 READY를 선언하지 않는다.
설치 여부나 상태 필드는 제품 테스트 통과의 근거가 아니다.

## 제공자 선택

1. 프로젝트의 테스트 명령, lockfile, Playwright 설정과 Python 가상환경을 확인한다.
2. 기존 테스트가 Node Playwright이면 해당 로컬 패키지·설정·러너를 사용한다.
   기존 Python 테스트이면 해당 가상환경의 Python을 사용한다.
3. 허용된 내장 브라우저 도구가 필요한 조작·증거를 제공하면 그것을 사용할 수 있다.
   단, 기존 자동 테스트를 수동 조작으로 바꿔 동일한 검증을 수행했다고 주장하지 않는다.
4. 기존 제공자가 없으면 프로젝트 언어·테스트 체계에 맞는 실행 환경을 제안한다.
   두 환경이 있으면 해당 TC의 기존 러너를 우선한다. 불명확한 선택만 사용자에게 묻는다.

설치가 필요하면 다음과 같이 영향이 다른 선택지를 제시한다:
- 프로젝트 로컬 의존성과 필요한 브라우저만 준비한다.
- 사용 가능한 기존 브라우저 도구로 같은 검증을 수행한다(동등성 확인 시).
- 브라우저 TC를 미검증으로 남기고 독립적인 다른 TC를 진행한다.
이미 허용된 설치 범위는 다시 승인받지 않는다. 시스템 패키지 설치나 전역 변경은
기존 허용 범위를 확인한다. 선택 전 임의 다운로드하지 않는다.

## 패키지와 브라우저 준비

명령의 작업 디렉터리는 실제 대상 프로젝트 루트다. 호스트가 CLAUDE_PROJECT_DIR를
제공하면 그 값을 사용하고, 다른 호스트는 확인된 ctx.project_root를 사용한다.
아래 PYTHON과 PW_LOCAL은 확인된 실행 파일 경로로 치환할 표기이지 실행 명령 이름이 아니다.

- Python: `PYTHON -m playwright --version`으로 선택된 가상환경을 확인한다.
  필요하면 프로젝트 의존성 관리자와 버전 정책을 사용해 playwright를 추가한다.
  단순 pip 환경은 `PYTHON -m pip install playwright==<검토한 버전>`을 사용하고
  해당 버전을 프로젝트 의존성 기록에도 반영한다. pytest fixture 기반 테스트에만
  pytest-playwright 등 실제 필요한 테스트 의존성을 추가한다.
- Node: 프로젝트 node_modules의 Playwright 실행 파일 또는 기존 package script를 사용한다.
  없다면 기존 npm/pnpm/yarn 및 lockfile 정책으로 개발 의존성을 추가한다.
  버전 조회를 위해 설치를 유발할 수 있는 bare npx를 먼저 실행하지 않는다.
- 브라우저만 빠진 경우 현재 패키지 버전으로 `PYTHON -m playwright install chromium`
  또는 `PW_LOCAL install chromium`처럼 대상 TC에 필요한 브라우저만 설치한다.
  Firefox/WebKit TC는 해당 엔진도 준비한다. 매번 최신 패키지로 업그레이드하지 않는다.
- `--with-deps`를 기본으로 사용하지 않는다. 시스템 의존성 오류가 실제 발생하고
  그 설치가 허용된 경우에만 별도로 처리한다. 브라우저 캐시 위치도 설치 영향에 포함한다.

준비 후 선택한 실제 런타임으로 대상 엔진을 실행하고 빈 페이지 열기·닫기를 확인한다.
이 검사까지 성공하면 READY, 실패하면 NOT_READY다. native 도구는 세션 접근과
필요 기능 사용 가능 여부를 확인한다. 설치/실행 실패를 다른 환경 설치 반복으로 덮지 않는다.

## 실행과 증거

- Python 일반 스크립트: `PYTHON path/to/browser_case.py`.
- Python pytest 테스트: 기존 설정으로 `PYTHON -m pytest <test-path>`.
- Node Playwright Test: 기존 package script 또는 `PW_LOCAL test <test-path>`.
- Python CLI 캡처: `PYTHON -m playwright screenshot <url> <output-path>`.
- Python CLI PDF: `PYTHON -m playwright pdf <url> <output-path>`.

Python 스크립트를 `playwright test file.py`로 실행하지 않는다. 클릭·입력·assertion은
실제 Python/Node API 또는 허용된 내장 도구를 사용한다.
스크린샷 하나를 전체 동작 검증의 대체물로 취급하지 않는다.

증거는 기존 `{ctx.ticket_folder}/screenshots/` 및 보고서 assets 규칙을 따른다.
보고서의 참조와 영구 복사본을 확인한 뒤에만 해당 임시 증거를 기존 cleanup 절차로 정리한다.
실행 불가 시 해당 TC의 원인을 partial result에 기록하고 기존 결과 스키마의 미실행/차단
표현에 매핑한다. 새 verdict 값을 임의 추가하거나 PASS로 바꾸지 않는다.
의존성이 없는 API/CLI 테스트는 계속할 수 있지만 최종 보고서에는 브라우저 검증 공백을 남긴다.

공식 근거: https://playwright.dev/python/docs/intro 및 https://playwright.dev/docs/intro
