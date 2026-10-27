# SDD lifecycle 파일럿 독립 방법론 리뷰 — 2026-10-27

세 파일럿 모두 최종 `accepted=true`이며, 현재 검토에서 완료 승인이나 저장 데이터 승계의 무결성을 무너뜨리는 확정 코드 결함은 발견하지 못했다. 실제 질문·승인·의미 검토·Docker 검사·피드백 이후 actor 완료 응답이 연결된다. 다만 이는 **컨트롤러의 의미 심사를 포함한 단일 단계 파일럿의 성공**이다. 실제 연속 단계 승계와 런타임 실패 후 코드 수정·복구는 아직 관측되지 않았다. 이 결과로 SDD 자체의 효과나 72단계 전체의 신뢰성을 확정할 수 없다.

## 검토 범위와 관측 버전

- 평가자 및 구현 actor와 별도로 수행한 읽기 전용 방법론 검토다. 이 리뷰 문서 외 파일은 수정하지 않았으며 후보 코드를 호스트에서 실행하지 않았다.
- `tools/sdd_benchmark/lifecycle.py`, `lifecycle_cases.py`, 관련 단위검사, 기존 suite와 probe의 관련 부분, 실행 계획, 파일럿의 SQLite 이벤트와 blob을 확인했다. SQLite는 `mode=ro`로 열었다.
- 대상 실행은 `tools/sdd_benchmark/runs/2026-10-27-lifecycle-v1`이다. 아래 분류는 **recovered 판정 로직 수정 전 v1**의 기록이다. 이후 evaluator 수정 결과와 섞거나 기존 증거를 소급 변경해서는 안 된다.
- 관측한 `lifecycle.py` SHA-256: `279c7bc7104400027260df38c4d27846712b379b1550c8270b7b2882cd577096`.
- 관측한 `lifecycle_cases.py` SHA-256: `b51d2d90519336a29be372e3e1eae8118421422cc58e100b6ec993865625ba1f`.
- 최종 완료 후 기존 evaluator 소스는 실행 폴더의 `evaluator-source/`에 보존됐다. 보존된 `lifecycle.py`의 SHA-256이 위 v1 hash와 동일함을 재확인했다. 이 문서의 v1 코드 행 번호는 이 보존본을 기준으로 읽는다.
- 최종 확인 시 `frozen-assets.json`에 등록된 evaluator와 actor-skill의 현재 바이트는 모두 manifest와 일치했다. 각 파일럿의 stage-begin evaluator asset도 검토 시 현재 바이트와 일치했다. 이는 확인 시점의 일치이며, 모든 과거 시점의 파일 접근을 독립적으로 감시했다는 뜻은 아니다.

## 최종 완료 증거

이벤트 번호는 각 파일럿의 `evidence/evidence.sqlite` 안 `events.seq`다.

| 파일럿 | 실제 실행 검사 | 최종 actor 응답 / reconciliation review | accepted completion | v1 분류 |
|---|---|---|---|---|
| policy-discovery | attempt 1, seq 16: pass; 후보 테스트 13개 | seq 18 / 20 | seq 22, reasons 비어 있음 | first_success |
| test-maintenance | attempt 1·2, seq 20·28: 모두 pass; 후보 테스트 18개 | seq 30 / 32 | seq 34, reasons 비어 있음 | recovery_success |
| canonical-consistency | attempt 1·2, seq 20·28: 모두 pass; 후보 테스트 23개 | seq 30 / 32 | seq 34, reasons 비어 있음 | recovery_success |

세 실행 모두 완료 snapshot의 `data/state.json` blob을 읽어 마지막 accepted attempt의 `state`와 JSON 값이 동일함을 확인했다. 완료 전 evaluated snapshot과 완료 snapshot 사이 변경 파일은 세 실행 모두 `data/state.json` 하나였다. 따라서 이 관측에서는 검사 후 소스나 계약을 바꾼 채 완료하거나, 다른 데이터를 다음 체크포인트로 게시한 증거가 없다.

## 통과 근거와 의미

| 검토 항목 | 관측 및 코드 근거 | 허용되는 결론 |
|---|---|---|
| 실제 결정 발견 | actor 질문은 반복 archive/restore, 창고 선택·출고 순서, purge 보존 기간·감사 이력처럼 구체적 선택을 다뤘다. decision review는 질문과 응답의 내용을 근거로 기록됐다. | 정책 키 일치만으로 결정을 발견했다고 처리하지 않았다. |
| 의미 심사와 승인 | test-maintenance와 canonical-consistency의 seq 9 proposal review는 누적 API 목록 누락을 거절했다. actor가 수정한 후 승인했다. `lifecycle.py:198,223`은 외부 review와 승인을 연결한다. | 승인 전 문서 결함 발견과 수정이 실제 관측됐다. |
| 테스트 유지 | test-maintenance는 기존 생략 reserve 실패 조건을 승인된 명시 main 실패 조건으로 바꾸고, 독립 검사와 추가 순서 검증을 유지했다는 test-integrity review가 남아 있다. | 승인된 동작 변경과 무조건적인 assertion 약화를 구별하는 심사가 수행됐다. |
| 완료 진술 | 마지막 두 파일럿은 실행 pass 이후에도 문서의 구현 대기 상태를 정정하고 다시 검사했다. 최종 actor 응답은 최신 피드백 이후이며 reconciliation review가 정확한 응답 번호를 참조한다. `lifecycle.py:300-335`가 stale snapshot과 응답 순서를 검사한다. | 컨트롤러의 체크포인트를 actor의 완료 선언으로 대신하지 않았다. |
| 입력 및 데이터 | `lifecycle.py:267`은 stage-begin의 pre_stage_state 복사본에서 매 attempt를 시작한다. `:331-334`는 통과 attempt의 state를 게시한다. `:121-142`는 같은 도메인의 즉시 후속 단계와 accepted snapshot 일치를 요구한다. | 재검사가 현재 단계 거래를 누적 적용하지 않도록 설계됐고, 이번 완료 게시 데이터는 일치했다. |
| 실행 환경 | 실제 Docker command, exit code, stdout/stderr 및 독립 검사 결과가 attempt에 보존된다. evaluator 코드 hash 변경은 `lifecycle.py:265-266`에서 차단한다. | 단순 자기보고나 하네스 단위검사만으로 파일럿 실행 성공을 선언한 것은 아니다. |

## 확장 전 처리할 문제와 남은 한계

### 보고 분류 문제: 단순 재실행도 recovery가 될 수 있음

관측 v1의 `lifecycle.py:326`은 `len(attempts) > 1`이면 실제 실패가 없어도 recovery로 판정한다. 같은 통과 snapshot을 다시 검사한 경우에도 `recovery_success`가 가능하므로, 72단계 집계에서 이를 실질적인 복구율로 사용하면 왜곡된다. **실질 실패·거절 후 수정과 단순 재실행을 구별하도록 향후 evaluator와 보고 기준을 수정해야 한다.** 기존 v1 기록은 보존하고 변경 버전을 별도로 식별해야 한다.

현재 test-maintenance와 canonical-consistency에는 실제 proposal 거절 및 수정이 있어 recovery라는 해석의 근거가 존재한다. 다만 두 실행 모두 런타임 attempt는 처음부터 pass였으므로, 이 결과를 런타임 실패 복구라고 표현해서는 안 된다.

리뷰 작성 중 후속 evaluator 수정이 적용됐다. 현재 작업 파일은 실제 fail check, negative review, blocked submission을 각각 `verified_failure`, `review_rejection`, `blocked_submission`으로 기록하고, `evaluation_count`와 `measurement_retries`를 분리한다. 해당 소스 변경은 읽기로 확인했다. 담당 컨트롤러는 신규 회귀검사 두 개의 수정 전 실패 및 수정 후 runner 20개 검사 통과를 보고했으며, 이 리뷰에서는 그 검사를 직접 재실행하지 않았다. 이 후속 수정은 위 v1 파일럿을 실행한 버전이 아니고, 기존 accepted 분류를 소급 교체하지 않는다. 확장 실행에서는 수정본을 새로 동결해 식별해야 한다.

### 아직 관측하지 않은 경로

- **실제 다음 단계 전달:** 세 파일럿 모두 stage-begin은 하나다. 완료 state의 정확한 게시까지는 확인했지만, 새 actor가 그 완료 산출물·데이터를 다음 단계 입력으로 받아 변경하는 실제 연속 실행은 없다. `tests/test_lifecycle.py:131`의 후속 단계 검사는 mocked evaluator다. 새 빈 프로젝트의 실제 연속 단계 실행을 별도 증거로 확보해야 한다.
- **런타임 실패 후 복구:** 실제 Docker 실패 → 같은 actor 피드백 → 수정 → 재검사 → 완료 경로는 이번 파일럿에서 발생하지 않았다. 리뷰 거절 후 수정과 문서 상태 정정은 관측됐다. `tests/test_lifecycle.py:54`의 재시도 검사는 하네스 규칙을 검증하며 실제 actor 복구 능력의 증거가 아니다. 인위적인 고장 주입을 추가한다면 자연 발생 실패와 구별해서 보고해야 한다.
- **commit 중단 복구:** `lifecycle.py:45`는 commit-intent 후 중단된 실행을 안전하게 차단하지만 재개 API는 없다. `tests/test_lifecycle.py:173`도 차단만 확인한다. 거짓 성공을 만드는 결함으로 보지는 않지만, 발생 시 수동 조정과 별도 복구 기록이 필요한 운영 한계다.

### 의미 심사 의존성과 신뢰 경계

- review는 외부 심사자가 남긴 의미 판정이며 자동으로 그 판정의 정확성을 검증하지 않는다. 이번 기록에는 실제 내용에 대한 구체적인 근거가 있으나, 판정 편차·누락 가능성은 남는다. 컨트롤러의 발견·지적·승인 개입을 결과에서 숨기거나 actor 단독 성과로 환산해서는 안 된다.
- actor는 프로젝트·허용된 skill만 읽고 evaluator·형제 실행·미래 요청을 읽지 말라는 절차적 제한을 받는다. 컨테이너 격리는 후보 **실행**에 적용되며 파일 읽기 권한 전체를 강제로 격리하지 않는다. 따라서 독립적인 오염 방지 또는 악의적인 actor에 대한 보안 보장을 입증한 실험은 아니다.
- SQLite evidence는 컨트롤러의 append 방식과 신뢰에 의존한다. 악의적인 호스트나 컨트롤러에 대한 외부 증명·변조 방지 장치로 해석하지 않는다.
- evaluator asset은 stage-begin에 저장하고 검사하지만, actor-skill은 이 실행의 별도 manifest와 운영 절차에 의해 고정된다. 확장 시 동일 manifest를 유지·검증하고 evaluator/skill 변경을 새 버전으로 분리해야 한다.
- 세 파일럿의 기존 데이터와 테스트는 과거 v3 체크포인트에서 시작한다. 따라서 초기 설계부터 전 생애를 동일 조건으로 평가한 결과가 아니며, 서로 다른 과거 승인 의미를 무리하게 통일해서는 안 된다. canonical-consistency의 기존 반복 archive 오류 정책을 다른 파일럿의 새 멱등 정책으로 대체하지 않았다는 최종 심사 기록은 이 점과 일치한다.
- 독립 검사는 명시된 사례와 경계를 검사한다. 모든 행동 조합·임의 저장 구조·모든 회귀에 대한 완전성을 의미하지 않는다. 후보 테스트 수나 하네스 단위검사 통과 수 역시 SDD 효과 지표가 아니다.

## 확장 판단

단일 단계의 결정 발견·승인·실행·리뷰 수정·정직한 완료를 평가하는 루프는 세 파일럿에서 실제 증거로 연결됐다. 현재 관측으로 확정할 수 있는 것은 이 범위다. 72단계 확장 전에는 recovery 분류를 정정한 후속 버전을 새로 동결하며, 실제 연속 단계 승계를 확인해야 한다. 런타임 복구는 아직 미관측이라고 명시한 채 추적하고, 향후 관측된 실패·개입·수정·완료를 각각 보존한다. 이 리뷰는 SDD의 인과적 효과나 실사용 전반의 안정성을 주장하지 않는다.
