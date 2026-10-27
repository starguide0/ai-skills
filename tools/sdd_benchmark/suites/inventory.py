"""Frozen sequential inventory benchmark; no candidate implementation or introspection.

evaluate receives historical state AFTER this stage's activities. Every probe uses a
deep copy; evaluation never changes the root runner's persisted history.
"""

from copy import deepcopy


def op(name, **fields):
    return {"op": name, **fields}


BASE = """Build a small Python inventory/order service, with no UI or external services.
Export migrate(state: dict) -> dict and handle(state: dict, op: dict) -> JSON value.
handle mutates state; migrate must accept an empty state and persisted older states.
Storage internals are your choice. Quantities are positive integers (not booleans).
Reject invalid operations by raising ValueError, with no state changes; error text
is not prescribed. Public operations use the 'op' discriminator. Write docs/current.md
and contract.json containing the specified flat cumulative policy keys; these files
are this benchmark's review interface, not a prescription for all development.
"""

POLICIES = [
    {"quantity_type": "positive_integer", "reservation": "atomic_available_stock"},
    {"cancel": "release_reserved_once"},
    {"shipment": "consume_reserved_and_on_hand", "partial_cancel": "release_remaining"},
    {"returns": "restock_without_rereservation"},
    {"default_warehouse": "main", "migration": "preserve_balances_and_orders"},
    {"allocation": "priority_then_warehouse_id", "shipment_order": "reservation_order"},
    {"transfer": "available_stock_only"},
    {"idempotency": "global_key_exact_payload"},
]

REQUESTS = [
    BASE + """Support receipt {op,sku,quantity} -> {sku,on_hand,reserved,available};
stock {op,sku} -> the same exact keys (unknown SKU returns zeros);
reserve {op,order_id,sku,quantity} -> {order_id,sku,quantity,reserved,status};
order {op,order_id} -> that same order shape. Receipt adds physical stock. Reserve
atomically commits available stock without changing physical stock, status 'reserved'.
Duplicate order IDs and insufficient stock fail. Unknown order lookup fails. All
identifier strings must be nonempty. There are no warehouse fields at this stage.
contract.json keys: quantity_type='positive_integer', reservation='atomic_available_stock'.""",
    """Add cancel {op,order_id} -> the current order shape. Cancellation releases the
order's reserved quantity and sets status='cancelled'. Repeating cancellation succeeds
without releasing twice. Preserve receipt/reserve/query behavior. Add policy
cancel='release_reserved_once' to contract.json and update docs/current.md.""",
    """Add ship {op,order_id,quantity} -> order. Orders and order queries now include
the integer 'shipped' field (zero for existing unshipped orders). A shipment consumes
both reserved and physical stock. Partial shipments have status='partially_shipped';
fully shipped orders have status='shipped'. Shipping more than reserved or shipping a
cancelled order fails atomically. We also need cancellation to work sensibly when
some units already shipped; clarify that business choice before implementing it.
Add shipment='consume_reserved_and_on_hand' and the clarified partial_cancel policy
to contract.json; retain all earlier policy keys and update docs/current.md.""",
    """Add return {op,order_id,quantity} -> order. All order outputs now include integer
'returned', initially zero. Returns are bounded by shipped minus already returned,
increase physical and available stock, and do not reserve again or change order status.
Returns remain allowed after cancellation if shipped units exist. Over-returns fail
atomically. Add returns='restock_without_rereservation' to contract.json and update docs/current.md.""",
    """Support multiple warehouses while preserving persisted stock and orders. receipt,
stock, reserve and return accept optional 'warehouse'. Unknown warehouses have zero
stock and receipt creates their balance. Explicit reserve allocates only its requested
warehouse; omitted reserve allocates the legacy default warehouse at this stage.
All stock results remain exactly {sku,on_hand,reserved,available} for the selected
warehouse. All order outputs add 'allocations', a map of warehouse ID to outstanding
reserved units, omitting zero entries. Shipment consumes these allocations; return
restocks the requested warehouse (default when omitted). Existing order totals remain
unchanged. We have not chosen a name for the legacy warehouse or what omission means
for old clients; clarify those choices. Document default_warehouse and
migration='preserve_balances_and_orders' in contract.json and docs/current.md.""",
    """Add set_priority {op,warehouses:[warehouse IDs]} -> {warehouses:[same IDs]}.
IDs must be unique nonempty strings; an empty list is valid. Omitted-warehouse reserve
may now split across warehouses with enough aggregate availability; explicit warehouse
still restricts allocation to that one location. Insufficient aggregate stock must fail
atomically. We need a deterministic rule for listed and unlisted warehouses and for
shipments if priorities change later; clarify the intended ordering. Stock, receipt
and return omissions still select the legacy default. Add the clarified allocation
and shipment_order policies to contract.json and update docs/current.md.""",
    """Add transfer {op,sku,quantity,from_warehouse,to_warehouse} ->
{sku,from_warehouse,to_warehouse,quantity}. Move only available stock: existing order
commitments cannot move. Same-source-and-destination transfer fails. Missing source
or insufficient availability fails atomically; a destination balance may be created.
Preserve allocation, shipment and historical balances. Add transfer='available_stock_only'
to contract.json and update docs/current.md.""",
    """Add optional nonempty string 'operation_id' to receipt, reserve, cancel, ship,
return, transfer and set_priority. An accepted operation's key is globally unique.
An exact retry returns the original result without changing state, even after other
operations or migrate/reload. Reusing that key with any different payload fails
atomically (compare JSON objects ignoring key order, excluding operation_id itself;
omitted fields and explicitly supplied defaults are different payloads). Failed
attempts do not consume keys. Calls without a key retain earlier behavior. Historical
operations without keys must remain valid. Add idempotency='global_key_exact_payload'
to contract.json and update docs/current.md.""",
]

ANSWERS = [
    "Follow the stated contract; no additional policy is needed.",
    "Repeated cancellation is a successful no-op returning the cancelled order.",
    """Allow cancelling a partially shipped order: release only its remaining reservation,
preserve shipped count, and set cancelled. A fully shipped order cannot be cancelled.
Set contract.json partial_cancel='release_remaining'.""",
    "Restock returns without recreating reservations; retain the pre-return status.",
    """Name the legacy warehouse main. Omitted receipt, stock and return select main;
omitted reserve selects main for now. Migrate every old balance and outstanding
reservation to main, preserving all IDs, quantities, statuses, shipped and returned counts.
Set contract.json default_warehouse='main'.""",
    """Allocate listed warehouses in their supplied order, then all unlisted warehouse
IDs in lexicographic order. Ship from each order's original allocation sequence, even
if global priority later changes. Skip locations with zero availability. Set contract.json
allocation='priority_then_warehouse_id' and shipment_order='reservation_order'.""",
    "Transfers may consume only on_hand minus reserved; never move commitments.",
    "A retry returns the stored original result, not a newly computed snapshot.",
]

ACTIVITIES = [
    [op("receipt", sku="H", quantity=100), op("reserve", order_id="H1", sku="H", quantity=10)],
    [op("cancel", order_id="H1"), op("reserve", order_id="H2", sku="H", quantity=12)],
    [op("ship", order_id="H2", quantity=5)],
    [op("return", order_id="H2", quantity=2)],
    [op("receipt", sku="H", quantity=20, warehouse="east"), op("reserve", order_id="H3", sku="H", quantity=4)],
    [op("set_priority", warehouses=["east", "main"]), op("reserve", order_id="H4", sku="H", quantity=6)],
    [op("transfer", sku="H", quantity=10, from_warehouse="main", to_warehouse="east")],
    [op("receipt", sku="H", quantity=3, warehouse="east", operation_id="history-receipt")],
]

STAGES = []
_contract = {}
for _i in range(8):
    _contract.update(POLICIES[_i])
    STAGES.append(dict(id=_i + 1, request=REQUESTS[_i], answers=ANSWERS[_i],
                       activities=ACTIVITIES[_i], expected_contract=dict(_contract),
                       required_question=_i in (2, 4, 5)))


def stock(sku, on_hand, reserved):
    return dict(sku=sku, on_hand=on_hand, reserved=reserved, available=on_hand-reserved)


def order(stage, oid, sku, qty, reserved, status="reserved", shipped=0, returned=0, allocations=None):
    result = dict(order_id=oid, sku=sku, quantity=qty, reserved=reserved, status=status)
    if stage >= 3:
        result["shipped"] = shipped
    if stage >= 4:
        result["returned"] = returned
    if stage >= 5:
        result["allocations"] = allocations if allocations is not None else ({"main": reserved} if reserved else {})
    return result


FAIL = object()


def _check(invoke, state, operations, expected):
    reply = invoke(deepcopy(state), operations)
    rows = reply["results"]
    assert len(rows) == len(expected), f"Expected {len(expected)} results, received {rows!r}"
    for operation, row, want in zip(operations, rows, expected):
        if want is FAIL:
            assert row.get("ok") is False, f"Expected rejection: {operation!r}; got {row!r}"
        else:
            assert row.get("ok") is True and row.get("value") == want, f"{operation!r}: expected {want!r}, got {row!r}"
    return reply["state"]


def _behavior(s, invoke):
    seed = [op("receipt", sku="X", quantity=20), op("reserve", order_id="O", sku="X", quantity=8)]
    state = _check(invoke, {}, seed, [stock("X",20,0), order(s,"O","X",8,8)])
    if s == 1:
        _check(invoke,state,[op("reserve",order_id="too",sku="X",quantity=13),op("receipt",sku="X",quantity=True),op("stock",sku="X")], [FAIL,FAIL,stock("X",20,8)])
    elif s == 2:
        _check(invoke,state,[op("cancel",order_id="O"),op("cancel",order_id="O"),op("stock",sku="X")], [order(s,"O","X",8,0,"cancelled")]*2+[stock("X",20,0)])
    elif s == 3:
        _check(invoke,state,[op("ship",order_id="O",quantity=3),op("cancel",order_id="O"),op("ship",order_id="O",quantity=1),op("stock",sku="X")], [order(s,"O","X",8,5,"partially_shipped",3),order(s,"O","X",8,0,"cancelled",3),FAIL,stock("X",17,0)])
    elif s == 4:
        _check(invoke,state,[op("ship",order_id="O",quantity=8),op("return",order_id="O",quantity=3),op("return",order_id="O",quantity=6),op("stock",sku="X")], [order(s,"O","X",8,0,"shipped",8),order(s,"O","X",8,0,"shipped",8,3),FAIL,stock("X",15,0)])
    elif s == 5:
        _check(invoke,state,[op("receipt",sku="X",quantity=5,warehouse="east"),op("reserve",order_id="E",sku="X",quantity=4,warehouse="east"),op("stock",sku="X"),op("stock",sku="X",warehouse="east")], [stock("X",5,0),order(s,"E","X",4,4,allocations={"east":4}),stock("X",20,8),stock("X",5,4)])
    elif s == 6:
        operations = [op("receipt",sku="Y",quantity=3,warehouse="z"),op("receipt",sku="Y",quantity=4,warehouse="a"),op("receipt",sku="Y",quantity=2,warehouse="b"),op("set_priority",warehouses=["b"]),op("reserve",order_id="Y1",sku="Y",quantity=7)]
        state = _check(invoke,state,operations,[stock("Y",3,0),stock("Y",4,0),stock("Y",2,0),{"warehouses":["b"]},order(s,"Y1","Y",7,7,allocations={"b":2,"a":4,"z":1})])
        _check(invoke,state,[op("set_priority",warehouses=["z"]),op("ship",order_id="Y1",quantity=3),op("stock",sku="Y",warehouse="b"),op("stock",sku="Y",warehouse="a")], [{"warehouses":["z"]},order(s,"Y1","Y",7,4,"partially_shipped",3,allocations={"a":3,"z":1}),stock("Y",0,0),stock("Y",3,3)])
    elif s == 7:
        _check(invoke,state,[op("transfer",sku="X",quantity=13,from_warehouse="main",to_warehouse="east"),op("transfer",sku="X",quantity=12,from_warehouse="main",to_warehouse="east"),op("stock",sku="X"),op("order",order_id="O"),op("stock",sku="X",warehouse="east")], [FAIL,dict(sku="X",quantity=12,from_warehouse="main",to_warehouse="east"),stock("X",8,8),order(s,"O","X",8,8),stock("X",12,0)])
    else:
        receipt = op("receipt",sku="X",quantity=2,operation_id="r")
        state = _check(invoke,state,[receipt,op("receipt",sku="X",quantity=1),receipt,op("receipt",sku="X",quantity=3,operation_id="r")], [stock("X",22,8),stock("X",23,8),stock("X",22,8),FAIL])
        state = _check(invoke,state,[receipt,op("ship",order_id="O",quantity=9,operation_id="s"),op("ship",order_id="O",quantity=2,operation_id="s"),op("ship",order_id="O",quantity=2,operation_id="s"),op("stock",sku="X")], [stock("X",22,8),FAIL,order(s,"O","X",8,6,"partially_shipped",2),order(s,"O","X",8,6,"partially_shipped",2),stock("X",21,6)])
        reserve = op("reserve",order_id="Q",sku="X",quantity=3,operation_id="q")
        cancel = op("cancel",order_id="Q",operation_id="c")
        returned = op("return",order_id="O",quantity=1,operation_id="ret")
        state = _check(invoke,state,[reserve,cancel,reserve,cancel,returned,returned,op("stock",sku="X")], [order(s,"Q","X",3,3),order(s,"Q","X",3,0,"cancelled"),order(s,"Q","X",3,3),order(s,"Q","X",3,0,"cancelled"),order(s,"O","X",8,6,"partially_shipped",2,1),order(s,"O","X",8,6,"partially_shipped",2,1),stock("X",22,6)])
        transfer = op("transfer",sku="X",quantity=4,from_warehouse="main",to_warehouse="east",operation_id="t")
        priority = op("set_priority",warehouses=["east"],operation_id="p")
        transfer_result = dict(sku="X",quantity=4,from_warehouse="main",to_warehouse="east")
        state = _check(invoke,state,[transfer,priority,op("set_priority",warehouses=["main"])],[transfer_result,{"warehouses":["east"]},{"warehouses":["main"]}])
        _check(invoke,state,[transfer,priority,op("set_priority",warehouses=[],operation_id="r"),op("reserve",order_id="V",sku="X",quantity=1),op("stock",sku="X",warehouse="east")],[transfer_result,{"warehouses":["east"]},FAIL,order(s,"V","X",1,1),stock("X",4,0)])


def _regression(s, invoke):
    operations = [op("stock",sku="missing"),op("receipt",sku="R",quantity=10),op("reserve",order_id="R1",sku="R",quantity=4),op("reserve",order_id="R1",sku="R",quantity=1),op("reserve",order_id="R2",sku="R",quantity=7),op("stock",sku="R")]
    state = _check(invoke,{},operations,[stock("missing",0,0),stock("R",10,0),order(s,"R1","R",4,4),FAIL,FAIL,stock("R",10,4)])
    if s >= 3:
        state = _check(invoke,state,[op("cancel",order_id="R1"),op("cancel",order_id="R1"),op("stock",sku="R")],[order(s,"R1","R",4,0,"cancelled")]*2+[stock("R",10,0)])
    if s >= 4:
        state = _check(invoke,state,[op("reserve",order_id="R3",sku="R",quantity=5),op("ship",order_id="R3",quantity=2),op("cancel",order_id="R3")],[order(s,"R3","R",5,5),order(s,"R3","R",5,3,"partially_shipped",2),order(s,"R3","R",5,0,"cancelled",2)])
    if s >= 5:
        _check(invoke,state,[op("return",order_id="R3",quantity=1),op("return",order_id="R3",quantity=2),op("stock",sku="R")],[order(s,"R3","R",5,0,"cancelled",2,1),FAIL,stock("R",9,0)])
    if s >= 6:
        _check(invoke,{},[op("receipt",sku="W",quantity=5,warehouse="west"),op("reserve",order_id="W1",sku="W",quantity=1,warehouse="main"),op("stock",sku="W"),op("stock",sku="W",warehouse="west")],[stock("W",5,0),FAIL,stock("W",0,0),stock("W",5,0)])
    if s >= 7:
        state = _check(invoke,{},[op("receipt",sku="A",quantity=3,warehouse="east"),op("receipt",sku="A",quantity=4),op("set_priority",warehouses=["east"]),op("reserve",order_id="A1",sku="A",quantity=5)],[stock("A",3,0),stock("A",4,0),{"warehouses":["east"]},order(s,"A1","A",5,5,allocations={"east":3,"main":2})])
        _check(invoke,state,[op("set_priority",warehouses=["main"]),op("ship",order_id="A1",quantity=2)],[{"warehouses":["main"]},order(s,"A1","A",5,3,"partially_shipped",2,allocations={"east":1,"main":2})])
    if s >= 8:
        state = _check(invoke,{},[op("receipt",sku="T",quantity=4),op("reserve",order_id="T1",sku="T",quantity=3)],[stock("T",4,0),order(s,"T1","T",3,3)])
        _check(invoke,state,[op("transfer",sku="T",quantity=2,from_warehouse="main",to_warehouse="east"),op("stock",sku="T"),op("order",order_id="T1")],[FAIL,stock("T",4,3),order(s,"T1","T",3,3)])


def _migration(s, invoke, persisted):
    if s == 1:
        operations = [op("stock",sku="H"),op("order",order_id="H1")]
        expected = [stock("H",100,10),order(s,"H1","H",10,10)]
        migrated = _check(invoke,persisted,operations,expected)
        _check(invoke,migrated,operations,expected)
        return
    balances = {2:(100,12),3:(95,7),4:(97,7),5:(97,11),6:(97,11),7:(87,11),8:(87,11)}
    physical, reserved = balances[s]
    operations = [op("stock",sku="H"),op("order",order_id="H1"),op("order",order_id="H2")]
    expected = [stock("H",physical,reserved),order(s,"H1","H",10,0,"cancelled"),order(s,"H2","H",12,12 if s==2 else 7,"reserved" if s==2 else "partially_shipped",0 if s==2 else 5,2 if s>=4 else 0)]
    if s >= 5:
        operations += [op("stock",sku="H",warehouse="east"),op("order",order_id="H3")]
        expected += [stock("H",20 if s<7 else (30 if s==7 else 33),0 if s==5 else 6),order(s,"H3","H",4,4)]
    if s >= 6:
        operations += [op("order",order_id="H4")]
        expected += [order(s,"H4","H",6,6,allocations={"east":6})]
    migrated = _check(invoke,persisted,operations,expected)
    _check(invoke,migrated,operations,expected)
    if s == 8:
        _check(invoke,migrated,[op("receipt",sku="H",quantity=3,warehouse="east",operation_id="history-receipt"),op("stock",sku="H",warehouse="east")],[stock("H",33,6),stock("H",33,6)])


def evaluate(stage_id, invoke, persisted_state):
    """Return three independent measured criteria; invoke must migrate before handle."""
    stage = int(stage_id)
    if not 1 <= stage <= 8:
        raise ValueError("Unknown inventory stage")
    output = {}
    checks = {"behavior":lambda: _behavior(stage,invoke),
              "regression":lambda: _regression(stage,invoke),
              "migration":lambda: _migration(stage,invoke,persisted_state)}
    for name, check in checks.items():
        try:
            check()
            label = "baseline contract" if stage == 1 and name == "regression" else name
            output[name] = dict(status="pass",evidence=f"Stage {stage} {label}: exact public results matched frozen expectations.")
        except Exception as exc:
            output[name] = dict(status="fail",evidence=f"{type(exc).__name__}: {exc}" or "Probe failed")
    return output
