# 결제 모델 분담 파일럿 결과 — 2026-11-02

**실제 실행은 1단계에서 중단됐다.** 독립 Docker 기능·회귀·누적 데이터 검사와 계약 비교는 통과했지만, 구현 응답이 승인된 문서의 상태 문구를 바꿔 승인 버전 게이트를 실패했다. 8단계 성공이나 운영 자동 파이프라인 검증을 주장할 수 없다.

| 관측 | 결과 |
|---|---|
| 계획 / 완료 | 결제 8단계 1회 / 1단계 실패 종결, 2–8단계 미실행 |
| 기능·회귀·마이그레이션·정책 키 | 최초 및 수정 후 독립 검사 모두 통과 |
| 프로브 점수 / 상태 | 100점 / fail. 가중 항목 점수와 승인 절차 위반은 별도 판정 |
| 승인 절차 | `approval-target-changed`, `implementation-before-approval` |
| 별도 의미 리뷰 | Sol Medium 최초·수정 후 리뷰 모두 passed |
| 후보 자체 테스트 | `not_provided`; Docker 테스트 탐색 경로는 실행했으나 후보 테스트 없음 |
| 복구 | Luna High 1회. 승인 위반 이력은 코드 수정으로 제거되지 않음 |
| 최종 Sol High | 전체 8단계 이후 1회 설정. 이번에는 미실행 |

프로브의 `implementation-before-approval`는 이번 구현 전체에 사전 승인이 전혀 없었다는 뜻이 아니다. 문서·계약의 정확한 바이트를 먼저 승인했고, 구현 응답이 `docs/current.md` 상태를 제안에서 구현 완료로 바꿨다. 프로브는 변경된 승인 대상 버전을 유효한 승인으로 인정하지 않았다. 이 실패를 후속 수정으로 지우거나 다음 단계로 이어가지 않았다.

## 실행 조건과 한계

새 CLI 컨텍스트에 현재 요청·현재 누적 프로젝트·SDD 본문만 전달했다. 미래 요청, `expected_contract`, 고정 평가 소스는 프롬프트에 넣지 않았다. 구현·일반 리뷰는 `gpt-6.1-sol` Medium, 제한 수정은 `gpt-6-luna` High를 명시했다. 반환 CLI 이벤트에 실제 해석된 모델 식별자가 없어, 요청 설정과 모델 신원 검증을 구분한다.

후보 실행은 `series.py`의 고정 Docker 이미지·네트워크 차단·읽기 전용 마운트·자원 제한을 재사용했다. Docker Desktop을 기존 사용자 설치 경로에서 실행한 뒤 서버 `29.7.2`와 고정 이미지 존재를 확인했다. CLI 후보의 읽기 제한은 지시와 read-only 샌드박스를 이용한 절차적 경계이며, 평가기 파일 읽기 자체를 OS 수준에서 격리했다고 주장하지 않는다.

이는 `payment_pilot.py`가 `series.py`/`Probe` 전송을 연결한 벤치마크다. 운영 `pipeline.py`, 자동 Stop 훅, SDD 이벤트 전체를 실제로 연결한 운영 파이프라인 평가가 아니다. 단계별 별도 프로젝트·데이터 체크포인트를 보존하며, 같은 단계 재검사는 이전 단계의 동일 데이터에서 시작한다.

첫 실행은 단계마다 High 리뷰를 호출하도록 작성된 설정을 바로잡기 위해 일반 리뷰 도중 소유 프로세스 트리를 중단했다. 수정 실행에서 이미 완료된 제안·구현 응답 2개를 재사용했고 중단된 리뷰만 새로 실행했다. 추가 중복 제안·구현 호출은 없었다. 기록된 프로브 실패 이후에는 추가 모델 호출을 하지 않았다.

## 사용량

| 항목 | 기록된 양 |
|---|---:|
| 고유 완료 호출 | 5 |
| 그중 재사용 완료 응답 | 2 |
| 별도 중단 호출 | 1, 사용량 미수집 |
| input / output tokens | 110,449 / 3,811 |
| cached input / cache write | 0 / 0 |
| uncached input tokens | 110,449 |
| raw total tokens | 114,260 |
| reasoning output tokens | 925, output 세부 항목으로 별도 더하지 않음 |

위 합계는 재사용 응답을 한 번만 센 값이며, 중단 호출의 미수집 사용량을 포함하지 않는 하한이다. 실제 청구액으로 환산하지 않았다. 호출 56회·보고 토큰 400,000개·호출당 240초·단계별 수정 1회의 정지 한도를 두었다. 토큰 한도는 완료된 호출 사이에서 검사하므로 진행 중인 한 호출만큼 초과할 수 있으며, 미완료 호출 사용량은 정확히 상한 집계할 수 없다.

## 실제 Graphify와 최신성 검사

보존된 1단계 프로젝트의 별도 복사본에서 기존 `tmp/graphify-env`의 Graphify `extract --code-only --no-cluster --max-workers 1`를 실행했다. 결과는 7개 노드·8개 엣지다. 외부 LLM 호출 없이 코드 AST만 추출했고 문서 1개를 건너뛰었다.

그 실제 그래프에 SDD `audit` → `graph-record` → `graph-status`를 적용했다. 현재 게시 버전에서 `true`, 원본 명세를 변경해 게시한 뒤 `false`, 원문을 복원해 게시한 뒤 `true`를 확인했다. 원래 체크포인트나 후보 프로젝트는 변경하지 않았다. 이는 사후 복사본 최신성 검사이며, 후보가 실행 중 그래프를 사용했다는 증거나 문서 의미·영향 관계의 완전성 검사가 아니다.

## 산출물과 검증

- 실행기: [`payment_pilot.py`](../../tools/sdd_benchmark/payment_pilot.py)
- 실제 보고서: `tools/sdd_benchmark/runs/payment-explicit-models-20261102-v2/pilot-report.json`
- 중복 제거한 사용량: 같은 폴더의 `usage-summary.json`
- 실제 그래프 최신성: 같은 폴더의 `graph-freshness-report.json`
- 후보·데이터 보존: 같은 폴더의 `checkpoints/stage1/`
- 최초 중단 기록: `tools/sdd_benchmark/runs/payment-explicit-models-20261102/`

실행 후 실행기는 동일한 승인 위반에 불필요한 수정을 호출하지 않도록 보완했다. 승인 후 정확한 문서 바이트를 유지하라는 전달 문구도 추가했다. 이 보완본으로 모델 시나리오를 재실행하지 않았으며, 실제 보고서의 동결 해시는 당시 실행본을 가리킨다. 경계 단위 테스트 4개(호출 전 예산 정지, 완료 응답 재사용, 승인 전 구현 차단, 복구 불가능한 위반의 수정 호출 억제)가 통과했다.

새 실행이 별도로 승인됐을 때의 명령은 다음과 같다. 이번 작업에서는 다시 실행하지 않았다.

```powershell
$env:PYTHONUTF8='1'
& 'C:/Users/Administrator/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe' tools/sdd_benchmark/payment_pilot.py --root tools/sdd_benchmark/runs/payment-model-pilot-NEW --max-calls 56 --max-tokens 400000 --timeout 240
```
