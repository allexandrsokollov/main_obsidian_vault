from __future__ import annotations

import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from policy_catalog import CONTROL_MODES, SCRIPTS, main


class CatalogTests(unittest.TestCase):
    root: Path = Path()
    source: Path = Path()
    registry: Path = Path()

    def make_vault(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.root / "10 Core/Rule.md"
        self.source.parent.mkdir()
        _ = self.source.write_text(
            "---\nstatus: active\nscope: python\n---\n# A\n## Required\n"
            + "- One long\n  rule.\n- Second rule.\n\n### More\n"
            + "| Name | Task |\n|---|---|\n| x | do it |\n\n"
            + "```py\n# Example\n- not a rule\n```\nRelated: [[Other]]\n",
            encoding="utf-8",
        )
        self.registry = self.root / "policies/catalog.tsv"

    def invoke(self, *args: str) -> tuple[int, str]:
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            status = main(["--vault", str(self.root), *args])
        return status, output.getvalue()

    def test_drift_and_review(self) -> None:
        self.make_vault()
        self.assertEqual(self.invoke("--write")[0], 0)
        rows = self.registry.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(rows), 5)
        self.assertIn("Required / More", rows[3])
        self.assertIn("reference", rows[4])
        self.assertNotEqual(self.invoke()[0], 0)
        _ = self.registry.write_text(
            "\n".join(rows).replace("classify", "required") + "\n",
            encoding="utf-8",
        )
        self.assertEqual(self.invoke()[0], 0)
        first_id = rows[1].split("\t")[0]
        self.assertIn("One long", self.invoke("--show", first_id)[1])
        self.assertNotEqual(self.invoke("--show", "wrong")[0], 0)
        original = self.source.read_text(encoding="utf-8")
        _ = self.source.write_text(
            original.replace("One long", "New\n- One long"), encoding="utf-8"
        )
        self.assertIn("Stale catalog", self.invoke()[1])
        self.assertEqual(self.invoke("--write")[0], 0)
        self.assertIn(
            rows[1].replace("classify", "required"),
            self.registry.read_text(encoding="utf-8"),
        )
        self.assertNotEqual(self.invoke()[0], 0)

    def test_excludes_archives_references_and_private_settings(self) -> None:
        self.make_vault()
        for path in [
            "90 Sources/References/Spec.md",
            ".obsidian/Secret.md",
            "10 Core/Old.md",
        ]:
            file = self.root / path
            file.parent.mkdir(parents=True, exist_ok=True)
            _ = file.write_text(
                "---\nstatus: archived\n---\n# Archived\nSecret\n"
                if "Old" in path
                else "---\nstatus: active\n---\n# Secret\nPrivate\n",
                encoding="utf-8",
            )
        self.assertEqual(self.invoke("--write")[0], 0)
        self.assertEqual(len(self.registry.read_text(encoding="utf-8").splitlines()), 5)

    def test_reject_duplicate_or_unknown_control(self) -> None:
        self.make_vault()
        self.assertEqual(self.invoke("--write")[0], 0)
        rows = self.registry.read_text(encoding="utf-8").replace("classify", "required")
        _ = self.registry.write_text(
            rows + rows.splitlines()[1] + "\n", encoding="utf-8"
        )
        self.assertIn("duplicate", self.invoke()[1])
        _ = self.registry.write_text(
            rows.replace("review\t-", "validator+review\tUNKNOWN"), encoding="utf-8"
        )
        self.assertIn("control", self.invoke()[1])

    def test_vault_catalog_maps_all_controls_to_sources(self) -> None:
        self.root = SCRIPTS.parents[2]
        self.assertEqual(self.invoke(), (0, ""))
        table = (
            (self.root / "policies/catalog.tsv")
            .read_text(encoding="utf-8")
            .splitlines()
        )
        controls = {row.split("\t")[3] for row in table[1:]}
        self.assertEqual(controls - {"-"}, set(CONTROL_MODES))
        status, excerpt = self.invoke("--show", "PY-ERROR-001")
        self.assertEqual(status, 0)
        self.assertIn("Clean Code and Architecture.md", excerpt)
        self.assertIn("sole handler", excerpt)
        self.assertIn("**last**", excerpt)
