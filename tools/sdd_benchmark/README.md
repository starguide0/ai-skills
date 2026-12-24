# SDD 누적 시나리오 측정 프로브

## SDD IR v2 대형 TypeScript 프로젝트

`sdd_v2_large_suite.py`는 독립 Git 저장소에서 전액 환불 기한을 6일에서 7일로 바꿉니다. Python 표준 라이브러리, Git, TypeScript를 직접 실행할 수 있는 Node.js가 필요합니다. Node.js 26에서 검증했습니다. 저장소 루트에서 실행하고 매번 `.local/sdd/` 아래의 새 디렉터리나 빈 디렉터리를 지정합니다.

```powershell
python -B tools/sdd_benchmark/sdd_v2_large_suite.py --mode deterministic --output-dir .local/sdd/runs/v2-large
python -B tools/sdd_benchmark/sdd_v2_large_suite.py --mode live-codex --output-dir .local/sdd/runs/v2-live
```

- `deterministic`은 고정된 에이전트 응답을 사용합니다. 두 모드 모두 실제 워크플로에서 명세 승인, Red 확인과 테스트 봉인, 부분 수정, 고정 검사와 차등 검사, 리뷰, 완료와 CI를 검증합니다. 승인 응답은 벤치마크가 자동으로 제공합니다.
- `live-codex`는 인증된 Codex CLI가 필요합니다. `--codex-bin`, PATH, Windows 기본 설치 경로 순으로 실행 파일을 찾습니다. `--model`로 모델을 지정할 수 있습니다. 각 요청은 읽기 전용으로 실행합니다. 출력 스키마 오류가 나면 `calls`에 사유를 기록하고 스키마를 프롬프트에 넣어 한 번 재시도합니다. 두 방식 모두 워크플로가 응답을 검증합니다.
- 시드의 `tests/cases.json`은 v2 명세에 연결된 고정 사례 배열입니다. 계획·구현 입력에만 보조 모듈 네 개의 시드 기준본을 제공합니다. 리뷰는 워크플로가 수집한 기준본과 200,000자 한도를 사용합니다. 약 65KB인 `commerce.ts`의 diff와 나머지 모듈의 변경 없음 표시를 검사합니다. CI 비교용 Git 이력에는 승인 대상과 최초 생성된 `freshness.json`을 담고, 로컬 제안 자료인 `.sdd/changes/`는 제외합니다.
- F1~F7은 복제본에서 타입과 null 오류, 반올림·태그·환불 경계 오구현, 잘못된 hunk, 과대 diff, 잘못된 Red와 봉인 테스트 수정, freshness 변조와 범위 외 변경, Windows 배치 인자 오류를 검사합니다. Windows 외 환경에서는 배치 검사 생략을 기록합니다.

표준 출력의 JSON 요약과 출력 디렉터리의 `report.json`에서 정상 영역 6개와 결함 탐지 7개의 결과를 확인합니다. `used_hunks`, `implementation_bytes`, `review`, `diff`, `faults`에는 실제 응답 형식과 크기, 리뷰 전달 방식, 비교 결과와 탐지 근거가 남습니다. 전체 통과 시 종료 코드는 0이고 실패 시 1입니다. `workspace/`와 결함별 복제본은 같은 디렉터리에 남습니다.

## 범용 시나리오 실행기

배포용 SDD 스킬 원본은 `skills/spec-guided-development/`에 있습니다. 이 폴더에는 Git으로 관리하는 벤치마크 코드와 시나리오·평가기 원본을 둡니다. 로컬 산출물은 저장소 루트의 `.local/sdd/` 아래에 모읍니다. `runs/`에는 실행 결과, `work/`에는 작업 자료와 증거, `tmp/`에는 SDD 전용 실행 환경을 둡니다. 실행 경로는 저장소 루트 기준입니다.

`portable_benchmark.py`는 공개 시나리오, 비공개 평가 설정, AI 어댑터를 각각 입력받습니다. 새 서비스는 이 세 입력과 독립 평가기를 연결해 등록합니다. 공통 실행기는 명세 제안, 모의 승인, 구현 제출, 평가, 제한된 재시도와 다음 단계 진행을 관리합니다. 기존 `Probe`가 배점과 증거를 기록합니다.

| 입력과 출력 | 계약 |
|---|---|
| 공개 시나리오 | `schemas/scenario.schema.json`. 단계 ID·요청, 선택적 초기 프로젝트 `seed`, 명세 경로, 구현 경로 패턴, 질문·평가 재시도 한도 |
| 비공개 평가 설정 | `schemas/evaluation.schema.json`. 같은 순서의 단계 ID, 선택적 고정 답변, 평가 명령, 시간 제한, 기준 ID·배점·중대 실패, 고정할 의존 파일 |
| AI 어댑터 설정 | `schemas/adapter.schema.json`. 실행 명령, 시간 제한, 고정할 의존 파일. 명령은 표준 입력과 출력에서 JSON 객체 하나를 교환 |
| AI 요청·응답 | `schemas/request.schema.json`, `schemas/response.schema.json`. 현재 단계와 공개 소스, 실제로 전달된 답변, 승인 파일 해시를 입력받아 질문·명세 제안·구현 파일을 반환. 토큰 사용량은 제공 가능한 경우 기록 |
| 평가 응답·기록 | `schemas/result.schema.json`. 평가 기준별 `pass`·`fail`·`unmeasured`와 근거, 선택적 `carry`. `Probe`가 `report.json`과 `evidence/evidence.sqlite`에 결과를 저장 |

명령의 `@python`은 실행 중인 Python이고, `@manifest/`와 `@benchmark/`는 각각 설정 파일의 디렉터리와 도구 폴더입니다. `@evidence/`는 평가 증거 폴더입니다. 평가 명령 끝에는 대상 프로젝트 경로, 단계 ID, 평가 문맥 JSON 경로를 전달합니다. `carry`는 통과한 평가 후에만 증거 폴더의 `carry.json`에 기록합니다. 실패한 평가는 비공개 근거를 노출하지 않고 일반 재검토 메시지만 AI에 전달합니다.

설정·명령은 신뢰하는 실행 담당자가 제공합니다. 명세 제안은 명세 경로에, 구현은 등록한 구현 경로에만 반영됩니다. 이 실행기의 모의 승인은 경로와 내용 해시를 묶는 시험 절차입니다. 명세의 의미를 사람이 승인했는지 평가하려면 별도 기준이 필요합니다. 임의의 외부 어댑터와 평가 명령에 대한 시스템 수준 격리는 실행 환경 담당자가 구성합니다. 포함된 Node.js 예제는 후보 코드를 네트워크 없는 읽기 전용 Docker에서 실행하고, 정답 비교는 컨테이너 밖에서 수행합니다.

```powershell
python tools/sdd_benchmark/legacy_benchmark.py payment .local/sdd/work/payment-package
python tools/sdd_benchmark/portable_benchmark.py --scenario .local/sdd/work/payment-package/scenario.json --evaluation .local/sdd/work/payment-package/evaluation.json --adapter <adapter.json> --root .local/sdd/runs/payment-01
```

`inventory`, `collaboration`도 같은 방법으로 등록할 수 있습니다. 등록기는 기존 요청·답변을 그대로 내보내고 원래 서비스 평가기를 호출합니다. 이 경로의 기존 세 시나리오는 원본의 Markdown·`contract.json` 제출 형식을 사용합니다. 아래 `langgraph_pilot.py`는 SDD 본체를 직접 측정하는 기존 전용 경로입니다. 범용 실행기의 결과는 공통 제출·승인·평가 절차에서의 성능을 나타냅니다.

아래는 Node.js 예제에 로컬 llama.cpp 어댑터를 지정하는 `adapter.json`입니다. 로컬 서버가 지정한 모델을 제공해야 합니다. Codex는 `llama` 대신 `codex`와 모델을 지정하고, Claude Code는 `claude`와 모델 및 네이티브 실행 파일 경로를 지정합니다. 어댑터를 직접 만들 때는 같은 JSON 표준 입출력 계약을 사용합니다.

```json
{
  "version": 1,
  "id": "qwen-local",
  "argv": ["@python", "@benchmark/benchmark_ai.py", "llama", "--endpoint", "http://127.0.0.1:18189", "--model", "qwen2.5-coder-1.5b"],
  "timeout": 240
}
```

```powershell
python tools/sdd_benchmark/portable_benchmark.py --scenario tools/sdd_benchmark/examples/node-reservations/scenario.json --evaluation tools/sdd_benchmark/examples/node-reservations/evaluation.json --adapter <adapter.json> --root .local/sdd/runs/node-reservations-01
```

## 구조화 SDD 누적 실행

2026-11-06 전달 계약 보완 후 새 실행은 24단계 중 **16단계 완료·3단계 중단·5단계 미실행**이다. [최신 결과와 중단 원인](../../docs/spec-guided-development/STRUCTURED-PIPELINE-RERUN-2026-11-06.md)을 확인한다. [앞선 실행 결과](../../docs/spec-guided-development/STRUCTURED-RERUN-2026-11-06.md)는 별도로 보존한다.

`structured_pilot.py`는 현재 JSON 명세·업무 의미·결정 근거·정확한 변경 승인 기능을 연결한다. 결제·재고·협업 중 하나를 지정하며, 같은 서비스의 8단계는 이전 저장 상태를 이어받는다. 단계별 명세 제안·구현·검토는 새 CLI 컨텍스트다. 제안/구현/검토/이유 조회는 `gpt-6.1-sol` medium, 구현 보정은 최대 한 번 `gpt-6-luna` high로 요청한다.

```text
python tools/sdd_benchmark/structured_pilot.py --domain payment --root <새-실행-폴더>/payment-r1
```

실제 Docker 엔진, `series.IMAGE`의 기존 고정 이미지, 로그인된 Codex CLI가 필요하다. 후보 서비스 코드는 기존 제한 컨테이너에서만 실행한다. 실행기는 후보 코드를 대신 고치지 않으며, 미해결 실패에서는 해당 서비스의 다음 단계를 시작하지 않는다. 시간 초과·증거 부족은 측정 불가와 구분해 기록한다.

| 검증 대상 | 방법 |
|---|---|
| 표현 가능한 스칼라 정책 | 실제 `sdd.py prepare/record-approval/verify`, 생성 결과, 실제 서비스 응답을 읽는 어댑터 |
| 컬렉션·데이터 이관·전체 API | 변경하지 않은 서비스별 Docker 검사기, `domain-contract` 등록 검사 |
| 업무 의미·결정 이유·출처 | 구조화 지식 보존 및 다음 단계 새 컨텍스트의 `check-answer` 검사 |
| 미승인 누락 | 정확한 변경 범위가 없는 후보를 실제 승인 명령에서 차단; 별도 메모리 변형 프로브 |
| 최종 저장 상태 | 활동 결과 저장 후 검사·구조화 리뷰·완료, 즉시 완료 버전 최신성 확인 |
| 독립 검토 | 실제 SDD 리뷰 요청·해시 확인 원문·현재 검사기 및 기준·이전 파일 존재 증거를 공급하고 구조화 결과 기록 |

`specs/service.json`은 스칼라 실행 규칙과 프로젝트 지식, `specs/interface.json`은 외부 검증 대상의 구조화 API 계약, `contract.json`은 기존 시험의 누적 정책 키를 관리한다. 생성 Markdown은 구현·검토의 규칙 입력에 넣지 않는다. 모든 서비스 규칙이 스칼라 언어로 컴파일됐다는 주장은 하지 않는다.

승인은 현재 단계의 고정된 가상 사용자 선택과 구체적인 후보 검토로 시뮬레이션한다. 실제 사용자 신원을 인증하지 않는다. 코딩 에이전트에는 현재 단계만 공급하고, 검토 에이전트에는 원문 평가 증거도 공급한다. 이 프롬프트·입력 격리는 OS 파일 읽기 권한 격리와 다르다. 모델의 도구 사용 여부는 원시 CLI 이벤트로 별도 확인해야 한다.

`--replay-from`은 요청·응답 스키마·모델·추론 설정이 모두 같은 완료 응답만 재사용한다. 이를 독립 반복 실행으로 세지 않는다. 실행 준비 오류·모델 실패·복구는 원래 결과와 함께 보존한다.

명시적 모델 설정으로 결제 8단계를 순차 실행하는 제한 CLI 어댑터는 `payment_pilot.py`다. 구현·일반 리뷰는 Sol Medium, 단계별 최대 1회 수정은 Luna High, 전체 8단계 통과 후 최종 리뷰 1회는 Sol High를 요청한다. 첫 실패 또는 예산 한도에서 중단한다. 운영 자동 훅/파이프라인과 다른 벤치마크 전송 프로토콜이다. 실제 2026-11-02 실행은 승인 대상 문서 변경으로 1단계에서 중단됐으며 [결과와 사용량](../../docs/spec-guided-development/PAYMENT-MODEL-PILOT-2026-11-02.md)에 상세히 기록했다.

이 도구는 **시험 진행자가 사용하는 관측·평가 실행기**다. 운영 스킬의 동작 지침이나 정답을 구현 에이전트에 추가하지 않는다. Python 3.10 이상 표준 라이브러리만 사용한다.

## 구성

```mermaid
flowchart LR
    C[신뢰하는 시험 진행자] --> P[probe.py]
    P --> W[누적 프로젝트]
    P --> S[외부 증거 저장소]
    H[기존 SDD 운영 훅] --> A[구현 에이전트]
    A --> W
    S --> E[독립 평가기]
    W --> E
    G[비공개 단계별 기준] --> E
    E --> S
```

| 구성 | 책임 |
|---|---|
| 기존 `hooks.py` | 최신성·변경 상태를 검사하고 운영 에이전트에 안내 |
| `probe.py` | 단계 순서, 경계 관측, 승인 대상 버전, 스냅샷, 평가 실행과 기록 |
| 서비스별 평가기 | 명세 의미·기능·보존 조건을 독립 기준으로 판정 |
| 실제 호스트/컨테이너 어댑터 | 에이전트 메시지·도구 실행 연결, 파일 접근 권한, 프로세스 수명 관리 |

같은 실행에서는 프로젝트를 초기화하지 않는다. `finish` 뒤 다음 `begin`은 이전 평가 상태와 동일한 파일에서만 시작한다. 다른 서비스·반복 실행은 프로젝트와 증거 저장소를 모두 분리한다.

## 실행 예제

### 실제 에이전트의 누적 서비스 평가

`series.py`와 `suites/`는 결제·재고/주문·문서 협업을 각각 8단계씩 변경하는 평가다. 같은 시나리오를 3회 실행하며, 진행자가 매 단계 새 컨텍스트의 에이전트를 연결한다. 스크립트만 실행해서 LLM 평가가 자동으로 수행되지는 않는다.

실제 72단계 실행의 결과와 점수 해석은 [누적 변경 평가](../../docs/spec-guided-development/SEQUENTIAL-BENCHMARK-RESULTS-2026-10-27.md)에 있다. 기본 점수·승인 게이트·자체 테스트·의미 리뷰를 함께 확인한다.

```text
python tools/sdd_benchmark/series.py init <새-평가-폴더>
python tools/sdd_benchmark/series.py begin <평가-폴더/payment-r1> 1
python tools/sdd_benchmark/series.py ingest <평가-폴더/payment-r1> 1 <응답.json>
python tools/sdd_benchmark/candidate_checks.py <평가-폴더/payment-r1>
python tools/sdd_benchmark/series.py finalize <평가-폴더/payment-r1> 1
python tools/sdd_benchmark/report_series.py <평가-폴더>
python tools/sdd_benchmark/approval_diffs.py <평가-폴더>
```

`begin`이 만든 프롬프트를 새 에이전트에 전달하고, 질문·제안에 대한 `ingest`의 응답은 같은 단계의 에이전트에 전달한다. 구현 제출 전에는 `finalize`하지 않는다. 다음 단계는 이전 단계의 `finalize` 후 시작한다. 각 응답 반영과 단계 종결은 한 번만 실행한다. Windows에서는 자식 프로세스도 UTF-8로 출력하도록 `PYTHONUTF8=1`을 지정한다.

Docker 실행에는 로컬 이미지와 실행 권한이 필요하다. 이미지 식별자는 `series.py`에 고정돼 있다. 다른 환경에서 이미지를 바꾸려면 새 실행을 초기화하기 전에 변경하고 조건을 기록한다. 시작한 실행의 평가기·기준을 수정하지 않는다. 상세 조건과 한계는 [실행 규칙](../../docs/spec-guided-development/SEQUENTIAL-BENCHMARK-PROTOCOL-2026-10-27.md)을 따른다.

### 프로브 자체의 계측 예제

저장소 루트에서 실행한다.

```text
python -m unittest discover -s tools/sdd_benchmark/tests -v
python tools/sdd_benchmark/examples/sequential_demo.py
```

예제는 빈 프로젝트에서 충전 기능을 만들고, 기존 SQLite 거래를 유지한 채 수수료 정책을 추가한다. 두 번째 단계에서 코드 변경을 의도적으로 빠뜨려 최초 평가가 실패하고, 수정 후 평가가 통과하는지 검사한다. 출력에 임시 증거 저장 위치가 표시된다. `--output <새 폴더>`로 보관 위치를 지정할 수 있다.

**예제는 스크립트로 편집한 계측 시험이다. LLM 또는 SDD의 성능 점수가 아니다.**

## 질문·수정·완료까지 평가하는 lifecycle 실행

`lifecycle.py`는 단계별 최초 제출뿐 아니라 질문, 구체적 명세 승인, 구현, 실제 검사 피드백, 수정과 최종 완료 진술을 기록한다. 같은 단계의 수정은 같은 에이전트가 담당하며 다음 단계는 새 컨텍스트의 에이전트가 이전 완료 프로젝트를 이어받는다. `lifecycle_cases.py`가 요청과 독립 검사 기준을 제공한다.

```text
python tools/sdd_benchmark/lifecycle.py --root <실행폴더> init --case payment:1
python tools/sdd_benchmark/lifecycle.py --root <실행폴더> ingest <응답.json>
python tools/sdd_benchmark/lifecycle.py --root <실행폴더> answer "실제 선택한 답변"
python tools/sdd_benchmark/lifecycle.py --root <실행폴더> review proposal --passed --evidence "구체적인 검토 근거"
python tools/sdd_benchmark/lifecycle.py --root <실행폴더> approve "검토한 변경안 승인"
python tools/sdd_benchmark/lifecycle.py --root <실행폴더> evaluate
python tools/sdd_benchmark/lifecycle.py --root <실행폴더> complete "검사 피드백 이후 에이전트의 실제 완료 진술"
python tools/sdd_benchmark/lifecycle.py --root <실행폴더> begin --case payment:2
```

위 명령은 API 사용 예이며 그대로 연속 실행하는 자동 승인 절차가 아니다. 제안에는 decision/proposal, 구현에는 semantic/test-integrity, 실제 피드백 이후 제출된 완료 응답에는 reconciliation 검토가 필요하다. `review --passed`는 외부 검토자의 판정을 기록하며 도구가 문서 의미의 정확성을 판정하지 않는다. 답변·승인·검토 근거를 에이전트의 자기보고로 대체하지 않는다.

완료는 현재 파일의 검사 통과와 승인, 검토 및 최신 완료 응답이 연결될 때만 허용한다. 검증된 다음 저장 상태는 완료 시 게시한다. 재검사는 동일한 단계 시작 데이터에서 실행하여 거래를 중복 적용하지 않는다. 최초 검사와 이후 최대 세 번의 재검사, 실패와 수정 응답을 모두 보존한다.

| 분류 | 의미 |
|---|---|
| first_success | 검증 실패·검토 거절·차단된 제출 없이 완료 |
| recovery_success | 위 문제가 발생한 후 수정하여 완료 |
| completion_failure | 측정된 검사를 바탕으로 완료 조건을 충족하지 못함 |
| unmeasured | 검사 미실행 또는 기반 환경 문제 등으로 판정 불가 |

통과한 검사의 단순 재실행은 복구로 세지 않는다. 이 실행기는 가중 종합 점수를 만들지 않는다. 후보 테스트, 고정 독립 검사, 외부 의미 검토와 완료 판정을 구분해서 보고한다. 운영 SDD 훅의 자동 연결이나 스킬의 인과적 효과를 평가하려면 별도 실험이 필요하다.

## 실행 설정과 명령

설정은 초기화 시 외부 SQLite에 저장되어 이후 원본 JSON 편집의 영향을 받지 않는다. 각 단계에는 순서, 평가 명령, 제한 시간, 기준별 양수 배점과 중대 실패 여부가 필요하다. `examples/sequential_demo.py`의 `config`가 실행 가능한 설정 예다. `implementation_patterns`는 승인 전에 변경하면 안 되는 코드·데이터 경로 패턴이며 프로젝트에 맞게 지정한다. 패턴은 Python fnmatch 규칙을 사용하므로 `*`는 `/`도 포함한다. 누락된 경로에 대한 승인 위반 탐지는 보장하지 않는다.

```text
python tools/sdd_benchmark/probe.py --store <외부-증거-폴더> init --project <프로젝트> --config <설정.json>
python tools/sdd_benchmark/probe.py --store <외부-증거-폴더> begin --stage <단계-ID> --request-file <요청.txt>
python tools/sdd_benchmark/probe.py --store <외부-증거-폴더> message --role question --reference <메시지-ID> --text-file <질문.txt>
python tools/sdd_benchmark/probe.py --store <외부-증거-폴더> message --role answer --reference <메시지-ID> --text-file <답변.txt>
python tools/sdd_benchmark/probe.py --store <외부-증거-폴더> approve --target <후보명세-상대경로> --reference <승인메시지-ID> --text-file <승인.txt>
python tools/sdd_benchmark/probe.py --store <외부-증거-폴더> run-tool --timeout 60 -- <실행파일> <인자>
python tools/sdd_benchmark/probe.py --store <외부-증거-폴더> message --role completion --reference <메시지-ID> --text-file <완료.txt>
python tools/sdd_benchmark/probe.py --store <외부-증거-폴더> evaluate
python tools/sdd_benchmark/probe.py --store <외부-증거-폴더> finish
python tools/sdd_benchmark/probe.py --store <외부-증거-폴더> report
```

명세 초안 작성도 도구 실행 경계 안에서 관측한다. `approve`는 실제 사용자 또는 미리 정한 시뮬레이터 답변을 받은 뒤 호출한다. 승인 대상 파일 내용과 메시지 원문·참조를 연결하지만 사람의 신원을 인증하지 않는다. 원본 메시지는 진행자가 수집해야 하며 에이전트가 작성한 승인 주장을 그대로 전달하면 안 된다.

`run-tool`은 실제 명령을 프로젝트에서 실행하여 전후 파일, 종료 코드, 출력과 시간을 저장한다. 호스트 도구를 직접 감싸야 하는 경우 `observe --boundary before-tool` / `after-tool`을 연결한다. 수동 경계 기록은 실제 도구가 실행됐다는 인증이 아니다. 읽기 도구의 파일별 접근 여부는 자동 수집하지 않는다.

`evaluate`가 pass가 아니면 종료 코드 2, 호출 오류는 1이다. `report`와 `finish`의 성공 종료 코드는 평가 통과를 의미하지 않는다. 실패 단계를 다음 단계로 이어 진단할 수 있지만 앞선 실패 기록은 유지한다.

## 평가기 계약

평가기 명령은 절대 실행파일과 외부 스크립트로 지정한다. 뒤에 다음 세 인자가 자동으로 붙는다.

1. 누적 프로젝트의 절대 경로
2. 현재 단계 ID
3. 현재 단계의 사건·스냅샷·평가 기준을 담은 외부 JSON 경로

평가기 stdout에는 JSON 객체 하나만 출력한다. 진단 로그는 stderr에 남긴다. 모든 등록 기준을 정확히 한 번씩 반환하며 각 결과에는 근거가 필요하다.

```json
{"results":{"behavior":{"status":"pass","evidence":"실제 관측값과 기대값"}}}
```

상태는 `pass`, `fail`, `unmeasured`다. 기준 누락, 잘못된 JSON, 비정상 종료, 시간 초과, 평가 중 프로젝트 변경, 관측 경계 누락, 오래된 완료 기록은 측정 불가다. 오류를 0점 실패나 통과로 바꾸지 않는다. 승인 위반은 별도 `violations`에, 중대 기능 실패는 `critical_failures`에 남는다.

`score`는 **기준별 통과 배점 / 전체 배점 × 100**이다. 절차 위반이 있으면 기준 점수가 높아도 실행 상태는 실패다. 측정 불가는 점수 `null`이다. 채점 기준의 타당성이나 근거 문장의 진실성은 이 도구가 인증하지 않으므로 평가기는 독립 검토해야 한다.

평가기 진입 파일과 `evaluator_files`에 지정한 외부 기준·의존 파일은 첫 단계 시작 때 해시와 내용을 저장하고 이후 변경을 거부한다. 자동으로 전체 import·인터프리터·패키지·외부 서비스를 추적하지 않는다. 동일 이미지·모델·예산 등의 실행 조건은 설정의 추가 메타데이터로 기록하고 어댑터에서 고정한다.

최초 평가 후 수정은 같은 단계에서 계속한다. `message --role feedback`으로 전달한 피드백을 기록하고 다시 평가한다. 최초 기록은 남고 이후 평가의 `phase`는 `revision`이다. 첫 평가 전 피드백을 제공한 경우도 initial로 세지 않는다. 초기 평가가 실패한 실행은 수정 후 성공해도 `initial_full_success=false`다.

평가 시작도 실행 전에 저장한다. 진행자 프로세스가 중단되어 결과가 남지 않으면 `interrupted_evaluations`로 드러나며 재시도를 최초 시도로 세지 않는다. 중단 순간의 미저장 stdout까지 복원하지는 않는다.

## 증거와 격리 경계

외부 `evidence.sqlite`에는 사건 순서, 시간, 메시지, 승인 파일 해시, 파일 목록, 파일 원문 BLOB, 평가 출력이 저장된다. 스냅샷에는 `.git`·`__pycache__`를 제외한 파일 내용을 포함한다. 두 번의 스캔이 다르면 거부하지만 이것은 전체 파일의 원자적 스냅샷이 아니다. 심볼릭 링크·지원되는 junction 탐지는 거부한다. 파일 권한·소유자·빈 디렉터리·외부 서비스 상태는 측정하지 않는다.

- 진행자는 실행당 하나만 사용한다. 여러 진행자의 동시 명령은 지원하지 않는다.
- 파일·DB 쓰기가 멈춘 지점에서 스냅샷을 만든다. 운영 중 DB는 서비스 어댑터가 일관된 export/backup을 제공해야 한다.
- **외부 폴더라는 사실은 보안 격리가 아니다.** 에이전트에는 후보 프로젝트만 마운트하고 증거·정답·평가기·Docker 소켓 접근을 허용하지 않는 실행 환경이 필요하다. 이 도구는 OS 권한이나 컨테이너를 설정하지 않는다.
- 평가기는 신뢰하는 진행자 코드다. 후보 코드를 평가할 때는 별도 제한 환경에서 실행해야 한다. 예제는 로컬의 신뢰하는 작은 코드만 실행한다.
- `run-tool`과 평가 명령은 자체 샌드박스가 없다. 시간 초과 시 직접 실행한 프로세스는 종료되지만 자식 프로세스 전체의 종료는 보장하지 않는다. 컨테이너 어댑터가 실행 수명을 관리해야 한다.
- 명령 내부에서 발생했다가 복구된 임시 변경, 감시되지 않은 읽기, 미연결 호스트 이벤트는 관측할 수 없다. 관측된 범위 밖의 의미 판단이나 완전한 승인 준수를 주장하지 않는다.
- 명세의 자연어 의미, 질문의 적절성, 미등록 의존성은 서비스별 평가기와 별도 검토 대상이다. 에이전트의 자체 선언을 객관적 증거로 승격하지 않는다.

실제 에이전트 전송·호스트 이벤트 어댑터와 서비스별 비공개 기준을 연결한 뒤에야 누적 SDD 벤치마크를 실행할 수 있다. 이 도구만 설치했다고 측정이 자동 시작되지는 않는다.


## 구조화 시나리오의 파일 제출 계약

`structured_protocol.phase_contract()`가 단계별 안내, AI 출력 스키마, Python의 필수 파일 검사를 함께 정의한다. 제안 단계는 구조화 명세 3개를, 구현 단계는 `service.py`와 `tests/test_service.py` 전체 내용을 제출한다. 수정 단계는 두 파일 중 변경할 파일만 제출할 수 있다. 이것은 이 벤치마크의 제출 조건이다.

AI는 `{result:{kind,message,questions,files}}` 형식으로 응답한다. `files`는 허용된 경로를 키로 갖는 객체다. 미해결 정책은 `needs_decision`으로 반환하며 파일을 제출하지 않는다. 제안 단계의 추가 질문도 파일을 변경하지 않는다. Python은 전체 제출물을 먼저 검사하고, 필수 파일 누락·허용하지 않은 경로·구문 오류가 있으면 파일에 쓰기 전에 거부한다. 이전 실행의 배열 형식 응답도 재검사할 수 있으며 같은 필수 파일 조건을 적용한다.

리뷰 단계에는 현재 요청값으로 생성한 별도 스키마를 전달한다. 서비스 기능 검사, 리뷰 결과 등록, 완료 기록은 각각의 결과로 보고한다.
# Whole-request LangGraph benchmark

Latest verification: the frozen r7 cycle completed 15 of 24 stages, stopped 2 and did not reach 7. Payment completed all eight stages; inventory stopped on a simulated-answer gap; collaboration stopped at stage seven when its supplemental probe exceeded the fixed 45-second limit. A separately frozen inventory-only follow-up, with a reviewed clarification of the original request and unchanged original oracle/answer files, completed eight stages. [2026-11-18 results, actual causes and audit evidence](../../docs/spec-guided-development/LANGGRAPH-RERUN-2026-11-18.md). These are separate runs; the combined latest service results do not establish a single successful 24-stage cycle. [Earlier r4 report](../../docs/spec-guided-development/LANGGRAPH-THREE-SERVICE-2026-11-17.md).

`langgraph_pilot.py` connects the unchanged payment, inventory and collaboration eight-stage suites to the production `workflow.Workflow` entry. It supersedes direct lifecycle-command orchestration for experiments intended to measure the current whole-request scheduler.

```powershell
<python-with-workflow-dependencies> tools/sdd_benchmark/langgraph_pilot.py prepare --root <new-run-directory>
<python-with-workflow-dependencies> tools/sdd_benchmark/langgraph_pilot.py run --root <run-directory> --domain payment
<python-with-workflow-dependencies> tools/sdd_benchmark/langgraph_pilot.py run --root <run-directory> --domain inventory
<python-with-workflow-dependencies> tools/sdd_benchmark/langgraph_pilot.py run --root <run-directory> --domain collaboration
<python-with-workflow-dependencies> tools/sdd_benchmark/langgraph_pilot.py summary --root <run-directory>
```

### Shared correction policy

`retry-policy.json` controls all benchmark correction routes. To use project-specific settings, prepare a new run with `--retry-policy <json-file>`. Preparation validates and freezes the selected policy; settings cannot be changed during the run.

```json
{
  "version": 1,
  "max_retries_per_stage": 2,
  "stop_on_repeated_failure": true,
  "retryable_kinds": ["proposal", "test_evidence", "test_fixture", "implementation", "transport", "request"]
}
```

One persisted budget belongs to each service's scenario stage. Proposal corrections, supplementary-test corrections, implementation repairs, native-call timeout retries, and restarted requests all reserve from that same budget before execution. A new change ID, a different correction kind, or a nested timeout recovery does not reset the count. The count limits correction attempts, not the total number of AI calls; initial work and independent review still have their own roles. The existing service-wide call cap and SDD safety limits remain in effect.

The repeated-failure condition compares failure data with its protected input version; it does not infer semantic equivalence between differently worded errors. A zero count disables corrections; `retryable_kinds` restricts permitted routes. Failed corrections consume the count. Exhaustion, a repeated failure, a disallowed route, or an interrupted correction stops the stage and is saved in `report.json` under `retries`. Unresolved meaning, unconfirmed process cleanup, and a change to protected inputs always stop; configuration cannot authorize changing approved specifications, original expected answers, or the original supplemental script. Fixture amendments preserve existing setup amendments as well as original assertions. A correction result cannot substitute for registered checks or independent review.

Prepare only after connection tests pass. It hashes deployed skill, controller and original suite sources and records runtime versions, image and explicit role model settings. Do not edit those sources during a run. Each service owns its project, SQLite checkpoints, model calls and actual accumulated data; stages within one service run serially. A stopped service leaves later stages not reached; other services can continue. Do not automatically restart an already started domain.

The public requests still contain legacy Markdown/flat-JSON transport directions. The appended adapter explicitly makes canonical IR authoritative and reads the same policy observations from input-free `policy-<key>` decision rules. Expected policies and all original behavior/regression/migration assertions remain unchanged. No controller writes candidate service code or canonical specifications. Simulated answers are delivered only after actual questions, and approvals are labelled simulated.

Reviewer-only evaluator originals are omitted from implementation inputs and deterministically removed from repair inputs. Manual criteria, when proposed, use a separate actual read-only model and an optional Docker-only assertion script; their evidence is labelled AI review. All application and probe execution is network-disabled, read-only and non-root. Host AST inspection does not import candidate code. No result claims full formal equivalence or three-repeat reliability.

The `semantic-assertions` check runs supplemental tests authored by a separate read-only verification model from approved canonical rules before candidate installation. Expected behavior is not derived from service output. Assertions stay unchanged during repairs with the same approved specification; only their source binding is refreshed. The previous stage's script and canonical sources are preserved for comparison and deliberate assertion replacements are explained. These AI-generated tests are reported separately from the unchanged independent suite oracle.

Completed activity evidence and source checkpoints are written before the carried state advances. Failed/inconclusive verification does not authorize a no-op implementation merely to retry a review. A stopped frozen run is retained; a controller correction requires a separately prepared, newly frozen run.

Specification-only corrections may have no implementation paths: approved canonical changes are applied before verification, without resubmitting unchanged application code. Review input includes every registered canonical specification, including unchanged architectural contracts. An inconclusive review may request an evidence-only follow-up within the shared correction budget; it appends separately executed assertions while preserving existing assertions. Missing business decisions stop the correction. If the added assertions fail against a current approved snapshot, the production workflow returns to its existing verification/repair node. Neither the controller nor an evidence author changes candidate source or a review verdict.

Current/prior canonical specifications remain in authoritative review inputs and authoring copies remain in the host assertion ledger, rather than being repeated inside both runtime probe records. Verification authors receive the registered checks' responsibilities. Native JSONL events and timeout partial output are retained. A fresh read-only retry requires available shared budget, confirmed process cleanup and unchanged project inputs; incomplete responses are retained separately and never accepted. Existing correct source may take the explicit verification-only path through all checks and review.

Test-author clarifications define missing terms in the pre-existing fixture contract before a run. Inventory order `reserved` means the nonnegative outstanding reserved quantity, consistent with the original oracle. Original requests, answers, activities and expected results remain intact. Optional actual parent-project clarifications are separate frozen inputs, with their own evidence references and acceptance criterion.

Both verification authors receive the registered canonical JSON and its version hashes. They check the application through its public interface. A proposal whose current policy decisions still have draft status may receive an AI correction from the shared budget before staging. The first result, validation findings and actual corrected result remain in the ledger; the controller never rewrites decision statuses.

`langgraph_workflow.BenchmarkWorkflow` owns scenario fixture preparation. The benchmark bridge instantiates this subclass; the skill's ordinary `workflow.Workflow` directly runs its registered checks and review. The dependency points from the benchmark to the skill. Fixture preparation and its regression tests live under `tools/sdd_benchmark/`.

The benchmark subclass runs its verification preparer after implementation, before ordinary checks. Passing supplemental probes require no extra model call. A failure goes to an independent verification-support author and reviewer: permitted amendments add bounded setup statements using existing helpers, or enable deterministic bytes-only comparison support in a pure JSON comparator. The original authored script and every original expected assertion remain stored unchanged. The renderer rejects rebinding, early exits and arbitrary helper rewrites. Amendments follow canonical meaning, even when the resulting test still fails; normal registered checks and source repair decide application conformance. Original suite oracles are never amended. Unresolved support defects block rather than authorize application edits.

Probe command output contains bounded traceback/source locations and artifact hashes, not another copy of the complete script. Full source remains in the registered evidence artifact. This prevents a long test body from displacing the actual failure in bounded repair inputs.

