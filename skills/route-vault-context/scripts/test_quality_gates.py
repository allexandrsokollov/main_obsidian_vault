"""Exercise the acceptance boundary with actual check summaries."""

from __future__ import annotations

import unittest

import pytest
from quality_gates import Verification, complete_test_run, require_project_policy


class AcceptanceTest(unittest.TestCase):
    def test_lint_verification_requires_explicitly_non_mutating_ruff(self) -> None:
        for args in (["."], ["--", "--no-fix"]):
            with self.subTest(args=args), pytest.raises(ValueError, match="--no-fix"):
                require_project_policy(["ruff", "check", *args])
        require_project_policy(["ruff", "check", "--no-fix", "."])

    def test_recorded_tests_reject_selection_filters(self) -> None:
        for option in (
            "-k",
            "-m",
            "-kfast",
            "-msmoke",
            "-qkfast",
            "--lf",
            "--last-failed",
            "--sw",
            "--stepwise",
            "--sw-skip",
            "--stepwise-skip",
            "--sw-reset",
            "--stepwise-reset",
            "--deselect=tests/test_slow.py",
        ):
            with self.subTest(option=option), pytest.raises(ValueError, match="canonical command"):
                require_project_policy(["pytest", option, "tests"])
        require_project_policy(["pytest", "-q", "tests/test_api.py::test_visible"])
        require_project_policy(["mypy", "-m", "app"])

    def test_unittest_discovery_must_not_filter_cases(self) -> None:
        with pytest.raises(ValueError, match="canonical command"):
            require_project_policy(["unittest", "discover", "-k", "visible"])

    def test_outcome_precedence(self) -> None:
        assert Verification([]).outcome == "PASSED"
        assert Verification(["test"]).outcome == "BLOCKED"
        assert Verification([], blocked=["runner"]).outcome == "BLOCKED"
        assert Verification([], failed=["lint"]).outcome == "FAILED"
        assert Verification(["test"], issues=["rule"]).outcome == "FAILED"
        assert Verification(["test"], failed=["lint"], blocked=["runner"]).outcome == "FAILED"

    def test_command_overrides_are_not_canonical(self) -> None:
        for option in ("--no-cov", "--ignore=E401", "--disable-error-code", "--deselect"):
            with pytest.raises(
                ValueError, match=r"^Use the canonical command without verification overrides$"
            ):
                require_project_policy(["pytest", option])
        require_project_policy(["pytest", "-q", "tests"])
        require_project_policy(["ruff", "check", "--no-fix", "."])

    def test_only_complete_nonempty_summaries_qualify(self) -> None:
        assert complete_test_run("unittest", "Ran 1 test in 0.1s\n\nOK\n")
        assert complete_test_run("unittest", "Ran 30 tests in 1s\n\nOK")
        assert complete_test_run("pytest", "======= 20 passed in 0.08s =======")
        for output in ("Ran 0 tests\nOK", "Ran 3 tests\nOK (skipped=1)", "OK", "1 passed"):
            assert not complete_test_run("unittest", output)
        for result in ("skipped", "xfailed", "xpassed", "deselected", "failed", "error", "errors"):
            assert not complete_test_run("pytest", f"1 passed, 1 {result} in 0.5s")
        for output in ("0 passed", "no tests ran", "Ran 1 test\nOK"):
            assert not complete_test_run("pytest", output)
