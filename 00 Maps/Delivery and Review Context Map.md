---
type: map-of-content
status: active
scope: delivery
verified: 2026-12-14
tags:
  - context-map
  - delivery
  - review
  - evidence
---

# Delivery and Review Context Map

Use this route alongside the nearest repository instructions and applicable
language or architecture guidance. Select only the rows that match the task.

## Task routing

| Task signal | Load | Stop when |
|---|---|---|
| Git delivery | [[Git and Review]] + [[Codex Instruction Strategy#Merge-request descriptions]] | The correct branch and open review request are verified and ready for human review |
| Deployment or live acceptance | [[Delivery and Acceptance]] | The authorized scope, deployed artifact, and functional outcome are independently evidenced |
| Test performance | [[Test Performance Evidence]] | The original baseline, comparable measurements, and test equivalence are documented |
| Cross-chat handoff | [[Codex Context Continuity#Compact handoff]] | A fresh agent can identify the latest accepted scope, verified state, and next action |

Keep actual targets, repository refs, authorizations, and internal evidence in
the task or its private project record. This map stores reusable rules.
