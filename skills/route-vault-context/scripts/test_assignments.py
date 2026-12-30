"""Verify the assignment boundary through Codex hook events."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import contextlib
import fcntl
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Barrier
import unittest
from unittest.mock import patch

import assignments
import pytest
import vault_check
import vault_hooks


class AssignmentTests(unittest.TestCase):
    def setUp(self) -> None:
        sandbox = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(sandbox).resolve() / "repo"
        self.root.mkdir()
        self.enterContext(
            patch.dict(os.environ, {"CODEX_HOME": sandbox, "CODEX_THREAD_ID": "parent"})
        )

    def spawn(self, message: str, session: str = "parent") -> dict[str, object]:
        event: dict[str, object] = {
            "hook_event_name": "PreToolUse",
            "session_id": session,
            "turn_id": "one",
            "cwd": str(self.root),
            "tool_name": "spawn_agent",
            "tool_input": {"agent_type": "worker", "message": message},
        }
        return vault_hooks.dispatch(event, self.root, (self.root,))

    def begin(self) -> str:
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Tester",
                "-c",
                "user.email=test@example.invalid",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "core.hooksPath=/dev/null",
                "commit",
                "--allow-empty",
                "-qm",
                "initial",
            ],
            cwd=self.root,
            check=True,
        )
        with contextlib.chdir(self.root):
            assert vault_check.main(["begin", "change"]) == 0
        return vault_check.token(self.root)

    def assignment(self, **changes: object) -> str:
        fields = {
            "task": vault_check.token(self.root),
            "checkout": str(self.root),
            "base": vault_check.base(self.root),
            "owner": "gateway",
            "files": ["src/counter.py"],
            "exclusions": ["tests"],
            "checks": ["pytest"],
            **changes,
        }
        return "Edit src/counter.py.\nVault-Write: " + json.dumps(fields)

    def assert_denied(
        self, message: str, session: str = "parent", reason: str = "Vault-Write"
    ) -> None:
        response = self.spawn(message, session)
        output = response["hookSpecificOutput"]
        assert isinstance(output, dict)
        assert output["permissionDecision"] == "deny"
        assert reason in output["permissionDecisionReason"]

    def join_worker(
        self, task: str, session: str, owner: str = "gateway"
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-B", assignments.__file__, "join", task, owner],
            cwd=self.root,
            env=dict(os.environ, CODEX_THREAD_ID=session),
            capture_output=True,
            text=True,
        )

    def edit(self, target: Path, session: str) -> dict[str, object]:
        command = f"*** Begin Patch\n*** Add File: {target}\n+x = 1\n*** End Patch\n"
        event: dict[str, object] = {
            "hook_event_name": "PreToolUse",
            "session_id": session,
            "turn_id": "one",
            "cwd": str(self.root),
            "tool_name": "apply_patch",
            "tool_input": {"command": command},
        }
        return vault_hooks.dispatch(event, self.root, (self.root,))

    def test_python_writer_without_assignment_is_denied_before_spawn(self) -> None:
        result = self.spawn("Edit src/counter.py to clamp negative values.")
        assert result == {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": "Python writers require a Vault-Write assignment.",
            }
        }

    def test_read_only_python_review_needs_no_assignment(self) -> None:
        assert self.spawn("Read-only review of src/counter.py. Report findings.") == {}
        assert self.spawn("Review src/counter.py. Do not edit any files.") == {}
        self.assert_denied("Review src/counter.py. Do not edit. Add a regression test.")

    def test_non_python_writer_needs_no_assignment(self) -> None:
        assert self.spawn("Edit src/menu.tsx to hide unavailable controls.") == {}

    def test_agent_prompt_alias_requires_the_same_assignment(self) -> None:
        event: dict[str, object] = {
            "hook_event_name": "PreToolUse",
            "session_id": "parent",
            "cwd": str(self.root),
            "tool_name": "Agent",
            "tool_input": {"prompt": "Modify src/counter.py."},
        }
        result = vault_hooks.dispatch(event, self.root, (self.root,))
        assert "Python writers require a Vault-Write assignment." in str(result)
        assert assignments.validate_spawn({"message": {}}, "parent", (self.root,)) == (
            "Expected a text assignment."
        )
        assert assignments.validate_spawn({}, "parent", (self.root,)) == ""

    def test_writer_must_join_the_existing_task_before_editing(self) -> None:
        task = self.begin()
        target = self.root / "src/counter.py"
        assert self.spawn(self.assignment()) == {}
        assert not assignments.permitted(self.root, task, "", target)
        assert not assignments.permitted(self.root, task, "child", target)
        assert not assignments.permitted(self.root, task, "child", None)
        assert "deny" in str(self.edit(target, "child"))

        result = self.join_worker(task, "child")

        assert result.returncode == 0, result.stderr
        assert self.edit(target, "child") == {}
        assert "deny" in str(self.edit(self.root / "src/client.py", "child"))
        assert "deny" in str(self.edit(target, "unassigned"))
        assert assignments.permitted(self.root, task, "child", target)
        assert assignments.permitted(self.root, task, "child", None)
        assert not assignments.permitted(self.root, task, "child", self.root / "src/client.py")
        assert not assignments.permitted(self.root, task, "child", self.root / "tests/test_api.py")
        assert not assignments.permitted(self.root, task, "child", self.root.parent / "other.py")
        assert not assignments.permitted(self.root, task, "another", target)
        assert vault_check.token(self.root) == task
        assert not target.exists()

    def test_contended_join_grants_no_access_until_successful_retry(self) -> None:
        task = self.begin()
        assert self.spawn(self.assignment()) == {}
        home = Path(os.environ["CODEX_HOME"])
        assignment = next((home / "vault-assignments").glob("*.json"))
        before = assignment.read_bytes()
        record = next((home / "vault-checks").glob("*.json"))
        with record.with_suffix(".lock").open("a", encoding="ascii") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            failed = self.join_worker(task, "child")

        assert failed.returncode == 1
        assert failed.stdout == ""
        assert failed.stderr == "Unable to read worker assignments (BlockingIOError).\n"
        assert assignment.read_bytes() == before
        assert not assignments.permitted(self.root, task, "child", self.root / "src/counter.py")
        assert len(list((home / "vault-hook-state").glob("active-*.json"))) == 1

        retry = self.join_worker(task, "child")
        assert (retry.returncode, retry.stdout, retry.stderr) == (0, "", "")
        assert assignments.permitted(self.root, task, "child", self.root / "src/counter.py")
        assert len(list((home / "vault-hook-state").glob("active-*.json"))) == 2

    def test_join_enrolls_only_the_assigned_worker_for_claims_outside_checkout(self) -> None:
        task = self.begin()
        assert self.spawn(self.assignment()) == {}
        with contextlib.chdir(self.root):
            assert vault_check.main(["report", "failed", "--reason", "Parent tests failed"]) == 0
        event: dict[str, object] = {
            "hook_event_name": "SubagentStop",
            "session_id": "parent",
            "agent_id": "child",
            "cwd": str(self.root.parent),
            "turn_id": "one",
            "last_assistant_message": "PASSED",
        }
        scopes = (self.root.parent,)
        assert self.join_worker(task, "child", owner="unknown").returncode == 1
        assert vault_hooks.dispatch(event, self.root, scopes) == {}
        assert self.join_worker(task, "child").returncode == 0

        neutral = vault_hooks.dispatch(
            {**event, "last_assistant_message": "Here is the review."}, self.root, scopes
        )
        result = vault_hooks.dispatch(event, self.root, scopes)

        assert neutral == {}
        assert result == {
            "decision": "block",
            "reason": (
                "QUALITY-001: FAILED. repo: FAILED. Failures (1): Parent tests failed | "
                "Pending (6): test, format, lint, mypy, basedpyright, review requirements\n"
                "Run vault_check.py status in each available checkout. Reconcile findings and "
                "rerun required checks. If stopping, report FAILED with causes and gaps."
            ),
        }
        assert vault_hooks.dispatch({**event, "agent_id": "other"}, self.root, scopes) == {}

    def test_join_cli_reports_invalid_task_and_grants_only_the_assigned_session(self) -> None:
        task = self.begin()
        assert self.spawn(self.assignment()) == {}
        error = io.StringIO()
        with (
            contextlib.chdir(self.root),
            patch.dict(os.environ, {"CODEX_THREAD_ID": "child"}),
            patch.object(sys, "argv", ["assignments.py", "join", "stale", "gateway"]),
            contextlib.redirect_stderr(error),
        ):
            assert assignments.main() == 1
            assert error.getvalue() == (
                "Unable to join the shared task: The verification task is missing or stale.\n"
            )
            assert not assignments.permitted(self.root, task, "child", None)
            with patch.object(sys, "argv", ["assignments.py", "join", task, "gateway"]):
                assert assignments.main() == 0
        assert assignments.permitted(self.root, task, "child", self.root / "src/counter.py")
        assert not assignments.permitted(self.root, task, "other", None)

    def test_join_cli_rejects_unknown_action_and_missing_worker_identity(self) -> None:
        task = self.begin()
        assert self.spawn(self.assignment()) == {}
        error = io.StringIO()
        with (
            contextlib.chdir(self.root),
            patch.dict(os.environ, {"CODEX_THREAD_ID": "child"}),
            patch.object(sys, "argv", ["assignments.py", "replace", task, "gateway"]),
            contextlib.redirect_stderr(error),
            pytest.raises(SystemExit) as invalid,
        ):
            assignments.main()
        assert invalid.value.code == 2
        assert "invalid choice" in error.getvalue()
        assert not assignments.permitted(self.root, task, "child", None)

        error = io.StringIO()
        with (
            contextlib.chdir(self.root),
            patch.dict(os.environ),
            patch.object(sys, "argv", ["assignments.py", "join", task, "gateway"]),
            contextlib.redirect_stderr(error),
        ):
            del os.environ["CODEX_THREAD_ID"]
            assert assignments.main() == 1
        assert "worker session" in error.getvalue()
        assert not assignments.permitted(self.root, task, "XXXX", None)
        assert vault_check.token(self.root) == task

    def test_missing_or_stale_task_cannot_grant_write_access(self) -> None:
        self.assert_denied(self.assignment())
        task = self.begin()
        self.assert_denied(self.assignment(task="0" * 32), reason="missing or stale")
        self.assert_denied(self.assignment(base="0" * 40), reason="base revision")
        self.assert_denied(self.assignment(), "another", reason="active parent")
        with pytest.raises(ValueError, match="missing or already claimed"):
            assignments.join(self.root, task, "child", "gateway")
        assert not assignments.permitted(self.root, task, "child", None)

    def test_bad_shape_or_multiple_assignments_cannot_reserve_a_file(self) -> None:
        self.begin()
        for message in (
            "Edit Python tests.\nVault-Write: {",
            "Edit Python tests.\nVault-Write: []",
            "Edit Python tests.\nVault-Write: {}",
            self.assignment(unknown="extra"),
            self.assignment().replace('"owner":', '"owner":"other","owner":'),
            self.assignment() + "\n" + self.assignment(owner="another"),
            self.assignment(owner=""),
            self.assignment(files=[]),
            self.assignment(files="src/counter.py"),
            self.assignment(checks=[]),
            self.assignment(checks=["    "]),
            self.assignment(checks=[" pytest"]),
            self.assignment(exclusions=[None]),
        ):
            with self.subTest(message=message):
                self.assert_denied(message)
        assert self.spawn(self.assignment()) == {}

    def test_inactive_or_already_claimed_identity_cannot_join_another_assignment(self) -> None:
        task = self.begin()
        assert self.spawn(self.assignment()) == {}
        assert self.spawn(self.assignment(owner="tests", files=["src/test.py"])) == {}
        for session in ("", "parent"):
            with self.subTest(session=session), pytest.raises(ValueError, match="worker session"):
                assignments.join(self.root, task, session, "gateway")
        assignments.join(self.root, task, "child", "gateway")
        with pytest.raises(ValueError, match="already owns an assignment"):
            assignments.join(self.root, task, "child", "tests")
        assignments.join(self.root, task, "tester", "tests")
        assert not assignments.permitted(self.root, task, "child", self.root / "src/test.py")
        assert assignments.permitted(self.root, task, "tester", self.root / "src/test.py")

    def test_symlink_created_after_join_restricts_access(self) -> None:
        task = self.begin()
        assert self.spawn(self.assignment()) == {}
        assignments.join(self.root, task, "child", "gateway")
        target = self.root / "src/counter.py"
        assert assignments.permitted(self.root, task, "child", target)

        (self.root / "src").symlink_to(self.root.parent)

        assert not assignments.permitted(self.root, task, "child", target)
        assert not (self.root.parent / "counter.py").exists()

    def test_reject_paths_outside_the_checkout_and_explicit_exclusions(self) -> None:
        self.begin()
        (self.root / "alias").symlink_to(self.root.parent)
        for path in (
            "../other.py",
            "/tmp/other.py",
            str(self.root / "src/counter.py"),
            "src//counter.py",
            "src/./counter.py",
            "src/../src/counter.py",
            "alias/other.py",
            ".git/config.py",
            "tests/test_counter.py",
            "src/../counter.py",
        ):
            with self.subTest(path=path):
                self.assert_denied(self.assignment(files=[path]))
        assert self.spawn(self.assignment()) == {}

    def test_ownership_conflicts_return_the_relevant_cause(self) -> None:
        self.begin()
        self.assert_denied(self.assignment(files=["src/x.py", "src/x.py"]), reason="Duplicate")
        self.assert_denied(self.assignment(files=["tests/x.py"]), reason="excluded")
        assert self.spawn(self.assignment()) == {}
        self.assert_denied(self.assignment(owner="other"), reason="another worker")
        self.assert_denied(self.assignment(files=["src/other.py"]), reason="already has")

    def test_assignment_rejects_unapproved_checkout_and_nested_repositories(self) -> None:
        self.begin()
        self.assert_denied(self.assignment(checkout=str(self.root.parent)), reason="outside")
        self.assert_denied(self.assignment(checkout=str(self.root) + "/."), reason="canonical")
        nested = self.root / "nested"
        subprocess.run(["git", "init", "-q", str(nested)], check=True)
        self.assert_denied(self.assignment(files=["nested/api.py"]), reason="nested checkout")
        assert self.spawn(self.assignment()) == {}

    def test_worker_joins_a_verified_linked_checkout_from_the_parent_workspace(self) -> None:
        self.begin()
        checkout = Path(os.environ["CODEX_HOME"]).resolve() / "worktrees" / "gateway"
        checkout.parent.mkdir()
        subprocess.run(
            ["git", "worktree", "add", "-q", "--detach", str(checkout)],
            cwd=self.root,
            check=True,
        )
        with contextlib.chdir(checkout):
            assert vault_check.main(["begin", "change"]) == 0
        task = vault_check.token(checkout)
        message = self.assignment(checkout=str(checkout), task=task)

        assert self.spawn(message) == {}
        assignments.join(checkout, task, "child", "gateway")

        assert self.edit(checkout / "src/counter.py", "child") == {}
        assert "deny" in str(self.edit(self.root / "src/counter.py", "child"))
        assert "deny" in str(self.edit(checkout / "src/counter.py", "other"))
        assert not assignments.permitted(self.root, task, "child", None)

    def test_worker_cannot_reassign_claimed_files_or_replace_its_session(self) -> None:
        task = self.begin()
        assert self.spawn(self.assignment()) == {}
        assignments.join(self.root, task, "child", "gateway")
        assignments.join(self.root, task, "child", "gateway")
        self.assert_denied(self.assignment(owner="another"))
        self.assert_denied(self.assignment(files=["src/client.py"]))
        result = self.join_worker(task, "another")
        assert result.returncode == 1
        assert "missing or already claimed" in result.stderr
        assert assignments.permitted(self.root, task, "child", self.root / "src/counter.py")
        assert not assignments.permitted(self.root, task, "another", None)

    def test_corrupted_assignment_record_revokes_access(self) -> None:
        task = self.begin()
        assert self.spawn(self.assignment()) == {}
        assignments.join(self.root, task, "child", "gateway")
        target = self.root / "src/counter.py"
        assert assignments.permitted(self.root, task, "child", target)
        records = Path(os.environ["CODEX_HOME"]) / "vault-assignments"
        (record,) = records.glob("*.json")
        original = json.loads(record.read_text())

        for corruption in (
            "{",
            "[]",
            '{"gateway":null}',
            '{"gateway":{"session":false}}',
            record.read_text().replace(
                '"session": "child"', '"session": "other", "session": "child"'
            ),
            json.dumps({"wrong-owner": original["gateway"]}),
        ):
            with self.subTest(corruption=corruption):
                record.write_text(corruption)
                assert not assignments.permitted(self.root, task, "child", target)
                self.assert_denied(self.assignment(owner="other", files=["src/other.py"]))
                assert record.read_text() == corruption
        assert vault_check.token(self.root) == task

    def test_default_home_stores_only_the_declared_assignment(self) -> None:
        with patch.dict(os.environ), patch.object(Path, "home", return_value=self.root.parent):
            del os.environ["CODEX_HOME"]
            self.begin()
            assert self.spawn("Private brief XYZ-42\n" + self.assignment()) == {}
        records = self.root.parent / ".codex" / "vault-assignments"
        (record,) = records.glob("*.json")
        assert "XYZ-42" not in record.read_text()
        assert json.loads(record.read_text())["gateway"]["files"] == ["src/counter.py"]

    def test_replacing_the_task_revokes_a_previous_join(self) -> None:
        task = self.begin()
        assert self.spawn(self.assignment()) == {}
        assignments.join(self.root, task, "child", "gateway")
        assert assignments.permitted(self.root, task, "child", None)

        with contextlib.chdir(self.root):
            assert vault_check.main(["begin", "change", "--replace", task]) == 0

        next_task = vault_check.token(self.root)
        assert next_task != task
        assert not assignments.permitted(self.root, task, "child", None)
        assert not assignments.permitted(self.root, next_task, "child", None)
        assert "deny" in str(self.edit(self.root / "src/counter.py", "child"))

    def test_two_workers_cannot_claim_the_same_file_concurrently(self) -> None:
        task = self.begin()
        barrier = Barrier(2, timeout=5)

        def reserve(owner: str) -> str:
            barrier.wait()
            reason = assignments.validate_spawn(
                {"message": self.assignment(owner=owner)}, "parent", (self.root,)
            )
            return owner if not reason else ""

        with ThreadPoolExecutor(max_workers=2) as workers:
            outcomes = list(workers.map(reserve, ["first", "second"]))
        assert outcomes.count("") == 1
        winner = next(owner for owner in outcomes if owner)
        assignments.join(self.root, task, "child", winner)
        assert assignments.permitted(self.root, task, "child", self.root / "src/counter.py")
