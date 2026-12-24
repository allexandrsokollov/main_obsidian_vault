---
type: playbook
status: active
scope: frontend
verified: 2026-12-15
tags:
  - frontend
  - review
---

# Frontend Changes

## Before planning

- Identify the target checkout and revision, then read the applicable
  `AGENTS.md` files from that checkout. Confirm the repository before applying
  any personal checklist, including when starting in a parent workspace or
  a worktree.
- Verify available scripts in the package manifest and CI. If the checkout
  lacks instructions or a command found on another branch, report the gap.
  Use that other branch only as a reference.
- Identify the owner of the behavior and a working example. Check the public
  API, existing components and data access patterns before adding abstractions.
  Give delegated reviewers the same scope and applicable exceptions.

## Review the changed behavior

| When the change touches | Inspect | Allow for |
|---|---|---|
| Shared UI | Keep permission decisions and domain mappings in the caller. Check the empty state and accessible controls. | A one-screen component can stay local. |
| Domain values | Reuse declared values for states, outcomes and limits. Preserve wire values and units. | Simple local literals can stay inline. |
| Queries | Follow a read through refresh and invalidation. Reuse the key and fetcher. Test what the user sees after a retry. | A small inline query can consume shared options. |
| Pagination | Check progress and termination against the API contract. Exercise a later page and any supported missing totals. | Deduplication depends on the identity contract. |
| Forms and rendering | Use named workflow steps and handlers for branching actions. Check validation, copy and error states. | Keep short callbacks and simple choices readable. Respect integration-required exports. |

## Completion evidence

- For permission changes, exercise allowed and denied actions through the UI.
  Check menu visibility and the action itself. For multi-step forms, verify
  forward and back navigation and draft retention where required.
- Compare the final diff with every accepted requirement. Link each requirement
  to a test or direct observation. Identify the owner of each changed file.
  Explain shared API changes and remove unrelated edits you introduced.
  Repeat the comparison after formatting and commit hooks. Keep deferred work
  open until the user explicitly accepts the scope change.
- For implementation, run focused behavior tests and the applicable review
  lint, standard lint, type and build checks from the target repository.
  Inspect new warnings even when CI suppresses them. Report blocked checks
  and explain intentional exceptions against the changed lines.
- For review, tie findings to a changed line and the applicable rule or
  observable failure. Distinguish preferences from required changes.
  Review alone grants no permission to edit, post or approve.

## Check instruction loading

Use a fresh task with a small proposed change and one valid exception.
Record which instructions were read, which defects were caught and whether
the exception survived. Repeat from the parent workspace and a worktree.
Include a different repository as a negative control. A successful route
only confirms that the guidance was selected.
