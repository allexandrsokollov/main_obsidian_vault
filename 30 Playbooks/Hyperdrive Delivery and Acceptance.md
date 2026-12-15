---
type: playbook
status: active
scope: hyperdrive
verified: 2026-12-14
tags:
  - hyperdrive
  - delivery
  - acceptance
---

# Hyperdrive Delivery and Acceptance

Use [[Git and Review]] for branch and merge-request work, and
[[Delivery and Acceptance]] for rollout and live verification. For a staged
shared-contract change, also use [[Integration Boundaries]].

Use an isolated task branch or worktree from the refreshed target base, normally
`develop`. Follow the current task and closest repository instructions for the
base and branch name. Include the task number in the branch name when available.
