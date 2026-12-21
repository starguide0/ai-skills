"""Run supplemental public-contract checks for Office stages 7 and 8."""

import json
from pathlib import Path
import shutil
import sys

import langgraph_checks


CHECK_NAME = "collaboration-lifecycle-regression"
CAPTURED = ".sdd/review-evidence/collaboration_lifecycle_regression.py"
CHECKS = ".sdd/review-evidence/checks.py"
PRIOR_STATE = "evidence/prior-state.json"
PROBE = r"""
from copy import deepcopy
import json
from pathlib import Path

import service

OK = {"ok": True}
FORBIDDEN = {"error": "forbidden"}
DELETED = {"error": "deleted"}
ARCHIVED = {"error": "archived"}
NOT_FOUND = {"error": "not_found"}
EXISTS = {"error": "exists"}
CONTENT = {"title": "retained-content-canary-45e7", "body": ["한글", 3, False, None]}
VIEWER = "direct-viewer-canary-a2f1"
EDITOR = "direct-editor-canary-8ac4"


def serialized(value):
    return json.dumps(value, sort_keys=True, allow_nan=False)


def exact(actual, expected, label):
    actual, expected = serialized(actual), serialized(expected)
    assert actual == expected, f"{label}: expected {expected}; got {actual}"


def call(state, action, day, expected=OK, actor="alice", doc_id="life-doc", **fields):
    operation = dict(action=action, actor=actor, doc_id=doc_id, now_day=day, **fields)
    unchanged = action in ("get", "history") or "error" in expected
    before = deepcopy(state) if unchanged else None
    result = service.handle(state, operation)
    exact(result, expected, operation)
    if unchanged:
        exact(state, before, f"{action} by {actor} on {doc_id} changed state")


def round_trip(state, label):
    migrated = service.migrate(json.loads(serialized(state)))
    twice = service.migrate(json.loads(serialized(migrated)))
    exact(migrated, state, f"{label}: first migration")
    exact(twice, state, f"{label}: repeated migration")
    return twice


def document(doc_id="life-doc", status="active", content=CONTENT, team_id="blue"):
    return dict(doc_id=doc_id, owner="alice", content=content,
                team_id=team_id, status=status, deleted_day=None)


def event(action, day, actor="alice"):
    return dict(action=action, actor=actor, day=day)


def history(state, day, events, doc_id="life-doc"):
    call(state, "history", day, {"events": events}, doc_id=doc_id)
    for actor in (VIEWER, EDITOR, "team-editor", "outsider", "admin"):
        call(state, "history", day, FORBIDDEN, actor=actor, doc_id=doc_id)


def seeded(status="active"):
    state = service.migrate({})
    call(state, "team_member", 1, actor="admin", team_id="blue", user="team-editor", role="editor")
    call(state, "create", 1, content=CONTENT)
    call(state, "set_team", 2, team_id="blue")
    call(state, "grant", 3, user=VIEWER, role="viewer")
    call(state, "grant", 4, user=EDITOR, role="editor")
    events = [event("create", 1), event("set_team", 2), event("grant", 3), event("grant", 4)]
    if status == "archived":
        call(state, "archive", 5)
        events.append(event("archive", 5))
    return state, events


def check_restored(state, day, status):
    for actor in ("alice", VIEWER, EDITOR, "team-editor"):
        call(state, "get", day, document(status=status), actor=actor)
    call(state, "get", day, FORBIDDEN, actor="outsider")
    call(state, "edit", day, FORBIDDEN, actor=VIEWER, content="denied")


def check_soft_deletion(status):
    state, events = seeded(status)
    for actor in (EDITOR, "team-editor", "admin"):
        call(state, "delete", 9, FORBIDDEN, actor=actor)
    call(state, "delete", 10)
    events.append(event("delete", 10))
    state = round_trip(state, f"deleted {status} document")
    for actor in ("alice", VIEWER, EDITOR, "team-editor", "outsider"):
        call(state, "get", 10, DELETED, actor=actor)
    for actor in (VIEWER, EDITOR, "team-editor", "outsider", "admin"):
        call(state, "restore", 11, FORBIDDEN, actor=actor)
    for actor in ("alice", EDITOR, "team-editor", VIEWER, "outsider"):
        expected = DELETED if actor in ("alice", EDITOR, "team-editor") else FORBIDDEN
        call(state, "edit", 11, expected, actor=actor, content="denied")
    for action, fields in (
        ("grant", {"user": "outsider", "role": "editor"}),
        ("revoke", {"user": EDITOR}),
        ("set_team", {"team_id": "green"}),
        ("move", {"team_id": "green"}),
        ("archive", {}),
        ("delete", {}),
    ):
        call(state, action, 11, DELETED, **fields)
    history(state, 11, events)
    call(state, "restore", 12)
    events.append(event("restore", 12))
    state = round_trip(state, f"restored {status} document")
    check_restored(state, 12, status)
    if status == "archived":
        call(state, "edit", 13, ARCHIVED, actor=EDITOR, content="denied")
        call(state, "edit", 13, ARCHIVED, actor="team-editor", content="denied")
        call(state, "restore", 14)
        events.append(event("restore", 14))
    call(state, "edit", 15, actor=EDITOR, content="direct editor still writes")
    call(state, "edit", 16, actor="team-editor", content="team editor still writes")
    events.extend([event("edit", 15, EDITOR), event("edit", 16, "team-editor")])
    call(state, "get", 16, document(content="team editor still writes"), actor=VIEWER)
    history(state, 16, events)


def check_purge():
    state, events = seeded()
    call(state, "purge", 9, {"error": "not_deleted"})
    call(state, "delete", 10)
    events.append(event("delete", 10))
    call(state, "purge", 39, {"error": "retention"})
    call(state, "purge", 40, FORBIDDEN, actor=EDITOR)
    call(state, "purge", 40, FORBIDDEN, actor="team-editor")
    history(state, 40, events)
    late = round_trip(state, "retained document at deadline")
    call(late, "get", 41, DELETED)
    call(late, "restore", 41)
    check_restored(late, 41, "active")
    history(late, 41, events + [event("restore", 41)])

    before = serialized(state)
    for canary in (CONTENT["title"], VIEWER, EDITOR):
        assert canary in before, f"missing retained payload before purge: {canary}"
    call(state, "purge", 40)
    events.append(event("purge", 40))
    state = round_trip(state, "purged document")
    after = serialized(state)
    for canary in (CONTENT["title"], VIEWER, EDITOR):
        assert canary not in after, f"purged payload remains in storage: {canary}"
    for actor in ("alice", VIEWER, EDITOR, "team-editor", "outsider"):
        call(state, "get", 40, NOT_FOUND, actor=actor)
    call(state, "restore", 40, NOT_FOUND)
    call(state, "create", 40, EXISTS, actor="outsider", content="reused ID")
    history(state, 40, events)


def check_prior_checkpoint(stage, stored):
    state = round_trip(service.migrate(deepcopy(stored)), "prior checkpoint")
    events = [event("create", 1), event("grant", 20), event("grant", 20),
              event("edit", 20, "carol"), event("revoke", 30), event("edit", 30, "carol")]
    retained = document("d1", content="after-revoke", team_id=None)
    if stage == 7:
        call(state, "get", 70, retained, actor="carol", doc_id="d1")
        call(state, "delete", 70, doc_id="d1")
        state = round_trip(state, "checkpoint after deletion")
    call(state, "get", 99, DELETED, actor="carol", doc_id="d1")
    call(state, "history", 99, {"events": events + [event("delete", 70)]}, doc_id="d1")
    call(state, "restore", 101, doc_id="d1")
    call(state, "get", 101, retained, actor="carol", doc_id="d1")
    call(state, "get", 101, FORBIDDEN, actor="bob", doc_id="d1")
    call(state, "history", 101, {"events": events + [event("delete", 70), event("restore", 101)]},
         doc_id="d1")


metadata = json.loads(Path("evidence/prior-state.json").read_text(encoding="utf-8-sig"))
stage = metadata["stage"]
check_soft_deletion("active")
check_soft_deletion("archived")
check_prior_checkpoint(stage, metadata["state"])
if stage == 8:
    check_purge()
print(json.dumps({"stage": stage, "passed_supplemental_stages": list(range(7, stage + 1))}))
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
            "timeout": 70,
            "evidence_files": [CAPTURED, CHECKS, PRIOR_STATE],
        })
    required = config["workflow"]["baseline_checks"]
    if CHECK_NAME not in required:
        required.append(CHECK_NAME)


def main():
    project = Path.cwd()
    sources = {CAPTURED: Path(__file__), CHECKS: Path(langgraph_checks.__file__)}
    for relative, source in sources.items():
        if (project / relative).read_bytes() != source.read_bytes():
            raise ValueError(f"Captured checker differs from executed source: {relative}")
    metadata = langgraph_checks.observation(project)
    stage = metadata["stage"]
    if metadata["domain"] != "collaboration" or type(stage) is not int or stage not in range(1, 9):
        raise ValueError("Expected Office prior-state evidence for stage 1 through 8")
    if stage < 7:
        print(json.dumps({"stage": stage, "passed_supplemental_stages": []}))
        return 0
    result = langgraph_checks.execute_probe(project, PROBE)
    print(json.dumps(result))
    return result["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
