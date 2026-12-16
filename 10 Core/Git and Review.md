---
type: guideline
status: active
scope: delivery
verified: 2026-12-14
tags:
  - git
  - delivery
  - review
---

# Git and Review

## Required

- Use Git to inspect the target base, current branch, and working tree before
  changing a repository. Preserve unrelated work and follow its nearest
  instructions and established delivery workflow.
- For authorized repository delivery, create or reuse the task branch or
  worktree, commit the scoped changes, push the branch, and open or update its
  pull request or merge request. Perform routine authorized steps directly.
  Honor read-only or local-only scope, explicit checkpoints, and access limits.
- Verify the remote source branch, target branch, head commit, and open review
  request. Report the review link and any checks still pending on that head.
- Apply [[Workflow and Quality Gates#Mandatory acceptance]] before calling
  the final revision ready to merge.
- Leave formal approval and the final merge to a human. Agents may review and
  report findings. Post review comments or mark a request ready only when the
  user authorizes the respective action.

## Forbidden

- Agents must never submit an approval, approve on behalf of another reviewer,
  satisfy a human approval gate, or merge a pull request, merge request, or
  equivalent code review. This applies through the UI, CLI, API, automation,
  and delegated work.
- Agents must never enable auto-merge, enqueue a merge, or bypass branch
  protection or review requirements.

Related: [[Delivery and Review Context Map]] · [[Codex Instruction Strategy#Merge-request descriptions]]
