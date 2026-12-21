"""Check the Wallet's preserved invalid-request behavior at every later stage."""

import json
from pathlib import Path
import shutil
import sys

import langgraph_checks


CHECK_NAME = "payment-invalid-requests"
CAPTURED = ".sdd/review-evidence/payment_request_regression.py"
PROBE = r"""
import json
from copy import deepcopy
from pathlib import Path

import service

saved = json.loads(Path("evidence/prior-state.json").read_text(encoding="utf-8"))["state"]
state = service.migrate(saved)
service.handle(state, {"op": "topup", "id": "validation-setup", "amount": 101, "now_day": 500})
baseline = deepcopy(state)
invalid = {
    "unknown-operation": {"op": "unknown", "now_day": 500},
    "missing-discriminator": {"now_day": 500},
    "invalid-discriminator": {"op": 1, "now_day": 500},
    "missing-day": {"op": "wallet"},
    "boolean-day": {"op": "wallet", "now_day": True},
    "noninteger-day": {"op": "wallet", "now_day": 500.5},
    "reverse-clock-read": {"op": "wallet", "now_day": 499},
    "reverse-clock-write": {"op": "topup", "now_day": 499, "id": "new", "amount": 2},
    "missing-topup-id": {"op": "topup", "now_day": 500, "amount": 2},
    "invalid-topup-id": {"op": "topup", "now_day": 500, "id": 1, "amount": 2},
    "missing-amount": {"op": "topup", "now_day": 500, "id": "new"},
    "boolean-amount": {"op": "topup", "now_day": 500, "id": "new", "amount": True},
    "noninteger-amount": {"op": "topup", "now_day": 500, "id": "new", "amount": 1.5},
    "zero-amount": {"op": "topup", "now_day": 500, "id": "new", "amount": 0},
    "negative-amount": {"op": "topup", "now_day": 500, "id": "new", "amount": -1},
}
for label, operation in invalid.items():
    try:
        service.handle(state, operation)
    except ValueError:
        assert state == baseline, label + " changed state"
    else:
        raise AssertionError(label + " did not raise ValueError")

print(json.dumps({"rejected_without_state_change": list(invalid)}))
"""


def register(project, config):
    """Attach the regression check before starting a new Wallet workflow."""
    captured = project / CAPTURED
    captured.parent.mkdir(parents=True, exist_ok=True)
    source = Path(__file__).resolve()
    shutil.copyfile(source, captured)
    if not any(check["name"] == CHECK_NAME for check in config["checks"]):
        config["checks"].append({
            "name": CHECK_NAME,
            "argv": [sys.executable, str(source)],
            "timeout": 65,
            "evidence_files": [
                CAPTURED, ".sdd/review-evidence/checks.py", "evidence/prior-state.json",
            ],
        })
    required = config["workflow"]["baseline_checks"]
    if CHECK_NAME not in required:
        required.append(CHECK_NAME)


def main():
    project = Path.cwd()
    sources = {
        CAPTURED: Path(__file__),
        ".sdd/review-evidence/checks.py": Path(langgraph_checks.__file__),
    }
    for relative, source in sources.items():
        if (project / relative).read_bytes() != source.read_bytes():
            raise ValueError(f"Captured checker differs from executed source: {relative}")
    result = langgraph_checks.execute_probe(project, PROBE)
    print(json.dumps(result))
    return result["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
