from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from patch_preview import preview


class PatchPreviewTests(unittest.TestCase):
    def checkout(self) -> Path:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name) / "checkout"
        root.mkdir()
        return root

    def test_multi_file_preview_has_no_filesystem_side_effects(self) -> None:
        root = self.checkout()
        original = root / "old.py"
        _ = original.write_text("n = 1\n", encoding="utf-8")
        patch = """*** Begin Patch
*** Add File: src/new module.py
+def double(n):
+    return 2 * n
*** Delete File: old.py
*** Add File: notes.md
+ordinary notes
*** End Patch"""
        self.assertEqual(
            preview(root, patch),
            [
                (
                    root / "src/new module.py",
                    "",
                    "def double(n):\n    return 2 * n\n",
                ),
                (original, "n = 1\n", ""),
            ],
        )
        self.assertEqual(original.read_text(encoding="utf-8"), "n = 1\n")
        self.assertEqual(list(root.iterdir()), [original])

    def test_sections_context_multiple_hunks_and_eof(self) -> None:
        root = self.checkout()
        target = root / "src.py"
        before = "def first():\n    pass\n\ndef last():\n    pass\n\nx = 0\nx = 0\n"
        _ = target.write_text(before, encoding="utf-8")
        patch = f"""*** Begin Patch
*** Update File: {target}
@@ def last():
-    pass
+    return 1
{chr(32)}
@@
-x = 0
+x = 1
*** End of File
*** End Patch"""
        after = "def first():\n    pass\n\ndef last():\n    return 1\n\nx = 0\nx = 1\n"
        self.assertEqual(preview(root, patch), [(target, before, after)])

    def test_move_previews_both_paths_and_keeps_original_baseline(self) -> None:
        root = self.checkout()
        source, dest = root / "a.py", root / "b.py"
        _ = source.write_text("a = 1\n", encoding="utf-8")
        patch = """*** Begin Patch
*** Update File: a.py
*** Move to: b.py
@@
-a = 1
+b = 2
*** End Patch"""
        self.assertEqual(
            preview(root, patch),
            [(source, "a = 1\n", ""), (dest, "a = 1\n", "b = 2\n")],
        )
        self.assertFalse(dest.exists())

    def test_ambiguous_or_unknown_edits_do_not_invent_proposed_content(self) -> None:
        root = self.checkout()
        target = root / "src.py"
        before = "pass\npass\n"
        _ = target.write_text(before, encoding="utf-8")
        for hunk in ("-pass\n+exit()", "-missing\n+exit()", "broken"):
            with self.subTest(hunk=hunk):
                patch = f"*** Begin Patch\n*** Update File: src.py\n@@\n{hunk}\n*** End Patch"
                self.assertEqual(preview(root, patch), [(target, before, None)])

    def test_unsafe_paths_do_not_read_external_content(self) -> None:
        root = self.checkout()
        external = root.parent / "private.py"
        _ = external.write_text("private\n", encoding="utf-8")
        (root / "alias.py").symlink_to(external)
        (root / "alias").symlink_to(external.parent)
        os.mkfifo(root / "pipe.py")
        for name in (
            "../private.py",
            str(external),
            "alias.py",
            "alias/private.py",
            "pipe.py",
        ):
            with self.subTest(name=name):
                patch = f"*** Begin Patch\n*** Delete File: {name}\n*** End Patch"
                [(target, before, after)] = preview(root, patch)
                self.assertTrue(target.is_absolute())
                self.assertEqual((before, after), ("", None))

    def test_add_does_not_assume_an_existing_path_is_new(self) -> None:
        root = self.checkout()
        target = root / "src.py"
        _ = target.write_text("n = 1\n", encoding="utf-8")
        patch = "*** Begin Patch\n*** Add File: src.py\n+n = 2\n*** End Patch"
        self.assertIsNone(preview(root, patch)[0][2])

    def test_moving_a_non_python_file_into_python_checks_every_line(self) -> None:
        root = self.checkout()
        _ = (root / "draft.txt").write_text("def example(): pass\n", encoding="utf-8")
        patch = """*** Begin Patch
*** Update File: draft.txt
*** Move to: example.py
@@
 def example(): pass
+example()
*** End Patch"""
        self.assertEqual(
            preview(root, patch),
            [(root / "example.py", "", "def example(): pass\nexample()\n")],
        )

    def test_inline_hunk_without_header_preserves_unedited_tail(self) -> None:
        root = self.checkout()
        target = root / "a.py"
        _ = target.write_text("n = 1\nprint(n)\n", encoding="utf-8")
        patch = """*** Begin Patch
*** Update File: a.py
-n = 1
+n = 2
*** End Patch"""
        self.assertEqual(
            preview(root, patch),
            [(target, "n = 1\nprint(n)\n", "n = 2\nprint(n)\n")],
        )
