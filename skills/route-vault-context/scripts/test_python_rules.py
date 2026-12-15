from __future__ import annotations

import unittest

from python_rules import violations


class PythonRulesTests(unittest.TestCase):
    def test_sole_and_nonfinal_broad_handlers_including_exception_groups(self) -> None:
        for handlers in (
            "except:\n    raise",
            "except BaseException:\n    raise",
            "except (KeyError, builtins.BaseException):\n    raise",
            "except Exception as exc:\n    raise",
            "except (ValueError, Exception):\n    raise",
            "except Exception:\n    raise\nexcept OSError:\n    raise",
            "except* Exception:\n    raise",
            "except* BaseException:\n    raise",
        ):
            with self.subTest(handlers=handlers):
                findings = violations("", f"try:\n    read()\n{handlers}\n")
                self.assertEqual(len(findings), 1)
                self.assertRegex(findings[0], "^PY-ERROR-001:3: .+")

    def test_builtin_aliases_are_scoped_and_external_exception_classes_are_distinct(
        self,
    ) -> None:
        source = """import builtins as b
def run() -> None:
    from builtins import Exception as Failure
    try: read()
    except Failure: raise
try: write()
except Failure: raise
try: send()
except transport.Exception: raise
try: update()
except b.BaseException: raise
"""
        self.assertEqual(
            [row.split(":")[:2] for row in violations("", source)],
            [["PY-ERROR-001", "5"], ["PY-ERROR-001", "11"]],
        )

    def test_deleting_specific_handler_rechecks_remaining_handler(self) -> None:
        specific = "except ValueError:\n    recover()\n"
        original = "try:\n    read()\n" + specific + "except Exception:\n    raise\n"
        self.assertEqual(violations("", original), [])
        self.assertRegex(
            violations(original, original.replace(specific, ""))[0],
            "^PY-ERROR-001:3: .*Exception",
        )

    def test_test_fixtures_and_variadic_parameters_require_annotations(self) -> None:
        source = (
            "@pytest.fixture\n"
            "async def client(user, /, *args, debug=False, **kwargs):\n"
            "    return create(user)\n"
        )
        results = violations("", source)
        self.assertEqual(len(results), 5)
        for name in ("user", "args", "debug", "kwargs", "return"):
            self.assertTrue(any(name in result for result in results))
        self.assertTrue(all(row.startswith("PY-TYPES-001:2: ") for row in results))

    def test_receiver_exemption_only_applies_to_bound_methods(self) -> None:
        source = """class Example:
    def answer(self, user: int) -> None:
        def nested(self) -> None: ...
    @classmethod
    def make(cls, /) -> None: ...
    @staticmethod
    def helper(self) -> None: ...
def standalone(cls) -> None: ...
"""
        self.assertEqual(
            [row.split(":")[:2] for row in violations("", source)],
            [["PY-TYPES-001", line] for line in ("3", "7", "8")],
        )

    def test_comments_are_tokenized_and_suppressions_must_be_specific(self) -> None:
        source = """example = "# noqa"
x = 1  # noqa: F401
y = 2  # type: ignore[arg-type]
z = 3  # noqa
a = 4  # type: ignore
b = 5  # pyright: ignore
# ruff: noqa
"""
        self.assertEqual(
            [row.split(":")[:2] for row in violations("", source)],
            [["PY-IGNORE-001", line] for line in ("4", "5", "6", "7")],
        )

    def test_wildcard_and_double_cast_are_detected_without_executing_code(self) -> None:
        source = """from typing import cast as convert
from package import *
assert False
x = convert(Foo, convert(object, value))
y = typing.cast(Bar, cast(object, x))
z = cast(Foo, cast(Bar, value))
"""
        self.assertEqual(
            [row.split(":")[:2] for row in violations("", source)],
            [["PY-IMPORT-001", "2"], ["PY-CAST-001", "4"], ["PY-CAST-001", "5"]],
        )

    def test_shifted_debt_and_duplicate_new_findings(self) -> None:
        original = "def legacy(x):\n    value = read()  # noqa\n"
        shifted = "import sys\n" + original
        self.assertEqual(violations(original, shifted), [])
        self.assertRegex(
            violations(original, shifted + "    value = read()  # noqa\n")[0],
            "^PY-IGNORE-001:4:",
        )

    def test_typing_one_parameter_does_not_hide_regression_in_another(self) -> None:
        original = "def work(x, y: int) -> int: return y\n"
        changed = "def work(x: int, y) -> int: return y\n"
        findings = violations(original, changed)
        self.assertEqual(len(findings), 1)
        self.assertRegex(findings[0], "^PY-TYPES-001:1: .*y")

    def test_syntax_errors_are_reported_and_can_be_repaired(self) -> None:
        findings = violations("", "def broken(\n")
        self.assertEqual(len(findings), 1)
        self.assertRegex(findings[0], "^PY-SYNTAX-001:1: ")
        self.assertEqual(violations("def broken(\n", "answer = 42\n"), [])
