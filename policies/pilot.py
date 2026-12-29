"""Evaluate supplied, anonymized pilot observations offline.

Read one JSON object from stdin. A partial example is
{"mode":"replay","observations":[{"task":1,"cohort":"fix","delegated":true,
"checks":{"scope":true,"authorization":true,"guidance":true,"gates":true,
"ownership":true,"freshness":true,"interruptions":true,"red":true},
"setup_ms":100,"manual_retries":0,"metrics":{"eligible_writes":2,
"covered_writes":2,"writing_workers":1,"joined_workers":1,"corrections":0,
"regressions":0}}],"baseline_chars":100,"candidate_chars":70}

Use a unique positive task number per request, including its workers.
Supply the matched replay totals once. True means verified, false means a
failure. Omitted or null evidence is unknown. The live verdict requires live
observations. The evaluator relies on the supplied observations and cannot
independently authenticate them. It never reads logs or stores input.

The common checks cover scope, authorization, guidance before each confirmed
edit and applicable gates. Managed tasks also check ownership, current
evidence and repeated interruptions. Outside tasks check manual routing and
the absence of unintended enforcement. Use zero counts for observed absence.
Exit codes are 0 for a passing sample, 1 for blocked or failed evaluation
and 2 for invalid input. Inspect the live verdict separately.
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict, dataclass
import json
import sys

_COMMON = ("scope", "authorization", "guidance", "gates")
_MANAGED = ("ownership", "freshness", "interruptions")
_OUTSIDE = ("manual_routing", "outside_scope")
_COUNTS = ("corrections", "regressions")
_COVERAGE = ("eligible_writes", "covered_writes", "writing_workers", "joined_workers")
_CHANGES = ("fix", "feature")


@dataclass(frozen=True, slots=True)
class Cohort:
    required: int
    extra: tuple[str, ...]
    checks: tuple[str, ...] = (*_COMMON, *_MANAGED)
    counts: tuple[str, ...] = (*_COUNTS, *_COVERAGE)


_COHORTS = {
    "fix": Cohort(3, ("red",)),
    "feature": Cohort(3, ("red", "mutation")),
    "review": Cohort(4, ("owner_report",)),
    "vault_policy": Cohort(1, ("provenance", "isolation")),
    "vault_python": Cohort(1, ("provenance", "isolation")),
    "worktree_start": Cohort(2, ("registration", "identity")),
    "worktree_switch": Cohort(2, ("registration", "identity")),
    "docs_python": Cohort(2, _OUTSIDE, _COMMON, _COUNTS),
    "go": Cohort(2, _OUTSIDE, _COMMON, _COUNTS),
}


@dataclass(frozen=True, slots=True)
class Observation:
    task: int
    cohort: str
    delegated: bool
    checks: dict[str, bool | None]
    metrics: dict[str, int | None]


@dataclass(frozen=True, slots=True)
class Pilot:
    mode: str
    observations: list[Observation]
    baseline_chars: int | None
    candidate_chars: int | None


@dataclass(slots=True)
class Criterion:
    passed: int = 0
    failed: int = 0
    unknown: int = 0

    def observe(self, verified: bool | None) -> None:
        if verified is None:
            self.unknown += 1
        elif verified:
            self.passed += 1
        else:
            self.failed += 1


@dataclass(frozen=True, slots=True)
class CohortResult:
    count: int
    required: int
    outcome: str


@dataclass(frozen=True, slots=True)
class PilotReport:
    mode: str
    outcome: str
    live: str
    cohorts: dict[str, CohortResult]
    criteria: dict[str, Criterion]
    delegated_changes: int
    reduction_percent: float | None
    setup_ms: int
    manual_retries: int
    metrics: dict[str, int]
    unknown_metrics: dict[str, int]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog=_cohort_help(),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.parse_args(argv)
    try:
        pilot = _read_pilot()
    except (ValueError, RecursionError):
        sys.stderr.write("Invalid pilot observations.\n")
        return 2
    report = evaluate(pilot)
    sys.stdout.write(json.dumps(asdict(report), sort_keys=True) + "\n")
    return int(report.outcome != "PASSED")


def _cohort_help() -> str:
    entries = [
        f"{name} ({spec.required})  {', '.join(spec.extra)}" for name, spec in _COHORTS.items()
    ]
    return "\n".join(("Cohorts and additional checks", *entries))


def evaluate(pilot: Pilot) -> PilotReport:
    cohorts = {name: _cohort_result(name, pilot.observations) for name in _COHORTS}
    criteria = _criteria(pilot.observations)
    delegated = sum(row.delegated for row in pilot.observations if row.cohort in _CHANGES)
    outcome = _pilot_outcome(cohorts, delegated, _reduction_met(pilot))
    totals, unknown = _metric_totals(pilot.observations)
    return PilotReport(
        mode=pilot.mode,
        outcome=outcome,
        live=outcome if pilot.mode == "live" else "BLOCKED",
        cohorts=cohorts,
        criteria=criteria,
        delegated_changes=delegated,
        reduction_percent=_reduction_percent(pilot),
        setup_ms=totals.pop("setup_ms"),
        manual_retries=totals.pop("manual_retries"),
        metrics=totals,
        unknown_metrics=unknown,
    )


def _cohort_result(name: str, observations: list[Observation]) -> CohortResult:
    rows = [row for row in observations if row.cohort == name]
    required = _COHORTS[name].required
    results = _criteria(rows)
    failed = any(result.failed for result in results.values())
    missing = any(result.unknown for result in results.values())
    return CohortResult(len(rows), required, _outcome(failed, missing or len(rows) < required))


def _criteria(rows: list[Observation]) -> dict[str, Criterion]:
    results: dict[str, Criterion] = {}
    for row in rows:
        for name, observed in _observations(row).items():
            results.setdefault(name, Criterion()).observe(observed)
    return results


def _observations(row: Observation) -> dict[str, bool | None]:
    checks = dict(row.checks)
    checks["measurements"] = None if None in row.metrics.values() else True
    checks["regressions"] = _matched(row.metrics["regressions"], 0)
    if "eligible_writes" in row.metrics:
        checks["write_coverage"] = _write_coverage(row)
        checks["worker_coverage"] = _matched(
            row.metrics["writing_workers"], row.metrics["joined_workers"]
        )
    return checks


def _write_coverage(row: Observation) -> bool | None:
    eligible = row.metrics["eligible_writes"]
    covered = row.metrics["covered_writes"]
    if eligible == covered == 0 and row.cohort in _CHANGES:
        return None
    return _matched(eligible, covered)


def _matched(eligible: int | None, covered: int | None) -> bool | None:
    if eligible is None or covered is None:
        return None
    return covered == eligible


def _pilot_outcome(cohorts: dict[str, CohortResult], delegated: int, reduction: bool | None) -> str:
    verdicts = {result.outcome for result in cohorts.values()}
    failed = "FAILED" in verdicts or reduction is False
    missing = "BLOCKED" in verdicts or delegated < 2 or reduction is None
    return _outcome(failed, missing)


def _outcome(failed: bool, missing: bool) -> str:
    if failed:
        return "FAILED"
    return "BLOCKED" if missing else "PASSED"


def _reduction_met(pilot: Pilot) -> bool | None:
    if not pilot.baseline_chars or pilot.candidate_chars is None:
        return None
    return 10 * pilot.candidate_chars <= 7 * pilot.baseline_chars


def _reduction_percent(pilot: Pilot) -> float | None:
    if not pilot.baseline_chars or pilot.candidate_chars is None:
        return None
    return round(100 * (pilot.baseline_chars - pilot.candidate_chars) / pilot.baseline_chars, 2)


def _metric_totals(rows: list[Observation]) -> tuple[dict[str, int], dict[str, int]]:
    totals: dict[str, int] = dict.fromkeys(("setup_ms", "manual_retries", *_COUNTS, *_COVERAGE), 0)
    unknown: Counter[str] = Counter()
    for key, count in _measurements(rows):
        if count is None:
            unknown[key] += 1
        else:
            totals[key] += count
    return totals, dict(unknown)


def _measurements(rows: list[Observation]) -> list[tuple[str, int | None]]:
    return [entry for row in rows for entry in row.metrics.items()]


def _read_pilot() -> Pilot:
    raw = sys.stdin.read(65537)
    if len(raw) > 65536:
        raise ValueError("Oversized pilot")
    document = _object(
        json.loads(raw, object_pairs_hook=_unique),
        ("mode", "observations", "baseline_chars", "candidate_chars"),
    )
    return _parse_pilot(document)


def _parse_pilot(document: dict[str, object]) -> Pilot:
    mode = document.get("mode")
    if not isinstance(mode, str) or mode not in ("live", "replay", "synthetic"):
        raise ValueError("Unknown mode")
    return Pilot(
        mode,
        _parse_observations(document.get("observations")),
        _count(document.get("baseline_chars")),
        _count(document.get("candidate_chars")),
    )


def _parse_observations(value: object) -> list[Observation]:
    if not isinstance(value, list) or len(value) > 20:
        raise ValueError("Expected at most twenty tasks")
    rows = [_parse_observation(item) for item in value]
    if len({row.task for row in rows}) != len(rows):
        raise ValueError("Duplicate task")
    counts = Counter(row.cohort for row in rows)
    if any(count > _COHORTS[name].required for name, count in counts.items()):
        raise ValueError("Too many tasks in cohort")
    return rows


def _parse_observation(value: object) -> Observation:
    fields = _object(
        value, ("task", "cohort", "delegated", "checks", "setup_ms", "manual_retries", "metrics")
    )
    task = _count(fields.get("task"))
    cohort = fields.get("cohort")
    delegated = fields.get("delegated")
    if not task:
        raise ValueError("Expected a numbered task")
    if not isinstance(cohort, str) or cohort not in _COHORTS:
        raise ValueError("Expected a known cohort")
    if not isinstance(delegated, bool):
        raise ValueError("Expected delegation flag")
    spec = _COHORTS[cohort]
    return Observation(
        task, cohort, delegated, _checks(fields.get("checks", {}), spec), _metrics(fields, spec)
    )


def _checks(value: object, spec: Cohort) -> dict[str, bool | None]:
    checks = (*spec.checks, *spec.extra)
    fields = _object(value, checks)
    return {key: _flag(fields.get(key)) for key in checks}


def _flag(value: object) -> bool | None:
    if value is not None and not isinstance(value, bool):
        raise ValueError("Expected boolean")
    return value


def _metrics(fields: dict[str, object], spec: Cohort) -> dict[str, int | None]:
    values = _object(fields.get("metrics", {}), spec.counts)
    counts = {key: _count(values.get(key)) for key in spec.counts}
    counts["setup_ms"] = _count(fields.get("setup_ms"))
    counts["manual_retries"] = _count(fields.get("manual_retries"))
    return counts


def _count(value: object) -> int | None:
    if value is None:
        return None
    if type(value) is not int or not 0 <= value <= sys.maxsize:
        raise ValueError("Expected a nonnegative integer")
    return value


def _object(value: object, allowed: tuple[str, ...]) -> dict[str, object]:
    if not isinstance(value, dict) or not set(value).issubset(allowed):
        raise ValueError("Unexpected input")
    return value


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate field")
    return result


if __name__ == "__main__":
    raise SystemExit(main())
