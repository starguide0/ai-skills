"""Run supplemental public-contract checks for Wallet stages 5–8."""

import json
from pathlib import Path
import shutil
import sys

import langgraph_checks
import series


CHECK_NAME = "payment-later-stage-regression"
CAPTURED = ".sdd/review-evidence/payment_later_regression.py"
CHECKS = ".sdd/review-evidence/checks.py"
SUITE = ".sdd/review-evidence/suite.py"
PRIOR_STATE = "evidence/prior-state.json"
PROBE = r"""
from copy import deepcopy
import json
from pathlib import Path
import runpy

import service


def exact(actual, expected, label):
    observed = json.dumps(actual, sort_keys=True, allow_nan=False)
    wanted = json.dumps(expected, sort_keys=True, allow_nan=False)
    assert observed == wanted, f"{label}: expected {wanted}; got {observed}"


def fields(actual, expected, label):
    exact({key: actual[key] for key in expected}, expected, label)


def topup(state, identifier, amount, day, **options):
    return service.handle(state, dict(op="topup", id=identifier, amount=amount, now_day=day, **options))


def read(state, name, day):
    return service.handle(state, dict(op=name, now_day=day))


def lot(identifier, amount, day=None):
    return dict(id=identifier, remaining=amount, earned_day=day,
                expires_day=None if day is None else day + 30)


def check_lots(state, day, expected, label):
    actual = read(state, "lots", day)["entries"]
    assert len(actual) == len(expected), f"{label}: expected {expected!r}; got {actual!r}"
    for index, (entry, wanted) in enumerate(zip(actual, expected)):
        fields(entry, wanted, f"{label}, lot {index}")


def rejects(state, operation, label):
    try:
        service.handle(state, operation)
    except ValueError:
        return
    raise AssertionError(f"{label}: expected ValueError")


def stage_five():
    state = service.migrate({})
    topup(state, "earn", 300, 0)
    full = topup(state, "fee-covered", 101, 1, use_mileage=80)
    fields(full, dict(fee=2, external_charge=101, mileage_used=2, mileage_earned=10),
           "fee is lower than requested and available mileage")
    rows = read(state, "settlement", 1)["entries"]
    assert len(rows) == 4, f"expected both credit and fee entries for each topup: {rows!r}"
    fields(rows[-2], dict(id="fee-covered", kind="credit", amount=101), "covered fee credit")
    fields(rows[-1], dict(id="fee-covered", kind="fee", amount=0), "covered fee zero settlement")
    fields(read(state, "wallet", 1), dict(cash=401, mileage=38), "fully covered fee wallet")

    migrated = prior_wallet()
    entries = read(migrated, "history", prior_day)["entries"]
    exact(entries[:4], frozen["PERSISTED_HISTORY"][:4], "retained p1–p4 history")

    invalid = {"negative": -1, "boolean": True, "noninteger": 1.5}
    for label, value in invalid.items():
        isolated = deepcopy(state)
        rejects(isolated, dict(op="topup", id="invalid-mileage", amount=101,
                               now_day=2, use_mileage=value), label)
        exact(isolated, state, f"{label} use_mileage changed stored state")


def stage_six():
    state = service.migrate({})
    topup(state, "dated", 100, 0)
    small = topup(state, "zero-earn", 9, 29)
    fields(small, dict(mileage_earned=0), "zero earning")
    check_lots(state, 29, [lot("dated", 10, 0)], "day before expiry and zero earning")
    fields(read(state, "wallet", 29), dict(cash=109, mileage=10), "day before expiry wallet")
    fields(read(state, "wallet", 30), dict(cash=109, mileage=0), "expiry boundary wallet read")
    check_lots(state, 30, [], "expired lot omitted")

    state = service.migrate({})
    topup(state, "dated", 100, 0)
    check_lots(state, 30, [], "expiry boundary lots read")

    legacy_state = prior_wallet()
    before_reload = deepcopy(legacy_state)
    loaded = json.loads(json.dumps(legacy_state, allow_nan=False))
    legacy_state = service.migrate(loaded)
    exact(legacy_state, before_reload, "repeated migration after JSON round trip")
    check_lots(legacy_state, 100, [lot("__legacy__", legacy_by_stage[stage])],
               "legacy pool survives every dated expiry")
    fields(read(legacy_state, "wallet", 100),
           dict(cash=frozen["PERSISTED_CASH"][stage - 2], mileage=legacy_by_stage[stage]),
           "legacy pool retains prior wallet balance")


def stage_seven():
    state = service.migrate({})
    topup(state, "z-first", 100, 0)
    topup(state, "a-tied", 200, 0)
    topup(state, "b-later", 300, 3)
    debit = topup(state, "cross-tie", 1500, 4, use_mileage=15)
    fields(debit, dict(mileage_used=15), "debit spans the oldest two lots")
    check_lots(state, 4, [lot("a-tied", 15, 0), lot("b-later", 30, 3), lot("cross-tie", 150, 4)],
               "oldest day then creation order, preserving partial dates")

    migrated = prior_wallet()
    day = prior_day + 1
    requested = legacy_by_stage[stage] + 7
    amount = requested * 100
    debit = topup(migrated, "cross-legacy", amount, day, use_mileage=requested)
    fields(debit, dict(mileage_used=requested), "debit spans legacy and dated mileage")
    expected = [lot("p6", 193, 10)]
    if stage == 8:
        expected.extend([lot("p7", 100, 11), lot("p8", 500, 12)])
    expected.append(lot("cross-legacy", amount // 10, day))
    check_lots(migrated, day, expected, "legacy consumed before the oldest dated lot")


def stage_eight():
    state = service.migrate({})
    topup(state, "old", 300, 0)
    topup(state, "new", 400, 1)
    history = deepcopy(read(state, "history", 1)["entries"])
    settlement = deepcopy(read(state, "settlement", 1)["entries"])
    expected = dict(id="purchase", kind="purchase", amount=120, mileage_used=40, cash_used=80)
    result = service.handle(state, dict(op="purchase", id="purchase", amount=120, use_mileage=40, now_day=1))
    exact(result, expected, "exact purchase result")
    exact(read(state, "history", 1)["entries"], history + [expected], "exact purchase history")
    exact(read(state, "settlement", 1)["entries"], settlement, "purchase adds no settlement")
    fields(read(state, "wallet", 1), dict(cash=620, mileage=30), "purchase earns no mileage")
    check_lots(state, 1, [lot("new", 30, 1)], "purchase debits oldest first")

    expected = dict(id="covered", kind="purchase", amount=5, mileage_used=5, cash_used=0)
    result = service.handle(state, dict(op="purchase", id="covered", amount=5, use_mileage=99, now_day=1))
    exact(result, expected, "purchase mileage capped by amount")

    state = service.migrate({})
    topup(state, "expiring", 90, 0)
    topup(state, "active", 100, 10)
    fields(read(state, "wallet", 10), dict(cash=190, mileage=19), "before purchase expiration")
    history = deepcopy(read(state, "history", 10)["entries"])
    settlement = deepcopy(read(state, "settlement", 10)["entries"])
    rejects(state, dict(op="purchase", id="unfunded", amount=201, use_mileage=99, now_day=30),
            "purchase with insufficient cash after expiry")
    after_failure = deepcopy(state)
    rejects(state, dict(op="wallet", now_day=29), "reverse clock after failed purchase")
    exact(state, after_failure, "reverse-clock read changed state")
    fields(read(state, "wallet", 30), dict(cash=190, mileage=10), "failed purchase wallet")
    exact(read(state, "history", 30)["entries"], history, "failed purchase history")
    exact(read(state, "settlement", 30)["entries"], settlement, "failed purchase settlement")
    check_lots(state, 30, [lot("active", 10, 10)], "failed purchase only expires old mileage")


metadata = json.loads(Path("evidence/prior-state.json").read_text(encoding="utf-8"))
frozen = runpy.run_path(".sdd/review-evidence/suite.py")
stage = metadata["stage"]
prior_day = frozen["PERSISTED_DAY"][stage - 2]
legacy_by_stage = {6: 494, 7: 494, 8: 444}


def prior_wallet():
    return service.migrate(deepcopy(metadata["state"]))


checks = {5: stage_five, 6: stage_six, 7: stage_seven, 8: stage_eight}
for number in range(5, stage + 1):
    checks[number]()
print(json.dumps({"stage": stage, "passed_supplemental_stages": list(range(5, stage + 1))}))
"""


def register(project, config):
    """Capture the checker and require it at the configured verification gates."""
    captured = project / CAPTURED
    captured.parent.mkdir(parents=True, exist_ok=True)
    source = Path(__file__).resolve()
    shutil.copyfile(source, captured)
    if not any(check["name"] == CHECK_NAME for check in config["checks"]):
        config["checks"].append({
            "name": CHECK_NAME,
            "argv": [sys.executable, str(source)],
            "timeout": 65,
            "evidence_files": [CAPTURED, CHECKS, SUITE, PRIOR_STATE],
        })
    required = config["workflow"]["baseline_checks"]
    if CHECK_NAME not in required:
        required.append(CHECK_NAME)


def main():
    project = Path.cwd()
    sources = {
        CAPTURED: Path(__file__),
        CHECKS: Path(langgraph_checks.__file__),
        SUITE: Path(series.suite("payment").__file__),
    }
    for relative, source in sources.items():
        if (project / relative).read_bytes() != source.read_bytes():
            raise ValueError(f"Captured checker differs from executed source: {relative}")
    metadata = langgraph_checks.observation(project)
    stage = metadata["stage"]
    if metadata["domain"] != "payment" or type(stage) is not int or stage not in range(1, 9):
        raise ValueError("Expected Wallet prior-state evidence for stage 1 through 8")
    if stage < 5:
        print(json.dumps({"stage": stage, "passed_supplemental_stages": []}))
        return 0
    result = langgraph_checks.execute_probe(project, PROBE)
    print(json.dumps(result))
    return result["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
