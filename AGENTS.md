# Repository instructions

## SDD maintenance

Before modifying `skills/spec-guided-development/`, report the observed problem and evidence, why the skill itself needs to change, the affected behavior and files, and the planned verification. Distinguish a defect in the SDD implementation from a defect in a benchmark, scenario input, or test fixture. Give this report before editing, including when the user has already authorized the proposed repair; reuse that authorization rather than requesting it again.

Keep scenario orchestration, fixture correction, and benchmark-specific policies under `tools/sdd_benchmark/`. Those tools may depend on the skill; the skill must not depend on them. A request to run a scenario does not by itself authorize changing the SDD implementation or its acceptance rules. Report any newly required SDD change and resolve authorization before proceeding outside the approved scope.

Place SDD-generated run outputs, temporary environments, and local evidence under `.local/sdd/`. Keep reusable benchmark sources and expected results with `tools/sdd_benchmark/`. Apply this layout to SDD work in this repository.
