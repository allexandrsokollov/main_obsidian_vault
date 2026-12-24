"""Exercise the public installer against isolated fake vaults and homes."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


class InstallerTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve() / "owner's vault"
        self.home = root / "codex home"
        self.home.mkdir(parents=True)
        self.scope = root / "my project"
        self.scope.mkdir()
        self.vault = root / "vault"
        self.installer = self.vault / "policies/install.py"
        self.installer.parent.mkdir(parents=True)
        shutil.copyfile(Path(__file__).with_name("install.py"), self.installer)
        self.source = self.vault / "skills/route-vault-context"
        self.target = self.home / "skills/route-vault-context"
        self.config = self.home / "hooks.json"
        self.hook = Path("scripts/vault_hooks.py")
        (self.source / "agents").mkdir(parents=True)
        (self.source / "scripts").mkdir()
        (self.source / "SKILL.md").write_text("skill")
        (self.source / "agents/openai.yaml").write_text("name: example")
        (self.source / self.hook).write_text(
            "import json, sys\nprint(json.dumps([sys.flags.isolated, *sys.argv[1:]]))"
        )

    def run_cli(self, *args: str, expected: int = 0) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(
            [sys.executable, "-B", str(self.installer), *args],
            env={**os.environ, "CODEX_HOME": str(self.home)},
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == expected, result.stderr
        return result

    def test_install_upgrade_and_remove_preserve_foreign_hooks(self) -> None:
        other = {"hooks": [{"type": "command", "command": "other"}]}
        prior = {"description": "mine", "hooks": {"Stop": [other], "SubagentStop": []}}
        self.config.write_text(json.dumps(prior))
        settings = self.home / "config.toml"
        settings.write_text("# unchanged")
        args = ("--scope", str(self.scope), "--scope", str(self.vault))
        self.run_cli(*args)
        original = self.config.read_bytes()
        self.run_cli(*args)
        assert original == self.config.read_bytes()
        groups = json.loads(original)["hooks"]
        assert set(groups) == {
            "SessionStart",
            "SubagentStart",
            "UserPromptSubmit",
            "Stop",
            "SubagentStop",
            "PreToolUse",
            "PostToolUse",
        }
        assert groups["Stop"][0] == other
        for event, group in groups.items():
            if event == "PreToolUse":
                assert group[-1]["matcher"] == "^(Bash|apply_patch|spawn_agent|Agent)$"
            if event == "PostToolUse":
                assert group[-1]["matcher"] == "^(Bash|apply_patch)$"
            assert group[-1]["hooks"][0]["timeout"] == 10
        command = groups["Stop"][-1]["hooks"][0]["command"]
        (self.source / self.hook).write_text("raise SystemExit(1)")
        result = subprocess.run(
            ["/bin/sh", "-c", command],
            capture_output=True,
            text=True,
            check=True,
        )
        assert json.loads(result.stdout) == [1, "--vault", str(self.vault.resolve()), *args]
        self.run_cli(*args)
        updated = json.loads(self.config.read_text())["hooks"]["Stop"][-1]["hooks"][0]["command"]
        assert command != updated
        assert re.search(r"^VAULT_HOOK_REVISION=[0-9a-f]{64} ", updated)
        assert (self.target / self.hook).read_text() == "raise SystemExit(1)"
        self.run_cli("--uninstall")
        assert json.loads(self.config.read_text()) == prior
        assert settings.read_text() == "# unchanged"
        assert not self.target.exists()

    def test_upgrade_preserves_legacy_hook_position_and_enables_agent_preflight(self) -> None:
        args = ("--scope", str(self.scope))
        self.run_cli(*args)
        manifest = self.target / ".vault-policy-install.json"
        saved = json.loads(manifest.read_bytes())
        saved.pop("preflight_matcher", None)
        manifest.write_text(json.dumps(saved))
        config = json.loads(self.config.read_bytes())
        hooks = config["hooks"]
        legacy = hooks["PreToolUse"][0]
        legacy["matcher"] = "^(Bash|apply_patch)$"
        other = {"matcher": "Read", "hooks": [{"type": "command", "command": "other"}]}
        hooks["PreToolUse"].append(other)
        self.config.write_text(json.dumps(config))

        self.run_cli(*args)
        upgraded = self.config.read_bytes()
        current = json.loads(upgraded)["hooks"]
        assert current["PreToolUse"][0]["matcher"] == "^(Bash|apply_patch|spawn_agent|Agent)$"
        assert current["PreToolUse"][1:] == [other]
        assert current["PostToolUse"] == hooks["PostToolUse"]
        self.run_cli(*args)
        assert self.config.read_bytes() == upgraded
        self.run_cli("--uninstall")
        assert json.loads(self.config.read_bytes()) == {"hooks": {"PreToolUse": [other]}}

    def test_refuses_downgraded_or_duplicate_agent_preflight(self) -> None:
        args = ("--scope", str(self.scope))
        self.run_cli(*args)
        saved = self.config.read_bytes()
        manifest = self.target / ".vault-policy-install.json"
        original = manifest.read_bytes()
        for variant in ("downgrade", "duplicate"):
            with self.subTest(variant=variant):
                config = json.loads(saved)
                groups = config["hooks"]["PreToolUse"]
                legacy = {**groups[0], "matcher": "^(Bash|apply_patch)$"}
                if variant == "downgrade":
                    groups[0] = legacy
                else:
                    groups.append(legacy)
                self.config.write_text(json.dumps(config))
                edited = self.config.read_bytes()
                result = self.run_cli(*args, expected=2)
                assert "Missing, duplicated or edited vault hook for PreToolUse" in result.stderr
                assert self.config.read_bytes() == edited
                assert manifest.read_bytes() == original

    def test_uninstall_preserves_new_user_entries_and_refuses_local_skill_changes(
        self,
    ) -> None:
        self.run_cli("--scope", str(self.scope))
        loaded = json.loads(self.config.read_text())
        loaded["hooks"]["Interrupt"] = [{"hooks": [{"type": "command", "command": "other"}]}]
        self.config.write_text(json.dumps(loaded))
        local = self.target / "SKILL.md"
        local.write_text("local change")
        self.run_cli("--scope", str(self.scope), expected=2)
        self.run_cli("--uninstall", expected=2)
        assert local.read_text() == "local change"
        assert json.loads(self.config.read_text()) == loaded
        local.write_text("skill")
        self.run_cli("--uninstall")
        assert json.loads(self.config.read_text()) == {
            "hooks": {"Interrupt": loaded["hooks"]["Interrupt"]}
        }

    def test_upgrade_keeps_user_hook_order_and_detects_manual_edits(self) -> None:
        self.run_cli("--scope", str(self.scope))
        loaded = json.loads(self.config.read_text())
        other = {"hooks": [{"type": "command", "command": "other"}]}
        loaded["hooks"]["Stop"].append(other)
        self.config.write_text(json.dumps(loaded))
        self.run_cli("--scope", str(self.vault))
        upgraded = json.loads(self.config.read_text())
        assert upgraded["hooks"]["Stop"][-1] == other
        upgraded["hooks"]["Stop"][0]["hooks"][0]["timeout"] = 12
        self.config.write_text(json.dumps(upgraded))
        self.run_cli("--uninstall", expected=2)
        assert json.loads(self.config.read_text()) == upgraded
        assert (self.target / self.hook).is_file()

    def test_symlink_config_is_untouched(self) -> None:
        original = self.home / "other.json"
        original.write_text("{}")
        self.config.symlink_to(original)
        self.run_cli("--scope", str(self.scope), expected=2)
        assert original.read_text() == "{}"
        assert self.config.is_symlink()
        assert not self.target.exists()

    def test_fresh_uninstall_removes_owned_config(self) -> None:
        self.run_cli("--scope", str(self.scope))
        self.run_cli("--uninstall")
        assert not self.config.exists()
        self.run_cli("--uninstall")

    def test_ambiguous_or_invalid_input_leaves_existing_files_untouched(self) -> None:
        for args in [(), ("--scope", "."), ("--scope", "/")]:
            self.run_cli(*args, expected=2)
        for invalid in ["{", '{"hooks": {}, "hooks": {}}', '{"hooks":{"Stop":{}}}']:
            self.config.write_text(invalid)
            self.run_cli("--scope", str(self.scope), expected=2)
            assert self.config.read_text() == invalid
            assert not self.target.exists()
        self.config.write_text("{}")
        self.target.mkdir(parents=True)
        (self.target / "keep").write_text("mine")
        self.run_cli("--scope", str(self.scope), expected=2)
        assert (self.target / "keep").read_text() == "mine"
        assert self.config.read_text() == "{}"


if __name__ == "__main__":
    unittest.main()
