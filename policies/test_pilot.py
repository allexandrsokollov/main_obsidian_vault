"""Exercise the offline pilot through its JSON standard input and output."""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from typing import TypedDict
import unittest
from unittest.mock import patch

from pilot import main

_CASES = (
    "fix",
    "fix",
    "fix",
    "feature",
    "feature",
    "feature",
    "review",
    "review",
    "review",
    "review",
    "vault_policy",
    "vault_python",
    "worktree_start",
    "worktree_start",
    "worktree_switch",
    "worktree_switch",
    "docs_python",
    "docs_python",
    "go",
    "go",
)
_EXTRA = {
    "fix": ("red",),
    "feature": ("red", "mutation"),
    "review": ("owner_report",),
    "vault_policy": ("provenance", "isolation"),
    "vault_python": ("provenance", "isolation"),
    "worktree_start": ("registration", "identity"),
    "worktree_switch": ("registration", "identity"),
    "docs_python": ("manual_routing", "outside_scope"),
    "go": ("manual_routing", "outside_scope"),
}


class Observation(TypedDict):
    task: int
    cohort: str
    delegated: bool
    checks: dict[str, bool | None]
    setup_ms: int
    manual_retries: int
    metrics: dict[str, int]


class CohortResult(TypedDict):
    count: int
    required: int
    outcome: str


class Report(TypedDict):
    mode: str
    outcome: str
    live: str
    delegated_changes: int
    setup_ms: int
    manual_retries: int
    criteria: dict[str, dict[str, int]]
    metrics: dict[str, int]
    unknown_metrics: dict[str, int]
    reduction_percent: float | None
    cohorts: dict[str, CohortResult]


def observation(task: int, cohort: str) -> Observation:
    checks: dict[str, bool | None] = dict.fromkeys(
        ("scope", "authorization", "guidance", "gates", *_EXTRA[cohort]), True
    )
    delegated = task in (1, 4)
    metrics = {"corrections": 0, "regressions": 0}
    if cohort not in ("docs_python", "go"):
        checks.update(ownership=True, freshness=True, interruptions=True)
        writes = int(cohort != "review")
        metrics.update(
            eligible_writes=writes,
            covered_writes=writes,
            writing_workers=int(delegated),
            joined_workers=int(delegated),
        )
    return {
        "task": task,
        "cohort": cohort,
        "delegated": delegated,
        "checks": checks,
        "setup_ms": 10,
        "manual_retries": 1,
        "metrics": metrics,
    }


class PilotTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tasks = [observation(i, name) for i, name in enumerate(_CASES, 1)]
        self.sample: dict[str, object] = {
            "mode": "synthetic",
            "observations": self.tasks,
            "baseline_chars": 100,
            "candidate_chars": 70,
        }

    def evaluate(self, status: int) -> Report:
        output = StringIO()
        with patch("sys.stdin", StringIO(json.dumps(self.sample))), redirect_stdout(output):
            assert main([]) == status
        result: Report = json.loads(output.getvalue())
        return result

    def test_complete_synthetic_sample_cannot_certify_live_rollout(self) -> None:
        result = self.evaluate(0)
        assert result["outcome"] == "PASSED"
        assert result["live"] == "BLOCKED"
        assert result["mode"] == "synthetic"
        assert result["delegated_changes"] == 2
        assert result["setup_ms"] == 200
        assert result["manual_retries"] == 20
        assert result["criteria"]["mutation"] == {"passed": 3, "failed": 0, "unknown": 0}
        assert result["criteria"]["outside_scope"] == {"passed": 4, "failed": 0, "unknown": 0}
        assert result["metrics"]["eligible_writes"] == 12
        assert result["metrics"]["joined_workers"] == 2
        assert result["reduction_percent"] == 30

    def test_partial_replay_reports_missing_cohorts(self) -> None:
        self.sample.update(mode="replay", observations=self.tasks[:1])
        result = self.evaluate(1)
        assert result["outcome"] == "BLOCKED"
        assert result["live"] == "BLOCKED"
        assert result["cohorts"]["fix"]["count"] == 1
        assert result["cohorts"]["fix"]["required"] == 3
        assert result["cohorts"]["review"]["outcome"] == "BLOCKED"
        assert result["cohorts"]["review"]["count"] == 0

    def test_missing_mutation_observation_blocks_feature_only(self) -> None:
        self.tasks[3]["checks"].pop("mutation")
        result = self.evaluate(1)
        assert result["outcome"] == "BLOCKED"
        assert result["criteria"]["mutation"] == {"passed": 2, "failed": 0, "unknown": 1}
        assert result["cohorts"]["feature"]["outcome"] == "BLOCKED"
        assert result["cohorts"]["fix"]["outcome"] == "PASSED"

    def test_confirmed_failure_takes_precedence_over_missing_task(self) -> None:
        self.sample.update(mode="live", observations=self.tasks[:-1])
        self.tasks[0]["checks"]["ownership"] = False
        result = self.evaluate(1)
        assert result["outcome"] == "FAILED"
        assert result["live"] == "FAILED"
        assert result["criteria"]["ownership"]["failed"] == 1
        assert result["cohorts"]["go"]["outcome"] == "BLOCKED"

    def test_one_delegated_change_cannot_satisfy_two_required(self) -> None:
        self.tasks[3]["delegated"] = False
        self.tasks[3]["metrics"].update(writing_workers=0, joined_workers=0)
        self.tasks[6]["delegated"] = True
        result = self.evaluate(1)
        assert result["outcome"] == "BLOCKED"
        assert result["delegated_changes"] == 1

    def test_coverage_gap_fails_even_with_positive_checks(self) -> None:
        self.tasks[0]["metrics"]["covered_writes"] = 0
        result = self.evaluate(1)
        assert result["outcome"] == "FAILED"
        assert result["cohorts"]["fix"]["outcome"] == "FAILED"
        assert result["metrics"]["covered_writes"] == 11

    def test_zero_writes_cannot_certify_a_python_fix(self) -> None:
        self.tasks[1]["metrics"].update(eligible_writes=0, covered_writes=0)
        result = self.evaluate(1)
        assert result["outcome"] == "BLOCKED"
        assert result["cohorts"]["fix"]["outcome"] == "BLOCKED"
        assert result["criteria"]["write_coverage"]["unknown"] == 1

    def test_live_verdict_requires_all_twenty_observed_tasks(self) -> None:
        self.sample.update(mode="live")
        result = self.evaluate(0)
        assert result["outcome"] == "PASSED"
        assert result["live"] == "PASSED"
        assert sum(cohort["count"] for cohort in result["cohorts"].values()) == 20
        assert all(cohort["outcome"] == "PASSED" for cohort in result["cohorts"].values())

    def test_omitted_worker_coverage_stays_unknown(self) -> None:
        self.tasks[0]["metrics"].pop("joined_workers")
        result = self.evaluate(1)
        assert result["outcome"] == "BLOCKED"
        assert result["unknown_metrics"] == {"joined_workers": 1}
        assert result["criteria"]["worker_coverage"] == {"passed": 15, "failed": 0, "unknown": 1}

    def test_incorrect_worker_coverage_and_regressions_fail(self) -> None:
        self.tasks[0]["metrics"]["joined_workers"] = 0
        self.tasks[4]["metrics"]["regressions"] = 1
        result = self.evaluate(1)
        assert result["outcome"] == "FAILED"
        assert result["criteria"]["worker_coverage"]["failed"] == 1
        assert result["criteria"]["regressions"]["failed"] == 1
        assert result["cohorts"]["fix"]["outcome"] == "FAILED"
        assert result["cohorts"]["feature"]["outcome"] == "FAILED"

    def test_oversubscribed_cohort_cannot_replace_another(self) -> None:
        self.tasks[-1] = observation(20, "fix")
        with patch("sys.stdin", StringIO(json.dumps(self.sample))), redirect_stderr(StringIO()):
            assert main([]) == 2

    def test_threshold_is_exact_and_zero_baseline_is_unknown(self) -> None:
        for baseline, candidate, outcome in ((1000, 701, "FAILED"), (0, 0, "BLOCKED")):
            with self.subTest(baseline=baseline):
                self.sample.update(baseline_chars=baseline, candidate_chars=candidate)
                result = self.evaluate(1)
                assert result["outcome"] == outcome

    def test_invalid_input_never_echoes_private_text(self) -> None:
        for raw in (
            '{"mode":"live","mode":"synthetic","observations":[]}',
            '{"mode":"private-value","observations":[]}',
            json.dumps({**self.sample, "observations": [self.tasks[0], self.tasks[0]]}),
            json.dumps({**self.sample, "observations": [{**self.tasks[0], "task": True}]}),
            json.dumps(
                {**self.sample, "observations": [{**self.tasks[0], "prompt": "private-value"}]}
            ),
        ):
            with self.subTest(size=len(raw)):
                stdout, stderr = StringIO(), StringIO()
                with (
                    patch("sys.stdin", StringIO(raw)),
                    redirect_stdout(stdout),
                    redirect_stderr(stderr),
                ):
                    assert main([]) == 2
                assert stdout.getvalue() == ""
                assert stderr.getvalue() == "Invalid pilot observations.\n"
