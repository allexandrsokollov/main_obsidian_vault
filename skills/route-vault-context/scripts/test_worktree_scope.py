"""Exercise external worktree coverage through the installed hook interface."""

from __future__ import annotations

from contextlib import nullcontext
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import pytest
from worktree_scope import WorktreeScopeError, linked_checkout

SCRIPTS = Path(__file__).resolve().parent
VAULT = SCRIPTS.parents[2]


class WorktreeFixture(unittest.TestCase):
    def setUp(self) -> None:
        sandbox = self.enterContext(tempfile.TemporaryDirectory())
        self.home = Path(sandbox).resolve()
        self.workspace = self.home / "workspace"
        self.repo = self.workspace / "service"
        self.worktrees = self.home / "codex" / "worktrees"
        self.worktrees.mkdir(parents=True)
        self.git("init", "-q", str(self.repo))
        self.git("-C", str(self.repo), "commit", "--allow-empty", "-qm", "initial")

    def git(self, *args: str) -> None:
        subprocess.run(
            [
                "git",
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "user.name=Tester",
                "-c",
                "user.email=test@example.invalid",
                "-c",
                "commit.gpgsign=false",
                *args,
            ],
            cwd=self.home,
            capture_output=True,
            check=True,
        )

    def link(self, target: Path) -> None:
        self.git("-C", str(self.repo), "worktree", "add", "-q", "--detach", str(target))


class LinkedCheckoutTests(WorktreeFixture):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(patch.dict(os.environ, CODEX_HOME=str(self.worktrees.parent)))
        self.scopes = (self.workspace,)

    def test_registered_checkout_owns_new_file(self) -> None:
        checkout = self.worktrees / "task with spaces" / "service"
        self.link(checkout)

        assert linked_checkout(checkout / "new/module.py", self.scopes) == checkout

    def test_default_codex_home_covers_registered_checkout(self) -> None:
        checkout = self.home / ".codex/worktrees/task"
        self.link(checkout)
        os.environ.pop("CODEX_HOME")

        with patch.object(Path, "home", return_value=self.home):
            assert linked_checkout(checkout, self.scopes) == checkout

    def test_parent_checkout_above_worktree_area_cannot_enroll_it(self) -> None:
        self.worktrees.rmdir()
        self.worktrees.parent.rmdir()
        self.link(self.worktrees.parent)
        self.worktrees.mkdir()

        assert linked_checkout(self.worktrees / "task", self.scopes) is None

    def test_relative_git_pointer_resolves_from_checkout(self) -> None:
        checkout = self.worktrees / "task"
        self.link(checkout)
        admin = os.path.relpath(self.repo / ".git/worktrees/task", checkout)
        (checkout / ".git").write_text(f"gitdir: {admin}\n")

        assert linked_checkout(checkout, self.scopes) == checkout

    def test_canonical_target_through_directory_alias(self) -> None:
        checkout = self.worktrees / "task"
        self.link(checkout)
        alias = self.workspace / "linked"
        alias.symlink_to(checkout, target_is_directory=True)

        assert linked_checkout(alias / "module.py", self.scopes) == checkout

    def test_unrelated_clone_remains_outside(self) -> None:
        clone = self.worktrees / "unrelated"
        self.git("clone", "-q", str(self.repo), str(clone))

        assert linked_checkout(clone, self.scopes) is None

    def test_nested_repository_does_not_inherit_parent_worktree(self) -> None:
        checkout = self.worktrees / "task"
        self.link(checkout)
        nested = checkout / "nested"
        self.git("init", "-q", str(nested))

        assert linked_checkout(nested / "module.py", self.scopes) is None

    def test_worktree_of_unapproved_repository_remains_outside(self) -> None:
        checkout = self.worktrees / "task"
        self.link(checkout)

        assert linked_checkout(checkout, (self.home / "other",)) is None

    def test_worktree_outside_codex_remains_outside(self) -> None:
        checkout = self.home / "other"
        self.link(checkout)
        alias = self.worktrees / "alias"
        alias.symlink_to(checkout, target_is_directory=True)

        assert linked_checkout(alias, self.scopes) is None

    def test_copied_git_pointer_is_refused(self) -> None:
        checkout = self.worktrees / "registered"
        self.link(checkout)
        copy = self.worktrees / "copy"
        copy.mkdir()
        (copy / ".git").write_bytes((checkout / ".git").read_bytes())

        reason = r"^Git worktree is not registered at this path$"
        with pytest.raises(WorktreeScopeError, match=reason):
            linked_checkout(copy, self.scopes)

    def test_missing_registration_is_refused(self) -> None:
        checkout = self.worktrees / "task"
        self.link(checkout)
        (self.repo / ".git/worktrees/task/gitdir").unlink()

        with pytest.raises(WorktreeScopeError, match="worktree"):
            linked_checkout(checkout, self.scopes)

    def test_broken_git_metadata_reports_verification_failure(self) -> None:
        checkout = self.worktrees / "task"
        self.link(checkout)
        (self.repo / ".git/worktrees/task/HEAD").unlink()

        reason = r"^Unable to verify Git worktree registration$"
        with pytest.raises(WorktreeScopeError, match=reason):
            linked_checkout(checkout, self.scopes)

    def test_pointer_to_another_git_common_directory_is_refused(self) -> None:
        checkout = self.worktrees / "task"
        self.link(checkout)
        outside = self.home / "outside"
        self.git("init", "-q", str(outside))
        (self.repo / ".git/worktrees/task/commondir").write_text(f"{outside / '.git'}\n")

        with pytest.raises(WorktreeScopeError, match=r"^Git worktree identity does not match"):
            linked_checkout(checkout, self.scopes)

    def test_symlinked_git_pointer_is_refused(self) -> None:
        checkout = self.worktrees / "task"
        self.link(checkout)
        marker = checkout / ".git"
        moved = marker.rename(checkout / "pointer")
        marker.symlink_to(moved)

        reason = r"^Refusing a symlinked worktree Git pointer$"
        with pytest.raises(WorktreeScopeError, match=reason):
            linked_checkout(checkout, self.scopes)

    def test_plain_directory_has_no_checkout(self) -> None:
        directory = self.worktrees / "plain"
        directory.mkdir()

        assert linked_checkout(directory, self.scopes) is None

    def test_stray_git_file_cannot_enroll_a_directory(self) -> None:
        directory = self.worktrees / "plain"
        directory.mkdir()
        (directory / ".git").write_text("unrelated")

        assert linked_checkout(directory, self.scopes) is None

    def test_pointer_to_regular_git_directory_cannot_enroll_a_directory(self) -> None:
        directory = self.worktrees / "plain"
        directory.mkdir()
        (directory / ".git").write_text(f"gitdir: {self.repo / '.git'}\n")

        assert linked_checkout(directory, self.scopes) is None

    def test_submodule_pointer_is_not_a_linked_worktree(self) -> None:
        directory = self.worktrees / "plain"
        directory.mkdir()
        (directory / ".git").write_text(f"gitdir: {self.repo / '.git/modules/nested'}\n")

        assert linked_checkout(directory, self.scopes) is None

    def test_git_pointer_at_byte_limit_is_accepted(self) -> None:
        checkout = self.worktrees / "task"
        self.link(checkout)
        pointer = checkout / ".git"
        pointer.write_bytes(pointer.read_bytes().ljust(8192, b"\n"))

        assert linked_checkout(checkout, self.scopes) == checkout

    def test_oversized_git_pointer_consumes_only_first_excess_byte(self) -> None:
        checkout = self.worktrees / "task"
        self.link(checkout)
        pointer = checkout / ".git"
        pointer.write_bytes(pointer.read_bytes().ljust(16384, b"\n"))

        with pointer.open("rb") as stream:
            with (
                patch.object(Path, "open", return_value=nullcontext(stream)),
                pytest.raises(WorktreeScopeError, match="oversized"),
            ):
                linked_checkout(checkout, self.scopes)
            assert stream.tell() == 8193

    def test_oversized_git_pointer_is_refused(self) -> None:
        checkout = self.worktrees / "task"
        self.link(checkout)
        pointer = checkout / ".git"
        pointer.write_bytes(pointer.read_bytes().ljust(8193, b"\n"))

        with pytest.raises(WorktreeScopeError, match="oversized"):
            linked_checkout(checkout, self.scopes)

    def test_malformed_trailing_spaces_do_not_retarget_worktree(self) -> None:
        checkout = self.worktrees / "task"
        self.link(checkout)
        pointer = checkout / ".git"
        pointer.write_bytes(pointer.read_bytes().rstrip(b"\n") + b" \n")

        with pytest.raises(WorktreeScopeError, match="registration"):
            linked_checkout(checkout, self.scopes)

    def test_named_pipe_is_refused_before_reading_git_pointer(self) -> None:
        directory = self.worktrees / "plain"
        directory.mkdir()
        os.mkfifo(directory / ".git")

        reason = r"^Expected a regular worktree Git pointer$"
        with (
            patch.object(Path, "open", side_effect=AssertionError("Attempted to open the pipe")),
            pytest.raises(WorktreeScopeError, match=reason),
        ):
            linked_checkout(directory, self.scopes)


class WorktreeScopeTests(WorktreeFixture):
    def hook(self, cwd: Path, event: str, **fields: object) -> dict[str, object]:
        message = {
            "hook_event_name": event,
            "session_id": "parent",
            "turn_id": "one",
            "cwd": str(cwd),
            **fields,
        }
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                str(SCRIPTS / "vault_hooks.py"),
                "--scope",
                str(self.workspace),
                "--vault",
                str(VAULT),
            ],
            env=dict(os.environ, CODEX_HOME=str(self.worktrees.parent)),
            input=json.dumps(message),
            capture_output=True,
            text=True,
            check=True,
        )
        reply: dict[str, object] = json.loads(result.stdout)
        return reply

    def patch(self, target: Path) -> dict[str, object]:
        command = f"*** Begin Patch\n*** Add File: {target}\n+x = 1\n*** End Patch\n"
        return self.hook(
            self.workspace, "PreToolUse", tool_name="apply_patch", tool_input={"command": command}
        )

    def test_parent_patch_requires_baseline_in_registered_worktree(self) -> None:
        checkout = self.worktrees / "task with spaces" / "service"
        self.link(checkout)
        target = checkout / "new" / "module.py"

        reply = self.patch(target)

        decision = reply.get("hookSpecificOutput")
        assert isinstance(decision, dict)
        assert decision["permissionDecision"] == "deny"
        assert "begin" in decision["permissionDecisionReason"]
        assert not target.exists()

    def test_child_in_registered_worktree_receives_quality_rules(self) -> None:
        checkout = self.worktrees / "task" / "service"
        self.link(checkout)
        subdir = checkout / "tests"
        subdir.mkdir()

        reply = self.hook(subdir, "SubagentStart", agent_id="worker")

        guidance = reply.get("hookSpecificOutput")
        assert isinstance(guidance, dict)
        assert "QUALITY-001" in guidance["additionalContext"]

    def test_unrelated_clone_with_same_history_remains_out_of_scope(self) -> None:
        clone = self.worktrees / "unrelated"
        self.git("clone", "-q", str(self.repo), str(clone))

        assert self.patch(clone / "module.py") == {}
        assert self.hook(clone, "SubagentStart", agent_id="worker") == {}

    def test_symlink_to_worktree_outside_codex_does_not_extend_scope(self) -> None:
        outside = self.home / "outside"
        self.link(outside)
        alias = self.worktrees / "alias"
        alias.symlink_to(outside, target_is_directory=True)

        assert self.hook(alias, "SubagentStart", agent_id="worker") == {}

    def test_copied_git_pointer_cannot_borrow_a_registered_worktree(self) -> None:
        checkout = self.worktrees / "registered"
        self.link(checkout)
        copy = self.worktrees / "copy"
        copy.mkdir()
        (copy / ".git").write_bytes((checkout / ".git").read_bytes())

        reply = self.patch(copy / "module.py")

        decision = reply.get("hookSpecificOutput")
        assert isinstance(decision, dict)
        assert decision["permissionDecision"] == "deny"
        assert "worktree" in decision["permissionDecisionReason"].lower()
        assert not (copy / "module.py").exists()
