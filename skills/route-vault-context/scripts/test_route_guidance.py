"""Exercise task and actor boundaries with the same routes used by live hooks."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from route_guidance import (
    assignment_guidance,
    guidance,
    policy_baseline,
    policy_fingerprints,
    target_guidance,
)
from task_routes import replay
from vault_core import MAP_FILES

VAULT = Path(__file__).resolve().parents[3]


class RouteGuidanceTests(unittest.TestCase):
    def setUp(self) -> None:
        home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {"CODEX_HOME": str(home)}))
        self.root = home / "repo"
        self.directory = home / "vault-hook-state"
        key = hashlib.sha256(b"owner").hexdigest()
        self.session = self.directory / ("route-" + key)

    def test_compact_followup_replays_full_guidance_after_compaction(self) -> None:
        first = guidance(VAULT, self.session, "owner", self.root, "UserPromptSubmit", "Fix Python")
        repeat = guidance(VAULT, self.session, "owner", self.root, "UserPromptSubmit", "continue")
        resume = guidance(VAULT, self.session, "owner", self.root, "SessionStart")

        assert MAP_FILES["python"] in first
        assert "Routing grants no permission." in repeat
        assert len(repeat) < len(first) / 2
        assert resume == first
        assert replay(VAULT, self.session) == first

    def test_new_checkout_cannot_reuse_previous_task_route(self) -> None:
        guidance(VAULT, self.session, "owner", self.root, "UserPromptSubmit", "Fix Python")

        changed = guidance(VAULT, self.session, "owner", self.root / "other", "SessionStart")

        assert changed == ""
        assert replay(VAULT, self.session) == ""

    def test_child_cannot_inherit_a_different_checkout_or_task(self) -> None:
        guidance(VAULT, self.session, "owner", self.root, "UserPromptSubmit", "Fix Python", "a")

        for root, task in ((self.root / "other", "a"), (self.root, "b")):
            with self.subTest(root=root, task=task):
                child = guidance(VAULT, self.session, "worker", root, "SubagentStart", task=task)
                assert child == ""

        assert MAP_FILES["python"] in replay(VAULT, self.session)

    def test_resume_compacts_only_an_unchanged_route(self) -> None:
        first = guidance(VAULT, self.session, "owner", self.root, "UserPromptSubmit", "Fix Python")

        resumed = guidance(VAULT, self.session, "owner", self.root, "SessionStart", resume=True)
        compacted = guidance(VAULT, self.session, "owner", self.root, "SessionStart")

        assert "Routing grants no permission." in resumed
        assert len(resumed) < len(first) / 2
        assert compacted == first

    def test_new_task_in_same_checkout_discards_old_route(self) -> None:
        guidance(VAULT, self.session, "owner", self.root, "UserPromptSubmit", "Fix Python", "a")

        changed = guidance(VAULT, self.session, "owner", self.root, "SessionStart", task="b")

        assert changed == ""
        assert replay(VAULT, self.session) == ""

    def test_begin_preserves_guidance_for_the_same_checkout(self) -> None:
        first = guidance(VAULT, self.session, "owner", self.root, "UserPromptSubmit", "Fix Python")

        target = target_guidance(
            VAULT, self.session, "owner", self.root, (Path("new.py"),), task="a"
        )

        assert target == ""
        assert replay(VAULT, self.session) == first

    def test_child_routes_are_isolated_from_parent_and_sibling(self) -> None:
        original = guidance(
            VAULT, self.session, "owner", self.root, "UserPromptSubmit", "Fix Python"
        )
        child = guidance(VAULT, self.session, "worker", self.root, "SubagentStart")
        corrected = guidance(
            VAULT, self.session, "worker", self.root, "UserPromptSubmit", "Review Bash"
        )

        assert child == original
        assert MAP_FILES["bash"] in corrected
        assert MAP_FILES["python"] not in corrected
        assert replay(VAULT, self.session) == original
        assert guidance(VAULT, self.session, "sibling", self.root, "SubagentStart") == original

    def test_first_confirmed_paths_supply_both_maps_once(self) -> None:
        guidance(VAULT, self.session, "owner", self.root, "SessionStart")
        guidance(
            VAULT, self.session, "owner", self.root, "UserPromptSubmit", "Fix the failing tests"
        )
        paths = (Path("code.py"), Path("helpers.pyi"), Path("build.sh"))

        first = target_guidance(VAULT, self.session, "owner", self.root, paths)
        repeat = target_guidance(VAULT, self.session, "owner", self.root, paths)

        assert first.count(MAP_FILES["python"]) == 1
        assert first.count(MAP_FILES["bash"]) == 1
        assert "Routing grants no permission." in first
        assert repeat == ""
        stored = replay(VAULT, self.session)
        assert "10 Core/Workflow and Quality Gates.md" in stored
        assert MAP_FILES["python"] in stored
        assert MAP_FILES["bash"] in stored
        assert "code.py" not in self.session.read_text(encoding="utf-8")

    def test_unrelated_files_do_not_trigger_language_guidance(self) -> None:
        guidance(VAULT, self.session, "owner", self.root, "SessionStart")
        for path in (Path("../outside.py"), Path("notes.md"), Path("react.tsx")):
            with self.subTest(path=path):
                assert target_guidance(VAULT, self.session, "owner", self.root, (path,)) == ""
                assert replay(VAULT, self.session) == ""

    def test_assignment_preview_is_scoped_and_does_not_modify_parent(self) -> None:
        original = guidance(
            VAULT, self.session, "owner", self.root, "UserPromptSubmit", "Review Bash"
        )
        paths = (Path("handlers.py"), Path("../outside.sh"))

        preview = assignment_guidance(VAULT, self.root, paths)

        assert MAP_FILES["python"] in preview
        assert MAP_FILES["bash"] not in preview
        assert "Routing grants no permission." in preview
        assert assignment_guidance(VAULT, self.root, (Path("notes.md"),)) == ""
        assert replay(VAULT, self.session) == original

    def test_assignment_supplies_missing_guidance_before_a_patch(self) -> None:
        guidance(VAULT, self.session, "owner", self.root, "UserPromptSubmit", "Review Bash")
        paths = (Path("module.py"),)
        assigned = target_guidance(VAULT, self.session, "worker", self.root, paths, assigned=True)

        assert MAP_FILES["python"] in assigned
        assert "10 Core/Workflow and Quality Gates.md" in assigned
        assert target_guidance(VAULT, self.session, "worker", self.root, paths) == ""
        assert MAP_FILES["python"] not in replay(VAULT, self.session)

    def test_review_hashes_include_only_the_selected_task_and_checkout(self) -> None:
        baseline = policy_baseline(VAULT)
        guidance(VAULT, self.session, "owner", self.root, "UserPromptSubmit", "Push", "a")
        guidance(VAULT, self.session, "worker", self.root, "UserPromptSubmit", "Review Bash", "a")

        selected = policy_fingerprints(VAULT, "owner", self.root, "a")

        assert selected[MAP_FILES["python"]] == baseline[MAP_FILES["python"]]
        assert "10 Core/Git and Review.md" in selected
        assert "30 Playbooks/Codex Instruction Strategy.md#Merge-request descriptions" in selected
        assert policy_fingerprints(VAULT, "owner", self.root, "b") == baseline
        assert MAP_FILES["bash"] in selected
        assert MAP_FILES["bash"] not in replay(VAULT, self.session)
        assert policy_fingerprints(VAULT, "owner", self.root / "other", "a") == baseline

    def test_new_policy_text_changes_review_hash_and_refreshes_guidance(self) -> None:
        vault = self.directory.parent / "vault"
        for name in ("00 Maps", "10 Core", "20 Frameworks", "30 Playbooks", "90 Sources"):
            copytree(VAULT / name, vault / name)
        guidance(vault, self.session, "owner", self.root, "UserPromptSubmit", "Push", "task")
        before = policy_fingerprints(vault, "owner", self.root, "task")
        path = vault / "10 Core/Git and Review.md"
        path.write_text(
            path.read_text(encoding="utf-8") + "\nNew review guidance.\n", encoding="utf-8"
        )

        updated = guidance(
            vault, self.session, "owner", self.root, "UserPromptSubmit", "continue", "task"
        )
        after = policy_fingerprints(vault, "owner", self.root, "task")

        assert MAP_FILES["delivery"] in updated
        assert after["10 Core/Git and Review.md"] != before["10 Core/Git and Review.md"]
        assert after[MAP_FILES["python"]] == before[MAP_FILES["python"]]
