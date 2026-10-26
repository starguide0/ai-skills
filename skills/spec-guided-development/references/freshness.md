# Shared specification freshness

Use `scripts/freshness.py` for on-demand publication of a folder-based specification revision. This is an advisory protocol: no resident process, watcher, read lock or automatic host registration. The [event runner](hooks.md) performs deterministic audits and checks when invoked by a host adapter. Agent Skills discovery alone does not run it on every turn.

After the user selects managed specifications, configure the actual canonical folders/files in `.sdd/freshness.json`:

```json
{"version":1,"roots":["specs"],"exclude":["specs/drafts/*","specs/graphify-out/*"]}
```

Roots must exist at initial publication and be project-relative. Later deletion of a root is published as `missing_roots` and does not prevent readers from checking the last publication. Missing owners require reconciliation, not an assumption that their constraints were approved for removal. Configure planning/design/schema files only when they actually own maintained facts. Keep runtime state, generated indexes and proposals outside these roots, or explicitly exclude them. All included file bytes and relative paths participate; no extension filter or Git commit is required. Added/deleted/renamed files change the hash. Symlinks are unsupported. Do not silently exclude unknown file types.

Use the host thread ID as a stable `session` identifier, or generate and retain one per chat. Never share another chat's acknowledgement. `<tool>` is the absolute helper path; `<root>` is the project root.

```text
python <tool> --root <root> audit
python <tool> --root <root> check --session <chat-id>
python <tool> --root <root> ack --session <chat-id> --hash <read-hash>
python <tool> --root <root> begin --session <chat-id>
python <tool> --root <root> end --session <chat-id>
```

- At adoption, chat resumption, before spec-dependent code changes, and when recovering interrupted work: `audit` recomputes/publishes from disk, repairing missed publication. It preserves other sessions' editing markers.
- Before a spec-dependent response/action: `check` reads the publication and advisory markers, not specification contents. If changed or never read, reread the configured specification corpus, reconcile earlier assumptions, then `ack` that exact hash. If the published hash changed during reading, repeat. A graph may locate evidence but does not replace refreshing the underlying specifications.
- Before editing specifications: `begin`. After the coherent edit: `end` computes the hash and clears only that session's marker. Run `end` even when changes were made through another editing tool. On failure/interruption the marker remains visible; do not automatically clear another session based on age. Confirm its work ended before closing that session's marker.
- If an editing marker exists, other chats may continue and read the current files. Mark the view as provisional; do not report that the representative hash proves current disk contents or treat partial edits as approved requirements. Reconcile again before final completion.

The publication describes the last successful scan, not a transactional snapshot. Two equal scans reduce unstable publication; concurrent writes can still occur afterward. `published:false` requests a later retry without locking readers. Publisher processes serialize scanning and replacement through a nonwaiting OS file guard; process exit releases it. Publication/session records use whole-file replacement, but cross-file transactions and tamper-proof proof of reading are not provided. Recovery occurs on an audit from an agent or host event; no activity means no automatic recovery. Approval and implementation state remain separate from this content hash. The event runner may publish intermediate edits while preserving editing markers.

## Graph freshness

After Graphify finishes against the audited specification revision, record the actual output:

```text
python <tool> --root <root> graph-record --hash <indexed-spec-hash> --graph .sdd/runtime/graphify-out/graph.json
python <tool> --root <root> graph-status
```

Recording checks the current disk hash and output existence. Status compares the published spec revision and graph output digest. This proves version association, not semantic completeness. If stale, rebuild before relying on its relationships; raw documents remain usable. Run audit before indexing to detect unpublished edits. Index scope must also record any code/config dependencies outside the spec corpus; this helper certifies only the configured specification corpus.

Freshness records live in `.sdd/runtime/freshness/`, already excluded from the approval helper's implementation fingerprints. Put derived graph output under `.sdd/runtime/graphify-out/` too, or explicitly account for a different output location in the project's change plan. Updating a read acknowledgement must not invalidate passing implementation checks. Establish freshness configuration before preparing a managed change.
