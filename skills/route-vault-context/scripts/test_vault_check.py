from __future__ import annotations

import contextlib
from dataclasses import dataclass
import hashlib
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

from hook_observation import Call, locked, start
import vault_check as checks
import vault_hooks

PENDING = ("test", "format", "lint", "mypy", "basedpyright", "review requirements")
MISSING_BASELINE = "Missing pre-edit baseline. Inspect the actual diff with policy_diff.py."


@dataclass(slots=True)
class ExpectedAudit:
    checkout: Path
    task: str
    state: str
    outcome: str
    selected: bool = False
    pending: tuple[str, ...] = ()
    failed: tuple[str, ...] = ()
    blocked: tuple[str, ...] = ()
    historical: dict[str, object] | None = None

    def response(self) -> dict[str, object]:
        key = hashlib.sha256(os.fsencode(self.checkout)).hexdigest()
        return {
            "marker": f"{key}-{self.task}" if self.task else key,
            "checkout": str(self.checkout),
            "task": self.task,
            "state": self.state,
            "outcome": self.outcome,
            "selected": self.selected,
            "historical": self.historical,
            "result": {
                "issues": [],
                "pending": list(self.pending),
                "failed": list(self.failed),
                "blocked": list(self.blocked),
            },
        }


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
        env = {"CODEX_HOME": sandbox, "PYTHONPATH": "", "CODEX_THREAD_ID": "owner"}
        self.enterContext(patch.dict(os.environ, env))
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
        self.confirm_red()
        self.source.write_text("value = 15\n")
        assert sorted(checks.changed(self.root)) == sorted([self.source, self.test_file])
        assert self.cli("run", "test", "--", *self.pytest[:-1]) != 0
        assert self.cli("run", "test", "--", *self.pytest) == 0
        assert "test" not in checks.pending(self.root)
        self.git("add", ".")
        self.git("commit", "-qm", "fix")
        assert "test" in checks.pending(self.root)
        assert self.cli("run", "test", "--", *self.pytest) == 0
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
        assert self.cli("begin", "change") != 0
        assert self.cli("begin", "change", "--replace", token) != 0
        assert token == checks.token(self.root)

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

    def test_tracked_fixture_change_invalidates_all_final_checks(self) -> None:
        fixture = self.root / "inputs.json"
        fixture.write_text("15")
        self.git("add", fixture.name)
        self.git("commit", "-qm", "Test input")
        assert self.cli("begin", "change") == 0
        self.pass_required_checks()
        assert "test" not in checks.pending(self.root)
        fixture.write_text("8")
        assert "test" in checks.pending(self.root)
        assert "mypy" in checks.pending(self.root)

    def test_new_begin_cannot_discard_an_active_failure(self) -> None:
        assert self.cli("begin", "fix") == 0
        task = checks.token(self.root)
        assert self.cli("report", "failed", "--reason", "API mismatch") == 0
        assert self.cli("begin", "fix") == 0
        self.assert_status("FAILED", "API mismatch")
        assert checks.token(self.root) == task
        assert self.cli("begin", "change") != 0
        with patch.dict(os.environ, CODEX_THREAD_ID="other"):
            assert self.cli("begin", "fix") != 0
            assert self.cli("report", "failed", "--reason", "stale writer") != 0
        assert checks.token(self.root) == task

    def test_feature_needs_observed_red_review_and_related_suite(self) -> None:
        assert self.cli("begin", "feature") == 0
        assert "red" in checks.pending(self.root)
        self.record_red()
        assert "review red" in checks.pending(self.root)
        assert self.cli("review", "red", "--reason", "Failed as expected") != 0
        self.confirm_red()
        self.source.write_text("value = 15\n")
        assert self.cli("run", "test", "--", *self.pytest) == 0
        assert "related" in checks.pending(self.root)
        assert self.cli("run", "mutation", "--", "make", "mutation") != 0
        assert self.cli("run", "related", "--", *self.pytest) != 0
        assert self.cli("run", "test", "--", *self.pytest) == 0
        assert self.cli("run", "related", "--", *self.pytest[:-1], "test_counter.py") == 0
        assert "related" not in checks.pending(self.root)

    def record_red(self) -> None:
        self.test_file.write_text(
            "from counter import value\ndef test_value() -> None:\n    assert value == 15\n"
        )
        assert self.cli("run", "red", "--", *self.pytest) == 0

    def confirm_red(self) -> None:
        assert (
            self.cli("review", "red", "--reason", "Expected 15, got 0", "--report", "turn-1") == 0
        )

    def test_required_suite_rejects_a_partial_selection(self) -> None:
        assert self.cli("begin", "change", "--suite", "tests") == 0
        with patch.object(checks, "_run_tool", return_value=(0, "3 passed")):
            assert self.cli("run", "suite", "--", "pytest", "tests/test_small.py") != 0
            assert "suite" in checks.pending(self.root)
            assert self.cli("run", "suite", "--", "pytest", "tests") == 0
        assert "suite" not in checks.pending(self.root)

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
        self.record_red()
        self.confirm_red()
        self.source.write_text("value = 15\n")
        assert self.cli("run", "test", "--", *self.pytest) == 0
        assert self.cli("run", "related", "--", *self.pytest[:-1], "test_counter.py") == 0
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

    def test_changed_source_cannot_be_certified_by_test_only_static_checks(self) -> None:
        assert self.cli("begin", "change") == 0
        self.source.write_text("value = 11\n")
        for gate, command in (
            ("format", "ruff format --check"),
            ("lint", "ruff check --no-fix"),
            ("mypy", "mypy"),
            ("basedpyright", "basedpyright"),
        ):
            with (
                self.subTest(gate=gate),
                patch.object(checks, "_run_tool", return_value=(0, "Success")) as run,
            ):
                assert self.cli("run", gate, "--", *command.split(), "tests") != 0
                run.assert_not_called()
                assert self.cli("run", gate, "--", *command.split(), "tests", "counter.py") == 0
                assert gate not in checks.pending(self.root)

    def test_static_result_requires_unchanged_tree_and_successful_exit(self) -> None:
        self.cli("begin", "change")
        with patch.object(checks, "_run_tool", return_value=(0, "")):
            assert (
                self.cli(
                    "run", "format", "--", "uv", "run", "--locked", "ruff", "format", "--check", "."
                )
                == 0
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
            ("lint", "ruff check --no-fix ."),
            ("mypy", "mypy ."),
            ("basedpyright", "basedpyright"),
        ):
            with patch.object(checks, "_run_tool", return_value=(0, "2 passed")):
                assert self.cli("run", gate, "--", *command.split()) == 0

    def requirements(self, reason: str) -> int:
        return self.cli(
            "review",
            "requirements",
            "--reason",
            reason,
            "--requirement",
            "counter=tests/test_value",
            "--scope",
            "Reviewed changed files for counter behavior",
        )

    def resolve_findings(self) -> None:
        result = checks.status(self.root)
        for finding in result.failed + result.blocked:
            item = finding.split()[0]
            assert item.startswith("manual-")
            assert self.cli("resolve", item, "--reason", "Restored coverage and reran checks") == 0

    def test_change_of_task_preserves_prior_record(self) -> None:
        assert self.cli("begin", "change") == 0
        task = checks.token(self.root)
        assert self.cli("begin", "fix", "--replace", "wrong") != 0
        assert self.cli("begin", "fix", "--replace", task, "--suite", "../outside") != 0
        assert self.cli("begin", "fix", "--replace", task) == 0
        assert task != checks.token(self.root)
        history = self.root.parent / "vault-checks" / "history"
        assert json.loads((history / f"{task}.json").read_text())["nonce"] == task

    def test_close_preserves_passed_evidence_across_independent_tasks(self) -> None:
        assert self.cli("begin", "change") == 0
        first = checks.token(self.root)
        self.pass_required_checks()
        assert self.requirements("Reviewed original counter") == 0
        self.assert_status("PASSED")
        assert self.cli("close", "--task", first) == 0
        archive = self.root.parent / "vault-checks" / "history" / f"{first}.json"
        evidence = archive.read_bytes()
        assert json.loads(evidence)["nonce"] == first
        assert self.cli("close", "--task", first) == 0
        with patch.dict(os.environ, CODEX_THREAD_ID="another-owner"):
            assert self.cli("begin", "fix") == 0
            assert checks.token(self.root) != first
            self.source.write_text("value = 3\n")
            self.assert_status("BLOCKED", "red", "test")
        assert archive.read_bytes() == evidence

    def manual_finding(self, outcome: str, reason: str) -> str:
        result = subprocess.run(
            [sys.executable, "-B", checks.__file__, "report", outcome, "--reason", reason],
            capture_output=True,
            text=True,
            check=True,
        )
        assert result.stderr == ""
        assert re.fullmatch(r"manual-[0-9a-f]{10}\n", result.stdout)
        return f"{result.stdout.strip()} {reason}"

    def test_deleted_checkout_keeps_owned_findings_visible_only_to_audit(self) -> None:
        workspace = self.root.parent
        old = workspace / "old"
        self.git("clone", "-q", str(self.root), str(old))
        with contextlib.chdir(old):
            assert self.cli("begin", "change") == 0
            task = checks.token(old)
            failure = self.manual_finding("failed", "Mypy failed")
            blocker = self.manual_finding("blocked", "No integration environment")
        old.rename(workspace / "removed")
        assert self.cli("begin", "change", "--new-scope") == 0
        self.assert_audit(
            ExpectedAudit(
                old,
                task,
                "unavailable",
                "BLOCKED",
                blocked=("Checkout unavailable",),
                historical={"task": task, "failed": [failure], "blocked": [blocker]},
            ),
            ExpectedAudit(
                self.root,
                checks.token(self.root),
                "active",
                "BLOCKED",
                selected=True,
                pending=PENDING,
            ),
        )
        stop = vault_hooks.dispatch(
            {
                "hook_event_name": "Stop",
                "session_id": "owner",
                "cwd": str(workspace),
                "last_assistant_message": "PASSED",
            },
            workspace,
            (workspace,),
        )
        assert stop == {
            "decision": "block",
            "reason": (
                "QUALITY-001: BLOCKED. repo: BLOCKED. "
                "Pending (6): test, format, lint, mypy, basedpyright, review requirements\n"
                "Run vault_check.py status in each available checkout. Reconcile findings and "
                "rerun required checks. If stopping, report BLOCKED with causes and gaps."
            ),
        }

    def test_unavailable_legacy_record_requires_unique_owner_and_marker(self) -> None:
        self.seed_legacy_failure()
        workspace = self.root.parent
        record = next((workspace / "vault-checks").glob("*.json"))
        original = json.loads(record.read_bytes())
        old = workspace / "old"
        self.assert_audit(
            ExpectedAudit(
                old,
                "",
                "unavailable",
                "BLOCKED",
                blocked=("Checkout unavailable",),
                historical={
                    "task": original["nonce"],
                    "failed": list(original["failed"].values()),
                    "blocked": [],
                },
            )
        )
        record.write_text(json.dumps({**original, "owner": "another-owner"}))
        self.assert_audit(
            ExpectedAudit(old, "", "unavailable", "BLOCKED", blocked=("Checkout unavailable",))
        )
        record.write_text(json.dumps({**original, "nonce": "1" * 32}))
        marker = next((workspace / "vault-hook-state").glob("checks-*/*"))
        marker.with_name(f"{marker.name}-{'2' * 32}").write_bytes(marker.read_bytes())
        self.assert_audit(
            ExpectedAudit(old, "", "unavailable", "BLOCKED", blocked=("Checkout unavailable",)),
            ExpectedAudit(
                old, "2" * 32, "unavailable", "BLOCKED", blocked=("Checkout unavailable",)
            ),
        )

    def seed_legacy_failure(self) -> None:
        workspace = self.root.parent
        old = workspace / "old"
        self.git("clone", "-q", str(self.root), str(old))
        with contextlib.chdir(old):
            assert self.cli("begin", "change") == 0
            self.manual_finding("failed", "Legacy failure")
        old.rename(workspace / "removed")
        state = workspace / "vault-hook-state"
        next(state.glob("active-*.json")).unlink()
        marker = next(state.glob("checks-*/*"))
        marker.rename(marker.with_name(marker.name.partition("-")[0]))
        record = next((workspace / "vault-checks").glob("*.json"))
        legacy = json.loads(record.read_bytes())
        legacy.pop("checkout")
        record.write_text(json.dumps(legacy))

    def test_pre_upgrade_delivery_ignores_history_but_audit_reports_it(self) -> None:
        workspace = self.root.parent
        old_task = self.seed_historical_markers(workspace)
        assert self.cli("begin", "change") == 0
        task = checks.token(self.root)
        self.pass_required_checks()
        assert self.requirements("Reviewed current work") == 0
        assert self.cli("close", "--task", task) == 0
        next((workspace / "vault-hook-state").glob("active-*.json")).unlink()

        event = {"session_id": "owner", "cwd": str(workspace), "turn_id": "delivery"}
        vault_hooks.dispatch(
            {**event, "hook_event_name": "UserPromptSubmit", "prompt": "Push the branch"},
            workspace,
            (workspace,),
        )
        stop = vault_hooks.dispatch(
            {**event, "hook_event_name": "Stop", "last_assistant_message": "Here is the update."},
            workspace,
            (workspace,),
        )
        assert stop == {}
        missing = [
            ExpectedAudit(
                workspace / f"missing-{index}",
                "",
                "unavailable",
                "BLOCKED",
                blocked=("Checkout unavailable",),
            )
            for index in range(7)
        ]
        self.assert_audit(
            *missing,
            ExpectedAudit(
                workspace / "previous",
                old_task,
                "identity-changed",
                "BLOCKED",
                blocked=("Checkout identity changed",),
                historical={"task": old_task, "failed": [], "blocked": []},
            ),
            ExpectedAudit(self.root, task, "closed", "PASSED"),
        )

    def seed_historical_markers(self, workspace: Path) -> str:
        old = workspace / "previous"
        self.git("clone", "-q", str(self.root), str(old))
        with contextlib.chdir(old):
            assert self.cli("begin", "change") == 0
            task = checks.token(old)
        old.rename(workspace / "original")
        self.git("clone", "-q", str(self.root), str(old))
        directory = next((workspace / "vault-hook-state").glob("checks-*"))
        self.seed_unavailable_markers(workspace, directory)
        return task

    def seed_unavailable_markers(self, workspace: Path, directory: Path) -> None:
        for index in range(7):
            path = os.fsencode(workspace / f"missing-{index}")
            (directory / hashlib.sha256(path).hexdigest()).write_bytes(path)

    def verification_files(self, workspace: Path) -> dict[Path, bytes]:
        return {
            path: path.read_bytes()
            for folder in ("vault-checks", "vault-hook-state")
            for path in (workspace / folder).rglob("*")
            if path.is_file()
        }

    def assert_audit(self, *entries: ExpectedAudit, expected_exit: int = 1) -> None:
        workspace = self.root.parent
        before = self.verification_files(workspace)
        result = subprocess.run(
            [sys.executable, "-B", checks.__file__, "audit"],
            capture_output=True,
            text=True,
            cwd=workspace,
        )
        assert result.returncode == expected_exit, result.stderr
        assert result.stderr == ""
        expected = sorted(
            (entry.response() for entry in entries), key=lambda row: str(row["marker"])
        )
        assert json.loads(result.stdout) == {"entries": expected}
        assert self.verification_files(workspace) == before

    def test_audit_keeps_deselected_failure_visible_without_enrolling_it(self) -> None:
        workspace = self.root.parent
        assert self.cli("begin", "change") == 0
        failure = self.manual_finding("failed", "Mypy failed")
        second = workspace / "current"
        self.git("clone", "-q", str(self.root), str(second))
        with contextlib.chdir(second):
            assert self.cli("begin", "change", "--new-scope") == 0
        self.assert_audit(
            ExpectedAudit(
                self.root,
                checks.token(self.root),
                "active",
                "FAILED",
                pending=PENDING,
                failed=(failure,),
            ),
            ExpectedAudit(
                second, checks.token(second), "active", "BLOCKED", selected=True, pending=PENDING
            ),
        )

    def test_audit_distinguishes_replacement_from_verified_closure(self) -> None:
        assert self.cli("begin", "change") == 0
        task = checks.token(self.root)
        assert self.cli("begin", "change", "--replace", task) == 0
        self.pass_required_checks()
        assert self.requirements("Reviewed successor") == 0
        second = checks.token(self.root)
        assert self.cli("close", "--task", second) == 0

        self.assert_audit(
            ExpectedAudit(
                self.root,
                task,
                "archived",
                "BLOCKED",
                blocked=("Replaced without verified closure",),
            ),
            ExpectedAudit(self.root, second, "closed", "PASSED"),
        )

    def test_new_unbaselined_write_after_closure_still_requires_begin(self) -> None:
        assert self.cli("begin", "change") == 0
        self.pass_required_checks()
        assert self.requirements("Reviewed original task") == 0
        task = checks.token(self.root)
        assert self.cli("close", "--task", task) == 0
        self.assert_audit(ExpectedAudit(self.root, task, "closed", "PASSED"), expected_exit=0)
        self.source.write_text("value = 1\n")
        event: dict[str, object] = {
            "session_id": "owner",
            "cwd": str(self.root),
            "hook_event_name": "PostToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "printf value > counter.py"},
        }
        observed = vault_hooks.dispatch(event, self.root, (self.root,))
        assert observed == {
            "hookSpecificOutput": {
                "hookEventName": "PostToolUse",
                "additionalContext": MISSING_BASELINE,
            }
        }

        stop = vault_hooks.dispatch(
            {**event, "hook_event_name": "Stop", "last_assistant_message": "PASSED"},
            self.root,
            (self.root,),
        )

        assert stop == {
            "decision": "block",
            "reason": (
                "QUALITY-001: BLOCKED. repo: BLOCKED. Pending (1): begin\n"
                "Run vault_check.py status in each available checkout. Reconcile findings and "
                "rerun required checks. If stopping, report BLOCKED with causes and gaps."
            ),
        }
        assert checks.token(self.root) == ""

    def test_change_rejects_inapplicable_related_without_invalidating_receipts(self) -> None:
        assert self.cli("begin", "change") == 0
        self.pass_required_checks()
        before = checks.status(self.root)
        assert before.pending == ["review requirements"]
        with patch.object(checks, "_run_tool") as runner:
            assert self.cli("run", "related", "--", "pytest", "test_counter.py") != 0
            runner.assert_not_called()
        assert checks.status(self.root) == before
        assert self.requirements("Reviewed changed scope") == 0
        self.assert_status("PASSED")

    def test_legacy_related_blocker_needs_evidence_and_explicit_resolution(self) -> None:
        assert self.cli("begin", "change") == 0
        path = next((self.root.parent / "vault-checks").glob("*.json"))
        record = json.loads(path.read_bytes())
        record["blocked"]["related"] = "related: Run the related test file or its directory"
        path.write_text(json.dumps(record))
        resolve = ("resolve", "related", "--reason", "No behavior change. Reviewed full scope.")
        assert self.cli(*resolve) != 0
        self.pass_required_checks()
        self.assert_status("BLOCKED", "related")
        assert self.cli(*resolve) == 0
        self.assert_status("BLOCKED", "review requirements")
        assert "related" in json.loads(path.read_bytes())["resolved"]
        assert self.requirements("Reviewed changed scope") == 0
        self.assert_status("PASSED")

    def test_actual_related_failure_still_invalidates_confirmed_results(self) -> None:
        assert self.cli("begin", "fix") == 0
        self.test_file.write_text(
            "from counter import value\n"
            "def test_value() -> None:\n    assert value == 15\n"
            "def test_limit() -> None:\n    assert value <= 10\n"
        )
        assert self.cli("run", "red", "--", *self.pytest) == 0
        self.confirm_red()
        self.source.write_text("value = 15\n")
        assert self.cli("run", "test", "--", *self.pytest) == 0
        assert "test" not in checks.pending(self.root)
        assert self.cli("run", "related", "--", *self.pytest[:-1], self.test_file.name) != 0
        self.assert_status("FAILED", "related failed")
        assert "test" in checks.pending(self.root)
        assert "red" not in checks.pending(self.root)

    def test_close_requires_current_evidence_and_exact_owner(self) -> None:
        assert self.cli("begin", "change") == 0
        task = checks.token(self.root)
        close = ("close", "--task", task)
        assert self.cli(*close) != 0
        self.pass_required_checks()
        assert self.requirements("Reviewed original counter") == 0
        with patch.dict(os.environ, CODEX_THREAD_ID="another-owner"):
            assert self.cli(*close) != 0
        assert self.cli("close", "--task", "0" * 32) != 0
        self.source.write_text("value = 3\n")
        assert self.cli(*close) != 0
        self.assert_status("BLOCKED", "test")
        assert checks.token(self.root) == task
        assert not (self.root.parent / "vault-checks" / "history" / f"{task}.json").exists()

    def test_recreated_checkout_cannot_reuse_previous_evidence(self) -> None:
        checkout = self.root.parent / "worktree"
        self.git("worktree", "add", "--detach", str(checkout))
        with contextlib.chdir(checkout):
            assert self.cli("begin", "change") == 0
            self.pass_required_checks()
            assert self.requirements("Reviewed original counter") == 0
            self.assert_status("PASSED")
        self.git("worktree", "remove", str(checkout))
        self.git("worktree", "add", "--detach", str(checkout))
        with contextlib.chdir(checkout):
            self.assert_status("BLOCKED", "verification unavailable")

    def test_close_waits_for_observations_and_recovers_interrupted_publication(self) -> None:
        assert self.cli("begin", "change") == 0
        self.pass_required_checks()
        assert self.requirements("Reviewed original counter") == 0
        task = checks.token(self.root)
        call = Call(self.root, task, "reader", "review")
        with locked(self.root):
            start(call, {}, [], True)
        self.assert_status("BLOCKED", "Outstanding tool calls")
        assert self.cli("close", "--task", task) != 0
        assert self.cli("begin", "fix", "--replace", task) != 0
        call.path.unlink()
        archive = self.root.parent / "vault-checks" / "history" / f"{task}.json"
        with patch.object(Path, "unlink", side_effect=OSError("Interrupted release")):
            assert self.cli("close", "--task", task) != 0
        original = archive.read_bytes()
        assert checks.token(self.root) == task
        assert self.cli("close", "--task", task) == 0
        assert archive.read_bytes() == original
        assert checks.token(self.root) == ""

    def test_close_keeps_unresolved_failure_visible(self) -> None:
        assert self.cli("begin", "change") == 0
        task = checks.token(self.root)
        assert self.cli("report", "failed", "--reason", "Broken API") == 0
        assert self.cli("close", "--task", task) != 0
        self.assert_status("FAILED", "Broken API")
        assert self.cli("begin", "change", "--replace", task) != 0
        assert checks.token(self.root) == task

    def test_legacy_owner_marker_retains_pending_work(self) -> None:
        assert self.cli("begin", "change") == 0
        state = self.root.parent / "vault-checks"
        record = next(state.glob("*.json"))
        data = json.loads(record.read_bytes())
        data.pop("checkout")
        data.pop("closed_digest")
        record.write_text(json.dumps(data))
        directory = checks.actor_directory(self.root.parent / "vault-hook-state", data["owner"])
        marker = directory / record.stem
        (directory / f"{record.stem}-{data['nonce']}").rename(marker)
        assert checks.marker_root(marker) == self.root
        assert checks.marker_task(marker, self.root) == data["nonce"]
        self.assert_status("BLOCKED", "review requirements")

    def test_requirements_are_bound_to_current_policy_sources(self) -> None:
        assert self.cli("begin", "change") == 0
        self.pass_required_checks()
        with patch.object(checks, "policy_fingerprints", return_value={"Rule#Section": "first"}):
            assert self.requirements("Reviewed the original rule") == 0
            self.assert_status("PASSED")
        self.assert_status("BLOCKED", "review requirements")
        assert checks.pending(self.root) == ["review requirements"]
        assert self.requirements("Reviewed current rules") == 0
        with patch.object(checks, "policy_baseline", return_value={"Rule": "changed"}):
            assert set(checks.REQUIRED) <= set(checks.pending(self.root))
        self.assert_status("PASSED")

    def test_mode_commands_preserve_task_stdout_and_exact_suite_paths(self) -> None:
        output = io.StringIO()
        messages = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(messages):
            assert checks.main(["begin", "change", "--suite", "tests"]) == 0
        assert output.getvalue() == checks.token(self.root) + "\n"
        assert "pytest -q tests" in messages.getvalue()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            assert checks.main(["status"]) == 1
        result = json.loads(output.getvalue())
        assert result["state"] == "active"
        assert result["kind"] == "change"
        assert result["commands"]["suite"] == "pytest -q tests"
        assert "related" not in result["commands"]
        assert "red" not in result["commands"]

    def test_requirements_need_scope_requirements_and_test_review(self) -> None:
        assert self.cli("begin", "change") == 0
        self.test_file.write_text("def test_example() -> None:\n    assert 1 == 1\n")
        self.pass_required_checks()
        assert self.requirements("Missing review") != 0
        assert (
            self.cli(
                "review",
                "requirements",
                "--reason",
                "All changed lines checked",
                "--scope",
                "test_counter.py",
                "--requirement",
                "R1=case 1",
                "--test-review",
                "test_counter.py=rubric-1",
            )
            == 0
        )
        self.assert_status("PASSED")

    def test_acceptance_requires_review_and_all_checks_after_failure(self) -> None:
        review = ("review", "requirements", "--reason", "Inspected coverage and scope.")
        assert self.cli("begin", "change") == 0
        self.assert_status("BLOCKED", "test")
        assert self.cli(*review) != 0
        self.pass_required_checks()
        self.assert_status("BLOCKED", "review requirements")
        assert self.cli(*review) != 0
        assert self.requirements("Inspected coverage and scope") == 0
        self.assert_status("PASSED")
        with patch.object(checks, "_run_tool", return_value=(1, "error")):
            assert self.cli("run", "lint", "--", "ruff", "check", "--no-fix", ".") != 0
        self.assert_status("FAILED", "lint")
        assert set(checks.REQUIRED) <= set(checks.pending(self.root))
        with patch.object(checks, "_run_tool", return_value=(0, "")):
            assert self.cli("run", "lint", "--", "ruff", "check", "--no-fix", ".") == 0
        self.assert_status("BLOCKED", "test")
        self.pass_required_checks()
        assert self.cli(*review) != 0
        assert self.requirements("Inspected coverage and scope") == 0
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
        assert self.requirements("Generic claim") != 0
        self.resolve_findings()
        assert self.requirements("Verified original coverage") == 0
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
        assert self.requirements("Integration suite passed") != 0
        self.resolve_findings()
        assert self.requirements("Integration suite passed") == 0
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
        assert [item.split(" ", 1)[1] for item in result.failed] == [
            "Unapproved exclusion",
            "Disabled assertion",
        ]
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
            assert checks.main(["run", "lint", "--", "ruff", "check", "--no-fix", "app"]) == 1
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
        self.record_red()
        self.confirm_red()
        self.source.write_text("value = 15\n")
        assert self.cli("run", "test", "--", *self.pytest) == 0
        assert self.cli("run", "related", "--", *self.pytest[:-1], "test_counter.py") == 0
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
