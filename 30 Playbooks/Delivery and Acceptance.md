---
type: playbook
status: active
scope: delivery
verified: 2026-12-14
tags:
  - delivery
  - deployment
  - acceptance
---

# Delivery and Acceptance

## Before changing a target

- Record the exact target identity, its endpoint, cluster context and namespace
  when applicable, authorized applications and workloads, requested operation,
  and current and expected artifact. Keep those values in the task's private
  delivery record. Follow the latest explicit target selection.
- Immediately before each change, compare the actual target, affected set, and
  planned operation with the authorized scope. Resolve a mismatch before acting.
  A related dependency can require verification without authorizing its deployment.
- Validate the required CI on the exact source revision. For shared artifacts,
  apply the publication and independent-resolution gate in [[Integration Boundaries]].
- When the target, affected set, or acceptance criteria change, identify the
  checks that need to be repeated and return to the earliest affected checkpoint.

## Verify delivery and acceptance

- Verify the deployed revision or immutable artifact identity for each authorized
  workload. Record sync status, health, warnings, and desired, updated, ready,
  available, and total replicas when applicable.
- Exercise the requested behavior through the real UI, API, or other applicable
  entry point. Verify the result, relevant persistence or downstream effects,
  and required cleanup. Use a direct API or backend observation when the UI
  cannot show the relevant state.
- Record local checks, exact-head CI, rollout state, live behavior, and any
  required telemetry separately. Identify the timestamp and evidence for each
  result, including checks that are blocked, unrun, or still pending.

Related: [[Delivery and Review Context Map]] · [[Git and Review]]
