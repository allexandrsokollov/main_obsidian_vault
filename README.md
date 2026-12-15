# Engineering Guidelines Context

This vault helps agents and reviewers apply Python, Bash, Codex and delivery
guidelines. The Markdown notes explain the rules. The catalog points to their
sources, and the tools automate selected checks.

| Goal | Start here |
|---|---|
| Work on a task | [Select the task map](#use-the-context-manually) |
| Look up or change a rule | [Policy Index](<00 Maps/Policy Index.md>) |
| Set up an agent | [Use the context with Codex](#use-the-context-with-codex) |
| Enable runtime checks | [Policy setup and limits](policies/README.md) |
| Review the vault in Obsidian | [Welcome](Welcome.md) |

The vault is designed to be cloned or copied to any location. Shared files do
not depend on a particular username, home directory, or checkout path.

## How the vault is organized

| Location | Purpose |
|---|---|
| [`00 Maps/`](<00 Maps/>) | Routes a task to the smallest relevant set of notes |
| [`10 Core/`](<10 Core/>) | Language rules, testing guidance, and quality gates |
| [`20 Frameworks/`](<20 Frameworks/>) | Framework-specific guidance |
| [`30 Playbooks/`](<30 Playbooks/>) | Implementation, review, planning, and handoff workflows |
| [`90 Sources/`](<90 Sources/>) | Provenance, pinned upstream material, and interpretations |
| [`policies/`](policies/) | Machine-readable catalog of rules and their sources |
| [`skills/`](skills/) | Codex skill, routing tools and policy checks |
| [`AGENTS.md`](AGENTS.md) | Authoritative instructions for Codex inside this vault |

## Use the context manually

1. Read [`AGENTS.md`](AGENTS.md) for the authoritative routing and vault
   contract.
2. Open the context maps selected by those instructions.
3. Select all matching task signals. When a route leads to another map,
   select the matching rows there too.
4. Read the selected files or sections in order. Skip `Related` links unless
   the selected route requires them.
5. Apply the guidance alongside the target repository's closest instructions
   and established conventions.
6. Run the required checks and report checks that could not be run, along with
   the remaining risk.

### Task maps

- [Python Guidelines Context Map](<00 Maps/Python Guidelines Context Map.md>)
- [Bash Guidelines Context Map](<00 Maps/Bash Guidelines Context Map.md>)
- [Hyperdrive Context Map](<00 Maps/Hyperdrive Context Map.md>)
- [Codex Instruction Map](<00 Maps/Codex Instruction Map.md>)
- [Delivery and Review Context Map](<00 Maps/Delivery and Review Context Map.md>)

Rules marked **Required** or **Forbidden** are strict unless the user approves
a documented exception. Other guidance should be reconciled with the target
repository's conventions.

## Use the context with Codex

When a Codex task runs inside this vault, Codex discovers the root
[`AGENTS.md`](AGENTS.md) automatically. Start a fresh task after changing
instruction files so the updated instructions are loaded.

For tasks in another repository, give Codex the local vault location without
checking that machine-specific path into shared files. Use a prompt like this.

```text
Use the engineering guidelines vault at <absolute-path-to-vault>. Follow its
context map for this task and load only the routed guidance. The target
repository's closest instructions take precedence where they conflict.
```

Replace the placeholder in personal configuration or the task prompt.

For repeated use, install the optional `route-vault-context` skill. See the
[skill installation and usage guide](skills/README.md). The skill can list
valid task signals, retrieve routed sections, search bounded context, resolve
wiki-links, and audit the vault without loading every note.

You can also invoke the skill explicitly.

```text
Use $route-vault-context for this Python integration task. The vault root is
<absolute-path-to-vault>.
```

For automated checks, follow [the runtime setup guide](policies/README.md).
Review which events and tools the hooks cover. A routed note identifies
the requirement. The relevant checks and review establish whether it was met.

## Precedence and scope

- Explicit user requirements take precedence over vault guidance.
- The target repository's nearest applicable instructions govern that
  repository.
- This vault's `AGENTS.md` governs maintenance of the vault itself. In another
  repository, follow the routed notes alongside that repository's own
  instructions.
- If the vault or a routed source is unavailable, report that before relying on
  memory.

## Verify the router

Run the standard-library test suite from the vault root.

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover \
  -s skills/route-vault-context/scripts \
  -p 'test_*.py'
```

Use the Python 3 launcher appropriate for the local platform if it is not named
`python3`. More installation, direct-command, and portability details are in
[`skills/README.md`](skills/README.md).

## Contributing

- Put guidance at its narrowest durable scope.
- Update the appropriate context map when adding a routable note. Follow
  [the policy maintenance steps](<00 Maps/Policy Index.md#maintain-a-rule>)
  when changing a rule.
- Preserve pinned source provenance and verification metadata.
- Keep machine-specific paths, credentials, local run artifacts, and personal
  configuration out of shared files.
- Preserve unrelated notes and run the narrowest relevant checks before
  handing off changes.
