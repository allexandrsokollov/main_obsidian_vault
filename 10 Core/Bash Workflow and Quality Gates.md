---
type: guideline
status: active
scope: bash
verified: 2026-07-31
tags:
  - bash
  - shell
  - workflow
  - quality-gates
---

# Bash Workflow and Quality Gates

## Non-negotiable workflow

- Apply [[Workflow and Quality Gates#Mandatory acceptance]] to the final change.
- Use [[Git and Review]] for Git and review-request delivery. Approval and
  merge are human actions.
- Tests are written or updated with every behavior change.
- Behavior fixes use RED and GREEN stages. Keep RED test-only: change
  only the focused behavior test, run it, record the expected behavior failure,
  confirm there is no production-code diff, and report that evidence. Start
  production implementation under the task's existing authorization unless
  the user requested a pause or implementation is out of scope.
- After implementing a feature and passing its focused and related tests, run
  targeted mutation testing against the changed production behavior before
  claiming the mutation gate passed.
- Applicable tests, `bash -n`, ShellCheck, and `shfmt` must pass before
  completion.
- Portability claims require execution on every supported interpreter/platform,
  not static analysis alone.
- Destructive or privileged behavior requires a safe test boundary and explicit
  verification of refusal paths before any live-path verification.
- Do not weaken, disable, or reconfigure quality rules to silence failures.
- Keep unavoidable suppressions local and specific, with a concrete safety
  explanation.

## Before editing

- Restate success as observable exit status, stdout, stderr, and side effects.
- Identify the interpreter, minimum version, platforms, and external utilities
  in scope.
- Identify the smallest relevant test or reproduction command.
- State assumptions that affect public CLI behavior, portability, destructive
  scope, privilege, or environment.
- Select context through [[Bash Guidelines Context Map]].
- Inspect existing shebang, options, style, tests, and CI commands before
  creating a new pattern.

## During editing

- Change only files and lines required by the request.
- Add or update tests in the same change.
- Assess each new or materially changed test with [[Test Quality Rubric]]. Use
  the pre-fix RED failure as primary sensitivity evidence for a behavior fix;
  use the rubric's post-implementation mutation protocol for a feature.
- Preserve the script's public status and output contracts unless the change is
  explicit.
- Keep expansions, arrays, filenames, and external-command arguments intact.
- Avoid unrelated formatting, renaming, cleanup, and refactoring.
- Do not test destructive behavior against real user, repository, system, or
  shared paths.

## Verification ladder

Run the narrowest useful checks first:

1. Focused behavior test or safe reproduction
2. Test-quality review with [[Test Quality Rubric]]
3. Related Bats file or test package
4. Targeted mutation testing for an implemented feature; when no supported
   runner exists, use the rubric's targeted temporary-defect fallback
5. Syntax check with the minimum supported Bash: `bash -n`
6. ShellCheck on the changed and sourced scope
7. `shfmt` diff check on the changed and test scope
8. Broader test suite
9. Supported Bash-version and operating-system matrix when portability or
   platform tools are affected
10. Safe end-to-end entry point in a disposable environment when practical

Report the exact command and blocker when a check cannot run. Do not claim
runtime correctness from syntax or static inspection alone.

## Done criteria

- Requested behavior is implemented through the real entry point.
- Tests cover success, relevant failure paths, adversarial inputs, and side
  effects.
- New or materially changed tests have credible evidence that they protect
  meaningful behavior and catch the relevant defect for the right reason.
  Apply the [[Test Quality Rubric]] conditions and score bands to guide review.
- An implemented feature's changed production behavior has targeted mutation
  evidence. Relevant surviving and uncovered mutants are resolved or explained;
  an unavailable mutation run is reported as not run and is not described as a
  passed gate.
- `bash -n`, ShellCheck, and `shfmt` pass without weakened configuration.
- Compatibility-sensitive behavior passes on the declared support matrix.
- Destructive and privileged paths fail closed and were verified only in an
  isolated, authorized boundary.
- Every changed line serves the request.
- No user-owned or unrelated work was reverted.

Related: [[Bash Static Analysis and Formatting]] · [[Bash Testing Strategy]] ·
[[Bash Implementation Playbook]] · [[Bash Sources]]
