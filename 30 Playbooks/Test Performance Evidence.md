---
type: playbook
status: active
scope: delivery
verified: 2026-12-14
tags:
  - testing
  - performance
  - evidence
---

# Test Performance Evidence

## Benchmark rules

- Pin the original baseline revision, command, and measurement before making
  changes. Keep that baseline in every overall comparison. Record a separately
  matched control when the original run used different conditions.
- Compare baseline and candidate with the same test selection, worker count,
  dependencies, runner or host class, service configuration, and coverage mode.
  Record relevant cache or warm-up state. Keep the requested process count.
- Record setup, test execution, teardown, and test-runner elapsed time separately.
  When applicable, record job wall time, queue time, and dependency preparation.
  Keep diagnostic or instrumented timings labeled with their conditions.
- Repeat comparable measurements when practical and show the timing range and
  median. Report absolute and percentage changes against the appropriate
  baseline. State which result is local, focused, full-suite, or CI evidence.
- Before claiming a suite-wide speedup, verify the full required test inventory,
  case outcomes, skips and skip reasons, and coverage settings and results.
  Explain legitimate case changes, coverage gaps, noise, or missing evidence.

## Benchmark record

```text
Goal and scope: <suite, constraint, outcome being measured>
Original baseline: <revision, command, date, runner, evidence link>
Matched control and candidate: <revisions, commands, runner, workers, cache mode>
Test equivalence: <case IDs, outcomes, skips and reasons, coverage evidence>
Timing: <setup, execution, teardown, test-runner elapsed, job wall, queue as applicable>
Result: <sample counts, range or median, absolute change, percentage, denominator>
Gaps and next action: <unverified checks or the next comparable run>
```

Related: [[Delivery and Review Context Map]] · [[Test Quality Rubric]]
