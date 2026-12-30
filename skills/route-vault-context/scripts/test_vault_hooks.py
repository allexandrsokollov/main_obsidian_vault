"""Exercise hook behavior through the JSON process interface."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parent
VAULT = SCRIPTS.parents[2]
PENDING = "Pending (6): test, format, lint, mypy, basedpyright, review requirements"
PENDING_BOTH = (
    "Pending (12): test (x2), format (x2), lint (x2), mypy (x2), "
    "basedpyright (x2), review requirements (x2)"
)
MISSING_BASELINE = "Missing pre-edit baseline. Inspect the actual diff with policy_diff.py."


def notice(outcome: str, summary: str) -> dict[str, object]:
    return {
        "decision": "block",
        "reason": (
            f"QUALITY-001: {outcome}. {summary}\n"
            "Run vault_check.py status in each available checkout. Reconcile findings and "
            f"rerun required checks. If stopping, report {outcome} with causes and gaps."
        ),
    }


def shared_notices(outcome: str, first: str, second: str, details: str) -> list[dict[str, object]]:
    return [
        notice(outcome, f"Checkouts: {first}, {second}\n{details}"),
        notice(outcome, f"Checkouts: {second}, {first}\n{details}"),
    ]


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
        self.env = dict(os.environ, CODEX_HOME=str(self.home / "codex"), CODEX_THREAD_ID="one")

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
        command = f"*** Begin Patch\n*** Add File: {target}\n+{content}\n*** End Patch\n"
        return str(
            self.hook("PreToolUse", tool_name="apply_patch", tool_input={"command": command})
        )

    def begin(self, kind: str) -> None:
        subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / "vault_check.py"), "begin", kind],
            env=self.env,
            cwd=self.repo,
            capture_output=True,
            check=True,
        )

    def test_unchanged_failure_stays_quiet_on_followup_but_blocks_false_success(self) -> None:
        self.begin("change")
        recorder = [sys.executable, "-B", str(SCRIPTS / "vault_check.py")]
        subprocess.run(
            [*recorder, "report", "failed", "--reason", "Mypy failed"],
            env=self.env,
            cwd=self.repo,
            capture_output=True,
            check=True,
        )
        first = self.hook("Stop", last_assistant_message="Here is the review.")
        assert first.get("decision") == "block"
        assert "Mypy failed" in str(first["reason"])

        followup = self.hook(
            "Stop", turn_id="later", last_assistant_message="The handler returns a list."
        )
        assert followup == {}
        claim = self.hook("Stop", turn_id="delivery", last_assistant_message="PASSED")
        assert claim.get("decision") == "block"
        status = subprocess.run(
            [*recorder, "status"], env=self.env, cwd=self.repo, capture_output=True, text=True
        )
        assert status.returncode == 1
        assert json.loads(status.stdout)["outcome"] == "FAILED"

    def report_failure(self, reason: str) -> None:
        subprocess.run(
            [
                sys.executable,
                "-B",
                str(SCRIPTS / "vault_check.py"),
                "report",
                "failed",
                "--reason",
                reason,
            ],
            env=self.env,
            cwd=self.repo,
            capture_output=True,
            check=True,
        )

    def test_changed_inputs_repeat_notice_even_with_same_pending_checks(self) -> None:
        self.begin("change")
        message = "The handler returns a list."
        first = self.hook("Stop", last_assistant_message=message)
        assert first.get("decision") == "block"
        assert self.hook("Stop", turn_id="later", last_assistant_message=message) == {}
        (self.repo / "notes.md").write_text("New verification input")
        changed = self.hook("Stop", turn_id="edited", last_assistant_message=message)
        assert changed == first

    def test_grouped_failures_preserve_pending_checks_and_detect_new_findings(self) -> None:
        self.begin("change")
        reasons = ["Check ownership of shell edits outside the assigned files."] * 30
        reasons.extend(["mypy failed (exit 1)", "mypy failed (exit 1)"])
        for reason in reasons:
            self.report_failure(reason)
        message = "Here is the review."
        first = self.hook("Stop", last_assistant_message=message)
        assert first.get("decision") == "block"
        summary = str(first["reason"])
        assert summary.count("ownership") == 1
        assert "30" in summary
        assert summary.count("mypy failed") == 1
        assert "Pending" in summary
        assert "review requirements" in summary
        assert "vault_check.py status" in summary
        assert "manual-" not in summary
        assert len(summary) < 650
        assert self.hook("Stop", turn_id="later", last_assistant_message=message) == {}

        self.report_failure("New failure after the original cutoff")
        changed = self.hook("Stop", turn_id="changed", last_assistant_message=message)
        assert changed.get("decision") == "block"
        assert "New failure after the original cutoff" in str(changed["reason"])

    def test_missing_checkout_is_named_and_reappearing_worktree_is_rechecked(self) -> None:
        self.begin("change")
        message = "Here is the review."
        first = self.hook("Stop", last_assistant_message=message)
        assert first.get("decision") == "block"
        moved = self.repo.rename(self.home / "moved")
        missing = self.hook("Stop", turn_id="missing", last_assistant_message=message)
        assert missing.get("decision") == "block"
        assert "workspace" in str(missing["reason"])
        assert "BLOCKED" in str(missing["reason"])
        assert self.hook("Stop", turn_id="review", last_assistant_message=message) == {}
        moved.rename(self.repo)
        assert self.hook("Stop", turn_id="restored", last_assistant_message=message) == first

    def begin_checkout(self, name: str, *options: str) -> Path:
        second = self.repo / name
        subprocess.run(["git", "clone", "-q", str(self.repo), str(second)], check=True)
        subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / "vault_check.py"), "begin", "change", *options],
            env=self.env,
            cwd=second,
            capture_output=True,
            check=True,
        )
        return second

    def test_multiple_checkouts_share_a_compact_notice_that_names_missing_paths(self) -> None:
        self.begin("change")
        self.report_failure("Mypy failed")
        second = self.begin_checkout("contracts")
        second.rename(self.home / "missing")
        first = self.hook("Stop", last_assistant_message="Here is the review.")
        assert first.get("decision") == "block"
        summary = str(first["reason"])
        assert "workspace (FAILED)" in summary
        assert "Unavailable: contracts" in summary
        assert "Mypy failed" in summary
        assert "Pending" in summary
        assert len(summary) < 600
        assert self.hook("Stop", turn_id="later", last_assistant_message="Review complete") == {}

    def test_delivery_reports_only_current_failure_with_legacy_missing_checkout(self) -> None:
        state = Path(self.env["CODEX_HOME"]) / "vault-hook-state"
        actor = state / f"checks-{hashlib.sha256(b'one').hexdigest()}"
        actor.mkdir(parents=True)
        previous = os.fsencode(self.repo / "old-checkout")
        marker = actor / hashlib.sha256(previous).hexdigest()
        marker.write_bytes(previous)
        self.begin("change")
        self.report_failure("Mypy failed")

        self.hook("UserPromptSubmit", prompt="Push the branch")
        result = self.hook("Stop", last_assistant_message="Here is the update.")

        assert marker.read_bytes() == previous
        assert result == {
            "decision": "block",
            "reason": (
                "QUALITY-001: FAILED. workspace: FAILED. Failures (1): Mypy failed | "
                "Pending (6): test, format, lint, mypy, basedpyright, review requirements\n"
                "Run vault_check.py status in each available checkout. Reconcile findings and "
                "rerun required checks. If stopping, report FAILED with causes and gaps."
            ),
        }

    def verification_state(self) -> dict[Path, bytes]:
        home = Path(self.env["CODEX_HOME"])
        return {
            path: path.read_bytes()
            for folder in ("vault-checks", "vault-hook-state")
            for path in (home / folder).rglob("*")
            if path.is_file() and not path.name.startswith("stop-")
        }

    def test_independent_task_ignores_old_cwd_until_new_verification_in_old_checkout(self) -> None:
        self.begin("change")
        self.report_failure("Old failure")
        record = next((Path(self.env["CODEX_HOME"]) / "vault-checks").glob("*.json"))
        original = record.read_bytes()
        self.begin_checkout("current", "--new-scope")

        self.hook("UserPromptSubmit", prompt="Push the branch")
        result = self.hook("Stop", last_assistant_message="Here is the update.")

        assert record.read_bytes() == original
        assert result == {
            "decision": "block",
            "reason": (
                "QUALITY-001: BLOCKED. current: BLOCKED. "
                "Pending (6): test, format, lint, mypy, basedpyright, review requirements\n"
                "Run vault_check.py status in each available checkout. Reconcile findings and "
                "rerun required checks. If stopping, report BLOCKED with causes and gaps."
            ),
        }

        self.report_failure("New failure")
        result = self.hook(
            "Stop", cwd=str(self.home), turn_id="followup", last_assistant_message="PASSED"
        )
        assert result in shared_notices(
            "FAILED",
            "workspace (FAILED)",
            "current (BLOCKED)",
            f"Failures (2): Old failure, New failure\n{PENDING_BOTH}",
        )

    def test_failed_independent_begin_preserves_both_current_checkouts(self) -> None:
        self.begin("change")
        self.report_failure("Unresolved failure")
        second = self.begin_checkout("current")
        before = self.verification_state()
        result = subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / "vault_check.py"), "begin", "fix", "--new-scope"],
            env=self.env,
            cwd=second,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 1
        assert result.stdout == ""
        assert result.stderr == (
            "Verification unavailable: Active task. Inspect status, join it "
            "or explicitly replace it\n"
        )
        assert self.verification_state() == before

        stop = self.hook("Stop", cwd=str(self.home), last_assistant_message="PASSED")
        assert stop in shared_notices(
            "FAILED",
            "workspace (FAILED)",
            "current (BLOCKED)",
            f"Failures (1): Unresolved failure\n{PENDING_BOTH}",
        )

    def test_missing_active_marker_blocks_even_with_other_checkout_evidence(self) -> None:
        self.begin("change")
        self.begin_checkout("current")
        state = Path(self.env["CODEX_HOME"]) / "vault-hook-state"
        marker = next(
            path for path in state.glob("checks-*/*") if path.read_bytes() == os.fsencode(self.repo)
        )
        marker.unlink()

        stop = self.hook("Stop", cwd=str(self.home), last_assistant_message="PASSED")

        assert stop in shared_notices(
            "BLOCKED",
            "workspace (BLOCKED)",
            "current (BLOCKED)",
            f"Blocked (1): Check task identity and history\n{PENDING}",
        )
        assert not marker.exists()

    def test_pre_upgrade_active_owner_blocks_without_marker_or_scope(self) -> None:
        self.begin("change")
        self.report_failure("Unresolved failure")
        state = Path(self.env["CODEX_HOME"]) / "vault-hook-state"
        next(state.glob("active-*.json")).unlink()
        next(state.glob("checks-*/*")).unlink()

        review = self.hook("Stop", last_assistant_message="Here is the review.")
        neutral = self.hook(
            "Stop", session_id="reader", last_assistant_message="Here is the review."
        )
        stop = self.hook("Stop", last_assistant_message="PASSED")

        assert neutral == {}
        assert review == stop
        assert stop == notice(
            "FAILED", f"workspace: FAILED. Failures (1): Unresolved failure | {PENDING}"
        )
        assert not list(state.glob("checks-*/*"))

    def test_invalid_selection_blocks_even_when_cwd_is_a_parent_directory(self) -> None:
        self.begin("change")
        state = Path(self.env["CODEX_HOME"]) / "vault-hook-state"
        selection = next(state.glob("active-*.json"))
        for invalid in ("{", "[]", '{"unexpected":"relative"}', '{"missing":"/old"}'):
            with self.subTest(invalid=invalid):
                selection.write_text(invalid)
                before = self.verification_state()
                result = self.hook("Stop", cwd=str(self.home), last_assistant_message="PASSED")
                assert result == notice(
                    "BLOCKED",
                    "Unknown checkout: BLOCKED. Blocked (1): Check task identity and history",
                )
                assert self.verification_state() == before

    def test_reading_old_checkout_does_not_enroll_it_for_future_delivery(self) -> None:
        self.begin("change")
        self.report_failure("Old failure")
        (self.repo / "old.py").write_text("value = 1\n")
        self.begin_checkout("current", "--new-scope")
        before = self.verification_state()
        reader = {
            "tool_name": "Bash",
            "tool_input": {"command": "git status --short"},
            "tool_use_id": "read",
        }
        assert self.hook("PreToolUse", **reader) == {}
        assert self.hook("PostToolUse", **reader) == {}
        assert self.hook("PostToolUse", tool_name="Bash", tool_input={"command": "git diff"}) == {}
        assert self.hook("PostToolUse", **{**reader, "tool_use_id": "missing-pre"}) == {}
        assert self.verification_state() == before
        self.hook("UserPromptSubmit", prompt="Verify all checks")

        result = self.hook("Stop", last_assistant_message="Here is the update.")

        assert result == notice("BLOCKED", f"current: BLOCKED. {PENDING}")

    def test_unpaired_observed_edit_without_begin_blocks_a_success_claim(self) -> None:
        target = self.repo / "module.py"
        target.write_text("value = 1\n")
        observed = self.hook(
            "PostToolUse", tool_name="Bash", tool_input={"command": "printf value > module.py"}
        )
        assert observed == {
            "hookSpecificOutput": {
                "hookEventName": "PostToolUse",
                "additionalContext": MISSING_BASELINE,
            }
        }
        markers = (Path(self.env["CODEX_HOME"]) / "vault-hook-state").glob("checks-*/*")
        assert [marker.read_bytes() for marker in markers] == [os.fsencode(self.repo)]
        assert target.read_text() == "value = 1\n"

        stop = self.hook("Stop", cwd=str(self.home), last_assistant_message="PASSED")

        assert stop == {
            "decision": "block",
            "reason": (
                "QUALITY-001: BLOCKED. workspace: BLOCKED. Pending (1): begin\n"
                "Run vault_check.py status in each available checkout. Reconcile findings and "
                "rerun required checks. If stopping, report BLOCKED with causes and gaps."
            ),
        }

    def test_foreign_read_claim_from_parent_checks_only_the_observed_task(self) -> None:
        self.begin("change")
        self.report_failure("Mypy failed")
        for actor, identifier in (("paired", "status"), ("post-only", "status"), ("no-id", "")):
            with self.subTest(actor=actor):
                self.assert_foreign_read_claim(actor, identifier)
        state = Path(self.env["CODEX_HOME"]) / "vault-hook-state"
        assert len(list(state.glob("active-*.json"))) == 1
        assert len(list(state.glob("checks-*/*"))) == 1

    def assert_foreign_read_claim(self, actor: str, identifier: str) -> None:
        reader = {
            "agent_id": actor,
            "tool_name": "Bash",
            "tool_use_id": identifier,
            "tool_input": {"command": "git status --short"},
        }
        if actor != "post-only":
            assert self.hook("PreToolUse", **reader) == {}
        subprocess.run(["git", "status", "--short"], cwd=self.repo, check=True)
        assert self.hook("PostToolUse", **reader) == {}
        parent = {"agent_id": actor, "cwd": str(self.home)}
        assert self.hook("SubagentStop", **parent, last_assistant_message="Review complete") == {}

        claim = self.hook("SubagentStop", **parent, last_assistant_message="PASSED")

        assert claim == notice(
            "FAILED", f"workspace: FAILED. Failures (1): Mypy failed | {PENDING}"
        )

    def test_foreign_post_only_write_blocks_parent_claim_without_granting_access(self) -> None:
        self.begin("change")
        self.report_failure("Mypy failed")
        record = next((Path(self.env["CODEX_HOME"]) / "vault-checks").glob("*.json"))
        before = record.read_bytes()
        target = self.repo / "module.py"
        target.write_text("value = 1\n")
        observed = self.hook(
            "PostToolUse",
            agent_id="writer",
            tool_name="Bash",
            tool_use_id="write",
            tool_input={"command": "printf value > module.py"},
        )
        claim = self.hook(
            "SubagentStop", agent_id="writer", cwd=str(self.home), last_assistant_message="PASSED"
        )

        assert observed == {
            "hookSpecificOutput": {
                "hookEventName": "PostToolUse",
                "additionalContext": (
                    "Missing tool observation. Confirm the task and checkout with the owner."
                ),
            }
        }
        assert claim == notice(
            "FAILED", f"workspace: FAILED. Failures (1): Mypy failed | {PENDING}"
        )
        assert record.read_bytes() == before
        assert target.read_text() == "value = 1\n"
        assert not (Path(self.env["CODEX_HOME"]) / "vault-assignments").exists()

    def test_missing_pre_with_tool_id_blocks_unbaselined_edit(self) -> None:
        target = self.repo / "module.py"
        target.write_text("value = 1\n")
        observed = self.hook(
            "PostToolUse",
            tool_name="Bash",
            tool_use_id="write",
            tool_input={"command": "printf value > module.py"},
        )
        stop = self.hook("Stop", cwd=str(self.home), last_assistant_message="PASSED")

        assert observed == {
            "hookSpecificOutput": {
                "hookEventName": "PostToolUse",
                "additionalContext": MISSING_BASELINE,
            }
        }
        assert stop == notice("BLOCKED", "workspace: BLOCKED. Pending (1): begin")
        assert target.read_text() == "value = 1\n"

    def test_dropped_post_keeps_possible_write_in_scope_after_independent_begin(self) -> None:
        self.begin("change")
        self.begin_checkout("current", "--new-scope")
        fields = {
            "tool_name": "Bash",
            "tool_use_id": "write",
            "tool_input": {"command": "printf value > module.py"},
        }
        assert self.hook("PreToolUse", **fields) == {}
        target = self.repo / "module.py"
        target.write_text("value = 1\n")

        stop = self.hook("Stop", cwd=str(self.home), last_assistant_message="PASSED")

        assert stop in shared_notices(
            "BLOCKED",
            "workspace (BLOCKED)",
            "current (BLOCKED)",
            f"Blocked (1): Outstanding tool calls require reconciliation\n{PENDING_BOTH}",
        )
        assert target.read_text() == "value = 1\n"
        assert self.hook("PostToolUse", **fields) == {}
        resumed = self.hook(
            "Stop", cwd=str(self.home), turn_id="next", last_assistant_message="PASSED"
        )
        assert resumed in shared_notices(
            "BLOCKED", "workspace (BLOCKED)", "current (BLOCKED)", PENDING_BOTH
        )

    def test_first_unrelated_turn_preserves_existing_failure_without_interrupting(self) -> None:
        self.begin("change")
        self.report_failure("Mypy failed")
        second = self.begin_checkout("old-checkout")
        second.rename(self.home / "missing")
        records = Path(self.env["CODEX_HOME"]) / "vault-checks"
        before = {path: path.read_bytes() for path in records.glob("*.json")}

        self.hook(
            "UserPromptSubmit", turn_id="dev2", prompt="Continue dev2 acceptance through the UI"
        )
        result = self.hook(
            "Stop",
            turn_id="dev2",
            last_assistant_message="The live environment still needs review.",
        )

        assert result == {}
        assert {path: path.read_bytes() for path in records.glob("*.json")} == before
        status = subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / "vault_check.py"), "status"],
            cwd=self.repo,
            env=self.env,
            capture_output=True,
            text=True,
        )
        assert status.returncode == 1
        assert json.loads(status.stdout)["outcome"] == "FAILED"

    def test_unrelated_turn_ignores_gaps_added_after_the_previous_stop(self) -> None:
        self.begin("change")
        self.report_failure("Mypy failed")
        reply = "The browser is ready for authentication."
        assert self.hook("Stop", last_assistant_message=reply).get("decision") == "block"
        self.report_failure("An older check failed")
        self.begin_checkout("old-checkout").rename(self.home / "missing")
        self.hook("UserPromptSubmit", turn_id="ui", prompt="Go to the UI. I will authenticate.")

        assert self.hook("Stop", turn_id="ui", last_assistant_message=reply) == {}

    def test_new_findings_and_edits_during_unrelated_turn_still_block(self) -> None:
        self.begin("change")
        self.report_failure("Mypy failed")
        reply = "The browser is ready."
        self.hook("UserPromptSubmit", turn_id="edit", prompt="Open the browser")
        (self.repo / "notes.md").write_text("New verification input")
        edited = self.hook("Stop", turn_id="edit", last_assistant_message=reply)
        assert edited.get("decision") == "block"
        assert "Mypy failed" in str(edited["reason"])

        self.hook("UserPromptSubmit", turn_id="failure", prompt="Open the browser")
        self.report_failure("A new check failed")
        failed = self.hook("Stop", turn_id="failure", last_assistant_message=reply)
        assert failed.get("decision") == "block"
        assert "A new check failed" in str(failed["reason"])

        self.hook("UserPromptSubmit", turn_id="blocked", prompt="Open the browser")
        subprocess.run(
            [
                sys.executable,
                "-B",
                str(SCRIPTS / "vault_check.py"),
                "report",
                "blocked",
                "--reason",
                "New missing evidence",
            ],
            cwd=self.repo,
            env=self.env,
            check=True,
            capture_output=True,
        )
        blocked = self.hook("Stop", turn_id="blocked", last_assistant_message=reply)
        assert blocked.get("decision") == "block"
        assert "New missing evidence" in str(blocked["reason"])

    def test_new_checkout_during_unrelated_turn_still_requires_verification(self) -> None:
        self.begin("change")
        self.report_failure("Mypy failed")
        self.hook("UserPromptSubmit", turn_id="ui", prompt="Open the browser")
        self.begin_checkout("new-checkout")

        result = self.hook("Stop", turn_id="ui", last_assistant_message="The browser is ready.")
        assert result.get("decision") == "block"
        assert "new-checkout (BLOCKED)" in str(result["reason"])

    def test_turn_change_back_to_an_older_warning_still_blocks(self) -> None:
        self.begin("change")
        self.report_failure("Mypy failed")
        reply = "Here is the update."
        first = self.hook("Stop", last_assistant_message=reply)
        assert first.get("decision") == "block"
        notes = self.repo / "notes.md"
        notes.write_text("Changed between turns")
        self.hook("UserPromptSubmit", turn_id="ui", prompt="Open the browser")
        notes.unlink()

        assert self.hook("Stop", turn_id="ui", last_assistant_message=reply) == first

    def test_first_turn_verification_delivery_and_success_still_block(self) -> None:
        cases = (
            ("verify all checks", "Here is the update."),
            ("Verify it", "Here is the update."),
            ("Please validate the changes", "Here is the update."),
            ("push the branch", "Here is the update."),
            ("Ship this change", "Here is the update."),
            ("Open the browser", "All mandatory checks passed."),
            ("Fix Python tests", "Here is the update."),
        )
        for index, (prompt, reply) in enumerate(cases):
            with self.subTest(prompt=prompt):
                self.env["CODEX_HOME"] = str(self.home / str(index))
                self.begin("change")
                self.report_failure("Mypy failed")
                self.hook("UserPromptSubmit", prompt=prompt)
                result = self.hook("Stop", last_assistant_message=reply)
                assert result.get("decision") == "block"
                assert "Mypy failed" in str(result["reason"])

    def test_turn_evidence_requires_matching_prompt_and_readable_state(self) -> None:
        self.begin("change")
        self.report_failure("Mypy failed")
        self.hook("UserPromptSubmit", turn_id="ui", prompt="Open the browser")
        reply = "The browser is ready."
        stale = self.hook("Stop", turn_id="other", last_assistant_message=reply)
        assert stale.get("decision") == "block"

        self.hook("UserPromptSubmit", turn_id="next", prompt="Open the browser")
        record = next((Path(self.env["CODEX_HOME"]) / "vault-checks").glob("*.json"))
        record.write_text("invalid")
        broken = self.hook("Stop", turn_id="next", last_assistant_message=reply)
        assert broken.get("decision") == "block"
        assert "Check task identity and history" in str(broken["reason"])

    def test_foreign_reader_can_finish_but_cannot_claim_success_or_edit_unassigned(self) -> None:
        self.begin("change")
        self.report_failure("Mypy failed")
        reader = {
            "session_id": "reader",
            "tool_name": "Bash",
            "tool_input": {"command": "git status --short"},
            "tool_use_id": "read",
        }
        self.hook("PreToolUse", **reader)
        subprocess.check_output(["git", "status", "--short"], cwd=self.repo)
        self.hook("PostToolUse", **reader)
        assert (
            self.hook("Stop", session_id="reader", last_assistant_message="Review complete") == {}
        )
        claim = self.hook("Stop", session_id="reader", last_assistant_message="PASSED")
        assert claim.get("decision") == "block"
        assert "Mypy failed" in str(claim["reason"])

        self.hook(
            "UserPromptSubmit", session_id="reader", turn_id="verify", prompt="verify all checks"
        )
        review = self.hook(
            "Stop", session_id="reader", turn_id="verify", last_assistant_message="Review complete"
        )
        assert review.get("decision") == "block"
        assert "Mypy failed" in str(review["reason"])

        writer = {**reader, "tool_input": {"command": "write"}, "tool_use_id": "write"}
        self.hook("PreToolUse", **writer)
        (self.repo / "other.py").write_text("value = 1\n")
        self.hook("PostToolUse", **writer)
        report = self.hook("Stop", session_id="reader", last_assistant_message="Review complete")
        assert report.get("decision") == "block"
        assert "ownership" in str(report["reason"])
        assert "Mypy failed" not in str(report["reason"])

    def test_unchanged_failure_blocks_explicit_delivery_but_allows_unrelated_questions(
        self,
    ) -> None:
        self.begin("change")
        self.report_failure("Mypy failed")
        message = "Here is the review."
        assert self.hook("Stop", last_assistant_message=message).get("decision") == "block"
        self.hook("UserPromptSubmit", turn_id="question", prompt="Why did my push fail?")
        assert self.hook("Stop", turn_id="question", last_assistant_message=message) == {}
        for turn, prompt in (("delivery", "push the branch"), ("verify", "verify all checks")):
            with self.subTest(prompt=prompt):
                self.hook("UserPromptSubmit", turn_id=turn, prompt=prompt)
                result = self.hook("Stop", turn_id=turn, last_assistant_message=message)
                assert result.get("decision") == "block"
                assert "Mypy failed" in str(result["reason"])
        assert self.hook("Stop", turn_id="later", last_assistant_message=message) == {}

    def test_success_claims_are_checked_again_after_a_notice(self) -> None:
        self.begin("change")
        self.report_failure("Mypy failed")
        first = self.hook("Stop", last_assistant_message="Here is the review.")
        assert first.get("decision") == "block"
        for message in (
            "Ready to merge",
            "All mandatory checks passed",
            "Task complete",
            "Done.",
            "Everything is green.",
        ):
            with self.subTest(message=message):
                result = self.hook("Stop", turn_id="later", last_assistant_message=message)
                assert result.get("decision") == "block"
        assert self.hook("Stop", stop_hook_active=True, last_assistant_message="Done.") == {}

    def test_neutral_reply_without_turn_id_and_negative_claim_can_finish(self) -> None:
        self.begin("change")
        self.report_failure("Mypy failed")
        first = self.hook("Stop", turn_id=None, last_assistant_message="Review complete")
        assert first.get("decision") == "block"
        assert self.hook("Stop", turn_id=None, last_assistant_message="Review complete") == {}
        assert self.hook("Stop", last_assistant_message="We are not ready to merge.") == {}

    def test_unchanged_feedback_does_not_save_prompt_or_reply_text(self) -> None:
        self.begin("change")
        self.report_failure("Private failure details")
        self.hook("UserPromptSubmit", prompt="Why did my push fail? Private request details")
        self.hook("Stop", last_assistant_message="Private reply details")
        state = Path(self.env["CODEX_HOME"]) / "vault-hook-state"
        for path in state.rglob("*"):
            if path.is_file():
                assert b"Private" not in path.read_bytes()

    def test_abbreviated_manual_reasons_can_be_reported_in_the_same_turn(self) -> None:
        cases = (
            (
                "Check ownership of shell edits outside the assigned files.",
                "Check shell edit ownership",
            ),
            (
                "Production changes observed before the test-only RED review.",
                "Edit before RED review",
            ),
        )
        for reason, label in cases:
            with self.subTest(label=label):
                self.env["CODEX_HOME"] = str(self.home / label)
                self.begin("change")
                self.report_failure(reason)
                first = self.hook("Stop", last_assistant_message="Here is the review.")
                assert first.get("decision") == "block"
                assert label in str(first["reason"])

                report = self.hook("Stop", last_assistant_message=f"FAILED: {label}")

                assert report == {}
                wrong = self.hook("Stop", last_assistant_message="FAILED: another check failed")
                assert wrong.get("decision") == "block"

    def test_existing_checkout_excluded_from_scope_remains_blocked(self) -> None:
        self.begin("change")
        self.report_failure("Mypy failed")
        original = self.repo
        self.repo = self.home / "other"
        self.repo.mkdir()
        assert (original / ".git").is_dir()

        response = self.hook("Stop", last_assistant_message="PASSED")

        assert response.get("decision") == "block"
        assert "workspace: BLOCKED" in str(response["reason"])
        assert "Checkout unavailable" in str(response["reason"])
        assert "Mypy failed" not in str(response["reason"])

    def test_unobserved_manual_failure_blocks_false_success(self) -> None:
        self.begin("change")
        subprocess.run(
            [
                sys.executable,
                "-B",
                str(SCRIPTS / "vault_check.py"),
                "report",
                "failed",
                "--reason",
                "Mypy failed",
            ],
            env=self.env,
            cwd=self.repo,
            capture_output=True,
            check=True,
        )
        result = self.hook("Stop", last_assistant_message="PASSED")
        assert result.get("decision") == "block"
        assert "Mypy failed" in str(result)
        for wrong in (
            "FAILED: unrelated issue. All mandatory checks passed.",
            "FAILED: pending CI.",
        ):
            assert self.hook("Stop", last_assistant_message=wrong).get("decision") == "block"
        assert self.hook("Stop", last_assistant_message="FAILED: Mypy failed") == {}
        assert self.hook("Stop", session_id="unrelated") == {}

    def test_late_stop_for_archived_task_does_not_report_new_task_failure(self) -> None:
        recorder = [sys.executable, "-B", str(SCRIPTS / "vault_check.py")]
        task = subprocess.check_output(
            [*recorder, "begin", "change"], env=self.env, cwd=self.repo, text=True
        ).strip()
        second_owner = dict(self.env, CODEX_THREAD_ID="two")
        subprocess.run(
            [*recorder, "begin", "change", "--replace", task],
            env=second_owner,
            cwd=self.repo,
            capture_output=True,
            check=True,
        )
        subprocess.run(
            [*recorder, "report", "failed", "--reason", "Second task failed"],
            env=second_owner,
            cwd=self.repo,
            capture_output=True,
            check=True,
        )
        archive = Path(self.env["CODEX_HOME"]) / "vault-checks" / "history" / f"{task}.json"
        archived = archive.read_bytes()

        late = self.hook("Stop", last_assistant_message="Review complete")
        current = self.hook("Stop", session_id="two", last_assistant_message="PASSED")

        assert current.get("decision") == "block"
        assert "Second task failed" in str(current["reason"])
        assert "Second task failed" not in str(late)
        assert archive.read_bytes() == archived

    def test_overlapping_owner_write_does_not_blame_reader(self) -> None:
        self.begin("change")
        writer = {
            "tool_name": "Bash",
            "tool_use_id": "owner-write",
            "tool_input": {"command": "printf value > note.txt"},
        }
        for order in ("reader-first", "writer-first"):
            with self.subTest(order=order):
                reader = {
                    "tool_name": "Bash",
                    "session_id": "reader",
                    "agent_id": "reader",
                    "tool_use_id": order,
                    "tool_input": {"command": "git status --short"},
                }
                self.hook("PreToolUse", **reader)
                subprocess.check_output(["git", "status", "--short"], cwd=self.repo)
                self.hook("PreToolUse", **writer)
                (self.repo / "note.txt").write_text(order, encoding="utf-8")
                if order == "reader-first":
                    observed = self.hook("PostToolUse", **reader)
                    self.hook("PostToolUse", **writer)
                else:
                    self.hook("PostToolUse", **writer)
                    observed = self.hook("PostToolUse", **reader)

                assert "ownership" not in str(observed)
                assert "BLOCKED" in str(self.hook("Stop"))
                assert self.hook("SubagentStop", agent_id="reader") == {}

    def test_begin_does_not_report_existing_files_as_production_changes(self) -> None:
        (self.repo / "notes.md").write_text("existing input", encoding="utf-8")
        command = f"{sys.executable} -B {SCRIPTS / 'vault_check.py'} begin fix"
        fields = {
            "tool_name": "Bash",
            "tool_input": {"command": command},
            "tool_use_id": "begin",
        }
        self.hook("PreToolUse", **fields)
        self.begin("fix")
        response = self.hook("PostToolUse", **fields)

        assert response == {}
        stop = self.hook("Stop")
        assert "BLOCKED" in str(stop)
        assert "red" in str(stop)

    def test_read_only_worker_does_not_repeat_an_unrelated_failure(self) -> None:
        self.begin("change")
        subprocess.run(
            [
                sys.executable,
                "-B",
                str(SCRIPTS / "vault_check.py"),
                "report",
                "failed",
                "--reason",
                "Sender latency exceeded budget",
            ],
            env=self.env,
            cwd=self.repo,
            capture_output=True,
            check=True,
        )
        for actor in ("reviewer", "researcher", "observer"):
            fields = {
                "tool_name": "Bash",
                "tool_input": {"command": "git status --short"},
                "tool_use_id": actor,
                "agent_id": actor,
            }
            self.hook("PreToolUse", **fields)
            subprocess.check_output(["git", "status", "--short"], cwd=self.repo)
            self.hook("PostToolUse", **fields)
            result = self.hook(
                "SubagentStop", agent_id=actor, last_assistant_message="Review complete."
            )
            assert result == {}
            claim = self.hook(
                "SubagentStop", agent_id=actor, last_assistant_message="All mandatory checks passed"
            )
            assert claim.get("decision") == "block"

        owner = self.hook("Stop", last_assistant_message="PASSED")
        assert owner.get("decision") == "block"
        assert "Sender latency exceeded budget" in str(owner["reason"])

    def test_missing_pre_tool_event_requires_owner_reconciliation(self) -> None:
        self.begin("change")
        (self.repo / "example.py").write_text("value = 1\n", encoding="utf-8")

        feedback = self.hook(
            "PostToolUse",
            tool_name="Bash",
            tool_input={"command": "write"},
            tool_use_id="missing-pre",
        )
        (self.repo / "example.py").unlink()
        owner = self.hook("Stop", last_assistant_message="PASSED")

        assert "missing" in str(feedback).lower()
        assert owner.get("decision") == "block"
        assert "missing" in str(owner["reason"]).lower()

    def test_first_confirmed_python_target_requests_missing_guidance_before_edit(self) -> None:
        self.hook("SessionStart")
        self.hook("UserPromptSubmit", prompt="Fix the failing tests")
        self.begin("change")

        first = self.patch("example.py", "value = 1")

        assert "deny" in first
        assert "Python Guidelines Context Map.md" in first
        assert self.patch("example.py", "value = 1") == "{}"

    def test_overlapping_unknown_writers_require_review_without_accusing_a_worker(self) -> None:
        self.begin("change")
        first = {
            "tool_name": "Bash",
            "tool_input": {"command": "write"},
            "tool_use_id": "first",
        }
        second = {**first, "tool_use_id": "second", "agent_id": "reviewer"}
        self.hook("PreToolUse", **first)
        self.hook("PreToolUse", **second)
        (self.repo / "shared.py").write_text("value = 1\n", encoding="utf-8")
        self.hook("PostToolUse", **second)
        self.hook("PostToolUse", **first)

        owner = self.hook("Stop")

        assert owner.get("decision") == "block"
        assert "BLOCKED" in str(owner["reason"])
        assert "reconciliation" in str(owner["reason"])
        assert "ownership of shell edits" not in str(owner["reason"])

    def test_observed_writer_restoring_a_witnessed_change_requires_review(self) -> None:
        self.begin("change")
        writer = {
            "tool_name": "Bash",
            "tool_input": {"command": "write"},
            "tool_use_id": "write",
        }
        reader = {
            "tool_name": "Bash",
            "tool_input": {"command": "git status --short"},
            "tool_use_id": "read",
            "agent_id": "reader",
        }
        self.hook("PreToolUse", **writer)
        self.hook("PreToolUse", **reader)
        target = self.repo / "example.py"
        target.write_text("value = 1\n", encoding="utf-8")
        self.hook("PostToolUse", **reader)
        target.unlink()
        self.hook("PostToolUse", **writer)

        owner = self.hook("Stop")

        assert "BLOCKED" in str(owner["reason"])
        assert "reconciliation" in str(owner["reason"])

    def test_worker_must_report_a_confirmed_out_of_scope_write(self) -> None:
        self.begin("change")
        fields = {
            "tool_name": "Bash",
            "tool_input": {"command": "printf value > other.py"},
            "tool_use_id": "write",
            "agent_id": "worker",
        }
        self.hook("PreToolUse", **fields)
        (self.repo / "other.py").write_text("value = 1\n", encoding="utf-8")
        self.hook("PostToolUse", **fields)

        worker = self.hook("SubagentStop", agent_id="worker", last_assistant_message="Done")
        parent = self.hook("Stop", last_assistant_message="PASSED")

        for outcome in (worker, parent):
            assert outcome.get("decision") == "block"
            assert "FAILED" in str(outcome["reason"])
            assert "ownership" in str(outcome["reason"])

    def test_worker_assignment_supplies_language_without_changing_parent_route(self) -> None:
        recorder = [sys.executable, "-B", str(SCRIPTS / "vault_check.py")]
        task = subprocess.check_output(
            [*recorder, "begin", "change"], cwd=self.repo, env=self.env, text=True
        ).strip()
        base = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=self.repo, text=True)
        assignment = {
            "task": task,
            "checkout": str(self.repo),
            "base": base.strip(),
            "owner": "writer",
            "files": ["example.py"],
            "exclusions": [],
            "checks": ["pytest"],
        }
        self.hook("UserPromptSubmit", prompt="Review Bash scripts")

        result = self.hook(
            "PreToolUse",
            tool_name="spawn_agent",
            tool_input={"message": "Vault-Write: " + json.dumps(assignment)},
        )

        assert "Python Guidelines Context Map.md" in str(result)
        assert "Bash Guidelines Context Map.md" not in str(result)
        current = self.hook("SessionStart")
        assert "Bash Guidelines Context Map.md" in str(current)
        assert "Python Guidelines Context Map.md" not in str(current)

    def test_read_only_worker_does_not_inherit_parent_failures(self) -> None:
        self.begin("change")
        (self.repo / "example.py").write_text("def bad(x): pass\n", encoding="utf-8")
        self.hook("PostToolUse", tool_name="Bash", tool_input={"command": "write"})
        assert self.hook("SubagentStop", agent_id="researcher") == {}
        assert self.hook("Stop", turn_id="later").get("decision") == "block"

    def test_shell_outside_assignment_reaches_parent(self) -> None:
        self.begin("change")
        event = {
            "tool_name": "Bash",
            "tool_input": {"command": "write"},
            "tool_use_id": "worker-call",
            "session_id": "worker",
        }
        self.hook("PreToolUse", **event)
        (self.repo / "outside.py").write_text("value = 1\n", encoding="utf-8")
        result = self.hook("PostToolUse", **event)
        assert "ownership" in str(result)
        assert "FAILED" in str(self.hook("Stop"))

    def test_registered_owner_cannot_move_a_python_file_outside_scope(self) -> None:
        self.begin("change")
        path = self.home / "outside.txt"
        command = (
            "*** Begin Patch\n*** Update File: old.py\n"
            f"*** Move to: {path}\n@@\n-x = 1\n+x = 2\n*** End Patch\n"
        )
        result = self.hook("PreToolUse", tool_name="apply_patch", tool_input={"command": command})
        assert "deny" in str(result)

    def test_followup_replays_rules_and_never_stores_prompt(self) -> None:
        self.hook("UserPromptSubmit", prompt="Fix Python tests. private-value-438")
        self.hook("UserPromptSubmit", turn_id="two", prompt="Continue with the same fix")
        child = self.hook("SubagentStart", turn_id="two", agent_id="child")
        assert "Test Quality Rubric" in str(child)
        assert "private-value-438" not in str(child)
        self.hook("UserPromptSubmit", turn_id="three", prompt="Hello")
        assert "Test Quality Rubric" not in str(self.hook("SessionStart"))

    def test_a_failure_survives_turn_change_and_incorrect_blocker(self) -> None:
        self.begin("change")
        (self.repo / "example.py").write_text("def f(x): pass\n", encoding="utf-8")
        self.hook("PostToolUse", tool_name="Bash", tool_input={"command": "write"})
        for message in ("PASSED", "BLOCKED: pending CI.", "FAILED: all checks passed"):
            stop = self.hook("Stop", turn_id="next", last_assistant_message=message)
            assert stop.get("decision") == "block"
            assert "FAILED" in str(stop["reason"])
        assert self.hook("Stop", turn_id="next", stop_hook_active=True) == {}

    def test_fresh_session_cannot_edit_with_another_tasks_record(self) -> None:
        self.begin("change")
        command = "*** Begin Patch\n*** Add File: foo.py\n+x = 1\n*** End Patch\n"
        response = self.hook(
            "PreToolUse", session_id="two", tool_name="apply_patch", tool_input={"command": command}
        )
        assert "deny" in str(response)

    def test_routing_and_scope(self) -> None:
        assert self.hook("SessionStart", cwd=str(self.home)) == {}
        assert "Python Guidelines" in str(self.hook("UserPromptSubmit", prompt="Fix Python tests"))
        assert "Workflow and Quality" in str(self.hook("SubagentStart"))
        assert self.hook("Stop") == {}

    def test_mandatory_gate_reaches_session_prompt_and_child(self) -> None:
        events: tuple[tuple[str, dict[str, str]], ...] = (
            ("SessionStart", {}),
            ("UserPromptSubmit", {"prompt": "Fix Python tests"}),
            ("SubagentStart", {}),
        )
        for event, fields in events:
            with self.subTest(event=event):
                guidance = str(self.hook(event, **fields))
                assert "mandatory" in guidance
                rule = "Never use comments to suppress type-checker or linter diagnostics."
                assert rule in guidance
                assert "BLOCKED" in guidance

    def test_readability_review_is_advisory_but_third_handler_blocks(self) -> None:
        self.begin("change")
        source = "def run() -> None:\n" + "    total = price + tax\n" * 6
        assert self.patch("example.py", source.strip().replace("\n", "\n+")) == "{}"
        (self.repo / "example.py").write_text(source, encoding="utf-8")
        review = self.hook("PostToolUse", tool_name="Bash", tool_input={"command": "write"})
        assert "PY-READ-001" in str(review)
        assert "PY-READ-001" not in str(self.hook("Stop"))
        nested = """try:
    try:
        try: read()
        except KeyError: raise
    except ValueError: raise
except OSError: raise"""
        assert "PY-NEST-001" in self.patch("other.py", nested.replace("\n", "\n+"))

    def test_post_edit_review_covers_complex_raises_and_redundant_else(self) -> None:
        self.begin("change")
        source = """def load(active: bool) -> int:
    if not active:
        raise InactiveError(
            user_id=user.id,
            reason="locked",
        )
    else:
        return 1
"""
        (self.repo / "example.py").write_text(source, encoding="utf-8")
        review = str(self.hook("PostToolUse", tool_name="Bash", tool_input={"command": "write"}))
        assert "raise_if_" in review
        assert "else" in review

    def test_multiple_advisories_cannot_crowd_out_a_blocker(self) -> None:
        self.begin("change")
        source = "".join(
            f"def load_{index}() -> None:\n" + "    total = price + tax\n" * 6 for index in range(8)
        )
        path = self.repo / "example.py"
        path.write_text(source + "def finish(): pass\n", encoding="utf-8")
        response = str(self.hook("PostToolUse", tool_name="Bash", tool_input={"command": "write"}))
        assert response.index("PY-TYPES-001") < response.index("PY-READ-001")
        assert "PY-TYPES-001" in str(self.hook("Stop"))
        assert "PY-READ-001" not in str(self.hook("Stop"))

    def test_production_patch_requires_checkpoint_for_fix(self) -> None:
        assert "begin" in self.patch("example.py", "x = 1")
        self.begin("fix")
        assert "FIX-RED-001" in self.patch("example.py", "x = 1")
        assert self.patch("tests/test_example.py", "def test_value() -> None: pass") == "{}"

    def test_reject_invalid_allow_clean(self) -> None:
        self.begin("change")
        assert "PY-TYPES-001" in self.patch("example.py", "def run(x): pass")
        assert self.patch("example.py", "def run(x: int) -> None: pass") == "{}"
        assert self.patch("readme.md", "def run(x): pass") == "{}"

    def test_detect_shell_edits_and_bound_retries(self) -> None:
        self.begin("feature")
        (self.repo / "example.py").write_text("def f(x): pass\n", encoding="utf-8")
        response = self.hook("PostToolUse", tool_name="Bash", tool_input={"command": "write"})
        assert "PY-TYPES-001" in str(response)
        assert self.hook("Stop").get("decision") == "block"
        assert self.hook("Stop", stop_hook_active=True) == {}
        assert self.hook("Stop", turn_id="next").get("decision") == "block"
        assert self.hook("Stop", session_id="unrelated") == {}
        wrong = self.hook("Stop", last_assistant_message="Blocked: missing mutation runner.")
        assert wrong.get("decision") == "block"
        assert (
            self.hook("Stop", last_assistant_message="FAILED: missing annotation in example.py")
            == {}
        )

    def test_config_only_edit_requires_current_verification(self) -> None:
        self.begin("change")
        for call_id in (None, "config"):
            with self.subTest(call_id=call_id):
                self.observe_config_edit(call_id)

    def observe_config_edit(self, call_id: str | None) -> None:
        fields = {
            "tool_name": "Bash",
            "tool_input": {"command": "edit pyproject.toml"},
            "tool_use_id": call_id,
            "turn_id": call_id or "no-tool-id",
        }
        assert self.hook("PreToolUse", **fields) == {}
        length = 96 if call_id else 88
        (self.repo / "pyproject.toml").write_text(f"[tool.ruff]\nline-length = {length}\n")
        self.hook("PostToolUse", **fields)
        self.assert_config_verification_pending(fields["turn_id"])

    def assert_config_verification_pending(self, turn_id: object) -> None:
        for event in ("Stop", "SubagentStop"):
            with self.subTest(event=event):
                stop = self.hook(
                    event,
                    turn_id=turn_id,
                    last_assistant_message="PASSED: All checks passed.",
                )
                assert stop["decision"] == "block"
                assert "BLOCKED" in str(stop["reason"])
                assert "basedpyright" in str(stop["reason"])
        message = "BLOCKED: Required checks have no current evidence."
        assert self.hook("Stop", turn_id=turn_id, last_assistant_message=message) == {}

    def test_only_explicit_failure_report_allows_turn_to_end(self) -> None:
        self.begin("change")
        (self.repo / "example.py").write_text("def f(x): pass\n", encoding="utf-8")
        self.hook("PostToolUse", tool_name="Bash", tool_input={"command": "write"})
        for message in (
            "PASSED: Done.\nBlocked tests are documented below.",
            "Incomplete explanation, but the task passed.",
            "FAILED:",
        ):
            with self.subTest(message=message):
                stop = self.hook("Stop", last_assistant_message=message)
                assert stop["decision"] == "block"
                assert "PY-TYPES-001" in str(stop["reason"])
        assert (
            self.hook("Stop", last_assistant_message="FAILED: Missing annotation in example.py.")
            == {}
        )

    def test_do_not_report_existing_worktree_debt_as_new(self) -> None:
        target = self.repo / "pending.py"
        target.write_text("def old(x): pass\n", encoding="utf-8")
        self.begin("change")
        target.write_text("def old(x): pass\nnew = 1\n", encoding="utf-8")
        args = {"tool_name": "Bash", "tool_input": {"command": "write"}}
        assert self.hook("PostToolUse", **args) == {}
        assert "PY-TYPES-001" not in str(self.hook("Stop"))
        target.write_text("def old(x): pass\ndef new(x): pass\n", encoding="utf-8")
        assert "PY-TYPES-001" in str(self.hook("PostToolUse", **args))

    def test_child_receives_only_resolved_routes(self) -> None:
        self.hook("UserPromptSubmit", prompt="Fix Python tests. Sample private string AB789.")
        child = str(self.hook("SubagentStart"))
        assert "Typing and DTO Contracts" in child
        assert "AB789" not in child
        self.hook("UserPromptSubmit", prompt="Hello")
        assert "Typing and DTO Contracts" not in str(self.hook("SubagentStart"))

    def test_shell_without_baseline_and_read_only_command(self) -> None:
        args = {
            "tool_name": "Bash",
            "tool_input": {"command": "ignored"},
            "tool_use_id": "42",
        }
        self.hook("PreToolUse", **args)
        assert self.hook("PostToolUse", **args) == {}
        assert self.hook("Stop") == {}
        self.hook("PreToolUse", **args)
        (self.repo / "file.py").write_text("def f(x): pass", encoding="utf8")
        assert "Missing pre-edit" in str(self.hook("PostToolUse", **args))
        assert self.hook("SubagentStop").get("decision") == "block"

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
        assert "PY-TYPES-001" in str(self.hook("PostToolUse", **args))
        self.hook("PreToolUse", **args)
        target.write_text("def good(x: int) -> None: pass", encoding="utf8")
        assert self.hook("PostToolUse", **args) == {}
        response = str(self.hook("Stop"))
        assert "PY-TYPES-001" not in response
        assert "basedpyright" in response

    def test_refuses_obvious_check_result_masking(self) -> None:
        for command in (
            "pytest -q || true",
            "uv run --locked pytest || :",
            "python3 -m pytest || exit 0",
            "ruff check --exit-zero .",
        ):
            with self.subTest(command=command):
                result = self.hook("PreToolUse", tool_name="Bash", tool_input={"command": command})
                assert "deny" in str(result)
                assert "mandatory" in str(result)
        for command in (
            "pytest -q",
            "pytest || exit $?",
            "pytest && true",
            "command -v pytest || true",
            "echo 'pytest || true'",
        ):
            with self.subTest(command=command):
                assert (
                    self.hook("PreToolUse", tool_name="Bash", tool_input={"command": command}) == {}
                )

    def test_review_actions(self) -> None:
        for cmd in [
            "gh pr merge 1",
            "glab mr approve 33",
            "git push -o merge_request.auto_merge",
        ]:
            result = self.hook("PreToolUse", tool_name="Bash", tool_input={"command": cmd})
            assert "HUMAN-MERGE-001" in str(result)
        for cmd in [
            "gh pr create",
            "git push -u origin feature",
            "echo 'gh pr merge 1'",
        ]:
            assert self.hook("PreToolUse", tool_name="Bash", tool_input={"command": cmd}) == {}


if __name__ == "__main__":
    unittest.main()
