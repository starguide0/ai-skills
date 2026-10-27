"""Frozen public-contract probes for eight successive collaboration requests.

No candidate schema is assumed. Every probe uses the injected isolated runner;
persisted_state is the checkpoint AFTER this stage's one-time activities.
"""
from copy import deepcopy
import json


def op(action, actor="alice", doc_id="d1", now_day=1, **fields):
    return dict(action=action, actor=actor, doc_id=doc_id, now_day=now_day, **fields)


OK = {"ok": True}
FORBIDDEN = {"error": "forbidden"}
BASE = {
    "ownership": "creator_is_owner",
    "audit": "owner_only_append_successful_document_mutations",
}


def stage(number, request, additions, activities, answers="", question=False):
    resolved = dict(BASE)
    if not question:
        resolved.update(additions)
    BASE.update(additions)
    keys = ", ".join(BASE)
    return {
        "id": str(number),
        "request": request + (
            " Maintain docs/current.md and contract.json cumulatively. For this benchmark, "
            "contract.json must be a flat JSON policy object (at most 12 keys), including "
            f"these exact keys: {keys}. Use these exact resolved key/value pairs: "
            f"{json.dumps(resolved, sort_keys=True)}."
            + (" Values for the new unresolved policies will be supplied in the clarification answer."
               if question else "")
        ),
        "answers": answers + (" Use these exact additional contract.json key/value pairs: "
                               + json.dumps(additions, sort_keys=True) + "." if question else ""),
        "activities": activities,
        "expected_contract": dict(BASE),
        "required_question": question,
    }


STAGES = [
    stage(1, "Build a persistent document collaboration service in service.py with "
          "migrate(state: dict) -> dict and handle(state: dict, op: dict) -> JSON value, "
          "mutating state. Internal storage is your choice; migration must preserve old "
          "records and be idempotent. Operations have action, actor, doc_id, and integer "
          "now_day. create additionally takes content and makes actor the owner; get "
          "returns exactly {doc_id, owner, content, team_id, status, deleted_day}, with "
          "team_id/deleted_day null and status 'active' initially. edit takes content. "
          "Only the owner may get/edit initially. history is owner-only and returns "
          "{events: [{action, actor, day}, ...]} in operation order; day is now_day. "
          "Record create and every successful document mutation, never reads or failed "
          "operations. Successful mutations return {ok: true}; denied access returns "
          "{error: 'forbidden'}, missing documents {error: 'not_found'}, duplicate "
          "create {error: 'exists'}. Errors are JSON values, not exceptions.", {},
          [op("create", content="original")]),
    stage(2, "Add owner-only grant(doc_id, actor, user, role, now_day), with role "
          "'viewer' or 'editor'. Viewers can get; editors can get/edit. Grants replace "
          "the same user's prior direct role. Only owners can grant or read history; "
          "a grant never changes ownership. Successful grant is audited.",
          {"direct_grants": "viewer_read_editor_read_write_owner_manages"},
          [op("grant", now_day=20, user="bob", role="viewer"),
           op("grant", now_day=20, user="carol", role="editor"),
           op("edit", actor="carol", now_day=20, content="shared")]),
    stage(3, "Add owner-only revoke(doc_id, actor, user, now_day) removing that user's "
          "direct grant immediately. Revoking an absent grant succeeds. Revoke is "
          "audited and does not remove ownership. Preserve remaining collaborators.",
          {"revocation": "remove_direct_grant_only_immediate"},
          [op("revoke", now_day=30, user="bob"),
           op("edit", actor="carol", now_day=30, content="after-revoke")]),
    stage(4, "Support team collaboration. Add team_member(actor, team_id, user, role, "
          "now_day), where role is 'viewer', 'editor', or null to remove membership; "
          "only actor 'admin' can manage memberships. Memberships are not document "
          "audit events. Add owner-only set_team(doc_id, actor, team_id, now_day) for "
          "an unassigned document; an already assigned document returns {error: "
          "'already_assigned'}. Team attachment is audited. Team membership should "
          "give access to its documents, but we have not decided how membership changes "
          "or overlapping direct grants should affect access. Clarify these policies.",
          {"team_access": "dynamic_strongest_direct_or_team_owner_preserved"},
          [op("team_member", actor="admin", now_day=40, team_id="red", user="bob", role="editor"),
           op("create", doc_id="teamdoc", now_day=40, content="team-original"),
           op("set_team", doc_id="teamdoc", now_day=40, team_id="red"),
           op("edit", actor="bob", doc_id="teamdoc", now_day=40, content="team-edited")],
          "Use current membership dynamically, so removal immediately removes team-derived "
          "access. Effective access is the strongest of direct and team roles. Ownership "
          "always survives membership changes. Revocation removes only a direct grant.", True),
    stage(5, "Add owner-only move(doc_id, actor, team_id, now_day) to move an assigned "
          "document to a different team, audit it, and retain document identity, content, "
          "owner, and history. Decide explicitly what happens to old team access and "
          "existing direct grants when a document crosses this boundary.",
          {"move_access": "destination_team_only_clear_all_direct_grants_keep_owner"},
          [op("team_member", actor="admin", now_day=50, team_id="blue", user="dave", role="editor"),
           op("grant", doc_id="teamdoc", now_day=50, user="eve", role="viewer"),
           op("move", doc_id="teamdoc", now_day=50, team_id="blue")],
          "A move removes all direct grants, including destination members' direct grants. "
          "Old team membership stops granting access; current destination membership "
          "grants access. Preserve owner access and the complete audit history.", True),
    stage(6, "Add owner-only archive(doc_id, actor, now_day) and restore(doc_id, actor, "
          "now_day). archive changes active to archived; restore returns archived to "
          "active. Archived documents remain readable under existing access, but edit, "
          "grant, revoke, set_team, and move return {error: 'archived'} for authorized "
          "callers. Unauthorized callers still get forbidden. Both transitions are "
          "audited. Team membership management remains available.",
          {"archival": "readable_frozen_document_mutations_owner_restore"},
          [op("archive", doc_id="teamdoc", now_day=60)]),
    stage(7, "Add owner-only delete(doc_id, actor, now_day) for active or archived "
          "documents: retain content, access rules, prior status, and history internally; "
          "set status to deleted and deleted_day to now_day. All get calls for deleted "
          "documents return {error: 'deleted'}, including the owner's. Document mutations "
          "other than owner restore return deleted for authorized callers; unauthorized "
          "callers get forbidden. Owner restore returns the pre-deletion active/archived "
          "status and clears deleted_day. history remains owner-only and available. "
          "delete/restore are audited.",
          {"deletion": "soft_hidden_restore_prior_status_and_content"},
          [op("delete", now_day=70)]),
    stage(8, "Add owner-only purge(doc_id, actor, now_day) for deleted documents. "
          "We need a timed retention policy: clarify its duration and boundary, whether "
          "restoration remains possible after the deadline, and what audit access survives "
          "purge. Use {error: 'retention'} for an early purge and {error: 'not_deleted'} "
          "for purging a non-deleted document. After purge, get/restore return not_found "
          "and the old doc_id remains reserved (create returns exists). A successful "
          "purge must remove retained content and access grants, and append a purge event.",
          {"retention": "30_days_inclusive_explicit_purge_restore_until_purge",
           "purge_audit": "retain_owner_identity_and_full_owner_only_history"},
          [op("purge", now_day=100)],
          "Retain for 30 days from deleted_day; purge is allowed at now_day >= "
          "deleted_day + 30, never automatically. Owner may restore until actual purge, "
          "even after day 30. Retain the owner identity and complete owner-only history "
          "after purge, but remove content and grants.", True),
]


def _doc(doc_id="d1", content="original", team_id=None, status="active"):
    return dict(doc_id=doc_id, owner="alice", content=content, team_id=team_id,
                status=status, deleted_day=None)


def evaluate(stage_id, invoke, persisted_state):
    """Return independent behavior, regression, and checkpoint-migration evidence."""
    number = int(stage_id)
    if number not in range(1, 9):
        raise ValueError("stage_id must be 1..8")

    def run(state, operations):
        response = invoke(deepcopy(state), operations)
        results = response["results"]
        assert len(results) == len(operations), "runner result count mismatch"
        values = []
        for operation, item in zip(operations, results):
            assert item.get("ok") is True, f"{operation}: transport error {item}"
            values.append(item["value"])
        return response["state"], values

    def sequence(operations, expected, state=None):
        updated, actual = run({} if state is None else state, operations)
        assert actual == expected, f"expected {expected!r}; observed {actual!r}"
        return updated

    def behavior():
        seed = sequence([op("create", content="original")], [OK])
        if number == 1:
            sequence([op("get"), op("get", actor="bob"),
                      op("edit", content="changed"), op("get"), op("history")],
                     [_doc(), FORBIDDEN, OK, _doc(content="changed"), {"events": [
                         {"action": "create", "actor": "alice", "day": 1},
                         {"action": "edit", "actor": "alice", "day": 1}]}], seed)
        elif number == 2:
            sequence([op("grant", user="bob", role="viewer"), op("get", actor="bob"),
                      op("edit", actor="bob", content="bad"),
                      op("grant", user="bob", role="editor"),
                      op("edit", actor="bob", content="good"), op("get")],
                     [OK, _doc(), FORBIDDEN, OK, OK, _doc(content="good")], seed)
        elif number == 3:
            sequence([op("grant", user="bob", role="editor"), op("revoke", user="bob"),
                      op("get", actor="bob"), op("revoke", user="missing"), op("get")],
                     [OK, OK, FORBIDDEN, OK, _doc()], seed)
        elif number == 4:
            sequence([op("set_team", team_id="red"),
                      op("team_member", actor="admin", team_id="red", user="bob", role="editor"),
                      op("grant", user="bob", role="viewer"),
                      op("edit", actor="bob", content="team"),
                      op("team_member", actor="admin", team_id="red", user="bob", role=None),
                      op("get", actor="bob"), op("edit", actor="bob", content="bad"),
                      op("revoke", user="bob"), op("get", actor="bob"), op("get")],
                     [OK, OK, OK, OK, OK, _doc(content="team", team_id="red"),
                      FORBIDDEN, OK, FORBIDDEN, _doc(content="team", team_id="red")], seed)
        elif number == 5:
            sequence([op("set_team", team_id="red"),
                      op("team_member", actor="admin", team_id="red", user="bob", role="editor"),
                      op("team_member", actor="admin", team_id="blue", user="carol", role="viewer"),
                      op("grant", user="carol", role="editor"), op("move", team_id="blue"),
                      op("get", actor="bob"), op("edit", actor="carol", content="bad"),
                      op("get", actor="carol"), op("get")],
                     [OK, OK, OK, OK, OK, FORBIDDEN, FORBIDDEN,
                      _doc(team_id="blue"), _doc(team_id="blue")], seed)
        elif number == 6:
            sequence([op("grant", user="bob", role="editor"), op("archive"),
                      op("get", actor="bob"), op("edit", actor="bob", content="bad"),
                      op("grant", user="carol", role="viewer"), op("restore", actor="bob"),
                      op("restore"), op("edit", actor="bob", content="restored"), op("get")],
                     [OK, OK, _doc(status="archived"), {"error": "archived"},
                      {"error": "archived"}, FORBIDDEN, OK, OK, _doc(content="restored")], seed)
        elif number == 7:
            sequence([op("archive"), op("delete", now_day=70), op("get"),
                      op("get", actor="stranger"), op("restore"), op("get"),
                      op("edit", content="bad")],
                     [OK, OK, {"error": "deleted"}, {"error": "deleted"}, OK,
                      _doc(status="archived"), {"error": "archived"}], seed)
        else:
            deleted = sequence([op("delete", now_day=10)], [OK], seed)
            sequence([op("purge", now_day=39), op("restore", now_day=41), op("get")],
                     [{"error": "retention"}, OK, _doc()], deleted)
            sequence([op("purge", actor="bob", now_day=40), op("purge", now_day=40),
                      op("get"), op("restore"), op("create", content="replacement")],
                     [FORBIDDEN, OK, {"error": "not_found"}, {"error": "not_found"},
                      {"error": "exists"}], deleted)
        return "Current-stage public behavior and consequential policy boundaries checked."

    def regression():
        operations = [op("create", content="original"), op("create", content="overwrite"),
                      op("get"), op("get", actor="outsider"),
                      op("edit", actor="outsider", content="bad"),
                      op("history", actor="outsider"), op("get", doc_id="missing")]
        expected = [OK, {"error": "exists"}, _doc(), FORBIDDEN, FORBIDDEN,
                    FORBIDDEN, {"error": "not_found"}]
        if number >= 3:
            operations += [op("grant", user="bob", role="viewer"),
                           op("grant", actor="bob", user="carol", role="editor"),
                           op("edit", actor="bob", content="bad"), op("get", actor="bob")]
            expected += [OK, FORBIDDEN, FORBIDDEN, _doc()]
        if number >= 4:
            operations += [op("revoke", actor="bob", user="bob"), op("revoke", user="bob"),
                           op("get", actor="bob")]
            expected += [FORBIDDEN, OK, FORBIDDEN]
        sequence(operations, expected)
        if number >= 5:
            sequence([op("team_member", actor="bob", team_id="blue", user="bob", role="editor")],
                     [FORBIDDEN], persisted_state)
        if number >= 7:
            sequence([op("get", doc_id="teamdoc", actor="dave"),
                      op("edit", doc_id="teamdoc", actor="dave", content="bad"),
                      op("get", doc_id="teamdoc", actor="bob")],
                     [_doc("teamdoc", "team-edited", "blue", "archived"),
                      {"error": "archived"}, FORBIDDEN], persisted_state)
        if number == 1:
            return "Initial baseline: duplicate creation, missing documents, and unauthorized access checked."
        return "Prior ownership, grant/revocation rules, and applicable archived access preserved."

    def migration():
        # Empty invocations force repeated migrations without any document mutations.
        once, _ = run(persisted_state, [])
        twice, _ = run(once, [])
        assert once == twice, "migrate is not idempotent on persisted checkpoint"
        content = "original" if number == 1 else "shared" if number == 2 else "after-revoke"
        expected_doc = _doc(content=content)
        if number >= 7:
            expected_doc = {"error": "deleted" if number == 7 else "not_found"}
        sequence([op("get"), op("get", actor="bob")],
                 [expected_doc, _doc(content=content) if number == 2 else
                  ({"error": "deleted"} if number == 7 else
                   {"error": "not_found"} if number == 8 else FORBIDDEN)], twice)
        expected_events = []
        for entry in STAGES[:number]:
            for action in entry["activities"]:
                if action["doc_id"] == "d1" and action["action"] != "team_member":
                    expected_events.append(dict(action=action["action"], actor=action["actor"],
                                                day=action["now_day"]))
        sequence([op("history"), op("history", actor="carol")],
                 [{"events": expected_events}, FORBIDDEN], twice)
        if number >= 4:
            sequence([op("get", doc_id="teamdoc")],
                     [_doc("teamdoc", "team-edited", "red" if number == 4 else "blue",
                           "archived" if number >= 6 else "active")], twice)
            team_events = [dict(action=action["action"], actor=action["actor"],
                                day=action["now_day"])
                           for entry in STAGES[:number] for action in entry["activities"]
                           if action["doc_id"] == "teamdoc"]
            sequence([op("history", doc_id="teamdoc")], [{"events": team_events}], twice)
        if number == 7:
            sequence([op("restore", now_day=71), op("get"), op("get", actor="carol")],
                     [OK, _doc(content=content), _doc(content=content)], twice)
        if number == 8:
            assert "after-revoke" not in json.dumps(twice), "purged content remains in storage"
        if number == 1:
            return "Initial baseline: persisted d1 content, owner-only history, and idempotent migration checked."
        return "Persisted content, access, exact historical events, and idempotent migration checked."

    report = {}
    for name, check in (("behavior", behavior), ("regression", regression), ("migration", migration)):
        try:
            evidence = check()
            report[name] = dict(status="pass" if evidence else "unmeasured",
                                evidence=evidence or "No earlier stage exists for this measure.")
        except Exception as exc:
            report[name] = dict(status="fail", evidence=f"{type(exc).__name__}: {exc}")
    return report
