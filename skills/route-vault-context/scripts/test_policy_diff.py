from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from policy_diff import diff_paths, findings, revision


class DiffTests(unittest.TestCase):
    def test_compare_complete_changed_file_and_new_fixture(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()

            def git(*args: str) -> None:
                subprocess.run(
                    [
                        "git",
                        "-c",
                        "core.hooksPath=/dev/null",
                        "-c",
                        "user.name=Example",
                        "-c",
                        "user.email=test@example.invalid",
                        "-c",
                        "commit.gpgsign=false",
                        *args,
                    ],
                    cwd=root,
                    check=True,
                )

            git("init", "-q")
            path = root / "api [1].py"
            source = "def old(x):\n    try:\n        return int(x)\n    except ValueError:\n        return 0\n    except Exception:\n        raise\n"
            path.write_text(source, encoding="utf8")
            git("add", ".")
            git("commit", "-qm", "initial")
            base = revision(root, "HEAD")
            path.write_text(
                source.replace("    except ValueError:\n        return 0\n", ""),
                encoding="utf8",
            )
            git("add", ".")
            fixture = root / "test_api.py"
            fixture.write_text("def test_thing(x) -> None: pass\n", encoding="utf8")
            paths = diff_paths(root, base)
            self.assertEqual([path, fixture], paths)
            results = findings(root, paths, base)
            self.assertEqual(2, len(results))
            self.assertIn("PY-ERROR-001", results[0])
            self.assertIn("PY-TYPES-001", results[1])
            path.write_text(source + "\n", encoding="utf8")
            fixture.write_text(
                "def test_thing(x: int) -> None: pass\n", encoding="utf8"
            )
            self.assertEqual([], findings(root, paths, base))
