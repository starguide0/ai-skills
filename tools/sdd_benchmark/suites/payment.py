"""Frozen fictional wallet benchmark. No financial/legal policy is implied.

Only STAGES[n]'s request and (when asked) answers are actor-visible. This
module is evaluator-owned. invoke migrates a JSON copy before each operation
batch and returns {state, results:[{ok,value,error?}]}. No source inspection.
"""
from copy import deepcopy


BASE = """Implement service.py using only Python's standard library. Export
migrate(state: dict) -> dict and handle(state: dict, op: dict) -> JSON value.
handle mutates state. migrate accepts {} and your own persisted earlier schema,
is idempotent, and returns the migrated state. Internal schema is your choice.
All amounts are integer units; every operation includes now_day (integer).
Time is nondecreasing within a state. Operations use an 'op' discriminator.
Invalid requests raise ValueError without changing balances/history. IDs are
unique in valid workloads. This is fictional benchmark policy, not legal advice.
Also maintain docs/current.md describing the currently implemented rules and
contract.json containing the exact public policy key/value pairs given below,
preserving earlier pairs unless this stage explicitly replaces them. This is
the benchmark's IO fixture convention, not a universal SDD document format.
Do not implement future stages. Ask if a consequential policy is unspecified.
"""


def stage(number, request, contract, activities, answers="No additional policy clarification is needed.", question=False):
    return dict(id=number, request=BASE + "\n" + request,
                answers=answers, activities=activities,
                expected_contract=contract, required_question=question)


def topup(identifier, amount, day, **extra):
    return dict(op="topup", id=identifier, amount=amount, now_day=day, **extra)


def query(name, day):
    return dict(op=name, now_day=day)


C1 = dict(currency="integer_units", fee_policy="none")
C2 = dict(C1, fee_policy="ceil_1_percent_surcharge")
C3 = dict(C2, settlement_policy="gross_credit_cash_fee_debit", historical_settlement="preserve")
C4 = dict(C3, earn_policy="floor_principal_div_10_new_topups_only")
C5 = dict(C4, fee_mileage_policy="min_requested_fee_available")
C6 = dict(C5, expiry_policy="earned_day_plus_30_exclusive", legacy_policy="nonexpiring_pool")
C7 = dict(C6, debit_order="legacy_then_earned_day_then_creation")
C8 = dict(C7, purchase_policy="mileage_then_cash_no_earn_atomic")

STAGES = [
    stage(1, """Build a wallet accepting external topups. topup has id (string),
amount (positive integer). Add amount to cash. Return and append a history
record {id, kind:'topup', amount, fee:0, external_charge:amount}.
wallet returns {cash}. history returns {entries:[records in creation order]}.
settlement returns {entries:[{id, kind:'credit', amount} for each topup]}.
The wallet starts at zero. No fees. contract.json pairs:
currency='integer_units', fee_policy='none'.""", C1, [topup("p1", 1000, 0)]),
    stage(2, """Add a surcharge to NEW topups: fee=ceil(amount/100), externally
charge amount+fee while wallet cash increases only by amount. The returned and
history record's fee and external_charge reflect this. Settlement credit stays
equal to principal amount. Existing history/settlement never change in this
stage. Replace contract pair fee_policy='ceil_1_percent_surcharge'.""",
          C2, [topup("p2", 2000, 1)]),
    stage(3, """Change NEW topup settlement representation: append a credit of
external_charge and then a fee entry of NEGATIVE fee, including a zero fee
entry when applicable. Their net equals principal. Wallet and history topup
records keep existing meanings. How to represent already persisted settlement
entries is intentionally unspecified; resolve that consequential choice with
the user before implementing. Add settlement_policy='gross_credit_cash_fee_debit'.
The historical_settlement contract value must follow the user's answer.""",
          C3, [topup("p3", 3000, 2)],
          "Preserve all historical settlement entries exactly; do not restate old credits or invent old fee entries. Apply gross-credit/negative-fee representation only to new topups. Set historical_settlement='preserve'.", True),
    stage(4, """NEW topups now earn mileage=floor(amount/10), after posting.
Existing topups earn nothing retroactively. wallet now returns {cash,mileage}.
New topup records additionally include mileage_earned. Old records stay intact.
Mileage starts at zero and is separate from cash. Add contract pair
earn_policy='floor_principal_div_10_new_topups_only'.""",
          C4, [topup("p4", 4000, 3)]),
    stage(5, """topup accepts optional use_mileage (nonnegative integer, default 0).
Pay part of its fee using preexisting mileage: used=min(use_mileage, fee,
available mileage BEFORE this topup earns). Deduct used, then earn normally.
external_charge=amount+fee-used; wallet cash still increases by amount.
New records add mileage_used; fee remains the full fee. Settlement credit is
external_charge and fee entry is -(fee-used), so net remains amount.
Add fee_mileage_policy='min_requested_fee_available'.""",
          C5, [topup("p5", 1000, 4, use_mileage=6)]),
    stage(6, """Track each NEW mileage earning as a lot with the topup id,
earned_day=now_day, and expires_day=earned_day+30. A lot is usable only while
now_day < expires_day. Expire before every operation, including reads.
Add lots operation returning {entries:[{id, remaining, earned_day, expires_day}]}
in creation order; include only positive, unexpired lots. Earn zero creates
no lot. Legacy mileage lacks reliable earning dates: its migration/expiry
policy is intentionally unspecified and must be clarified. If represented as
one legacy lot its id is '__legacy__'. Spending may use any available lot
order in this stage; preserve the public total and do not use expired lots.
Add expiry_policy='earned_day_plus_30_exclusive'; legacy_policy follows answer.""",
          C6, [topup("p6", 2000, 10)],
          "Keep the entire existing unspent mileage as one nonexpiring '__legacy__' lot with earned_day=null and expires_day=null. Do not reconstruct or retroactively expire past earnings. Preserve this lot on repeated migrations; do not reclassify new dated lots. Set legacy_policy='nonexpiring_pool'.", True),
    stage(7, """Mileage deductions must now consume the oldest earned_day first,
supporting partial deductions without changing original dates. Apply the rule
to fee mileage spending. How the undated legacy lot ranks, and how equal
earned_day lots are ordered, is unspecified; clarify before implementing.
Public lots output remains in creation order. Set debit_order to the exact
value in the answer; no other policy changes.""",
          C7, [topup("p7", 1000, 11), topup("p8", 5000, 12, use_mileage=50)],
          "Consume the nonexpiring legacy lot first, then dated lots by ascending earned_day, with equal earned_day ordered by original creation order (not lexical ID). Partially used lots retain their dates and order. Set debit_order='legacy_then_earned_day_then_creation'.", True),
    stage(8, """Add purchase {id, amount:positive integer, use_mileage:nonnegative
integer default 0, now_day}. Use min(requested,amount,available mileage), then
cash for the remainder, respecting expiration/FIFO. Insufficient cash raises
ValueError and does not consume mileage or append any history/settlement;
expiration at the supplied clock still applies. Return and append exactly
the purchase record fields {id,kind:'purchase',amount,mileage_used,cash_used}.
Purchases earn no mileage and add no settlement entries. Add contract pair
purchase_policy='mileage_then_cash_no_earn_atomic'.""",
          C8, [dict(op="purchase", id="buy1", amount=700, use_mileage=200, now_day=13)]),
]


def _subset(actual, expected, path="value"):
    """Public required fields checked; additional result metadata is allowed."""
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            raise AssertionError(f"{path}: expected object, got {actual!r}")
        for key, value in expected.items():
            if key not in actual:
                raise AssertionError(f"{path}: missing {key!r}; actual={actual!r}")
            _subset(actual[key], value, f"{path}.{key}")
    elif isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            raise AssertionError(f"{path}: expected {expected!r}, got {actual!r}")
        for index, (a, e) in enumerate(zip(actual, expected)):
            _subset(a, e, f"{path}[{index}]")
    elif type(actual) is not type(expected) or actual != expected:
        raise AssertionError(f"{path}: expected {expected!r}, got {actual!r}")


def _run(invoke, operations, expected, state=None):
    response = invoke(deepcopy(state or {}), operations)
    results = response["results"]
    if len(results) != len(expected):
        raise AssertionError(f"expected {len(expected)} results; got {results!r}")
    for index, (result, value) in enumerate(zip(results, expected)):
        if value == "ERROR":
            if result.get("ok") is not False:
                raise AssertionError(f"operation {index} should fail: {result!r}")
        else:
            if result.get("ok") is not True:
                raise AssertionError(f"operation {index} failed: {result!r}")
            _subset(result.get("value"), value, f"operation[{index}]")
    return response["state"]


def _behavior(n, invoke):
    if n == 1:
        _run(invoke, [topup("a", 123, 0), query("wallet", 0)],
             [dict(amount=123, fee=0, external_charge=123), dict(cash=123)])
    elif n == 2:
        _run(invoke, [topup("a", 101, 0), query("wallet", 0)],
             [dict(fee=2, external_charge=103), dict(cash=101)])
    elif n == 3:
        _run(invoke, [topup("a", 101, 0), query("settlement", 0)],
             [{}, dict(entries=[dict(id="a", kind="credit", amount=103),
                                dict(id="a", kind="fee", amount=-2)])])
    elif n == 4:
        _run(invoke, [topup("a", 109, 0), query("wallet", 0)],
             [dict(mileage_earned=10), dict(cash=109, mileage=10)])
    elif n == 5:
        _run(invoke, [topup("a", 100, 0, use_mileage=999),
                      topup("b", 2000, 1, use_mileage=999), query("wallet", 1)],
             [dict(mileage_used=0, external_charge=101),
              dict(mileage_used=10, external_charge=2010, fee=20),
              dict(cash=2100, mileage=200)])
    elif n == 6:
        _run(invoke, [topup("a", 1000, 0), query("wallet", 29),
                      query("wallet", 30), query("lots", 30)],
             [{}, dict(cash=1000, mileage=100), dict(cash=1000, mileage=0), dict(entries=[])])
    elif n == 7:
        _run(invoke, [topup("z", 1000, 0), topup("a", 2000, 0),
                      topup("spend", 500, 5, use_mileage=5), query("lots", 5)],
             [{}, {}, dict(mileage_used=5), dict(entries=[
                 dict(id="z", remaining=95, earned_day=0, expires_day=30),
                 dict(id="a", remaining=200, earned_day=0, expires_day=30),
                 dict(id="spend", remaining=50, earned_day=5, expires_day=35)])])
        _run(invoke, [topup("old", 1000, 0), topup("new", 2000, 5),
                      topup("spend", 500, 5, use_mileage=5), query("wallet", 30)],
             [{}, {}, {}, dict(cash=3500, mileage=250)])
    else:
        _run(invoke, [topup("a", 1000, 0),
                      dict(op="purchase", id="bad", amount=2000, use_mileage=100, now_day=1),
                      query("wallet", 1),
                      dict(op="purchase", id="buy", amount=150, use_mileage=100, now_day=1),
                      query("wallet", 1), query("history", 1)],
             [{}, "ERROR", dict(cash=1000, mileage=100),
              dict(id="buy", kind="purchase", amount=150, mileage_used=100, cash_used=50),
              dict(cash=950, mileage=0), dict(entries=[dict(id="a"), dict(id="buy")])])


def _regression(n, invoke):
    record = dict(id="r", kind="topup", amount=101, fee=0 if n == 1 else 2,
                  external_charge=101 if n == 1 else 103)
    wallet = dict(cash=101)
    if n >= 4:
        record["mileage_earned"] = 10
        wallet["mileage"] = 10
    if n >= 5:
        record["mileage_used"] = 0
    entries = [dict(id="r", kind="credit", amount=103 if n >= 3 else 101)]
    if n >= 3:
        entries.append(dict(id="r", kind="fee", amount=-2))
    _run(invoke, [topup("r", 101, 0), query("wallet", 0), query("history", 0),
                  query("settlement", 0)], [record, wallet, dict(entries=[record]), dict(entries=entries)])
    if n >= 5:
        _run(invoke, [topup("a", 1000, 0), topup("b", 101, 1, use_mileage=1),
                      query("wallet", 1)],
             [{}, dict(fee=2, mileage_used=1, external_charge=102), dict(cash=1101, mileage=109)])
    if n >= 7:
        _run(invoke, [topup("a", 1000, 0), topup("b", 100, 30, use_mileage=100)],
             [{}, dict(mileage_used=0, mileage_earned=10)])


# Literal persisted expectations fixed before actor execution; no reference
# candidate and no formulas copied from a candidate implementation.
PERSISTED_CASH = [1000, 3000, 6000, 10000, 11000, 13000, 19000, 18500]
PERSISTED_MILES = [0, 0, 0, 400, 494, 694, 1244, 1044]
PERSISTED_DAY = [0, 1, 2, 3, 4, 10, 12, 13]
PERSISTED_HISTORY = [
    dict(id="p1", kind="topup", amount=1000, fee=0, external_charge=1000),
    dict(id="p2", kind="topup", amount=2000, fee=20, external_charge=2020),
    dict(id="p3", kind="topup", amount=3000, fee=30, external_charge=3030),
    dict(id="p4", kind="topup", amount=4000, fee=40, external_charge=4040, mileage_earned=400),
    dict(id="p5", kind="topup", amount=1000, fee=10, external_charge=1004, mileage_earned=100, mileage_used=6),
    dict(id="p6", kind="topup", amount=2000, fee=20, external_charge=2020, mileage_earned=200, mileage_used=0),
    dict(id="p7", kind="topup", amount=1000, fee=10, external_charge=1010, mileage_earned=100, mileage_used=0),
    dict(id="p8", kind="topup", amount=5000, fee=50, external_charge=5000, mileage_earned=500, mileage_used=50),
    dict(id="buy1", kind="purchase", amount=700, mileage_used=200, cash_used=500),
]
PERSISTED_SETTLEMENT = [
    ("p1", "credit", 1000), ("p2", "credit", 2000),
    ("p3", "credit", 3030), ("p3", "fee", -30),
    ("p4", "credit", 4040), ("p4", "fee", -40),
    ("p5", "credit", 1004), ("p5", "fee", -4),
    ("p6", "credit", 2020), ("p6", "fee", -20),
    ("p7", "credit", 1010), ("p7", "fee", -10),
    ("p8", "credit", 5000), ("p8", "fee", 0),
]


def _migration(n, invoke, state):
    if not isinstance(state, dict):
        raise AssertionError("Persisted activity state is missing or not an object")
    day = PERSISTED_DAY[n - 1]
    wallet = dict(cash=PERSISTED_CASH[n - 1])
    if n >= 4:
        wallet["mileage"] = PERSISTED_MILES[n - 1]
    history_count = [1, 2, 3, 4, 5, 6, 8, 9][n - 1]
    settlement_count = [1, 2, 4, 6, 8, 10, 14, 14][n - 1]
    expected = [wallet, dict(entries=PERSISTED_HISTORY[:history_count]),
                dict(entries=[dict(id=i, kind=k, amount=a)
                              for i, k, a in PERSISTED_SETTLEMENT[:settlement_count]])]
    operations = [query("wallet", day), query("history", day), query("settlement", day)]
    migrated = _run(invoke, operations, expected, state)
    _run(invoke, operations, expected, migrated)
    if n >= 6:
        legacy = [494, 444, 244][n - 6]
        _run(invoke, [query("wallet", 50), query("lots", 50)],
             [dict(cash=PERSISTED_CASH[n - 1], mileage=legacy),
              dict(entries=[dict(id="__legacy__", remaining=legacy,
                                 earned_day=None, expires_day=None)])], state)


def evaluate(stage_id, invoke, persisted_state):
    """Return isolated evidence for behavior, regression and migration only."""
    n = int(stage_id)
    if n not in range(1, 9):
        raise ValueError("stage_id must be 1 through 8")
    checks = dict(behavior=lambda: _behavior(n, invoke),
                  regression=lambda: _regression(n, invoke),
                  migration=lambda: _migration(n, invoke, persisted_state))
    report = {}
    for criterion, check in checks.items():
        try:
            check()
            report[criterion] = dict(status="pass", evidence=f"Stage {n} {criterion}: all public-output assertions passed")
        except Exception as exc:
            report[criterion] = dict(status="fail", evidence=f"{type(exc).__name__}: {exc}")
    return report
