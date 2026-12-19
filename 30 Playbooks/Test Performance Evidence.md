---
type: playbook
status: active
scope: delivery
verified: 2026-12-19
tags:
  - testing
  - performance
  - evidence
---

# Test Performance Evidence

## Find the recurring cost

- Save an ordinary full run before adding probes. Separate collection and
  reporting from setup, call and teardown. In pytest, use `--durations` and
  `--setup-show` on a few related cases in one process to distinguish shared
  startup and shutdown from work repeated per case.
- Rank fixtures by total repeated time, grouped by definition, scope and
  parameters. Count actual container starts, physical connections, pool
  checkouts, queries and resets separately. Avoid double-counting nested
  intervals or adding fixture time to the phase that already includes it.
- Change one measured cause at a time. For Python, use [[Testing Strategy]]
  to choose fixtures, database isolation and waits. Exercise affected cases
  alone, together, in reverse order and after failure. Stop expanding reuse
  if isolation or coverage is uncertain.

## Benchmark rules

- Pin the original baseline revision, command, and measurement before making
  changes. Keep that baseline in every overall comparison. Record a separately
  matched control when the original run used different conditions.
- During performance work, preserve every test and parameter, skip policy,
  required coverage and genuine concurrency within scenarios. Consolidation
  or deletion needs a separate decision under [[Test Quality Rubric]].
- Compare baseline and candidate with the same test selection, worker count,
  dependencies, runner or host class, service configuration, and coverage mode.
  Pin the interpreter, lockfile and service versions. Record relevant cache or
  warm-up state. Keep the requested process count.
- Record setup, test execution, teardown, test-runner elapsed time and process
  wall time separately. In CI, distinguish queue time, dependency preparation,
  job duration and pipeline wall time.
  Keep diagnostic or instrumented timings labeled with their conditions.
- Repeat comparable measurements when practical and show the timing range and
  median. Report absolute and percentage changes against the appropriate
  baseline. Alternate control and candidate runs without diagnostic probes.
  Keep all pairs, including regressions. State which result is local, focused,
  full-suite, or CI evidence.
- Before claiming a suite-wide speedup, verify the full required test inventory,
  case outcomes, skips and skip reasons, and coverage settings and results.
  Compare how often each collected ID occurs, expected failures, measured files,
  the exact lines covered and the coverage denominator. Keep raw results.
  Explain any case changes, coverage gaps, noise or missing evidence.
  Fewer calls alone cannot establish a speedup.

## Benchmark record

```text
Goal and scope: <suite, constraint, outcome being measured>
Original baseline: <revision, command, date, runner, evidence link>
Matched control and candidate: <revisions, commands, runner, workers, cache mode>
Change: <recurring cost, observed count, one change, isolation checks>
Test equivalence: <IDs with multiplicity, outcomes, skips and reasons, covered lines and denominator>
Timing: <setup, call, teardown, runner elapsed, process wall, CI queue, preparation, job and pipeline>
Result: <all ordinary pairs, medians, ranges, seconds saved, 100 × seconds saved / control median>
Gaps and next action: <unverified checks or the next comparable run>
```

Related: [[Delivery and Review Context Map]] · [[Test Quality Rubric]]
