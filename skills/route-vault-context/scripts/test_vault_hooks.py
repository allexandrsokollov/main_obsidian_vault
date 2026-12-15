"""Exercise hook behavior through the JSON process interface."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
VAULT = SCRIPTS.parents[2]


class HookTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.repo = self.home / "workspace"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)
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
                "commit",
                "--allow-empty",
                "-qm",
                "initial",
            ],
            cwd=self.repo,
            check=True,
        )
        self.env = dict(os.environ, CODEX_HOME=str(self.home / "codex"))

    def hook(self, event: str, **fields: object) -> dict[str, object]:
        message = {
            "hook_event_name": event,
            "session_id": "one",
            "turn_id": "turn",
            "cwd": str(self.repo),
        }
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                str(SCRIPTS / "vault_hooks.py"),
                "--scope",
                str(self.repo),
                "--vault",
                str(VAULT),
            ],
            input=json.dumps({**message, **fields}),
            text=True,
            capture_output=True,
            env=self.env,
            check=True,
        )
        parsed: dict[str, object] = json.loads(result.stdout)
        return parsed

    def patch(self, target: str, content: str) -> str:
        command = (
            f"*** Begin Patch\n*** Add File: {target}\n+{content}\n*** End Patch\n"
        )
        return str(
            self.hook(
                "PreToolUse", tool_name="apply_patch", tool_input={"command": command}
            )
        )

    def begin(self, kind: str) -> None:
        subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / "vault_check.py"), "begin", kind],
            env=self.env,
            cwd=self.repo,
            capture_output=True,
            check=True,
        )

    def test_routing_and_scope(self) -> None:
        self.assertEqual({}, self.hook("SessionStart", cwd=str(self.home)))
        self.assertIn(
            "Python Guidelines",
            str(self.hook("UserPromptSubmit", prompt="Fix Python tests")),
        )
        self.assertIn("Workflow and Quality", str(self.hook("SubagentStart")))
        self.assertEqual({}, self.hook("Stop"))

    def test_production_patch_requires_checkpoint_for_fix(self) -> None:
        self.assertIn("begin", self.patch("example.py", "x = 1"))
        self.begin("fix")
        self.assertIn("FIX-RED-001", self.patch("example.py", "x = 1"))
        self.assertEqual(
            "{}", self.patch("tests/test_example.py", "def test_value() -> None: pass")
        )

    def test_reject_invalid_allow_clean(self) -> None:
        self.begin("change")
        self.assertIn("PY-TYPES-001", self.patch("example.py", "def run(x): pass"))
        self.assertEqual(
            "{}", self.patch("example.py", "def run(x: int) -> None: pass")
        )
        self.assertEqual("{}", self.patch("readme.md", "def run(x): pass"))

    def test_detect_shell_edits_and_bound_retries(self) -> None:
        self.begin("feature")
        (self.repo / "example.py").write_text("def f(x): pass\n", encoding="utf-8")
        response = self.hook(
            "PostToolUse", tool_name="Bash", tool_input={"command": "write"}
        )
        self.assertIn("PY-TYPES-001", str(response))
        self.assertEqual("block", self.hook("Stop").get("decision"))
        self.assertEqual({}, self.hook("Stop", stop_hook_active=True))
        self.assertEqual({}, self.hook("Stop", turn_id="unrelated"))
        self.assertEqual(
            {},
            self.hook(
                "Stop", last_assistant_message="Blocked: missing mutation runner."
            ),
        )

    def test_do_not_report_existing_worktree_debt_as_new(self) -> None:
        target = self.repo / "pending.py"
        target.write_text("def old(x): pass\n", encoding="utf-8")
        self.begin("change")
        target.write_text("def old(x): pass\nnew = 1\n", encoding="utf-8")
        args = {"tool_name": "Bash", "tool_input": {"command": "write"}}
        self.assertEqual({}, self.hook("PostToolUse", **args))
        self.assertNotIn("PY-TYPES-001", str(self.hook("Stop")))
        target.write_text("def old(x): pass\ndef new(x): pass\n", encoding="utf-8")
        self.assertIn("PY-TYPES-001", str(self.hook("PostToolUse", **args)))

    def test_child_receives_only_resolved_routes(self) -> None:
        self.hook(
            "UserPromptSubmit", prompt="Fix Python tests. Sample private string AB789."
        )
        child = str(self.hook("SubagentStart"))
        self.assertIn("Typing and DTO Contracts", child)
        self.assertNotIn("AB789", child)
        self.hook("UserPromptSubmit", prompt="Hello")
        self.assertNotIn("Typing and DTO Contracts", str(self.hook("SubagentStart")))

    def test_shell_without_baseline_and_read_only_command(self) -> None:
        args = {
            "tool_name": "Bash",
            "tool_input": {"command": "ignored"},
            "tool_use_id": "42",
        }
        self.hook("PreToolUse", **args)
        self.assertEqual({}, self.hook("PostToolUse", **args))
        self.assertEqual({}, self.hook("Stop"))
        self.hook("PreToolUse", **args)
        (self.repo / "file.py").write_text("def f(x): pass", encoding="utf8")
        self.assertIn("Missing pre-edit", str(self.hook("PostToolUse", **args)))
        self.assertEqual("block", self.hook("SubagentStop").get("decision"))

    def test_shell_violation_and_repair_under_real_call_ids(self) -> None:
        self.begin("change")
        args = {
            "tool_name": "Bash",
            "tool_input": {"command": "ignored"},
            "tool_use_id": "42",
        }
        self.hook("PreToolUse", **args)
        target = self.repo / "api.py"
        target.write_text("def bad(x): pass", encoding="utf8")
        self.assertIn("PY-TYPES-001", str(self.hook("PostToolUse", **args)))
        self.hook("PreToolUse", **args)
        target.write_text("def good(x: int) -> None: pass", encoding="utf8")
        self.assertEqual({}, self.hook("PostToolUse", **args))
        response = str(self.hook("Stop"))
        self.assertNotIn("PY-TYPES-001", response)
        self.assertIn("basedpyright", response)

    def test_review_actions(self) -> None:
        for cmd in [
            "gh pr merge 1",
            "glab mr approve 33",
            "git push -o merge_request.auto_merge",
        ]:
            result = self.hook(
                "PreToolUse", tool_name="Bash", tool_input={"command": cmd}
            )
            self.assertIn("HUMAN-MERGE-001", str(result))
        for cmd in [
            "gh pr create",
            "git push -u origin feature",
            "echo 'gh pr merge 1'",
        ]:
            self.assertEqual(
                {},
                self.hook("PreToolUse", tool_name="Bash", tool_input={"command": cmd}),
            )


if __name__ == "__main__":
    unittest.main()
