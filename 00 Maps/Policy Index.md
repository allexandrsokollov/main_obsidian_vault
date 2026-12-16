---
type: map-of-content
status: active
scope: policy
verified: 2026-12-15
tags:
  - policy
  - context-map
---

# Policy Index

Use this index to find or change one rule. For a task, start with the
applicable context map and select only the rows that match. Read the rule
under its original heading, including any conditions and exceptions.

## Find a rule by purpose

| Purpose | How to apply it | Example source |
|---|---|---|
| Required | Identify what must hold and how to verify it. | [[Typing and DTO Contracts#Function signatures]] |
| Forbidden | Check for the prohibited behavior, including after edits. | [[Clean Code and Architecture#Forbidden]] |
| Preference | Use the recommended approach when compatible with local constraints. | [[Python Module Organization#Default order]] |
| Workflow | Check the order of operations and retain evidence at the relevant step. | [[Workflow and Quality Gates#Non-negotiable workflow]] |

A workflow can contain strict requirements. A rule can require human
judgment even when it is mandatory. The source section determines its force.

## Find a rule by task

| Start here | Follow the matching route for |
|---|---|
| [[Workflow and Quality Gates#Before starting codebase work]] | Checkout and index readiness before code exploration in any language |
| [[Workflow and Quality Gates#Mandatory acceptance]] | Acceptance outcomes and mandatory checks for every language |
| [[Python Guidelines Context Map]] | Design, type contracts, static checks, testing, error handling and framework rules |
| [[Bash Guidelines Context Map]] | Interpreter contracts, safety, tests and script verification |
| [[Hyperdrive Context Map]] | Frontend changes, shared contracts, integration, deployment and live acceptance |
| [[Codex Instruction Map]] | Instruction placement, planning, review descriptions and continuity |
| [[Delivery and Review Context Map]] | Git, human review, release evidence, test performance and handoffs |

For example, a Python bug fix involving a new test fixture uses both the
behavior-change and new-code routes. Check the fixture's signature as well
as the production function. Capture the failing test and the test-only
change before implementing the fix. The final diff alone cannot show that
order.

## Maintain a rule

1. Edit the owning note. Keep upstream attribution in [[Upstream Sources]],
   [[Bash Sources]], [[Codex Product Sources]] or [[Tracing Sources]].
   Record local interpretation in [[Interpretation Notes]] or
   [[Bash Sources#Local interpretations]].
2. Check that the task map still reaches the source. Update the
   [policy catalog](../policies/README.md) and preserve the identifier for the same
   obligation when moving or clarifying it.
3. For automated checks, add a failing case and a nearby acceptable case.
   For judgment calls, identify the evidence a reviewer should inspect.
   Verify the route and report any checks that remain blocked.
