from __future__ import annotations

import contextlib
import importlib.util
import io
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
