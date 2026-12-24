---
type: playbook
status: active
scope: codex
verified: 2026-08-05
tags:
  - codex
  - context
  - agents
  - planning
  - handoff
---

# Codex Context Continuity

Persist current truth, not conversation history.

| Context | Store in |
|---|---|
| Repeated rule | `AGENTS.md` |
| Accepted architecture or compatibility | Focused project note |
| Material task choice | Decision checkpoint |
| Current work state | Compact handoff |
| Raw logs and history | Referenced archive, loaded only when needed |

Promote only facts likely to recur. Keep task-specific decisions local.

## Decision checkpoint

Use only when unresolved choices could materially change behavior, API,
compatibility, architecture, tests, safety, or external state.

```text
Goal: <observable result>
Scope: In <changes>; Out <non-goals>
Accepted decisions: <material choices already settled>
Assumptions: <material assumptions only>
Verification: <evidence required>
Open decisions: <user choice or None>
```

Pause only for open material decisions.

## Compact handoff

After noisy exploration or before a fresh task, replace history with:

```text
Task ID: <shared task identifier>
Goal: <one observable outcome>
Checkout: <verified worktree and base revision>
Assignment: <owner, allowed files, exclusions and authorized actions>
Rules: <applicable source sections and policy version>
Baseline: <shared record and owner, if applicable>
Updated: <date, time zone, and owner or responsible role>
Current state: <what is true now>
Accepted decisions: <choices not to reopen>
Constraints: <invariants and non-goals>
Evidence: <exact refs, links, observed results, and time last verified>
Verification: <required checks, results and remaining gaps by category>
Risks: <unresolved facts or None>
Next action: <one precise step, owner, and any human action needed>
```

Keep one current handoff per ticket or workstream in its project record. Keep
it under 500 words. Preserve the latest accepted state, uncertainty, exact
references, and anything that can affect behavior or verification. Drop
chronology, repeated instructions, raw output, resolved investigation, rejected
options without continuing consequences, and speculative follow-ups. Replace
the previous handoff; do not summarize summaries.

A fresh agent must be able to identify success, current state, fixed decisions,
boundaries, evidence, risks, and the next action from the handoff alone.
For delegated work, give each worker its assignment before it starts. Before
editing, confirm the checkout, ownership and shared record for the task.
Use one baseline per checkout and task. Return the changed paths, results and
open findings to the parent. The parent reconciles each result against the
combined final diff and reports all affected checkouts.

When a new decision invalidates earlier evidence, identify the affected result
and record the earliest checkpoint that needs to be repeated.

## Retrospective

After repeated correction, update the narrowest durable layer and remove broader
duplicates.

When a correction changes accepted behavior, architecture, environment, or
acceptance criteria, stop the superseded path. Restate the accepted replacement,
identify which plans, implementation, and evidence are now stale, and resume
from the earliest affected checkpoint.

Classify each correction before promoting it:

- An existing-rule violation needs a stronger execution or verification
  checkpoint, not duplicated wording.
- A missing rule belongs at the narrowest durable scope that would have
  prevented the failure.
- A task-local preference remains in the task or decision checkpoint and must
  not become universal guidance.

After two corrections on the same design axis, do not perform another
speculative rewrite. Capture the accepted behavior, rejected approaches, scope
limit, required evidence, and any genuinely open material decision. Pause only
when that decision could change behavior, compatibility, architecture, tests,
or safety; otherwise implement the most direct accepted design.

Related: [[Codex Instruction Map]] · [[Codex Instruction Strategy]] · [[Codex Product Sources]]
