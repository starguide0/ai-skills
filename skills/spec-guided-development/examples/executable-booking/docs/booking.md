# 예약 예제 정책

사람이 확인하는 생성 명세서입니다. 규칙 변경은 기준 JSON 명세에 반영한 뒤 다시 생성합니다.

- 명세 버전: `sdd-ir/1`
- 명세 ID: `booking`
- 명세 SHA-256: `250e1cf312f28ba976697e8f5c980fc2ca00894031458db2cd7764d2b0b1283e`
- 변환기 SHA-256: `c72a4bc62d5d2c01c1d946eb417ddbc614311252480b0116eefb4eb867ab7b5a`

## 입력

| 이름 | 타입·제약 |
|---|---|
| event | {"enum": ["confirm", "wait"], "type": "string"} |
| requested | {"minimum": 1, "type": "integer", "unit": "seat"} |
| seats | {"minimum": 0, "type": "integer", "unit": "seat"} |
| state | {"enum": ["pending", "confirmed"], "type": "string"} |

## capacity — 요청 인원 수용 가능 여부

- 종류: constraint
- 의존 규칙: 없음
- 요구 근거: capacity-requirement
- 성립 조건: (입력.seats ≥ 입력.requested)

## accept — 확인 요청 수락

- 종류: decision
- 의존 규칙: capacity
- 출력: {"type": "boolean"}
- 일치 정책: unique
- otherwise: false

| 경우 | 조건 | 결과 |
|---|---|---|
| pending-confirm-with-capacity | (규칙.capacity 그리고 ((입력.event = "confirm") 그리고 (입력.state = "pending"))) | true |

## next-state — 처리 후 예약 상태

- 종류: transition
- 의존 규칙: accept
- 출력: {"enum": ["pending", "confirmed"], "type": "string"}
- 현재 상태: 입력.state
- 이벤트: 입력.event
- on_unmatched: stay

| 경우 | 이전 상태 | 이벤트 | 조건 | 다음 상태 |
|---|---|---|---|---|
| confirm | pending | confirm | 규칙.accept | confirmed |

## remaining — 처리 후 남은 인원

- 종류: decision
- 의존 규칙: accept
- 출력: {"minimum": 0, "type": "integer", "unit": "seat"}
- 일치 정책: unique
- otherwise: 입력.seats

| 경우 | 조건 | 결과 |
|---|---|---|
| accepted | 규칙.accept | (입력.seats − 입력.requested) |

## 업무 의미

| 개념 | 상태 | 의미 | 입력 | 근거 |
|---|---|---|---|---|
| Available capacity | confirmed | Available capacity is the number of seats still reservable, not the original capacity. | seats | capacity-requirement |
| Requested seats | confirmed | Requested seats are the positive number of seats to reserve in this operation. | requested | debit-requirement |
| Reservation state and event | confirmed | A pending reservation has not been confirmed; a confirm event requests confirmation. | state, event | confirmation-requirement |

## 결정과 이유

| 결정 | 상태 | 적용 대상 | 내용 | 이유 | 근거 |
|---|---|---|---|---|---|
| use-all-capacity | accepted | rule:capacity | A request equal to available capacity is allowed. | The example permits using every available seat. | capacity-requirement |
| confirm-once | accepted | rule:accept, rule:next-state | Only a pending reservation with enough capacity can be newly confirmed. | A repeated confirmation must not consume seats again. | confirmation-requirement |
| debit-on-acceptance | accepted | rule:remaining | Subtract requested seats only when the reservation is accepted. | Rejected or waiting operations must preserve available capacity. | debit-requirement |

## 미결정 사항

기록된 미결정 사항이 없습니다. 모든 요구가 확정됐다는 증명은 아닙니다.

## 출처

- capacity-requirement: example:booking:capacity — A request equal to available capacity is allowed.
- confirmation-requirement: example:booking:confirmation — Only a pending reservation with enough capacity can be newly confirmed.
- debit-requirement: example:booking:debit — Subtract requested seats only when the reservation is accepted.

## 기준 명세의 전체 표현

```json
{
  "id": "booking",
  "inputs": {
    "event": {
      "enum": [
        "confirm",
        "wait"
      ],
      "type": "string"
    },
    "requested": {
      "minimum": 1,
      "type": "integer",
      "unit": "seat"
    },
    "seats": {
      "minimum": 0,
      "type": "integer",
      "unit": "seat"
    },
    "state": {
      "enum": [
        "pending",
        "confirmed"
      ],
      "type": "string"
    }
  },
  "knowledge": {
    "concepts": [
      {
        "id": "available-capacity",
        "inputs": [
          "seats"
        ],
        "meaning": "Available capacity is the number of seats still reservable, not the original capacity.",
        "source_refs": [
          "capacity-requirement"
        ],
        "status": "confirmed",
        "title": "Available capacity"
      },
      {
        "id": "requested-seats",
        "inputs": [
          "requested"
        ],
        "meaning": "Requested seats are the positive number of seats to reserve in this operation.",
        "source_refs": [
          "debit-requirement"
        ],
        "status": "confirmed",
        "title": "Requested seats"
      },
      {
        "id": "reservation-state",
        "inputs": [
          "state",
          "event"
        ],
        "meaning": "A pending reservation has not been confirmed; a confirm event requests confirmation.",
        "source_refs": [
          "confirmation-requirement"
        ],
        "status": "confirmed",
        "title": "Reservation state and event"
      }
    ],
    "decisions": [
      {
        "applies_to": [
          "rule:capacity"
        ],
        "id": "use-all-capacity",
        "rationale": "The example permits using every available seat.",
        "source_refs": [
          "capacity-requirement"
        ],
        "statement": "A request equal to available capacity is allowed.",
        "status": "accepted"
      },
      {
        "applies_to": [
          "rule:accept",
          "rule:next-state"
        ],
        "id": "confirm-once",
        "rationale": "A repeated confirmation must not consume seats again.",
        "source_refs": [
          "confirmation-requirement"
        ],
        "statement": "Only a pending reservation with enough capacity can be newly confirmed.",
        "status": "accepted"
      },
      {
        "applies_to": [
          "rule:remaining"
        ],
        "id": "debit-on-acceptance",
        "rationale": "Rejected or waiting operations must preserve available capacity.",
        "source_refs": [
          "debit-requirement"
        ],
        "statement": "Subtract requested seats only when the reservation is accepted.",
        "status": "accepted"
      }
    ],
    "open_questions": [],
    "sources": [
      {
        "excerpt": "The example permits using every available seat.",
        "id": "capacity-requirement",
        "kind": "requirement",
        "path": "specs/example-requirements.json",
        "reference": "example:booking:capacity",
        "sha256": "cadbba9403333f9802e295cfda27dc09110502098ff50f7f3c1c04169b8b884b",
        "summary": "A request equal to available capacity is allowed."
      },
      {
        "excerpt": "A repeated confirmation must not consume seats again.",
        "id": "confirmation-requirement",
        "kind": "requirement",
        "path": "specs/example-requirements.json",
        "reference": "example:booking:confirmation",
        "sha256": "cadbba9403333f9802e295cfda27dc09110502098ff50f7f3c1c04169b8b884b",
        "summary": "Only a pending reservation with enough capacity can be newly confirmed."
      },
      {
        "excerpt": "Rejected or waiting operations must preserve available capacity.",
        "id": "debit-requirement",
        "kind": "requirement",
        "path": "specs/example-requirements.json",
        "reference": "example:booking:debit",
        "sha256": "cadbba9403333f9802e295cfda27dc09110502098ff50f7f3c1c04169b8b884b",
        "summary": "Subtract requested seats only when the reservation is accepted."
      }
    ]
  },
  "rules": [
    {
      "assert": {
        "args": [
          {
            "input": "seats"
          },
          {
            "input": "requested"
          }
        ],
        "op": "gte"
      },
      "depends_on": [],
      "id": "capacity",
      "kind": "constraint",
      "source_refs": [
        "capacity-requirement"
      ],
      "title": "요청 인원 수용 가능 여부"
    },
    {
      "cases": [
        {
          "id": "pending-confirm-with-capacity",
          "then": true,
          "when": {
            "args": [
              {
                "rule": "capacity"
              },
              {
                "args": [
                  {
                    "args": [
                      {
                        "input": "event"
                      },
                      "confirm"
                    ],
                    "op": "eq"
                  },
                  {
                    "args": [
                      {
                        "input": "state"
                      },
                      "pending"
                    ],
                    "op": "eq"
                  }
                ],
                "op": "and"
              }
            ],
            "op": "and"
          }
        }
      ],
      "depends_on": [
        "capacity"
      ],
      "hit_policy": "unique",
      "id": "accept",
      "kind": "decision",
      "otherwise": false,
      "output": {
        "type": "boolean"
      },
      "title": "확인 요청 수락"
    },
    {
      "cases": [
        {
          "id": "accepted",
          "then": {
            "args": [
              {
                "input": "seats"
              },
              {
                "input": "requested"
              }
            ],
            "op": "subtract"
          },
          "when": {
            "rule": "accept"
          }
        }
      ],
      "depends_on": [
        "accept"
      ],
      "hit_policy": "unique",
      "id": "remaining",
      "kind": "decision",
      "otherwise": {
        "input": "seats"
      },
      "output": {
        "minimum": 0,
        "type": "integer",
        "unit": "seat"
      },
      "title": "처리 후 남은 인원"
    },
    {
      "cases": [
        {
          "event": "confirm",
          "from": "pending",
          "id": "confirm",
          "to": "confirmed",
          "when": {
            "rule": "accept"
          }
        }
      ],
      "depends_on": [
        "accept"
      ],
      "event": {
        "input": "event"
      },
      "id": "next-state",
      "kind": "transition",
      "on_unmatched": "stay",
      "output": {
        "enum": [
          "pending",
          "confirmed"
        ],
        "type": "string"
      },
      "state": {
        "input": "state"
      },
      "title": "처리 후 예약 상태"
    }
  ],
  "title": "예약 예제 정책",
  "version": 1
}
```
