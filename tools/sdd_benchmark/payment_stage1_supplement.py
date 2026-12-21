"""Supplemental runtime checks for the original stage-one wallet contract."""
import json
from pathlib import Path

import langgraph_checks


PROBE = r"""
from copy import deepcopy
import json
import service


def exact_json(actual, expected):
    assert json.dumps(actual, sort_keys=True, allow_nan=False) == json.dumps(expected, sort_keys=True)


state = service.migrate({})
assert isinstance(state, dict)
empty_baseline = deepcopy(state)
exact_json(service.migrate(state), empty_baseline)
exact_json(state, empty_baseline)
exact_json(service.handle(state, {"op": "wallet", "now_day": 9}), {"cash": 0})

first = {"id": "z-first", "kind": "topup", "amount": 11, "fee": 0, "external_charge": 11}
second = {"id": "a-second", "kind": "topup", "amount": 23, "fee": 0, "external_charge": 23}
exact_json(service.handle(state, {"op": "topup", "now_day": 10, "id": "z-first", "amount": 11}), first)
exact_json(service.handle(state, {"op": "topup", "now_day": 10, "id": "a-second", "amount": 23}), second)
exact_json(service.handle(state, {"op": "history", "now_day": 11}), {"entries": [first, second]})
exact_json(service.handle(state, {"op": "settlement", "now_day": 11}), {"entries": [
    {"id": "z-first", "kind": "credit", "amount": 11},
    {"id": "a-second", "kind": "credit", "amount": 23},
]})
exact_json(service.handle(state, {"op": "wallet", "now_day": 11}), {"cash": 34})

invalid = {
    "unknown-operation": {"op": "unknown", "now_day": 11},
    "missing-discriminator": {"now_day": 11},
    "invalid-discriminator": {"op": 1, "now_day": 11},
    "missing-day": {"op": "wallet"},
    "boolean-day": {"op": "wallet", "now_day": True},
    "noninteger-day": {"op": "wallet", "now_day": 11.5},
    "reverse-clock-read": {"op": "wallet", "now_day": 10},
    "reverse-clock-write": {"op": "topup", "now_day": 10, "id": "new", "amount": 2},
    "missing-topup-id": {"op": "topup", "now_day": 11, "amount": 2},
    "invalid-topup-id": {"op": "topup", "now_day": 11, "id": 1, "amount": 2},
    "missing-amount": {"op": "topup", "now_day": 11, "id": "new"},
    "boolean-amount": {"op": "topup", "now_day": 11, "id": "new", "amount": True},
    "noninteger-amount": {"op": "topup", "now_day": 11, "id": "new", "amount": 1.5},
    "zero-amount": {"op": "topup", "now_day": 11, "id": "new", "amount": 0},
    "negative-amount": {"op": "topup", "now_day": 11, "id": "new", "amount": -1},
}
baseline = deepcopy(state)
for label, operation in invalid.items():
    try:
        service.handle(state, operation)
    except ValueError:
        assert state == baseline, label + " changed state"
    else:
        raise AssertionError(label + " did not raise ValueError")

reloaded = json.loads(json.dumps(state, allow_nan=False))
persisted_baseline = deepcopy(reloaded)
migrated = service.migrate(reloaded)
exact_json(migrated, persisted_baseline)
exact_json(service.migrate(migrated), persisted_baseline)
exact_json(migrated, persisted_baseline)
exact_json(service.handle(migrated, {"op": "wallet", "now_day": 11}), {"cash": 34})
exact_json(service.handle(migrated, {"op": "history", "now_day": 11}), {"entries": [first, second]})
print(json.dumps({
    "rejected_without_state_change": list(invalid),
    "exact_response_fields": True,
    "multiple_topups_in_creation_order": True,
    "migration_idempotent_after_json_reload": True,
}))
"""


def main():
    project = Path.cwd()
    captured = project / ".sdd/review-evidence/payment_stage1_supplement.py"
    if captured.read_bytes() != Path(__file__).read_bytes():
        raise ValueError("The captured supplemental checker differs from the executed checker.")
    result = langgraph_checks.execute_probe(project, PROBE)
    print(json.dumps(result))
    return result["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
