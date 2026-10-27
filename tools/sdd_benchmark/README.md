# SDD 누적 시나리오 측정 프로브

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
