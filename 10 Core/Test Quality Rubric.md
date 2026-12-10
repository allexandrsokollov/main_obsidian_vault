---
type: guideline
status: active
scope: code
verified: 2026-12-10
tags:
  - python
  - bash
  - testing
  - review
  - quality-gates
---

# Test Quality Rubric

Use this local rubric to judge each new, materially changed, or specifically
reviewed test. It records the test-quality protocol supplied by the user on
2026-07-31.

## Scoring method

Score each applicable criterion using the test code and execution evidence.

| Score | Meaning |
| --- | --- |
| **2** | Evidence confirms full compliance. |
| **0.5** | Evidence confirms partial compliance. Name the specific gap. |
| **0** | The criterion is unmet or the evidence contradicts it. |
| **Unverified** | Evidence is missing. Count zero points and keep this status visible. |
| **Not applicable** | The criterion does not apply to the scenario. Record why and exclude it from the maximum. |

Record the reason for every result below 2 and for each exclusion. A missing
assertion or missing evidence still leaves the criterion applicable.

## Criteria

| Criterion | What a strong test demonstrates |
|---|---|
| **Protects meaningful behavior** | Verifies a current requirement, business rule, boundary, or known regression. |
| **Fails when the behavior is broken** | The exact case fails when a relevant defect is introduced. A relevant defect that survives earns 0. |
| **Checks the direct result against an independent expectation** | Checks the promised result or specific error against the contract, a known example, or an invariant. The implementation under test does not compute its own expected result. |
| **Fails for the correct reason** | The intended assertion detects the defect. Show that execution reached the relevant path when setup or a test double could cause a superficially similar failure. |
| **Runs deterministically in its intended job** | The test runs in its intended CI job and controls time, randomness, ordering, and shared state where they matter. A skip, expected failure, or retry masking a failure earns no full credit. |
| **Tests observable behavior** | Exercises the entry point used by real callers and checks outcomes visible at that boundary. Checks ordering when the order is part of the contract. |
| **Uses realistic dependencies** | Exercises the real behavior where it matters. Test doubles reproduce the relevant interface and behavior, including signatures and errors. |
| **Tests one understandable scenario with distinct value** | The name states the scenario and outcome. The case or parameter adds protection for a distinct behavior, boundary, or failure mode. |
| **Uses a meaningful case and discriminating data** | Covers a relevant success, failure, or boundary. The inputs distinguish a correct result from a plausible wrong one, such as matching and nonmatching records in a filter test. |
| **Is maintainable and has proportionate setup** | Setup, action, and expected result are easy to read. Each expensive dependency supports an assertion that needs it. |
| **Checks the complete API response body** | For an API test, checks the expected status and strictly compares the entire response body, for both success and error cases as applicable. Use the response rules below. |
| **Checks relevant side effects** | Verifies required work and the absence of forbidden work at the relevant observable boundaries. Use the side-effect checks below. |

### Complete API response

Award 2 only when the comparison covers all fields, nested values, types, and
unexpected fields. Compare JSON structurally. Preserve array order where it is
part of the contract. Control generated values through fixtures or verify them
against an independent source. Assert an empty body explicitly where required.
Award 0.5 for a partial body comparison or schema validation alone. A test that
checks the status alone earns 0 for this criterion.

### Side effects

Award 2 only when the test verifies every material required and forbidden
effect of the scenario. Award 0.5 when it observes some but misses a material
effect or verifies a call without checking the contract it carries. Award 0
when the scenario has relevant effects and the test checks none of them.
Use these checks where the contract requires them.

- **Persistence.** Read committed state from an independent transaction when
  durability matters. Check that state which must stay untouched did so.
- **Downstream calls and events.** Verify the destination, payload, and count
  when they are contractual. Check the absence of forbidden calls or events.
- **Failure and recovery.** Inject the intended failure. Verify committed,
  rolled-back, or compensated state and the absence of forbidden partial work.
- **Retry and idempotency.** Repeat the operation under the promised conditions.
  Verify the result and the resulting records, events, or jobs.
- **Scope isolation.** Seed data outside the target scope and verify that it
  remains untouched when the operation could affect it.
- **Asynchronous work.** Check the terminal state or completion event when the
  contract promises completion. Check the correct job was queued durably when
  the contract promises acceptance.

## Interpretation

The 12 criteria give a maximum of **24** when all apply. Report the earned
points and applicable maximum (`2 × applicable criteria`). For the bands,
calculate `24 × earned points ÷ applicable maximum` and classify before
rounding. For example, `18/22` becomes approximately `19.64/24` and stays below 20.

| Score on the 24-point scale | Decision |
| --- | --- |
| **20–24** | Strong if the conditions below are met. Address any remaining gaps. |
| **18 to under 20** | Improve. Keep the scenario and fix the gaps in its protection. |
| **Below 18** | Reconsider. Rewrite if it gives unique protection. Merge or remove if the requirement is obsolete or a named test provides equivalent protection. |

A strong test has no 0 or unverified results. It must earn 2 for meaningful
behavior, defect detection, the correct failure reason, and deterministic
execution. API response and side-effect checks must each earn 2 when applicable.
A score of 22/24 with 0 for the API body still requires improvement. Confirm
equivalent coverage at the relevant boundary, including material outcomes and
side effects, before consolidation or removal.

## Evidence and review workflow

1. Identify the requirement, rule, boundary, or defect the test claims to
   protect.
2. Run the test against the intended production behavior.
3. For new behavior and fixes, use RED-first. Capture the expected failure with
   a test-only change, then confirm the same test passes on the implementation.
   After implementing a feature, follow the targeted mutation protocol below.
4. Score all 12 criteria. Record the exact evidence of defect detection and
   explain any gaps, unverified results, or exclusions.
5. Check the conditions for a strong test and the score band. Record whether to
   keep, improve, rewrite, merge, or remove it, with the reason.

Do not manufacture a mutation that only breaks setup or an unrelated path.
Sensitivity evidence is valuable only when the test fails because the claimed
behavior changed.

## Post-implementation mutation protocol

After implementing a feature and passing its focused and related tests, run
targeted mutation testing against the changed production behavior.

- Use the target repository's configured mutation tool, command, environment,
  and dependency set. Do not introduce or reconfigure mutation tooling merely
  to make the check appear to pass.
- Start with the changed production files, functions, or modules and the tests
  intended to protect them. Expand the scope only when the behavior crosses a
  boundary that the narrow target cannot exercise credibly.
- Classify results as killed, survived, not covered, timed out or errored, or
  equivalent/out of scope. Do not rely on an aggregate mutation score alone.
- Treat a relevant surviving or uncovered mutant as missing test evidence.
  Strengthen the behavior-focused test, rerun the affected normal tests, and
  rerun the mutation target.
- Explain equivalent or out-of-scope mutants. Do not distort production code
  or add implementation-coupled assertions solely to kill a mutant.
- When the repository has no supported mutation runner, introduce the smallest
  relevant temporary defect when practical, confirm that the intended test
  fails for the expected reason, restore the production logic, and verify the
  final diff. Report this as targeted sensitivity evidence, not as a complete
  tool-based mutation run.
- Report the repository and working directory, exact command, mutated scope,
  tests exercised, result categories, disposition of relevant survivors, and
  any blocker or substitution.

There is no universal mutation-score threshold. A repository-specific stricter
threshold takes precedence. The shared gate is that relevant surviving and
uncovered mutants in the changed behavior are either resolved or explicitly
accounted for.

Related: [[Testing Strategy]] · [[Workflow and Quality Gates]] ·
[[Review Checklist]] · [[Bash Testing Strategy]] ·
[[Bash Workflow and Quality Gates]] · [[Bash Review Checklist]]
