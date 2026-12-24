---
type: map-of-content
status: active
scope: hyperdrive
verified: 2026-12-15
tags:
  - hyperdrive
  - context-map
  - delivery
  - acceptance
---

# Hyperdrive Context Map

Use the general language route first, then load only the Hyperdrive context
required by the task. Do not follow `Related` links by default.

| Task signal | Load | Stop when |
|---|---|---|
| Python implementation or review | [[Python Guidelines Context Map]] and [[Workflow and Quality Gates]] | Behavior, checks, and quality gates are known |
| Frontend implementation or review | [[Frontend Changes]] | Target instructions, ownership, exceptions and checks are known |
| Behavior change or test review | [[Test Quality Rubric#Evidence and review workflow]] | Each changed test has an observable requirement, sensitivity evidence and a review |
| Shared library, contract, cross-service, compatibility, transport, or consumer update | [[Integration Boundaries]] | Owner, artifact gate, consumers, compatibility, and evidence are known |
| Branch, worktree, push, or merge-request work | [[Git and Review]] and the closest repository instructions | The authorized review request and its head are known. Approval and merge are human actions. |
| Deployment or live Hyperdrive testing | [[Delivery and Acceptance]] | The authorized scope, deployed artifact, live behavior, and remaining gaps are known |

Keep task-specific URLs, revisions, access prerequisites, inventory, and accepted
architecture in the task or a focused project note. Do not promote them into
this map.
