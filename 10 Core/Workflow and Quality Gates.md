---
type: guideline
status: active
scope: python
source_revision: 885b4e41af02a3c432de5086e74d3bd347cc70ca
tags:
  - python
  - workflow
  - quality-gates
---

# Workflow and Quality Gates

## Mandatory acceptance

These rules apply to developers and agents in every language.

- Reject the entire change if it violates any applicable mandatory rule or if
  any mandatory check fails, including a failure already present on the
  baseline. Passing checks elsewhere cannot compensate.
- Developers and agents must get explicit user authorization before changing
  requirements, weakening checks, reducing required coverage, or disabling
  required tests. Document any authorized change. Never hide failures.
- Never use comments to suppress type-checker or linter diagnostics in
  production code or tests. This includes a single rule on one line, a block
  or a whole file, even with a justification. Fix the cause and rerun the
  check. If you cannot fix it, report the diagnostic and keep merge blocked.
- Fix the cause of every violation or failure and rerun every applicable
  mandatory acceptance check against the final revision. Keep an expected
  test-only RED failure as intermediate evidence.
- Record the required check, exact command and reason when verification is
  unavailable or incomplete. Completion and merge stay blocked until every
  mandatory rule is satisfied and every mandatory check passes.
- Review mandatory rules that require judgment. Investigate advisory warnings
  against the applicable rule and reject the change if a violation is confirmed.

Report the outcome for the final revision.

| Outcome | When to report it |
|---|---|
| `PASSED` | Every applicable mandatory rule is satisfied and all mandatory checks passed. |
| `FAILED` | A mandatory rule was violated or a mandatory check failed. Report any missing evidence as well. |
| `BLOCKED` | Required evidence is missing, stale, or incomplete, and no violation or failed check is confirmed. |

## Non-negotiable workflow

- Use [[Git and Review]] for Git and review-request delivery. Approval and
  merge are human actions.
- Tests are written or updated with every behavior change.
- Behavior fixes and new behavior use RED and GREEN stages. Keep RED test-only.
  Change only the focused test. Confirm the test reached the intended path
  and failed on the expected assertion. Record the failure, verify the absence
  of a production-code diff and report the evidence before implementation.
  Continue under the existing authorization unless the user requested a pause
  or implementation is out of scope. Run the same test for GREEN.
- After implementing a feature and passing its focused and related tests, run
  targeted mutation testing against the changed production behavior before
  claiming the mutation gate passed.
- Applicable tests, `ruff`, `mypy`, and `basedpyright` must pass before
  completion.
- Do not weaken, disable, or reconfigure quality rules to silence failures.
- Keep any unavoidable coverage exclusion local, specific and explained.

## Before starting codebase work

This user-required gate applies to every language, before code exploration,
review, implementation planning, or editing.

- Use the installed `codebase-memory` skill and `codebase-memory-mcp` to create
  or update the code graph for each repository or worktree in the task's scope.
- Check `list_projects` and `index_status`, then run `index_repository` for
  the exact checkout to create a missing graph or refresh an existing graph.
  Wait for indexing to complete and verify its status before starting work.
- Keep indexing limited to the repositories in scope. Recheck and refresh the
  graph when switching checkouts or when source changes make it stale.
- If the tool is unavailable or indexing fails, report the blocker and stop
  before codebase work; do not silently skip this gate or claim the graph is
  current.
- Follow the skill's coverage checks and source-verification requirements
  when using graph results; successful indexing alone does not prove complete
  coverage.

## Before editing

- Restate the intended behavior in verifiable terms.
- Identify the smallest relevant test or reproduction command.
- State assumptions that affect behavior, architecture, tests, or public API.
- Identify applicable context through [[Python Guidelines Context Map]].
- Inspect existing conventions before creating a new pattern.

## During editing

- Change only files and lines required by the request.
- Add or update tests in the same change.
- Assess each new or materially changed test with [[Test Quality Rubric]].
  Record the review once and reference it from the task. Use the original RED
  failure as sensitivity evidence and the rubric's post-implementation
  mutation protocol for a feature.
- Avoid unrelated formatting, renaming, cleanup, and refactoring.

## Verification ladder

Run the narrowest useful checks first:

1. Focused test for changed behavior
2. Test-quality review with [[Test Quality Rubric]]
3. Related test module or package
4. Targeted mutation testing for an implemented feature; resolve or explain
   relevant surviving and uncovered mutants, then rerun affected normal tests
   and the mutation target
5. Broader suite when risk or project practice requires it
6. `ruff` on the changed scope
7. `mypy` on the changed scope
8. `basedpyright` on the changed scope

Report the exact command and blocker when a check cannot run. Do not claim completion from inspection alone when executable verification is available.

## Verification provenance

- Run verification from the target repository with its canonical command,
  working directory, locked environment, and resolved dependencies.
- Another repository's virtual environment, a `PYTHONPATH` override, a sibling
  source checkout, or unpublished code carrying an existing released version
  does not verify the target repository.
- For every claimed gate, record the checkout, revision, checked inputs,
  policy version, command, paths, dependency source or version and result.
  Record focused and related tests separately. Invalidate stale results when
  any checked input changes. Report deviations and resulting risk instead of
  describing the gate as passed.
- Report unrelated baseline failures. If a required check fails on the
  baseline, reject the change and record the failure. Get user authorization
  before making a correction outside the requested scope.

## Done criteria

- Requested behavior is implemented.
- Tests cover success and relevant failure paths.
- New or materially changed tests have credible evidence that they protect
  meaningful behavior and catch the relevant defect for the right reason.
  Apply the [[Test Quality Rubric]] conditions and score bands to guide review.
- An implemented feature's changed production behavior has targeted mutation
  evidence. Relevant surviving and uncovered mutants are resolved or explained;
  an unavailable mutation run is reported as not run and is not described as a
  passed gate.
- Changed behavior is verified through a real entry point when practical.
- `ruff`, `mypy`, and `basedpyright` pass without weakened configuration.
- Every changed line serves an accepted requirement. Compare the combined
  final diff with the requirements and link each to a test or observation.
  Review the diff again after formatting and commit hooks.
- No user-owned or unrelated work was reverted.

Related: [[Linting and Type Checking]] · [[Testing Strategy]] ·
[[Implementation Playbook]] · [[Upstream Sources]]
