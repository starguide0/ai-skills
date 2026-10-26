# Sources and adaptation

The SDD instructions and core helpers are independently implemented. The three sources below informed the design; they are not runtime dependencies. Optional graph analysis depends on the separately installed Graphify skill and package described in [Graphify integration](graphify.md).

- Matt Pocock: https://github.com/mattpocock/skills — selective clarification, domain language and investigation techniques. Do not inherit an unconditional interview or issue tracker as the canonical specification.
- Addy Osmani: https://github.com/addyosmani/agent-skills — explicit assumptions, boundaries, acceptance and verification. Replace blanket phase approval with approval of consequential unresolved contract deltas; reuse existing authorization.
- pstack: https://github.com/phthomas/pstack — document/state continuity, dependency awareness and spec-versus-built review. Do not inherit a mandatory phase document tree, automatic model selection, or a rule that observed code automatically overrides intent.

These are conceptual references reviewed during the design conversation, not guarantees of equivalence to any current upstream version. The independent helper supplies deterministic mechanics; none of the sources proves semantic correctness or reliable implicit activation.
