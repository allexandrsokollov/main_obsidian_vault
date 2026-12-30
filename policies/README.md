# Using the vault in Codex

The [Policy Index](<../00 Maps/Policy Index.md>) leads to the original rules.
The [catalog](catalog.tsv) records each passage's priority, scope, enforcement
method, control ID and source. Read the owning section for its conditions.
Only reviewed checks can block work. The catalog never executes Markdown.

## Install once on a local machine

Use Python 3.11+ on macOS or Linux, Git and a trusted checkout. From the vault
root, replace the example project path with an existing absolute directory.
Repeat `--scope` for each approved root. Under `$CODEX_HOME/worktrees`,
a linked checkout also qualifies when Git confirms its registered path,
administrative directory and common directory under an approved root.
Independent clones need their own explicit scope. Never enroll a whole
worktrees directory just to reach one project.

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
Inspect the initial branch, staged, unstaged and untracked work. The parent
runs `begin fix`, `begin feature` or `begin change` before the first
Python edit. Use `change` only for work without new or corrected behavior.
Declare each mandatory broader suite path with `--suite PATH` at begin.
The related suite is already mandatory for a fix or feature.

The owner is the Codex thread (`CODEX_THREAD_ID`). Outside Codex the
recorder uses a local CLI identity. Repeating the same begin resumes the
record. Preserve the ID printed on standard output. For another task in a
clean checkout, inspect `status` and use
`begin KIND --replace PREVIOUS_TASK`. An outstanding failure or recorded
blocker prevents replacement. The prior record is archived. Use another
checkout for independent work. Never reset a baseline to erase history.
Before upgrading, finish active tasks with the version that began them.
Older records have no thread owner and cannot authorize writes.

### Select the checkouts for this task

Each Codex actor keeps a selection of checkout paths and exact task IDs.
The selection survives follow-ups and includes joined assignments. Run the
ordinary `begin` in each repository needed for the same task. For example,
from the second checkout run the first command below. Both checkouts remain
subject to Stop, even when the working directory is their common parent.

For an independent task, review outstanding work and report its actual
outcome before switching. Run the second command from the new checkout.
Use the appropriate task kind and include any required `--suite` paths.

~~~bash
python3 -B ~/.codex/skills/route-vault-context/scripts/vault_check.py begin fix
python3 -B ~/.codex/skills/route-vault-context/scripts/vault_check.py begin fix --new-scope
~~~

A successful `--new-scope` selects just that task for this actor. It preserves
previous records, findings, receipts and ownership. It grants no permission to
discard unresolved work, share a baseline or replace a task in the same checkout.
A failed begin leaves the previous selection in place. To resume a selected-out
task, run the original begin command with the same kind and suite paths.
New verification results, recorded findings and observed writes also bring
their checkout back into scope. A successful close retires the exact binding.
Ordinary reads, `status` and `audit` leave the selection alone.

After upgrading, explicitly resume each unfinished task that belongs to the
current work. An older checkout marker alone is historical evidence. Where
no selection exists, Stop can still check the current checkout's active owner
record or check a foreign record for explicit verification, delivery or a
success claim. A missing or replaced checkout in the current selection still
blocks acceptance.

To inspect all recorded markers for this actor, including history, run this
read-only command from any directory, including a parent without Git metadata.

~~~bash
python3 -B ~/.codex/skills/route-vault-context/scripts/vault_check.py audit
~~~

Each JSON entry identifies the checkout, task, selection, state, outcome
and verification details. `closed` identifies an archive with verified closure.
`archived` identifies a replacement without closure. Unavailable checkouts,
changed identities, missing records and unbound markers require review.
For a missing or changed checkout, `historical` can show saved findings from
the same owner's exact task or a uniquely attributable legacy record.
These findings describe the original checkout. The audit entry stays blocked.
The command returns nonzero for unresolved entries, including historical ones.
Use `status` in an available checkout for its current verdict. Audit leaves
all records intact and does not establish a new baseline.

In Codex set the tool working directory to the checkout root. Run the
recorder directly in one command, using the path shown here for a default
installation or the absolute installed path for a custom home. A shell
variable, command chain or multiline wrapper can leave an observation open
during the command itself. This prevents final review and closure. The
examples below show separate commands.

### Check the selected context

Confirm the checkout, task and applicable sources before editing. A short
follow-up such as “fix them” can extend a Python review in the same task.
Delivery guidance for “push” grants no permission. Reconfirm scope after
an ambiguous reply or a change of checkout, task or environment. Children
can inherit applicable guidance and make their own selections.

If the first file target reveals a missing language map, read it and resolve
the applicable sources before retrying the edit. Use the manual router when
the tool does not expose a target. Use project instructions for languages
without a map. A reminder cannot prove that an agent followed a rule.

The requirements review records fingerprints of the core Python policies
and selected guidance for this task, including worker selections. Recheck
the affected guidance after note edits. Inspect `status`, rerun the required
checks and renew the review before accepting the result.

### Finish a verified task

A passing result applies to the checked inputs. Keep the task active through
the last authorized change, including commit hooks when applicable. Repeat
the checks and final review if any input changes. When all writers have
finished, the owner can close the exact task from its checkout.

~~~bash
python3 -B ~/.codex/skills/route-vault-context/scripts/vault_check.py status
python3 -B ~/.codex/skills/route-vault-context/scripts/vault_check.py close --task TASK_ID
~~~

Replace `TASK_ID` with the ID from the current record. A successful close
preserves the final evidence under `$CODEX_HOME/vault-checks/history`.
The next task must establish its own baseline. An archived replacement
without a successful close does not certify earlier work. Retain the original
record if the checkout disappeared, its registration changed or another
owner has unfinished work. Reconcile the discrepancy before proceeding.
Do not copy receipts to a recreated checkout.

### Share a checkout

Read-only research can start immediately. For Python edits include one
`Vault-Write:` line in the delegation message, using the task and base
from `status`. Give each worker a unique owner name, exact relative files,
exclusions and checks. Include the required behavior and approval limits in
the surrounding brief. For example, substitute real values here.

~~~text
Vault-Write: {"task":"TASK","checkout":"/absolute/checkout","base":"BASE","owner":"routes","files":["tests/test_users.py"],"exclusions":["app"],"checks":["pytest"]}
~~~

From the checkout root the assigned worker runs
`python3 -B "$HOME/.codex/skills/route-vault-context/scripts/assignments.py" join TASK routes`.
Verify the join and assigned files before editing. Report observed results,
the test-only diff and missing evidence to the parent. Only the parent
records gates and final reviews. Keep shell writes serialized. When two
tools overlap, a file stamp cannot establish who changed a file.
Use `$CODEX_HOME` in place of `$HOME/.codex` for a custom installation.

Keep each tool call paired with its own completion event. A checkout-wide
file change can be visible to several overlapping calls. A verified writer
can account for a change observed by a reader. Reconcile any unexplained
changes with the owner before acceptance. Give parallel writers separate
registered worktrees if their changes cannot be serialized. Recheck the
integrated checkout after combining work.

Workers report what they verified and any findings within their assignment.
The parent remains responsible for the full result, including failures a
worker cannot address. Never claim a project passed on the strength of a
worker's assignment alone.

### Record the checks

The example assumes the target uses uv, pytest and an `app` package.
Adapt commands to its actual environment, paths and frozen dependencies.
The hooks never run project tests on their own.

The recorder prints task-specific command hints on standard error at
`begin`. Inspect `state` (`active`, `idle` or `unavailable`), `kind` and
`commands` in `status` separately from the verdict. A `change` has no focused RED
node. Run its focused tests through `run test` and any broader suites
declared at begin through `run suite`. The recorder refuses an inapplicable
`run related` request before starting verification. Fixes and features
require the exact RED node for GREEN, followed by the related file or
directory. A feature also requires mutation and a review of the results.
For an older `change` record blocked by an inapplicable related selection,
the owner must inspect the original evidence and rerun the applicable gates.
Use `resolve related --reason "evidence of the selection error"` only for
that legacy blocker. A real failed check still requires correction and a
successful rerun.

~~~bash
python3 -B ~/.codex/skills/route-vault-context/scripts/vault_check.py begin fix

# Write only the focused regression test, then inspect all working tree changes.
python3 -B ~/.codex/skills/route-vault-context/scripts/vault_check.py run red -- uv run --locked pytest -q tests/test_users.py::test_missing_user
~~~

Confirm the expected assertion failed and no production code changed.
Report the failure and test-only delta before implementing the fix.
A verified expected failure returns success from the wrapper and preserves
the original tool exit. A collection error cannot satisfy this checkpoint.
After reporting the actual assertion and confirming it reached the intended
path, record the report reference and the expected failure. This is a
reviewer's attestation. The recorder cannot verify a chat message. Only
then edit production code. Rerun the same node and the applicable related
suite. Run any additional declared suite with `run suite --` and the
same paths. Keep configuration options and dependencies locked.

~~~bash
python3 -B ~/.codex/skills/route-vault-context/scripts/vault_check.py review red --report turn-1 --reason "Missing user returned 500. Expected 404."
# Implement the behavior after the RED report.
python3 -B ~/.codex/skills/route-vault-context/scripts/vault_check.py run test -- uv run --locked pytest -q tests/test_users.py::test_missing_user
python3 -B ~/.codex/skills/route-vault-context/scripts/vault_check.py run related -- uv run --locked pytest -q tests/test_users.py
python3 -B ~/.codex/skills/route-vault-context/scripts/vault_check.py run format -- uv run --locked ruff format --check app tests
python3 -B ~/.codex/skills/route-vault-context/scripts/vault_check.py run lint -- uv run --locked ruff check --no-fix app tests
python3 -B ~/.codex/skills/route-vault-context/scripts/vault_check.py run mypy -- uv run --locked mypy app tests
python3 -B ~/.codex/skills/route-vault-context/scripts/vault_check.py run basedpyright -- uv run --locked basedpyright
python3 -B ~/.codex/skills/route-vault-context/scripts/vault_check.py status
~~~

### Final acceptance

Apply [Mandatory acceptance](<../10 Core/Workflow and Quality Gates.md#mandatory-acceptance>)
to every change. The Python recorder requires a final requirements review
after all automated checks and any RED or mutation reviews. Inspect the diff,
advisories, baseline failures, test selection, configuration, coverage and any
mandatory checks outside the recorder. Document the evidence. Never put
credentials, private data or command output in review reasons.

~~~bash
python3 -B ~/.codex/skills/route-vault-context/scripts/vault_check.py review requirements --scope "Reviewed all changed handlers and tests after commit hooks" --requirement "missing-user=tests/test_users.py::test_missing_user" --test-review "tests/test_users.py=review-7" --reason "The related suite passed and the 404 case covers the reported failure."
python3 -B ~/.codex/skills/route-vault-context/scripts/vault_check.py status
~~~

Only `PASSED` returns zero. `FAILED` takes precedence over `BLOCKED` when
both a failure and missing evidence exist. A failed check or interrupted
verification invalidates the set of final results. Fix the cause, repeat
the failed command and rerun all mandatory checks. A narrower successful
run cannot clear the failure. An expected test-only RED remains historical.

Use `report failed --reason "…"` for a confirmed manual violation and
`report blocked --reason "…"` for a missing required check. Record the
exact command and cause safely. Both invalidate the final results. After correcting
each cause, rerun every check. Resolve each ID printed
by the recorder with `resolve ID --reason "evidence of the resolution"`.
A generic review cannot clear findings. Provide one `--requirement ID=REF`
per accepted requirement, a final scope review and one `--test-review PATH=REF`
per changed test file pointing to the per-test rubric. Review actual evidence
before attesting. A reference alone cannot establish its correctness.
Reporting a blocker never permits merge.

### Verification evidence

- If the original test changes after RED, rerun it and inspect why it changed.
  Use `review red-test --reason "..."` only after confirming continued sensitivity.
  Preserve the historical RED checkpoint. Replaying a test later cannot
  prove the original order.
- For a feature, record RED and GREEN and run related tests first. Use `run mutation --`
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
Choose the interpreter in the environment before starting the recorder.

~~~bash
python3 -B ~/.codex/skills/route-vault-context/scripts/vault_check.py run mutation -- make mutation
~~~

The target runs `policies/mutation/run.sh` and mutates `auto_route.py`,
`python_rules.py`, `quality_gates.py`, `check_commands.py`, `task_routes.py` and `worktree_scope.py`. This covers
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
| SubagentStart | Resolve stored parent route IDs against current notes. Confirm assignment-specific scope separately. |
| PreToolUse | Validate Python writer assignments at spawn. For previewable Python patches, check checkout, owner, baseline, reviewed RED and new syntax-tree or suppression findings. Reject common direct GitHub and GitLab approval, merge and automatic merge commands. |
| PostToolUse | Recheck observed Python changes from patch and shell calls. A shell write already happened. Return corrective feedback. |
| Stop and SubagentStop | Recheck the observed task and request one corrective pass for new or changed gaps. Recheck explicit verification, delivery requests and completion claims even after a notice. |

Before a possible write, the hook tracks its checkout until the matching
PostToolUse. A missing completion leaves that observation pending for review.
An observed write enrolls the task. A read-only observation without an explicit
selection can inform verification or a success claim in the same turn,
including from a parent directory. It leaves the active selection unchanged.

The owner receives a compact summary of failures, blockers and pending checks.
Repeated reasons share a count. Missing selected checkouts are named for
review. Run `vault_check.py status` in each available checkout to inspect
the full findings. An unresolved task still requires an accurate `FAILED`
or `BLOCKED` report when handing off the work.

For a potentially unrelated prompt, the hook performs an extra read-only
scan of the actor's selected checkouts to compare their evidence at Stop.
An unrelated turn can finish quietly on its first reply when the same
actor's findings and checked inputs already existed at prompt submission
and remain unchanged at Stop. This includes a known unavailable checkout.
New findings, changed inputs and newly tracked checkouts require review.
Without a matching turn or reliable evidence, the usual Stop check applies.
An ordinary follow-up can still finish quietly after an identical notice.
The notification cache holds only digests of the evidence and turn
identifiers. An unrelated reader can finish a review without inheriting
the owner's verdict. An observed writer
remains responsible for its own findings. A request to verify the work or
claim of project completion checks the full result. Language matching is
best effort. The one-retry limit prevents an endless correction loop.
The recorder and the mandatory acceptance rules remain authoritative.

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

`PY-IGNORE-001` flags new Python comments that suppress lint or typing
diagnostics, including single-code ignores. It checks comment tokens for
common directives such as `noqa`, `type: ignore`, `pyright: ignore` and
`pylint: disable`. Review existing comments, other tool options and other
languages under [Mandatory acceptance](<../10 Core/Workflow and Quality Gates.md#mandatory-acceptance>).

The other seven mapped controls are `PY-ERROR-001`, `PY-TYPES-001`,
`PY-IMPORT-001`, `FIX-RED-001`,
`FEATURE-MUT-001`, `PY-CHECKS-001` and `HUMAN-MERGE-001`.
`PY-SYNTAX-001` reports a parser error. Inspect actual exception ownership,
cause preservation, meaningful assertions, architecture, Bash verification,
deployment authorization and live results separately.

**Boundaries.** Local hooks depend on [Codex hook coverage and trust](https://learn.chatgpt.com/docs/hooks).
Scope uses the session directory and recognized tool destinations. Fuzzy patches, external paths,
file links, large files, unsupported encodings, shell indirection, tools outside
the matchers and timeouts can escape inspection. An agent can misclassify a
task. Shell matching is not a permissions system. A stop hook can request
continuation, but cannot certify completion. Keep human-only permissions
and independent checks on the server. Never use an agent to approve or merge.

The recorder uses `$CODEX_HOME/vault-checks` for local per-checkout file and
command hashes, baseline findings, revisions, test nodes, results and review
reasons. Final receipts depend on the checkout, commit, tracked and
non-ignored untracked files, installed policy scripts and the observable
project virtual environment. Verification in a different environment,
untracked external dependencies and ignored runtime inputs need separate
review. `vault-hook-state` holds route identifiers, transient file stamps
and checkout markers. Local worker records contain assignments and paths.
Keep evidence references free of secrets. Never save prompts or raw tool
output in the recorder.

### Pilot after renewed trust

Use a fresh parent and child in a disposable checkout to verify live
assignment, write and stop events before relying on them. Include a registered
linked worktree and an unrelated checkout. Test one permitted case for each
refusal. For the next 20 comparable tasks, record covered writes / eligible
writes, joined workers / writing workers, contradictory passes, unrelated
blocks, corrections, regressions, retries and extra time. Report unknowns
separately. Target full coverage and zero contradictory passes or unrelated
blocks. A missing hook event cannot prove compliance. Keep any pilot notes
local and omit private contents.

### Evaluate a pilot locally

Run `python3 -B policies/pilot.py --help` for the observation format.
Supply a local JSON file on standard input.

~~~bash
python3 -B policies/pilot.py < "$OBSERVATIONS"
~~~

Use one numeric identifier per user task, counting its workers and follow-ups
with that task. Record three fixes, three features, four read-only reviews,
one policy update, one Python vault task, two worktree starts, two checkout
switches and four outside-scope controls. The outside controls cover two
docs-as-code Python tasks and two Go tasks. Assign worktree
cases first. Include at least two delegated fixes or features. Record any
exclusions separately so a missing case stays visible.

Use `synthetic` for fixtures and `replay` for historical observations.
Use `live` only for observations from the reviewed installed version.
Compare repeated guidance characters on the same event sequence. Target
at least a 30% reduction while retaining all applicable mandatory guidance.
Record unknown observations honestly. A successful simulation cannot
establish live behavior. The evaluator reads the supplied observations only.
It neither installs hooks nor grants permission to expand their scope.

On a regression, pause expansion and preserve the evidence. Before restoring
a reviewed installation, check compatibility with active records and obtain
authorization. Recheck hook trust and exercise a fresh parent, a worker, a
registered worktree and an unrelated clone. Rerun applicable checks on any
affected revision before relying on its results.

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
