# Graphify dependency

Graph-backed analysis depends on the upstream **graphify** Agent Skill and its `graphifyy` Python package. Basic SDD and freshness do not require it. Tested package: **0.9.94**, upstream source commit `c588b72d936927790a87ad009955078ed40562a3`, https://github.com/Graphify-Labs/graphify. The dependency is loaded on demand rather than copied into SDD instructions.

When the project has selected graph-backed management, first check for a compatible installed Graphify skill/interpreter and reuse it without reinstalling. If installation or a version change is needed, tell the user the package/version, destination, search/relationship purpose and network download. Offer installation or continuing without graph analysis, and wait for explicit approval. Graph mode selection is not installation consent. A prior explicit approval covering the same package/version and destination remains valid.

Only after approval, run `scripts/setup_graphify.py --env <explicit-tool-environment> --approval-evidence "<actual user approval reference>"` using Python 3.10+. This installs the pinned package and materializes its upstream generic `SKILL.md` and references inside that isolated environment. The evidence argument prevents accidental unqualified invocation; it does not authenticate the user. Read the returned skill file. Keep the environment outside the specification corpus and source control. No global instructions, automatic hooks, MCP server or watcher are installed by this helper. Do not bypass the consent requirement through upstream auto-install/upgrade instructions, direct pip commands, or test installations.

Apply these SDD integration constraints when using the dependency:

Use structured `context`/`impact` relations for recorded business meaning and decision provenance. Graphify adds navigation over the selected original sources/code. Exclude generated Markdown from the rule corpus; do not re-extract its prose as a competing specification.

1. Use only the user-selected project corpus. Check detected files against freshness roots/exclusions; report unsupported/skipped files. Put graph outputs outside the hashed specification roots, normally `.sdd/runtime/graphify-out/`, and pass the actual output path to queries. Adapt the upstream pipeline's output directory without changing its scan root; a working-directory change must not silently change corpus coverage.
2. Follow the upstream skill's extraction/build pipeline. Code structure can use deterministic extraction; prose relationships require the host agent's semantic reading. Use the current agent for prose extraction unless another backend is explicitly selected. Do not infer authorization to use a provider from an API key being present. Do not start watch/server/hooks or globally install/upgrade tools as a side effect.
3. Preserve evidence paths, relation direction and extracted/inferred distinctions. Search documents, trace relationships with `query`, `path`, `explain`, and inspect the original source before asserting a constraint. Missing graph edges mean unknown coverage, not proven independence.
4. Do not promote inferred edges to approved policy or overwrite `.sdd/config.json` dependencies automatically. Suggest confirmed dependency changes through the normal project review. An index is derived data, never a second canonical specification.
5. Audit before building and use `graph-record` after building. Check `graph-status` before graph-dependent answers. A stale index must be rebuilt or explicitly bypassed using source documents. Lack of Graphify should be reported; offer basic document search instead of claiming graph analysis occurred.

Verified local CLI forms (use the returned interpreter):

```text
<python> -m graphify query "<question>" --graph <graph.json>
<python> -m graphify path "<node-a>" "<node-b>" --graph <graph.json>
<python> -m graphify explain "<node>" --graph <graph.json>
```

The slash-command full pipeline is an Agent Skill workflow, not equivalent to a bare CLI `extract` call. Headless `extract` may select external LLM backends; do not substitute it silently. Read the installed upstream references for supported build/query options. Optional visualization/exports are only needed when they help the task.
