# Using the vault in Codex

The [Policy Index](<../00 Maps/Policy Index.md>) leads to the original rules.
The [catalog](catalog.tsv) records each passage's priority, scope, enforcement
method, control ID and source. Read the owning section for its conditions.
Only reviewed checks can block work. The catalog never executes Markdown.

## Install once on a local machine

Use Python 3.11+ on macOS or Linux, Git and a trusted checkout. From the vault
root, replace the example project path with an existing absolute directory.
Repeat `--scope` for each root, including separate worktrees when needed.

~~~bash
python3 -B policies/install.py --scope "$PWD" --scope "/absolute/project/path"
~~~

1. Review the changes to `$CODEX_HOME/hooks.json` and
   `$CODEX_HOME/skills/route-vault-context`. The default home is `~/.codex`.
   The installer copies a snapshot of the scripts and leaves `config.toml`
   alone. Existing inline hooks may cause a mixed-source startup warning.
2. Open `/hooks` in the Codex CLI. Inspect and trust the seven new command
   definitions before relying on them. Start a fresh session. The installer
   does not set trust. Check the actual client and tool paths you use.
3. Ask for a Python fix in a disposable project. Verify that the relevant
   notes appear, a patch before `begin` is denied, a missing annotation is
   flagged, and a clean test patch is allowed.
4. Reinstall with all desired scopes after reviewing script changes. A new
   script digest changes the hook definition and requires renewed review.
   Markdown routing reads the active checkout. Use `-B` for installed scripts
   to keep bytecode out of the managed snapshot. A conflicting, manually
   installed or modified skill requires reconciliation before replacement.

For removal, run `python3 -B policies/install.py --uninstall` from the vault.
This removes the managed copy and its hook definitions. Personal instructions,
other hooks and local verification records remain separate. If you added a
personal route to this guide, remove that route when retiring the integration.

## Agent workflow

Use only the applicable context. Scope each Python task to its real Git checkout.
Before code work, follow [the graph gate](<../10 Core/Workflow and Quality Gates.md#before-starting-codebase-work>).
Inspect the initial branch, staged, unstaged and untracked work. Begin once
before the first edit, even if the previous task recorded a passing result.
Choose `fix` for a behavior fix, `feature` for new functionality or `change`
for other Python edits. Never restart a baseline to hide an earlier change.
Share the same record across workers editing one checkout. Use distinct
checkouts for independent tasks. Serialize verification commands.

The example assumes the target uses uv, pytest and an `app` package.
Adapt commands to its actual environment, paths and frozen dependencies.
The hooks never run project tests on their own.

~~~bash
CHECK="$HOME/.codex/skills/route-vault-context/scripts/vault_check.py"
python3 -B "$CHECK" begin fix

# Write only the focused regression test, then inspect all working tree changes.
python3 -B "$CHECK" run red -- uv run --locked pytest -q tests/test_users.py::test_missing_user
~~~

Confirm the expected assertion failed and no production code changed.
Report the failure and test-only delta before implementing the fix.
A verified expected failure returns success from the wrapper and preserves
the original tool exit. A collection error cannot satisfy this checkpoint.
Then rerun the same node and the applicable related suite.

~~~bash
python3 -B "$CHECK" run test -- uv run --locked pytest -q tests/test_users.py::test_missing_user
uv run --locked pytest -q tests/test_users.py
python3 -B "$CHECK" run format -- uv run --locked ruff format --check app tests
python3 -B "$CHECK" run lint -- uv run --locked ruff check --no-fix app tests
python3 -B "$CHECK" run mypy -- uv run --locked mypy app tests
python3 -B "$CHECK" run basedpyright -- uv run --locked basedpyright
python3 -B "$CHECK" status
~~~

### Final acceptance

Apply [Mandatory acceptance](<../10 Core/Workflow and Quality Gates.md#mandatory-acceptance>)
to every change. The Python recorder requires a final requirements review
after all automated checks and any RED or mutation reviews. Inspect the diff,
advisories, baseline failures, test selection, configuration, coverage and any
mandatory checks outside the recorder. Document the evidence. Never put
credentials, private data or command output in review reasons.

~~~bash
python3 -B "$CHECK" review requirements --reason "Reviewed the diff and coverage. All required suites and external checks passed on this revision."
python3 -B "$CHECK" status
~~~

Only `PASSED` returns zero. `FAILED` takes precedence over `BLOCKED` when
both a failure and missing evidence exist. A failed check or interrupted
verification invalidates the set of final results. Fix the cause, repeat
the failed command and rerun all mandatory checks. A narrower successful
run cannot clear the failure. An expected test-only RED remains historical.

Use `report failed --reason "…"` for a confirmed manual violation and
`report blocked --reason "…"` for a missing required check. Record the
exact command and cause safely. Both invalidate the final results. Resolve
these reports before attesting to the requirements again. A new review
records that resolution. Reporting a blocker never permits merge.

### Verification evidence

- If the original test changes after RED, rerun it and inspect why it changed.
  Use `review red-test --reason "..."` only after confirming continued sensitivity.
  Preserve the historical RED checkpoint. Replaying a test later cannot
  prove the original order.
- For a feature, run focused and related tests first. Use `run mutation --`
  with the repository's own `mutmut run` or `make mutation` target. Resolve
  relevant surviving or uncovered mutants and rerun the tests and mutation
  target. Record the actual disposition with `review mutation --reason "..."`.
  A zero exit alone leaves review pending. Neither review accepts an empty
  reason. Keep private details out of review text.
- If a canonical runner, failure shape or command is unsupported, use the
  repository's real checks and report the automation gap explicitly. Never
  substitute an unrelated environment or a passing command. A temporary
  defect exercise is sensitivity evidence only. Preserve human checkpoints.
- `status` returns nonzero for pending evidence. Report blockers, exact
  commands, scope, unrun checks and risk. Review whether each result proves
  the required behavior and covers the correct packages and dependencies.

## Run mutation tests locally

From the Vault root on macOS or Linux, run `make mutation` with uv, make
and jq installed. The default uses the active `python3`. Select an installed
interpreter with `PYTHON=3.13 make mutation` or `PYTHON=3.14 make mutation`.
Each run prints the selected version. The first run downloads mutmut 3.10.0
and the pinned development dependencies into an isolated environment.

After normal tests, record a feature check through the verification wrapper.
Set the version before the command to keep the recorded target unchanged.

~~~bash
PYTHON=3.13 python3 -B "$CHECK" run mutation -- make mutation
~~~

The target runs `policies/mutation/run.sh` and mutates `auto_route.py`,
`python_rules.py`, `quality_gates.py` and `check_commands.py`. This covers
routing, Python findings, acceptance decisions and command recognition.
Use the CLI and hook integration tests to verify the file and process boundaries.

Each run prints a fresh temporary directory outside the Vault. The runner
stages the current scripts under `src/` so mutmut sees the same module names
as pytest. Tests retain their original directory depth and use copies of the
Vault notes. Generated files stay out of the live note index.

In the printed directory, inspect `results.txt` and
`mutants/mutmut-cicd-stats.json`. To see a surviving change, run
`uvx --python 3.13 mutmut@3.10.0 show <mutant-id>` there, using the version
from your run.
Empty, incomplete and errored runs fail. A completed run may still contain
survivors or uncovered code. Review those results against the task scope
before recording the disposition. Keep any evidence you need before the
temporary directory is cleaned up.

## What runs automatically

| Event | Action inside configured roots |
|---|---|
| SessionStart | Check catalog freshness and provide startup guidance, including after resume or compaction. |
| UserPromptSubmit | Match signals across five maps and supply a bounded set of paths and excerpts. Confirm ambiguous or unmatched requests manually. |
| SubagentStart | Supply the last resolved parent guidance when available. Confirm assignment-specific scope separately. |
| PreToolUse | For previewable Python patches, check baseline, RED and new syntax-tree or suppression findings. Reject common direct GitHub and GitLab approval, merge and automatic merge commands. |
| PostToolUse | Recheck observed Python changes from patch and shell calls. A shell write already happened. Return corrective feedback. |
| Stop and SubagentStop | Request a bounded corrective pass for missing evidence or unresolved findings in an observed turn. A report starting with `FAILED` or `BLOCKED` and a reason can end the turn without certifying the change. |

`QUALITY-001` covers shared acceptance. The hooks flag new explicit
pytest or unittest skips and expected failures, and deny common direct
failure masking such as `pytest || true`. The recorder rejects weakening
options and incomplete test summaries. Run diagnostic subsets separately.
Review conditional skips, removed assertions, lowered thresholds and
indirect commands manually. The source scan identifies new findings.
Existing failures in a required check still block the change.

The [readability rules](<../10 Core/Code Readability.md>) have two controls.
`PY-NEST-001` blocks new third-level or deeper nested exception handlers.
`PY-READ-001` provides review suggestions after edits. It never denies
a patch or blocks completion. It flags an estimate above five lines of logic,
looking through calls and constructors for decisions and calculations. The
syntax tree can miss domain transformations and complex expressions. Review
the count, names, extraction boundaries and repeated errors even without a hint.

`PY-CAST-001` enforces the [typing cast rule](<../10 Core/Clean Code and Architecture.md#forbidden>).
The scan blocks new direct typing casts, including import aliases, in
production code and tests. It cannot infer intent. Check the actual binding
for an ambiguous bare `cast` and review indirect calls and existing casts
when tracing a type mismatch.

The other eight mapped controls are `PY-ERROR-001`, `PY-TYPES-001`,
`PY-IMPORT-001`, `PY-IGNORE-001`, `FIX-RED-001`,
`FEATURE-MUT-001`, `PY-CHECKS-001` and `HUMAN-MERGE-001`.
`PY-SYNTAX-001` reports a parser error. Inspect actual exception ownership,
cause preservation, meaningful assertions, architecture, Bash verification,
deployment authorization and live results separately.

**Boundaries.** Local hooks depend on [Codex hook coverage and trust](https://learn.chatgpt.com/docs/hooks).
Scope depends on session working directory. Fuzzy patches, external paths,
file links, large files, unsupported encodings, shell indirection, tools outside
the matchers and timeouts can escape inspection. An agent can misclassify a
task. Shell matching is not a permissions system. A stop hook can request
continuation, but cannot certify completion. Keep human-only permissions
and independent checks on the server. Never use an agent to approve or merge.

The recorder uses `$CODEX_HOME/vault-checks` for local per-checkout file and
command hashes, baseline findings, revisions, test nodes, results and review
reasons. Configured inputs include Python files, common configuration files
and lockfiles. Changes invalidate matching execution receipts. Other languages,
external environments and all runtime inputs cannot be inferred from these
hashes. `vault-hook-state` holds scoped routing excerpts, transient file stamps
and checkout markers. No prompt archive, command output archive, analytics
or compliance measurement is added.

## Maintain or verify a rule

From the vault root, use the original source scripts for catalog maintenance.

~~~bash
SCRIPTS=skills/route-vault-context/scripts
python3 -B "$SCRIPTS/policy_catalog.py" --show PY-ERROR-001
python3 -B "$SCRIPTS/policy_catalog.py"
python3 -B "$SCRIPTS/vault_router.py" audit --vault "$PWD"
~~~

Edit the owning note once. Then use `policy_catalog.py --write` and inspect
the TSV diff. Retain the ID for an equivalent obligation when changing wording
or moving it. Assign new obligations a reviewed priority and enforcement
method. The check rejects unclassified passages, duplicate IDs and source
drift. Routing, workflow, preferences and reference examples remain distinct
from strict prohibitions. Compound passages retain the source's qualifications.
For automated controls add a failing case and a nearby acceptable case.
Only active top-level guidance, vault instructions and the skill are indexed.
Pinned references, private configuration and historical chats stay outside it.

Install `policies/requirements-dev.txt` into a dedicated environment for the
full suite. Run these checks locally with Python optimization disabled.

~~~bash
python -B -m unittest discover -s skills/route-vault-context/scripts
python -B -m unittest discover -s policies
ruff format --check skills policies
ruff check --no-fix skills policies
mypy
basedpyright
~~~

From another Git checkout, run `policy_diff.py --base <trusted-commit>` using
the absolute path to a reviewed copy. It checks changed Python files against
that commit, including staged and untracked files. Exit codes are 0 for a
clean scan, 1 for findings and 2 for unavailable verification. Keep the
checker independent of the proposed change when configuring other projects.
