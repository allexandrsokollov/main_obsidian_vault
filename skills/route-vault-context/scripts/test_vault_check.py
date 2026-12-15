from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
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
        self.enterContext(
            patch.dict(os.environ, {"CODEX_HOME": sandbox, "PYTHONPATH": ""})
        )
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
        self.assertEqual(checks.pending(self.root), ["begin"])
        self.assertEqual(checks.changed(self.root), [])
        self.assertEqual(self.cli("begin", "fix"), 0)
        token = checks.token(self.root)
        self.test_file.write_text(
            "from counter import value\ndef test_value() -> None:\n    assert value == 15\n"
        )
        self.assertEqual(self.cli("run", "red", "--", *self.pytest), 0)
        self.assertNotIn("red", checks.pending(self.root))
        self.source.write_text("value = 15\n")
        self.assertCountEqual(checks.changed(self.root), [self.source, self.test_file])
        self.assertNotEqual(self.cli("run", "test", "--", *self.pytest[:-1]), 0)
        self.assertEqual(self.cli("run", "test", "--", *self.pytest), 0)
        self.assertNotIn("test", checks.pending(self.root))
        self.git("add", ".")
        self.git("commit", "-qm", "fix")
        self.assertNotIn("test", checks.pending(self.root))
        Path("uv.lock").write_text("revision = 1\n")
        self.assertIn("test", checks.pending(self.root))
        self.test_file.write_text(
            self.test_file.read_text() + "# Explain the boundary.\n"
        )
        self.assertNotIn("red", checks.pending(self.root))
        self.assertIn("review changed RED test", checks.pending(self.root))
        self.assertIn("test", checks.pending(self.root))
        review = ("review", "red-test", "--reason")
        self.assertNotEqual(self.cli(*review, "   "), 0)
        self.assertIn("review changed RED test", checks.pending(self.root))
        self.assertEqual(
            self.cli(
                *review, "Only added a comment. The failing assertion is unchanged."
            ),
            0,
        )
        self.assertNotIn("review changed RED test", checks.pending(self.root))
        self.assertIn("test", checks.pending(self.root))
        self.assertEqual(self.cli("run", "test", "--", *self.pytest), 0)
        self.assertNotIn("test", checks.pending(self.root))
        self.test_file.write_text(self.test_file.read_text().replace("== 15", ">= 0"))
        self.assertIn("review changed RED test", checks.pending(self.root))
        self.assertIn("test", checks.pending(self.root))
        self.assertEqual(self.cli("begin", "change"), 0)
        self.assertNotEqual(token, checks.token(self.root))

    def test_unborn_checkout_and_malformed_record(self) -> None:
        child = self.root / "empty"
        child.mkdir()
        with contextlib.chdir(child):
            self.git("init", "-q")
            self.assertEqual(self.cli("begin", "change"), 0)
            self.assertEqual(checks.base(child), "")
            self.assertEqual(checks.token(child.parent), "")
            self.assertIn("test", checks.pending(child))
        self.assertEqual(self.cli("begin", "change"), 0)
        self.assertRegex(checks.base(self.root), r"^[a-f0-9]{40,64}$")
        for receipt in (self.root.parent / "vault-checks").glob("*.json"):
            receipt.write_text("bad state")
        self.assertEqual(checks.base(self.root), "")
        self.assertEqual(checks.pending(self.root), ["verification unavailable"])

    @unittest.skipUnless(importlib.util.find_spec("pytest"), "requires pytest")
    def test_collection_error_and_production_delta_do_not_count(self) -> None:
        self.cli("begin", "fix")
        self.test_file.write_text("from nonexistent_for_vault_tests import widget\n")
        self.assertNotEqual(self.cli("run", "red", "--", *self.pytest), 0)
        self.test_file.write_text("def test_value() -> None:\n    assert False\n")
        self.source.write_text("value = 20\n")
        self.assertNotEqual(self.cli("run", "red", "--", *self.pytest), 0)
        self.assertIn("red", checks.pending(self.root))

    def test_serial_writes_and_stale_results(self) -> None:
        self.assertEqual(self.cli("begin", "change"), 0)

        def modify_tree(argv: list[str]) -> tuple[int, str]:
            self.assertEqual(argv, ["mypy", "."])
            self.assertNotEqual(self.cli("begin", "feature"), 0)
            self.source.write_text("value=3\n")
            return (0, "Success")

        with patch.object(checks, "_run_tool", side_effect=modify_tree):
            self.assertNotEqual(self.cli("run", "mypy", "--", "mypy", "."), 0)
        self.assertIn("mypy", checks.pending(self.root))
        self.assertEqual(checks.changed(self.root), [self.source])
        self.assertNotIn("mutation", checks.pending(self.root))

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
                self.assertNotEqual(self.cli("run", gate, "--", *command.split()), 0)
                self.assertIn(gate, checks.pending(self.root))

    def test_feature_requires_tests_before_mutation_and_separate_review(self) -> None:
        self.cli("begin", "feature")
        self.assertNotEqual(self.cli("run", "mutation", "--", "make", "mutation"), 0)
        self.test_file.write_text(
            "import unittest\nclass Example(unittest.TestCase):\n    def test_x(self) -> None:\n        self.assertTrue(True)\n"
        )
        self.assertEqual(
            self.cli("run", "test", "--", sys.executable, "-m", "unittest", "discover"),
            0,
        )
        self.assertNotIn("test", checks.pending(self.root))
        with patch.object(checks, "_run_tool", return_value=(0, "")):
            self.assertEqual(self.cli("run", "mutation", "--", "make", "mutation"), 0)
            self.assertIn("review mutation results", checks.pending(self.root))
            review = ("review", "mutation", "--reason")
            self.assertNotEqual(self.cli(*review, "   "), 0)
            self.assertIn("review mutation results", checks.pending(self.root))
            reason = "Reviewed counter mutations. Both were killed by test_x."
            self.assertEqual(self.cli(*review, reason), 0)
            self.assertNotIn("review mutation results", checks.pending(self.root))
            self.assertNotIn("mutation", checks.pending(self.root))
            self.assertEqual(self.cli("run", "mutation", "--", "make", "mutation"), 0)
            self.assertIn("review mutation results", checks.pending(self.root))
            self.source.write_text("value = 12\n")
            self.assertNotEqual(self.cli(*review, reason), 0)
            self.assertIn("mutation", checks.pending(self.root))

    def test_static_result_requires_unchanged_tree_and_successful_exit(self) -> None:
        self.cli("begin", "change")
        with patch.object(checks, "_run_tool", return_value=(0, "")):
            self.assertEqual(
                self.cli(
                    "run", "format", "--", "uv", "run", "ruff", "format", "--check", "."
                ),
                0,
            )
        self.assertNotIn("format", checks.pending(self.root))
        with patch.object(checks, "_run_tool", return_value=(1, "")):
            self.assertNotEqual(
                self.cli("run", "format", "--", "ruff", "format", "--check", "."), 0
            )
        self.assertIn("format", checks.pending(self.root))
