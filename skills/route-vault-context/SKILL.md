---
name: route-vault-context
description: Resolve local vault guidance for Python and Bash changes, Hyperdrive work, Codex instruction design, Git delivery, live acceptance, performance and handoffs. Use when Codex needs bounded guidance or a vault link and metadata audit.
---

# Route Vault Context

Resolve both locations before running a bundled script:

- `<skill-dir>` is the directory containing this `SKILL.md`.
- `<vault-root>` is the user-provided or repository-configured absolute path to
  the vault. If no path is provided, use the current workspace only when it
  contains `00 Maps/Codex Instruction Map.md` and
  `00 Maps/Python Guidelines Context Map.md`.

Do not assume a username, home directory, or checkout location. If the vault
cannot be located, report that instead of relying on remembered guidance. The
commands below use `python3`; use another local Python 3 launcher when needed.

## Route a task

1. Before codebase work, read `10 Core/Workflow and Quality Gates.md` under
   `Before starting codebase work`. For each relevant map run the route
   command below. Start with `python` or `bash`, then layer `hyperdrive`
   for its multi-repository, shared-contract and deployment work. Use
   `codex` for instruction design and `delivery` for Git and review requests,
   live acceptance, test performance or handoffs.
2. Select every applicable task signal from the corresponding context map. For
   shared-library, cross-service, compatibility, transport, or observability
   work, include the applicable Python integration signal.
3. Run:

   ```bash
   python3 -B "<skill-dir>/scripts/vault_router.py" route \
     --vault "<vault-root>" \
     --map "<map>" \
     --signal "<exact task signal>"
   ```

4. Read the returned files or sections in order, applying the conditions in
   the selected rows. If a source is another map, resolve its applicable
   rows too. Include typing guidance for new Python test helpers and fixtures.
5. Do not follow `Related` links unless a selected map row explicitly routes to
   them.
6. Report the paths, headings, line ranges, and routing reasons used.

The optional runtime hook uses `scripts/auto_route.py` to suggest applicable
sources and selected rules from prompt keywords. Confirm the actual scope
against the maps, especially after a correction or delegation. If a prompt
has no recognized signal, use the manual route. Suggestions never authorize
actions or prove that the rules were followed.

If the applicable signal is uncertain, inspect the deterministic choices first:

```bash
python3 -B "<skill-dir>/scripts/vault_router.py" signals \
  --vault "<vault-root>" \
  --map "<map>"
```

Do not silently choose between ambiguous signals or note names. Explicit user
requirements and repository-local instructions take precedence over vault
guidance.

## Search or retrieve

Use `search` for bounded lexical retrieval with frontmatter filters:

```bash
python3 -B "<skill-dir>/scripts/vault_router.py" search \
  --vault "<vault-root>" \
  --query "transport compatibility" \
  --scope python --status active --tag integration
```

Use `section` for one exact heading and `links` to inspect a note's resolved
wiki-links. Prefer these bounded operations over reading unrelated whole notes.

## Audit the vault

For vault maintenance or a loading audit, run:

```bash
python3 -B "<skill-dir>/scripts/vault_router.py" audit \
  --vault "<vault-root>" \
  --stale-after-days 180
```

The script is read-only. Treat broken links, ambiguous links, missing headings,
invalid dates, stale dates, and unverified active notes as separate findings.
