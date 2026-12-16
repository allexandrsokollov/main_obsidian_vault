from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import io
from pathlib import Path
import tempfile
import unittest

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
        assert self.invoke("--write")[0] == 0
        rows = self.registry.read_text(encoding="utf-8").splitlines()
        assert len(rows) == 5
        assert "Required / More" in rows[3]
        assert "reference" in rows[4]
        assert self.invoke()[0] != 0
        _ = self.registry.write_text(
            "\n".join(rows).replace("classify", "required") + "\n",
            encoding="utf-8",
        )
        assert self.invoke()[0] == 0
        first_id = rows[1].split("\t")[0]
        assert "One long" in self.invoke("--show", first_id)[1]
        assert self.invoke("--show", "wrong")[0] != 0
        original = self.source.read_text(encoding="utf-8")
        _ = self.source.write_text(
            original.replace("One long", "New\n- One long"), encoding="utf-8"
        )
        assert "Stale catalog" in self.invoke()[1]
        assert self.invoke("--write")[0] == 0
        assert rows[1].replace("classify", "required") in self.registry.read_text(encoding="utf-8")
        assert self.invoke()[0] != 0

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
        assert self.invoke("--write")[0] == 0
        assert len(self.registry.read_text(encoding="utf-8").splitlines()) == 5

    def test_reject_duplicate_or_unknown_control(self) -> None:
        self.make_vault()
        assert self.invoke("--write")[0] == 0
        rows = self.registry.read_text(encoding="utf-8").replace("classify", "required")
        _ = self.registry.write_text(rows + rows.splitlines()[1] + "\n", encoding="utf-8")
        assert "duplicate" in self.invoke()[1]
        _ = self.registry.write_text(
            rows.replace("review\t-", "validator+review\tUNKNOWN"), encoding="utf-8"
        )
        assert "control" in self.invoke()[1]

    def test_vault_catalog_maps_all_controls_to_sources(self) -> None:
        self.root = SCRIPTS.parents[2]
        assert self.invoke() == (0, "")
        table = (self.root / "policies/catalog.tsv").read_text(encoding="utf-8").splitlines()
        controls = {row.split("\t")[3] for row in table[1:]}
        assert controls - {"-"} == set(CONTROL_MODES)
        status, excerpt = self.invoke("--show", "PY-ERROR-001")
        assert status == 0
        assert "Clean Code and Architecture.md" in excerpt
        assert "sole handler" in excerpt
        assert "**last**" in excerpt

    def test_shared_acceptance_policy_is_cross_language(self) -> None:
        self.root = SCRIPTS.parents[2]
        result, message = self.invoke("--show", "QUALITY-001")
        assert result == 0, message
        assert "Mandatory acceptance" in message
        catalog = (self.root / "policies/catalog.tsv").read_text()
        assert (
            "QUALITY-001\tcode\t10 Core/Workflow and Quality Gates.md\tMandatory acceptance"
            in catalog
        )
