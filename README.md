# Engineering guidelines for coding agents

This Obsidian vault gives coding agents a shared set of engineering rules.
A **context map** matches a task to the notes an agent should read. The notes
explain the rules and how to verify them. Optional Codex hooks suggest relevant
sections, check selected Python edits and flag missing verification evidence.

You can read the Markdown in any editor or open [Welcome](Welcome.md) in
Obsidian. Choose the integration that fits your environment.

| I want to… | Start here |
|---|---|
| Give an agent access to the rules | [Connect a local vault](#connect-a-local-vault) |
| Select notes by hand or from a script | [Route a task](#route-a-task) |
| Use a Codex skill or enable local hooks | [Set up Codex](#set-up-codex) |
| See what the agent should do during a fix | [Work through a Python bug](#work-through-a-python-bug) |
| Find the source of a rule | [Policy Index](<00 Maps/Policy Index.md>) |

## Connect a local vault

Clone the vault somewhere your agent can read. If it runs in a container or
remote workspace, use a path visible **inside that environment**. For a team,
agree on a reviewed Git revision so everyone reads the same rules.

```bash
git clone https://github.com/allexandrsokollov/main_obsidian_vault.git
cd main_obsidian_vault
pwd -P
```

For one task, paste the following into the prompt. For repeated use, put it in
your agent's personal instructions, such as
[Codex's `~/.codex/AGENTS.md`](https://developers.openai.com/codex/guides/agents-md/).
Replace the placeholder with the path printed above.

```text
Use the engineering vault at <absolute-path-to-vault>.
Before codebase work, follow "Before starting codebase work" in
"10 Core/Workflow and Quality Gates.md".
In "00 Maps", select the language map and any matching project or workflow
maps. Read the default notes and the sections for every matching row. Follow
nested maps. Skip Related links unless a selected row requires them.
Follow my explicit instructions and the target repository's nearest
instructions first. Report missing sources or blocked checks and remaining risk.
```

**Before using the full workflow on code**, set up the separate
[Codebase Memory MCP server](https://github.com/DeusData/codebase-memory-mcp)
and `codebase-memory` skill. The [pre-work check](<10 Core/Workflow and Quality Gates.md#before-starting-codebase-work>)
requires the agent to check existing projects and index status, refresh the
exact checkout or worktree, and confirm it is ready before exploring code.
If indexing fails, stop and report the blocker. You can try the routing
example below without indexing a project.

Keep machine paths in personal settings. The vault's [AGENTS.md](AGENTS.md)
governs this vault. Use your project's own instructions for commands,
compatibility constraints and approval boundaries. For example, a team
using uv and pytest could add this to its repository instructions.

```text
Use the Python map for changes under app/ and tests/. For a pull request,
also select Git delivery in the Delivery and Review map.
Run a focused test with uv run --locked pytest -q <node-id>.
Preserve existing HTTP response fields. Leave approval and merge to a human.
```

## Route a task

Pick all matching rows in the relevant maps. For example, a Python fix that
also needs a pull request uses both `python` and `delivery`.

| Map | Use it for |
|---|---|
| [`python`](<00 Maps/Python Guidelines Context Map.md>) | Typing, tests, [exception translation](<10 Core/Clean Code and Architecture.md#shared-exception-translation>), integration, tracing and framework rules |
| [`bash`](<00 Maps/Bash Guidelines Context Map.md>) | Interpreter choice, safe arguments, shell tests and static checks |
| [`hyperdrive`](<00 Maps/Hyperdrive Context Map.md>) | Project-specific contracts, deployments and [frontend review](<30 Playbooks/Frontend Changes.md>) after confirming the target repository and checkout |
| [`codex`](<00 Maps/Codex Instruction Map.md>) | Instruction placement, task planning and handoffs |
| [`delivery`](<00 Maps/Delivery and Review Context Map.md>) | Git and human review, live acceptance, test performance and handoffs |

For an agent or script with shell access, run this read-only example from the
vault root with Python 3.11+. The router uses only the standard library.

```bash
ROUTER=skills/route-vault-context/scripts/vault_router.py
python3 -B "$ROUTER" signals --vault "$PWD" --map python
python3 -B "$ROUTER" route --vault "$PWD" --map python \
  --signal 'Bug fix or behavior change'
```

The first command lists valid signals. The second returns JSON with source
paths, headings, line ranges and reasons. Look for **Testing Strategy**,
**Test Quality Rubric** and **Implementation Playbook** alongside the default
Python notes, with an empty `warnings` list.

For a custom agent, pass the selected sections from `sources` into its task
context in order. Resolve paths relative to the vault root. Repeat `--signal`
for additional matches and run the router again for each nested map. Check
warnings and revisit the route if the task changes. Read each rule in context.
**Required** and **Forbidden** rules need a documented, user-approved exception
to depart from them.

## Set up Codex

Choose **one** installation method. Both use the local vault path above.
Neither installs Codebase Memory.

- **On-demand routing.** Follow the [manual skill guide](skills/README.md)
  to copy the complete `route-vault-context` directory. Start a fresh task
  and invoke `$route-vault-context` by name.
- **Automatic routing and selected checks.** On macOS or Linux with Git and
  Python 3.11+, review the [scoped installer](policies/README.md#install-once-on-a-local-machine).
  It installs its own skill snapshot and hook definitions. From the vault
  root, replace the example path with an existing project directory. Repeat
  `--scope` for each additional approved workspace. The installer also
  covers Git-registered linked worktrees under `$CODEX_HOME/worktrees`
  belonging to approved repositories.

  ```bash
  python3 -B policies/install.py --scope "/absolute/path/to/project"
  ```

  Review the installed scripts and `hooks.json` in your Codex home. Open
  [`/hooks`](https://developers.openai.com/codex/hooks/) in the CLI and inspect
  the seven definitions before trusting them. Start a fresh session in scope.
  After script changes, reinstall with all desired scopes and review changed
  definitions again. The hooks read notes from the live vault checkout.

Try this in a fresh task in the target project. Add the skill name if you
chose on-demand routing.

```text
For a Python bug fix that adds a new test fixture, show which vault sections
apply and why. List the checks required before editing and before handoff.
Only report the route. Do not edit files.
```

Expect the testing notes above plus **Typing and DTO Contracts** for the new
fixture. To check enforcement, use the [disposable project exercise](policies/README.md#install-once-on-a-local-machine).
The [hook coverage table](policies/README.md#what-runs-automatically) explains
which patches can be blocked, which changes are inspected after a write and
which decisions still require review. Project tests must be run explicitly.

## Work through a Python bug

Suppose the user asks, “Return 404 when the requested user is missing. Keep
the response for an existing user unchanged.”

1. **Establish the baseline.** Follow the pre-work check, inspect existing
   changes and find the project's test command. If you use the Codex recorder,
   run the following once in the target checkout before editing. Workers on
   that checkout [join the parent’s record](policies/README.md#share-a-checkout)
   before editing their assigned files.

   ```bash
   CHECK="${CODEX_HOME:-$HOME/.codex}/skills/route-vault-context/scripts/vault_check.py"
   python3 -B "$CHECK" begin fix
   ```

2. **Reproduce the bug.** Add only the focused regression test. Run it and
   confirm it fails on the unexpected response. Report the failure and
   verify the diff is test-only before touching production code. Record
   the expected assertion and report reference with `review red`.
3. **Verify the fix.** Make the smallest change, rerun the same test and
   run the related tests, including the existing-user case. Run the project's
   formatting, lint and type checks. The [recorder walkthrough](policies/README.md#agent-workflow)
   shows the exact commands for a project using uv and pytest.
4. **Hand off.** Review the diff. With the recorder, run
   `python3 -B "$CHECK" status` to identify missing evidence. Report
   what passed, what was skipped and what remains uncertain. For authorized
   delivery, follow [Git and Review](<10 Core/Git and Review.md>). Approval
   and merge belong to a human.

For **new features**, use `begin feature` and the same test-only RED
checkpoint before implementing the behavior. After focused
and related tests pass, run the target project's mutation tests against the
changed behavior. Review surviving and uncovered mutants using the
[Test Quality Rubric](<10 Core/Test Quality Rubric.md>). Use `begin change`
for other Python edits.

## Maintain the vault

The [core notes](<10 Core/>), [framework guides](<20 Frameworks/>) and
[playbooks](<30 Playbooks/>) own the guidance. Preserve the [sources](<90 Sources/>)
and follow [Maintain a rule](<00 Maps/Policy Index.md#maintain-a-rule>) to
update the map, [catalog](policies/catalog.tsv) and affected checks.
Keep private configuration, credentials and local run artifacts out of Git.

Run these checks locally from the vault root. See the [full verification
guide](policies/README.md#maintain-or-verify-a-rule) for pinned dependencies
and static checks.

```bash
python3 -B skills/route-vault-context/scripts/policy_catalog.py
python3 -B skills/route-vault-context/scripts/vault_router.py audit --vault "$PWD"
python3 -B -m unittest discover -s skills/route-vault-context/scripts
python3 -B -m unittest discover -s policies
```

The vault's [local mutation target](policies/README.md#run-mutation-tests-locally)
covers `auto_route.py` and `python_rules.py` against their focused tests. On macOS or Linux
with make, uv, uvx and jq, run `PYTHON=3.13 make mutation` or
`PYTHON=3.14 make mutation`. Inspect the reports in the printed temporary
directory for survivors and uncovered code.
