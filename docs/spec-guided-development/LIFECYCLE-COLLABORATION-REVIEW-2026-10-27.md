# Collaboration lifecycle 독립 검토 — 2026-10-27

세 반복의 최종 구현에서 승인된 핵심 정책을 위반하는 구체적 동작 결함은 정적 검토로 확인하지 못했다. 그러나 r1·r2의 현재 문서 상단 이력 목록은 마지막 단계까지 갱신되지 않았다. 따라서 24단계 accepted를 “현재 계약의 모든 문장이 완전히 정합함”으로 확대 해석하면 안 된다. 아래 문서 문제는 실행 결함과 구분한다.

검토 기준 경로는 `tools/sdd_benchmark/runs/2026-10-27-lifecycle-v2/`이다. 각 `collaboration-rN/project/`의 현재 문서·JSON 계약·소스와 테스트 assertion, frozen `evaluator-source/lifecycle_cases.py` 및 `suites/collaboration.py`, 각 `evidence/evidence.sqlite`의 실제 질문·답변·승인·평가·완료 이벤트를 대조했다. SQLite 연결에는 `mode=ro`를 사용했다. 후보 import/호스트 실행, baseline 파일 수정, 재평가는 하지 않았다.

## 발견 사항

| 구분 | 근거 | 판단과 영향 |
|---|---|---|
| P3 현재 계약의 요약 목록 갱신 누락 | r1 `project/docs/current.md:13`은 history 대상을 create/edit/grant/revoke/set_team/move/archive/delete/restore로 열거하면서 purge를 빠뜨린다. r2 `project/docs/current.md:21`은 문서 변경 목록과 전환을 열거하면서 delete와 purge를 빠뜨린다. | 후반 삭제·purge 절과 JSON 계약은 해당 이벤트를 명시하고 소스도 기록한다. 현재 동작 실패의 증거는 아니지만 상단 문장을 완전한 목록으로 읽으면 잘못된 계약을 얻는다. frozen `lifecycle_cases.py:66`의 전체 현재 계약 정합성 기준에 맞추려면 요약 목록을 갱신하거나 상세 상태별 규칙으로 명시적으로 연결해야 한다. |
| 독립 검증 범위 제한 | frozen `suites/collaboration.py`의 `behavior()`는 `number == ...` 분기로 현재 단계의 시나리오만 실행한다. `regression()`은 선택된 이전 규칙을 검사한다. `lifecycle_cases.py:252`는 6단계 이후 반복 archive/restore 검사를 추가한다. | 최종 8단계의 independent pass가 1~7단계의 모든 behavior 재실행을 뜻하지는 않는다. 후보 전체 unittest는 실행되었으므로 이전 테스트가 전부 사라진 공백은 아니다. accepted만으로 미검사 조합까지 옳다고 단정할 수 없다. |

r3 상단 변경 설명(`docs/current.md:16`)도 purge를 열거하지 않지만 “모든 이벤트”라는 배타적 목록은 아니고 후반 완전 삭제 절에 상세 규칙이 있다. 이를 별도 실행 결함으로 세지 않았다. 모든 반복에서 상태별 상세 절은 archived 변경 차단, deleted get 우선 오류, purge 후 not_found 예외를 제공한다. 단순히 앞 절의 일반 규칙만 떼어내어 권한 결함으로 판정하지 않았다.

## 고정 순서 및 승인 내용 대조

| 단계 | 승인된 의미 | 최종 소스·문서 판단 |
|---|---|---|
| 1–3 | 소유권, 정확한 get, 성공 변경 감사, 직접 viewer/editor, revoke 즉시 적용 및 없는 grant 회수 성공 | 세 반복 모두 유지. history는 소유자 전용이고 조회/실패는 감사에 추가하지 않는다. |
| 4 | 현재 팀 멤버십, 직접/팀 중 강한 권한, 독립 회수, 소유권 보존 | 모두 구현. r1 답변 event 70, r2 59, r3 59로 실제 선택을 확인했다. |
| 5 | 모든 직접 권한 제거, 이전 팀 접근 종료, 목적지 현재 권한, 소유권·전체 이력 유지 | 모두 구현. 답변 event r1 91/r2 88/r3 80. 미배정 not_assigned·동일 팀 same_team은 실제 추가 답변으로 승인되어 임의 도입으로 분류하지 않았다. |
| 6 | 실제 보관/복원만 감사, 반복은 소유자 검사 후 ok·무변경 | 모두 구현. 답변 event r1 112/r2 109/r3 101. 구현이 원래 존재했다는 이유만으로 선택을 추정하지 않았다. |
| 7 | 삭제 전 active/archived 보존, 모두에게 deleted get, 작업별 권한 우선, 소유자 복원 | 모두 구현. archived로 복구한 뒤 두 번째 restore는 active 전환이며 active 반복 restore는 무변경이다. |
| 8 | 30일 포함 경계, 명시적 purge, 실제 purge 전 기한 후 복원, 소유자·전체 감사만 보존, ID 재사용 금지 | 모두 구현. 답변 event r1 151/r2 148/r3 140. r3 질문·답변은 기한 후 복원을 별도로 묻거나 답하지 않았지만 event 141의 구체적 proposal은 기한 후 restore와 자동 purge 부재를 명시하고 후속 proposal 검토·승인을 거쳤다. 따라서 최종 승인 부재로 단정하지 않는다. |

r1은 tombstone을 `purged_documents`, r2는 `documents` 안의 status 없는 최소 레코드, r3는 별도 `purged`에 저장한다. 이는 자유인 내부 구조 차이다. 코드의 분기상 세 방식 모두 create exists, 소유자 history 허용, 기타 문서 작업 not_found, 반복 migration 후 payload 재생성 방지를 제공한다. 서로 다른 저장 구조를 곧바로 동작 차이로 세지 않았다. 유효 입력 밖의 null 팀 ID·미지원 action·손상된 저장 데이터는 이번 판정에 추가하지 않았다.

## 테스트 및 완료 증거

| 반복 | 최종 평가 event | 최종 completion event | 기록된 후보 unittest | 완료 연결 |
|---|---:|---:|---:|---|
| r1 | 162 | 168 | 35개 OK | 완료 actor-response 164가 해당 평가 피드백과 현재 산출물을 대조 |
| r2 | 159 | 165 | 43개 OK | 최종 completion이 attempt 159를 참조 |
| r3 | 151 | 157 | 37개 OK | 완료 actor-response 153이 해당 평가 피드백과 현재 산출물을 대조 |

각 최종 attempt에는 activities, behavior, regression, migration, migration_idempotence, repeat_lifecycle, candidate-tests가 pass로 기록되어 있다. 후보 테스트는 read-only mount, network none 등의 Docker 실행 argv와 실제 unittest 결과를 남겼다. 이것은 기존 실행 기록의 확인이며 이번 검토에서 재실행했다는 뜻이 아니다.

세 DB의 모든 ingest에서 기존 테스트 파일의 전후 해시를 비교했다. 생성된 테스트 파일의 후속 수정·삭제는 발견하지 못했다. 따라서 기존 assertion을 지워 통과시킨 증거는 없다. 최종 테스트에는 권한별 실패와 상태 불변, 직접/팀 권한 변화, 반복 전환 무이력, 삭제 전 상태 복원, 보존 기간 경계, 최소 tombstone 및 migration assertion이 남아 있다. 테스트 작성자의 내부 저장 구조에 의존하는 검사는 독립 블랙박스 증거와 구분해야 한다.

세 프로젝트의 모든 최종 파일 SHA-256은 각 최종 completion의 snapshot 파일 해시와 일치했다. 평가 이후 completion까지 소스·계약·테스트 해시는 유지되고, controller의 checkpoint 저장으로 `data/state.json`만 평가 전 snapshot과 달라진다. 이를 미검증 코드 변경으로 세지 않았다. 완료를 pending/proposed로 남겨 둔 현재 상태 선언이나 실제 기록과 다른 최종 테스트 수는 확인하지 못했다.

## 남는 한계와 별도 추가 검사 제안

이번 검토는 읽기 전용 정적 검토와 기존 증거 검토이며 실행 가능한 전체 입력 공간에 대한 동등성 증명은 아니다. 기존 테스트가 수정되지 않았다는 사실은 테스트가 완전하다는 뜻이 아니다. 제안하는 추가 검사는 baseline 밖 별도 출력 폴더와 동일 격리 컨테이너에서, 최종 코드 각각에 1~8단계의 전체 public behavior를 다시 적용하고 관찰 결과를 비교하는 것이다. 특히 팀 이동 → archive → 멤버 제거/재부여 → delete → 기한 후 restore → 재삭제 → purge → 반복 migrate → owner/nonowner history 조합을 포함하면 단계 간 상호작용을 보강할 수 있다. 원본 DB의 accepted 결과를 덮어쓰지 말고 별도 검증 결과로 보고해야 한다.
