from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import vault_check as checks


class VerificationTest(unittest.TestCase):
    node = "test_counter.py::test_value"
    pytest = (sys.executable, "-m", "pytest", "-q", node)

    @property
    def root(self) -> Path:
        return Path.cwd()

    @property
    def source(self) -> Path:
        return self.root / "counter.py"

    @property
    def test_file(self) -> Path:
        return self.root / "test_counter.py"

    def setUp(self) -> None:
        sandbox = self.enterContext(tempfile.TemporaryDirectory())
        root = Path(sandbox).resolve() / "repo"
        root.mkdir()
        self.enterContext(contextlib.chdir(root))
        self.enterContext(patch.dict(os.environ, {"CODEX_HOME": sandbox, "PYTHONPATH": ""}))
        self.git("init", "-q")
        self.source.write_text("value = 0\n")
        self.git("add", ".")
        self.git("commit", "-qm", "initial")

    def git(self, *args: str) -> None:
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Demo",
                "-c",
                "user.email=demo@example.invalid",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "core.hooksPath=/dev/null",
                *args,
            ],
            check=True,
        )

    def cli(self, *args: str) -> int:
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            try:
                return checks.main(list(args))
            except SystemExit as error:
                if isinstance(error.code, int):
                    return error.code
                raise

    @unittest.skipUnless(importlib.util.find_spec("pytest"), "requires pytest")
    def test_fix_uses_actual_test_and_keeps_red_across_production_changes(self) -> None:
        assert checks.pending(self.root) == ["begin"]
        assert checks.changed(self.root) == []
        assert self.cli("begin", "fix") == 0
        token = checks.token(self.root)
        self.test_file.write_text(
            "from counter import value\ndef test_value() -> None:\n    assert value == 15\n"
        )
        assert self.cli("run", "red", "--", *self.pytest) == 0
        assert "red" not in checks.pending(self.root)
        self.source.write_text("value = 15\n")
        assert sorted(checks.changed(self.root)) == sorted([self.source, self.test_file])
        assert self.cli("run", "test", "--", *self.pytest[:-1]) != 0
        assert self.cli("run", "test", "--", *self.pytest) == 0
        assert "test" not in checks.pending(self.root)
        self.git("add", ".")
        self.git("commit", "-qm", "fix")
        assert "test" not in checks.pending(self.root)
        Path("uv.lock").write_text("revision = 1\n")
        assert "test" in checks.pending(self.root)
        self.test_file.write_text(self.test_file.read_text() + "# Explain the boundary.\n")
        assert "red" not in checks.pending(self.root)
        assert "review changed RED test" in checks.pending(self.root)
        assert "test" in checks.pending(self.root)
        review = ("review", "red-test", "--reason")
        assert self.cli(*review, "   ") != 0
        assert "review changed RED test" in checks.pending(self.root)
        assert self.cli(*review, "Only added a comment. The failing assertion is unchanged.") == 0
        assert "review changed RED test" not in checks.pending(self.root)
        assert "test" in checks.pending(self.root)
        assert self.cli("run", "test", "--", *self.pytest) == 0
        assert "test" not in checks.pending(self.root)
        self.test_file.write_text(self.test_file.read_text().replace("== 15", ">= 0"))
        assert "review changed RED test" in checks.pending(self.root)
        assert "test" in checks.pending(self.root)
        assert self.cli("begin", "change") == 0
        assert token != checks.token(self.root)

    def test_unborn_checkout_and_malformed_record(self) -> None:
        child = self.root / "empty"
        child.mkdir()
        with contextlib.chdir(child):
            self.git("init", "-q")
            assert self.cli("begin", "change") == 0
            assert checks.base(child) == ""
            assert checks.token(child.parent) == ""
            assert "test" in checks.pending(child)
        assert self.cli("begin", "change") == 0
        assert re.search(r"^[a-f0-9]{40,64}$", checks.base(self.root))
        for receipt in (self.root.parent / "vault-checks").glob("*.json"):
            receipt.write_text("bad state")
        assert checks.base(self.root) == ""
        assert checks.pending(self.root) == ["verification unavailable"]

    @unittest.skipUnless(importlib.util.find_spec("pytest"), "requires pytest")
    def test_collection_error_and_production_delta_do_not_count(self) -> None:
        self.cli("begin", "fix")
        self.test_file.write_text("from nonexistent_for_vault_tests import widget\n")
        assert self.cli("run", "red", "--", *self.pytest) != 0
        self.test_file.write_text("def test_value() -> None:\n    assert False\n")
        self.source.write_text("value = 20\n")
        assert self.cli("run", "red", "--", *self.pytest) != 0
        assert "red" in checks.pending(self.root)

    def test_serial_writes_and_stale_results(self) -> None:
        assert self.cli("begin", "change") == 0

        def modify_tree(argv: list[str]) -> tuple[int, str]:
            assert argv == ["mypy", "."]
            assert self.cli("begin", "feature") != 0
            self.source.write_text("value=3\n")
            return (0, "Success")

        with patch.object(checks, "_run_tool", side_effect=modify_tree):
            assert self.cli("run", "mypy", "--", "mypy", ".") != 0
        assert "mypy" in checks.pending(self.root)
        assert checks.changed(self.root) == [self.source]
        assert "mutation" not in checks.pending(self.root)

    def test_rejects_unrelated_commands(self) -> None:
        self.cli("begin", "change")
        for gate, command in [
            ("test", "echo success"),
            ("mypy", "mypy --version"),
            ("lint", "ruff check --fix"),
            ("format", "ruff format"),
            ("test", "pytest --collect-only"),
            ("basedpyright", "basedpyright --help"),
        ]:
            with self.subTest(command=command):
                assert self.cli("run", gate, "--", *command.split()) != 0
                assert gate in checks.pending(self.root)

    def test_feature_requires_tests_before_mutation_and_separate_review(self) -> None:
        self.cli("begin", "feature")
        assert self.cli("run", "mutation", "--", "make", "mutation") != 0
        self.test_file.write_text(
            "import unittest\nclass Example(unittest.TestCase):\n   "
            " def test_x(self) -> None:\n        self.assertTrue(True)\n"
        )
        assert self.cli("run", "test", "--", sys.executable, "-m", "unittest", "discover") == 0
        assert "test" not in checks.pending(self.root)
        with patch.object(checks, "_run_tool", return_value=(0, "")):
            assert self.cli("run", "mutation", "--", "make", "mutation") == 0
            assert "review mutation results" in checks.pending(self.root)
            review = ("review", "mutation", "--reason")
            assert self.cli(*review, "   ") != 0
            assert "review mutation results" in checks.pending(self.root)
            reason = "Reviewed counter mutations. Both were killed by test_x."
            assert self.cli(*review, reason) == 0
            assert "review mutation results" not in checks.pending(self.root)
            assert "mutation" not in checks.pending(self.root)
            assert self.cli("run", "mutation", "--", "make", "mutation") == 0
            assert "review mutation results" in checks.pending(self.root)
            self.source.write_text("value = 12\n")
            assert self.cli(*review, reason) != 0
            assert "mutation" in checks.pending(self.root)

    def test_static_result_requires_unchanged_tree_and_successful_exit(self) -> None:
        self.cli("begin", "change")
        with patch.object(checks, "_run_tool", return_value=(0, "")):
            assert (
                self.cli("run", "format", "--", "uv", "run", "ruff", "format", "--check", ".") == 0
            )
        assert "format" not in checks.pending(self.root)
        with patch.object(checks, "_run_tool", return_value=(1, "")):
            assert self.cli("run", "format", "--", "ruff", "format", "--check", ".") != 0
        assert "format" in checks.pending(self.root)

    def assert_status(self, outcome: str, *details: str) -> None:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = checks.main(["status"])
        report = json.loads(output.getvalue())
        assert report.get("outcome") == outcome, report
        assert result == int(outcome != "PASSED")
        for detail in details:
            assert detail in output.getvalue(), report

    def pass_required_checks(self) -> None:
        for gate, command in (
            ("test", "pytest"),
            ("format", "ruff format --check ."),
            ("lint", "ruff check ."),
            ("mypy", "mypy ."),
            ("basedpyright", "basedpyright"),
        ):
            with patch.object(checks, "_run_tool", return_value=(0, "2 passed")):
                assert self.cli("run", gate, "--", *command.split()) == 0

    def test_acceptance_requires_review_and_all_checks_after_failure(self) -> None:
        review = ("review", "requirements", "--reason", "Inspected coverage and scope.")
        assert self.cli("begin", "change") == 0
        self.assert_status("BLOCKED", "test")
        assert self.cli(*review) != 0
        self.pass_required_checks()
        self.assert_status("BLOCKED", "review requirements")
        assert self.cli(*review) == 0
        self.assert_status("PASSED")
        with patch.object(checks, "_run_tool", return_value=(1, "error")):
            assert self.cli("run", "lint", "--", "ruff", "check", ".") != 0
        self.assert_status("FAILED", "lint")
        assert set(checks.REQUIRED) <= set(checks.pending(self.root))
        with patch.object(checks, "_run_tool", return_value=(0, "")):
            assert self.cli("run", "lint", "--", "ruff", "check", ".") == 0
        self.assert_status("BLOCKED", "test")
        self.pass_required_checks()
        assert self.cli(*review) == 0
        self.assert_status("PASSED")
        Path("pyproject.toml").write_text("[tool.mypy]\nstrict = true\n")
        self.assert_status("BLOCKED", "test", "basedpyright")
        assert self.cli(*review) != 0

    def test_missing_tool_and_skipped_execution_cannot_preserve_success(self) -> None:
        self.cli("begin", "change")
        self.pass_required_checks()
        with patch.object(checks, "_run_tool", side_effect=FileNotFoundError("missing")):
            assert self.cli("run", "mypy", "--", "mypy", ".") != 0
        self.assert_status("BLOCKED", "mypy", "FileNotFoundError")
        assert set(checks.REQUIRED) <= set(checks.pending(self.root))
        for summary in ("2 passed, 1 skipped", "1 passed, 3 xfailed", "1 passed, 2 deselected"):
            with patch.object(checks, "_run_tool", return_value=(0, summary)):
                assert self.cli("run", "test", "--", "pytest") != 0
            self.assert_status("BLOCKED", "test")

    def test_rule_violation_and_manual_failure_prevent_acceptance(self) -> None:
        self.cli("begin", "change")
        self.source.write_text("def compute(x): return x\n")
        self.pass_required_checks()
        self.assert_status("FAILED", "PY-TYPES-001")
        assert self.cli("review", "requirements", "--reason", "Reviewed") != 0
        self.source.write_text("value = 1\n")
        self.pass_required_checks()
        assert self.cli("report", "failed", "--reason", "Coverage was reduced") == 0
        self.assert_status("FAILED", "Coverage was reduced")
        assert self.cli("report", "blocked", "--reason", "Runner unavailable") == 0
        self.assert_status("FAILED", "Coverage was reduced", "Runner unavailable")
        assert self.cli("review", "requirements", "--reason", "Reviewed") != 0
        self.pass_required_checks()
        assert self.cli("review", "requirements", "--reason", "Verified original coverage") == 0
        self.assert_status("PASSED")

    def test_reject_weakened_verification_commands_before_execution(self) -> None:
        self.cli("begin", "change")
        for gate, cmd in [
            ("lint", "ruff check --ignore F401"),
            ("lint", "ruff check --extend-ignore=F401"),
            ("lint", "ruff check --config=lint.ignore=['F401']"),
            ("mypy", "mypy --disable-error-code=assignment ."),
            ("test", "pytest --cov-fail-under=0"),
            ("test", "pytest --deselect=tests/test_x.py"),
        ]:
            with (
                self.subTest(cmd=cmd),
                patch.object(checks, "_run_tool", return_value=(0, "1 passed")) as run,
            ):
                assert self.cli("run", gate, "--", *cmd.split()) != 0
                run.assert_not_called()
                self.assert_status("BLOCKED", gate)

    def test_a_subset_cannot_clear_a_failed_suite(self) -> None:
        self.cli("begin", "change")
        with patch.object(checks, "_run_tool", return_value=(1, "1 failed")):
            assert self.cli("run", "test", "--", "pytest", "tests") != 0
        self.pass_required_checks()
        self.assert_status("FAILED", "test failed")
        assert self.cli("review", "requirements", "--reason", "Other checks passed") != 0
        with patch.object(checks, "_run_tool", return_value=(0, "3 passed")):
            assert self.cli("run", "test", "--", "pytest", "tests") == 0
        self.assert_status("BLOCKED", "review requirements")

    def test_manual_blocker_invalidates_results_until_explicit_review(self) -> None:
        self.cli("begin", "change")
        self.pass_required_checks()
        assert self.cli("report", "blocked", "--reason", "Unavailable integration runner") == 0
        self.assert_status("BLOCKED", "Unavailable integration runner", "lint")
        self.pass_required_checks()
        assert self.cli("review", "requirements", "--reason", "  ") != 0
        self.assert_status("BLOCKED", "Unavailable integration runner")
        assert self.cli("review", "requirements", "--reason", "Integration suite passed") == 0
        self.assert_status("PASSED")

    def assert_rejected(self, reason: str, *args: str) -> None:
        error = io.StringIO()
        with contextlib.redirect_stderr(error):
            assert checks.main(list(args)) == 1
        assert error.getvalue() == f"Verification unavailable: {reason}\n"

    def test_report_keeps_all_reasons_and_rejects_empty_explanations(self) -> None:
        assert self.cli("begin", "change") == 0
        report = ("report", "failed", "--reason")
        self.assert_rejected("Describe the violation or unavailable check", *report, "  ")
        assert self.cli(*report, "Unapproved exclusion") == 0
        assert self.cli(*report, "Disabled assertion") == 0
        result = checks.status(self.root)
        assert result.failed == ["Unapproved exclusion\nDisabled assertion"]
        self.assert_rejected(
            "Resolve violations and rerun all mandatory checks before review",
            "review",
            "requirements",
            "--reason",
            "Inspected the changes",
        )
        assert checks.status(self.root) == result

    def test_failed_check_diagnostic_survives_a_clean_subset(self) -> None:
        assert self.cli("begin", "change") == 0
        error = io.StringIO()
        with (
            contextlib.redirect_stderr(error),
            patch.object(checks, "_run_tool", return_value=(1, "")),
        ):
            assert checks.main(["run", "lint", "--", "ruff", "check", "app"]) == 1
        assert error.getvalue() == "lint failed (exit 1)\n"
        self.pass_required_checks()
        self.assert_rejected(
            "Verification remains incomplete",
            "review",
            "requirements",
            "--reason",
            "Only ran another target",
        )

    def test_inspection_gaps_do_not_become_success_or_false_violations(self) -> None:
        self.assert_status("BLOCKED", "begin")
        assert self.cli("begin", "change") == 0
        self.source.write_text("#" * (2**21 + 1))
        self.pass_required_checks()
        self.assert_status("BLOCKED", "counter.py: check unavailable")
        assert self.cli("review", "requirements", "--reason", "Inspection missing") != 0
        for record in (self.root.parent / "vault-checks").glob("*.json"):
            record.write_text("corrupt")
        self.assert_status("BLOCKED", "verification unavailable", "JSONDecodeError")

    def test_mutation_success_requires_separate_review(self) -> None:
        self.cli("begin", "feature")
        self.pass_required_checks()
        output = io.StringIO()
        with (
            contextlib.redirect_stdout(output),
            patch.object(checks, "_run_tool", return_value=(0, "")),
        ):
            assert checks.main(["run", "mutation", "--", "make", "mutation"]) == 0
        assert (
            output.getvalue() == "Review mutation results and survivor dispositions separately.\n"
        )
        self.assert_status("BLOCKED", "review mutation results")

    def test_status_keeps_existing_findings_separate_from_new_violations(self) -> None:
        self.source.write_text("def old(x): pass\n")
        self.git("add", "counter.py")
        self.git("commit", "-qm", "Existing code")
        self.test_file.write_text("def existing_test(value): pass\n")
        assert self.cli("begin", "change") == 0
        for path in (self.source, self.test_file):
            path.write_text(path.read_text() + "value = 1\n")
        result = checks.status(self.root)
        assert result.issues == []
        assert result.outcome == "BLOCKED"
        self.source.write_text(self.source.read_text() + "def new(y): pass\n")
        violations = checks.status(self.root)
        assert violations.outcome == "FAILED"
        assert len(violations.issues) == 2
        assert all("new" in issue for issue in violations.issues)
