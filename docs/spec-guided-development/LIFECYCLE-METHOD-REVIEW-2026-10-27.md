# SDD lifecycle v2 독립 방법론·증거 리뷰

완료된 **72/72단계에서 증거 연결을 무너뜨리는 불일치는 발견하지 못했다.** SQLite 원장 직접 집계와 최종 `aggregate.json` 모두 최초 성공 65, 복구 성공 7이며 진행 중 단계는 없다. 마지막 `inventory-r3 / inventory:8`의 attempt 151 → feedback 152 → actor completion 153 → reconciliation review 155 → accepted completion 157도 별도로 재확인했다. 이 결과는 **고정된 과제·SDD 스킬·명시적 승인 절차·컨트롤러 의미 심사를 함께 적용한 조건**의 관측이며, SDD 단독 효과를 증명하지 않는다.

검토는 `lifecycle.py`, `lifecycle_cases.py`, 관련 단위검사, 실행 계획, v2 프롬프트·manifest, 9개 실행의 SQLite 이벤트와 blob을 대상으로 했다. DB는 모두 `mode=ro`로 열었고 후보 코드를 import하거나 실행하지 않았다. 최종 원장 이벤트는 1,470개다. 이 보고서 외 하네스·실행·스킬을 수정하지 않았다. 단위검사는 소스를 검토했으며 이 리뷰에서 재실행하지 않았다.

| 검증 대상 | 직접 확인한 결과 |
|---|---|
| 분류 | 완료 72개를 실패 check·거절 review·차단 제출에서 재산출해 기록과 전부 일치했다. 단순 평가 횟수 증가는 복구가 아니다. |
| 승인·현재 파일 | 최신 승인 문서 hash 또는 승인 이후 현재 문서의 의미 동일성 review가 유효했다. semantic/test-integrity/reconciliation review도 완료 전 평가 snapshot과 일치했다. |
| 실제 피드백 뒤 완료 | 최종 attempt → 해당 feedback → actor completion → 해당 actor 응답을 참조한 reconciliation review → accepted completion 순서가 72개 모두 성립했다. 컨트롤러 완료 문장만으로 대체하지 않았다. |
| 게시 상태 | 완료 snapshot의 `data/state.json` blob을 JSON으로 읽은 값이 accepted attempt의 `state`와 72개 모두 같았다. 평가 후 게시 사이에 다른 후보 파일은 변경되지 않았다. |
| 연속 단계 | 63개 후속 stage-begin snapshot이 직전 accepted completion과 같았다. 각 pre_stage_state도 해당 snapshot의 저장 데이터와 일치했다. 마지막 단계의 시작 연결도 포함한다. |
| blob·동결 자산 | 확인한 471개 blob의 SHA-256이 키와 일치했다. manifest의 19개 파일과 모든 stage-begin evaluator 자산이 현재 바이트와 일치했다. |
| 실행 기록 | 확인 시점의 독립 검사·후보 테스트 명령 총 965개가 `docker run`으로 기록됐다. 후보 테스트와 독립 호출 모두 네트워크 차단·읽기 전용 bind mount·비특권 사용자·자원 제한을 사용하는 코드다. |

`lifecycle.py`의 v2 SHA-256은 `41b065da55c106b5bdff936fc656f5d9d0d29751baf582a24f924c3e7a0fbd34`이며 v2 보존 소스와 같다. `lifecycle_cases.py`는 `b51d2d90519336a29be372e3e1eae8118421422cc58e100b6ec993865625ba1f`다. hash 일치는 확인 시점의 사실이며 전 기간에 대한 외부 파일 감시를 의미하지 않는다.

분류는 아래 사례처럼 해석해야 한다. 이벤트 번호는 각 실행의 `evidence/evidence.sqlite`에서 독립적이다.

| 사례 | 증거와 올바른 해석 |
|---|---|
| collaboration-r1:2 | proposal 거절 seq24, 문법 결함 semantic 거절 seq32, 실제 Docker `SyntaxError` 실패 seq35 뒤 복구. 실행 실패와 리뷰 거절이 함께 있는 사례다. |
| inventory-r2:7 | seq130에서 후보 cancellation 테스트의 `0 != -6` 실패. seq134/135는 다중 창고 승인 계약에 맞게 창고별 allocations를 사용하는 기대값 수정과 기존 보존 assertion 유지를 심사했다. seq137은 pass다. 실제 실행 실패 복구이지만 서비스 동작 결함 수정으로 표현해서는 안 된다. |
| inventory-r1:8, payment-r1:6·8, payment-r3:2·6 | `review_rejection`에 따른 복구이며 런타임 실패 복구와 분리한다. |
| collaboration-r2:4, payment-r2:6 | 평가를 두 번 했지만 실제 실패·거절·차단이 없어 `first_success`다. 통과 재검사를 복구로 세던 v1 결함이 이 기록에서는 재현되지 않는다. |

v2 분류 코드는 실제 fail check, negative review, blocked submission을 각각 이유로 보존하며 측정 불가 재시도와 평가 횟수를 따로 기록한다. `test_passing_recheck_is_not_recovery`, `test_unmeasured_retry_is_distinct_from_verified_failure`가 해당 구별을 검사한다. 하네스 검사는 모의 evaluator/Docker를 사용하므로 자체로 실제 actor 수행의 증거는 아니다. 이번 실제 연속 수행 증거는 위 SQLite 원장에서 확인했다.

보고 시 다음 한계를 유지해야 한다.

- 결정 발견·문서 의미·정당한 테스트 변경·완료 진술의 정확성은 컨트롤러가 외부 review로 판정한다. 코드가 증명하는 것은 그 판정과 현재 hash·승인·응답 순서의 연결이다. review 내용의 참 자체를 자동 증명하지 않는다. 이 리뷰도 72단계 전체 계약을 새로 의미 재심사한 것은 아니다.
- actor 프롬프트는 스킬 외에도 승인 선행, canonical 문서 소유자, 수정 제출 형식, 실제 피드백 후 완료를 상세히 지시한다. root의 지적·승인·재검사 개입을 숨기거나 actor의 무지원 성과로 환산하지 않는다. no-skill 대조군이 없어 스킬의 인과적 기여·우월성·일반 성공률을 추정할 수 없다.
- actor 읽기 범위는 절차적 제한이다. Docker는 후보 실행을 격리하지만 actor가 숨은 평가 파일을 읽지 못하도록 OS 권한을 분리한 실험은 아니다. 기록된 실행 경로와 이 리뷰 자체에서는 호스트 후보 실행이 없지만 모든 호스트 행위를 외부 감시한 보장은 아니다.
- 같은 도메인의 8단계는 파일·데이터를 승계하므로 72개의 독립 표본이 아니다. 고정 사례의 통과는 임의 입력·모든 회귀·실서비스 안정성을 보장하지 않는다. 테스트 개수도 효과 크기가 아니다.
- SQLite는 신뢰된 단일 컨트롤러의 append 절차와 quiescent writer 전제에 의존한다. 악의적인 호스트 변조를 막는 외부 증명은 아니다. commit-intent 중단 시 차단하지만 자동 복구 API는 없어 수동 조정이 필요하다.
- v1 파일럿 보존본의 `lifecycle.py` hash는 기존 리뷰와 같은 `279c7bc7104400027260df38c4d27846712b379b1550c8270b7b2882cd577096`이다. v1의 알려진 분류 결함과 당시 기록을 v2로 소급 덮어쓰지 않는다. 이전 v3도 이 리뷰에서 수정하지 않았으며 v3 전체의 과거 대비 불변성을 새 기준 없이 독립 증명했다고 주장하지 않는다.

실행 계획의 실제 연속 승계와 피드백 뒤 복구는 72단계 완료 원장에서 관측됐다. 최종 재검증에서는 1,470개 이벤트, 471개 blob, 965개 기록된 Docker 검사 명령 및 manifest 19개 파일을 확인했으며 최종 집계와 원장이 일치했다. 리뷰 도중 정적 집계가 원장보다 뒤처진 시점은 있었으나 최종 집계 재생성으로 해소됐다. 별도의 결제 탐색 검사 결과는 동결된 72단계 분류나 위 명령 수에 합산하지 않는다.
