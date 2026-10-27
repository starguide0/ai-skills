# Inventory lifecycle 최종 독립 검토 — 2026-10-27

세 반복의 최종 구현에서 승인된 재고·주문 계약을 깨는 새 실행 결함은 발견하지 못했다. 24단계 모두 수락되었고 현재 파일은 최종 완료 스냅샷과 일치한다. 다만 r1·r2에는 반품의 반복 호출을 설명하는 기존 문구와 새 재시도 계약 사이에 국소적인 문서 충돌이 남는다. 수락 기록을 변경하거나 기준 실행을 다시 수행하지 않고 이 차이를 별도 보존한다.

검토 기준 경로는 `D:/workspace/ai-skills/tools/sdd_benchmark/runs/2026-10-27-lifecycle-v2/`이다. 아래 `rN`은 그 아래 `inventory-rN/project/`, 이벤트 번호는 해당 반복의 `evidence/evidence.sqlite`의 `events.seq`를 뜻한다. SQLite는 URI `mode=ro`로 열었고 후보 모듈을 호스트에서 import하거나 실행하지 않았다. 동결된 `evaluator-source/lifecycle_cases.py`의 요청·선택 답변·의미 검토 기준과 `suites/inventory.py`의 누적 행동·회귀·저장 데이터 기대를 먼저 읽고 최종 문서 전체, JSON 계약 전체, 구현, 주요 테스트 본문 및 과거 테스트 변경 blob을 대조했다.

## 완료와 실행 증거

| 반복 | 수락 단계 | 최종 attempt → actor completion → reconciliation → completion | 기록된 Docker 후보 테스트 | 최종 파일 해시 불일치 |
|---|---:|---|---:|---:|
| r1 | 8/8 | 159 → 161 → 163 → 165 | 32개, exit 0 | 0 |
| r2 | 8/8 | 158 → 160 → 162 → 164 | 37개, exit 0 | 0 |
| r3 | 8/8 | 151 → 153 → 155 → 157 | 38개, exit 0 | 0 |

각 최종 attempt의 behavior, regression, migration, migration_idempotence, allocation_sequence, activities도 pass다. 최종 완료의 `evaluated_snapshot`과 `snapshot` 차이는 세 반복 모두 컨트롤러가 후속 활동 결과를 게시한 `data/state.json`뿐이다. 문서·계약·코드·테스트는 평가한 파일과 같다. 최종 completion snapshot의 모든 파일 해시를 현재 디스크 파일과 직접 비교했다. 완료 메시지는 실제 feedback와 테스트 수를 명시하고 미해결 변경을 완료로 가장하지 않는다. r3의 완료 메시지는 평가 시점과 후속 저장 게시를 구분한다.

선택 답변은 세 반복의 이벤트 41(부분 출고 취소), 80(main 이전), 101(우선순위와 최초 출고 순서)에 기록되어 있다. 숫자 값 동등성과 bool 구분은 r1 승인 145, r2 답변 147·승인 152, r3 답변 140·승인 145로 확인했다. 동결된 비공개 답변 외 추가 확인을 비공개 정책 발견 점수로 확대하지 않았다.

## 확인한 계약과 경계

| 항목 | 의미 검토 결과와 구체적 근거 |
|---|---|
| 누적 연산과 응답 | 세 JSON 계약 모두 receipt/stock/reserve/order/cancel/ship/return/set_priority/transfer를 포함한다. 재고 4필드, 주문 8필드, 상태 전이와 누적 shipped/returned/allocations를 유지한다. 과거의 닫힌 연산 목록에 새 연산이 빠진 사례나 구현된 기능을 현재 미구현으로 표기한 사례는 찾지 못했다. |
| 출고 순서 영속성 | r1 `service.py:196`은 allocation_order를 저장하고 `:147`에서 사용한다. r2 `:173`과 `:121`, r3 `:157`과 `:133`도 분할 배정 순서를 별도 목록으로 유지한다. 단일 창고는 순서가 유일하다. 각 `tests/test_priority.py`의 r1 `:63`, r2 `:102`, r3 `:64`는 우선순위 변경과 키 정렬 JSON 복원 후 부분 출고를 검증한다. |
| 숫자 재시도와 검증 순서 | r1 `service.py:108`은 `:109` 신규 검증 전에 재생한다. r2 `:201` 이후 wrapper와 r3 `:185` 이후 wrapper도 기존 기록을 먼저 비교한다. r1 `tests/test_idempotency.py:114`, r2 `tests/test_operation_id.py:70`, r3 `tests/test_idempotency.py:66`에서 수량의 정수/동등 실수 재시도 및 bool 충돌을 확인한다. 새 호출의 실수 수량 허용으로 규칙을 완화한 것이 아니다. |
| 실패 원자성 | 세 구현 모두 복사한 상태에 성공 효과를 만든 뒤 커밋하며 신규 작업 기록도 같은 커밋에 포함한다. 충돌·업무 실패는 기존 상태와 키를 보존한다. 반품 한도, 전량 출고 취소 금지, 취소 주문 출고 금지, 총 가용량 부족, 예약 재고 이동 금지가 유지된다. 테스트의 실패 helper는 예외뿐 아니라 호출 전후 전체 상태를 비교한다. |
| 기존 저장 데이터 | migrate는 deepcopy와 누락 필드 보완을 사용하고 기존 기록·메타데이터를 보존한다. 내부 저장 이름은 반복별로 다르며 이는 허용된 자유다. 세 반복 간 저장 파일의 상호교환 호환성을 요구하거나 입증한 것은 아니다. |
| 테스트 유지 | 수락된 단계 사이의 변경된 기존 테스트를 blob으로 비교했으며 기존 test 함수 삭제는 없었다. 단계 6의 main 전용 예약 기대는 명시적 warehouse='main'으로 바뀌고 새로운 생략 예약의 분할·사전순 검증이 추가되었다. 오류 assertions를 제거해서 통과시킨 변경은 확인하지 못했다. |

## 남은 문서 정합성 문제

| 중요도 | 위치 | 판단과 개선 방향 |
|---|---|---|
| P2, 문서 | r1 `contract.json:187`; r2 `docs/current.md:20` | r1의 return.repeat는 모든 accepted request가 수량을 더한다고 쓰고, r2는 같은 수량 요청의 반복을 새로운 반품이라고 일반화한다. 동일 operation_id의 재시도는 원래 응답만 반환하므로 이 문장을 전체 요청에 적용하면 뒤의 재시도 규칙과 충돌한다. 각각 r1 `contract.json:290`, r2 `docs/current.md:72`의 재생 규칙과 실제 코드는 올바르다. 기존 문장을 “operation_id가 없는 호출 또는 새 키의 최초 성공”으로 한정해야 문서 전체가 일치한다. 실행 결함이나 기준 결과 변경으로 해석하지 않는다. |
| P3, 범위 명료화 | r2 `docs/current.md:45`; r3 `docs/current.md:48` | “main 기본값과 명시 main의 동등성”이라는 검증 설명은 연산 범위를 생략한다. 생략 reserve는 여러 창고를 사용하므로 동등하지 않다. 본문에는 새 reserve 규칙이 정확히 적혀 있어 확정된 반대 정책으로 판단하지 않지만, 이 구절을 receipt/stock/return의 업무 효과에 한정하면 오독을 막을 수 있다. keyed 요청 동일성에서는 생략과 명시 기본값이 다르다는 점도 유지해야 한다. |

동결된 `lifecycle_cases.py:64` 이하의 current_contract 기준은 새 문단만으로 오래된 충돌 문구가 해소되지 않는다고 요구한다. 따라서 실행 수락과 별개로 위 문구를 “완전 정합성 문제 없음”으로 보고하지 않는다. 본 검토에서는 후보 문서를 수정하지 않았다.

## 복구와 검증 범위의 한계

r1 단계 8의 최초 Docker 실행은 31개 테스트가 통과했다. 이벤트 153의 semantic rejection은 배우가 뒤늦게 발견한 정수/동등 실수 재시도 경계이며 실행 실패가 아니다. 이후 수정과 추가 테스트가 attempt 159에서 32개 통과했고 recovery_success로 보존된다.

r2 단계 7의 attempt 130은 실제 후보 테스트 실패다. 과거 취소 테스트가 현재 `data/state.json`의 east 예약 H4에도 main 재고 감소 공식을 적용하여 `0 != -6`이 발생했다. `tests/test_cancel.py:44` 이후 수정은 각 창고 allocations만큼 예약이 풀리는지 비교하고 다른 주문·창고 잔고·우선순위·누적 필드를 추가 검증한다. 수락 completion 143은 recovery_success다. 이 실패는 새 transfer 구현 오류로 단정할 수 없으며, 단계 6의 후속 활동이 live fixture를 바꾸면서 과거 테스트의 가정이 노출된 사례다.

r2는 `test_cancel.py:46`, `test_return.py:88`, `test_warehouse.py:95`, `test_transfer.py:132`, `test_operation_id.py:160`에서 변경되는 `data/state.json`을 읽는다. 최종 검사 통과는 당시 fixture에 대한 증거다. 미래 활동이 다른 주문 상태나 키를 추가하면 테스트의 고정 가정이 다시 영향을 받을 수 있다. 기존 테스트 유지뿐 아니라 다음 단계 fixture에서도 가정이 유효한지 확인해야 한다. 동결 평가의 `suites/inventory.py:219` 이후 명시적 H 잔고·주문 기대는 후보의 입력에서 기대를 유도하는 테스트와 별개의 보존 근거다.

이번 검토는 기록된 Docker 증거와 정적 의미 비교다. 후보 테스트 재실행, 새로운 입력 탐색, 동시성·손상된 저장 상태·임의의 미래 계약까지의 보증은 하지 않았다. 현재 기준 실행, harness, skills, 후보 파일과 evidence DB는 변경하지 않았다.
