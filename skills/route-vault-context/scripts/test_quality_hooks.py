"""Exercise the check masking and stop report controls in-process."""

from __future__ import annotations

import unittest

import check_commands as checks


class CheckMaskingTests(unittest.TestCase):
    def test_preserves_quoted_arguments_and_command_boundaries(self) -> None:
        assert checks.shell_segments('pytest tests/X.py::test_1[param] "x + y" X || true') == [
            (["pytest", "tests/X.py::test_1[param]", "x + y", "X"], "||"),
            (["true"], ""),
        ]

    def test_recognizes_direct_and_wrapped_checks_that_mask_failure(self) -> None:
        for command in (
            "pytest -q || true",
            "uv run pytest || true",
            "python -m unittest discover || true",
            "python vault_check.py run test -- pytest || true",
            "'pytest' || true",
            "ruff check . || :",
            "mypy src || exit 0",
            "cd work && python3.13 -I -B -m pytest -q ||\ntrue",
            "uv run --frozen --locked basedpyright || true",
            "ruff check --exit-zero .",
            "uv run --locked ruff check --exit-zero .",
            "/tools/python3 -B /tools/vault_check.py status || true",
            "make mutation || true",
            "mutmut run || true",
            "bash -n script.sh || true",
            "shellcheck script.sh || true",
            "shfmt -d script.sh || true",
            "git diff --check || true",
        ):
            with self.subTest(command=command):
                assert checks.masks_check_failure(checks.shell_segments(command))

    def test_preserves_commands_that_do_not_mask_check_failure(self) -> None:
        for command in (
            "pytest -q",
            "ruff check .",
            "python unrelated.py run || true",
            "python || true",
            "pytest && true",
            "pytest || exit $?",
            "pytest -q || exit 1",
            "ruff format --check src",
            "git diff --quiet || true",
            "echo 'pytest || true'",
            "command -v pytest || true",
            "python3 -c 'print(42)' || true",
            "python3 -B vault_check.py begin feature || true",
            "uv run --locked || true",
            "",
            "echo 'unterminated",
        ):
            with self.subTest(command=command):
                assert not checks.masks_check_failure(checks.shell_segments(command))


class StopReportTests(unittest.TestCase):
    def test_explicit_unsuccessful_outcome_starts_the_report(self) -> None:
        for message in (
            "FAILED: Ruff found an invalid import.",
            "FAILED Ruff found an invalid import.",
            "BLOCKED - The test dependencies are unavailable.",
            "BLOCKED — The test dependencies are unavailable.",
            "  \nBlocked: The test dependencies are unavailable.",
            "**FAILED**: Lint failed.",
            "**BLOCKED:** The test runner did not start.",
        ):
            with self.subTest(message=message):
                assert checks.reports_unsuccessful_end(message)

    def test_no_success_report_or_missing_reason_is_accepted(self) -> None:
        for message in (
            "",
            "PASSED: All checks passed.\nBLOCKED: Some tests were skipped.",
            "Incomplete explanation. PASSED.",
            "A failed test was observed.",
            "FAILEDLY reporting a check.",
            "BLOCKED -",
            "FAILED:",
            "**BLOCKED:**",
            "**FAILED**:",
        ):
            with self.subTest(message=message):
                assert not checks.reports_unsuccessful_end(message)
