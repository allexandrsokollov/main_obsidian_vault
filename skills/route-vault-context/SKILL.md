---
name: route-vault-context
description: Route Python implementation, review, integration, and compatibility tasks, Codex instruction design and planning, and engineering delivery, test performance, and handoff tasks into a local Markdown knowledge vault. Use when Codex needs bounded guidance or a vault link and metadata audit.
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

1. Select `python`, `codex`, or `delivery` for the current task. Use `delivery`
   for Git and review requests, live acceptance, test performance, or a handoff.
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

4. Read only the returned files or sections, in returned order.
5. Do not follow `Related` links unless a selected map row explicitly routes to
   them.
6. Report the paths, headings, line ranges, and routing reasons used.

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
