from __future__ import annotations

import re
from textwrap import indent
import unittest

from python_rules import fingerprints, regressions, violations


def wrap_in_handler(body: str) -> str:
    return "try:\n" + indent(body, "    ") + "except KeyError:\n    raise\n"


def review(source: str, before: str = "") -> list[str]:
    return regressions(fingerprints(before), source, include_advice=True)


class PythonRulesTests(unittest.TestCase):
    def test_sixth_line_of_logic_needs_review(self) -> None:
        five = '''async def prepare() -> Order:
    """Return the saved order."""
    draft = await load()
    if draft is None:
        raise Missing()
    subtotal = draft.quantity * draft.price
    discount = subtotal * draft.rate
    net = subtotal - discount
    tax = net * draft.tax_rate
    order: Order = Order(
        customer=draft.customer,
        total=net,
    )
    await save(order)
    return order
'''
        six = five.replace("total=net,", "total=net + tax,")
        assert review(five) == []
        assert review(six, five) == [
            "PY-READ-001:1: Review prepare for more than five lines of logic."
        ]
        assert review("\n" + six, six) == []
        assert violations(five, six) == []
        assert review(six.replace("prepare", "test_prepare")) == []

    def test_calls_and_construction_only_count_embedded_logic(self) -> None:
        calls = "Order(load(), price(), fee(), tax(), customer(), address())"
        choices = ", ".join(["left if active else right"] * 6)
        for action in ("return ", "order = ", "order: Order = ", ""):
            with self.subTest(action=action):
                start = f"def build_order() -> Order: {action}"
                assert review(start + calls) == []
                assert review(f"{start}Order({choices})")[0].startswith("PY-READ-001:1:")

    def test_decisions_count_once_and_nested_functions_have_their_own_budget(self) -> None:
        guards = "if price < 0: return\n" * 5
        inner = "def apply_discount() -> None:\n    price *= rate\n"
        body = "def process() -> None:\n" + indent(guards + inner, "    ")
        assert review(body) == []
        assert review(body + "    price += tax\n")[0].startswith("PY-READ-001:1:")

    def test_branch_calculations_count_and_annotation_only_lines_do_not(self) -> None:
        for branch in (
            "if active:\n    total += fee\nelse:\n    total -= discount\n",
            "total = total + fee if active else total - discount\n",
        ):
            with self.subTest(branch=branch):
                body = "total: int\ntotal = price * quantity\ntotal -= rebate\n" + branch
                five = "def quote() -> int:\n" + indent(body, "    ")
                assert review(five + "    return total\n") == []
                assert review(five + "    return total + tax\n") == [
                    "PY-READ-001:1: Review quote for more than five lines of logic."
                ]

    def test_loop_and_match_decisions_count_inside_the_function(self) -> None:
        body = "for item in items:\n    publish(item)\nmatch status:\n"
        cases = "".join(f"    case {index}: handle()\n" for index in range(4))
        five = "def route() -> None:\n" + indent(body + cases, "    ")
        assert review(five) == []
        assert review(five + "        case _: fallback()\n")[0].startswith("PY-READ-001:1:")

    def test_redundant_else_requires_a_direct_exit(self) -> None:
        for exit_statement in ("return", "raise Error()", "break", "continue"):
            with self.subTest(exit_statement=exit_statement):
                body = f"if empty: {exit_statement}\nelse: consume()"
                assert review(body) == [
                    "PY-READ-001:1: Review the else or elif after an unconditional exit."
                ]
        assert review("if empty: log()\nelse: consume()") == []
        assert review("if empty: raise Error()") == []

    def test_branch_review_resets_at_scopes_and_skips_flat_elif_chains(self) -> None:
        loop = "for item in items:\n    while ready:\n        if key: send()\n"
        assert review(loop) == [
            "PY-READ-001:3: Review nested control flow for guard clauses or extraction."
        ]
        assert review("if x: a()\nelif y: b()\nelif z: c()") == []
        assert review("if x:\n    if y:\n        def act() -> None:\n            if z: c()") == []
        assert review("async def load() -> None:\n" + indent("async " + loop, "    ")) == [
            "PY-READ-001:4: Review nested control flow for guard clauses or extraction."
        ]

    def test_existing_debt_does_not_mask_a_new_finding_in_another_function(self) -> None:
        pair = wrap_in_handler(wrap_in_handler("read()\n"))
        source = "def load() -> None:\n" + indent(wrap_in_handler(pair), "    ")
        changed = source.replace("load", "refresh")
        assert [issue.split(":")[0] for issue in review(changed, source)] == [
            "PY-READ-001",
            "PY-NEST-001",
        ]

    def test_review_repeated_exception_construction_across_functions(self) -> None:
        first = "def load() -> None: raise Missing(key)\n"
        second = "def save() -> None: raise Missing(key)\n"
        assert review(first + second, first) == [
            "PY-READ-001:2: Review repeated raises for a raise_if_ guard or typed factory."
        ]
        assert review(first + second.replace("key", "other")) == []
        assert review((first + second).replace("Missing", "build_missing_error")) == []
        assert review((first + second).replace("Missing", "errors._build_missing_error")) == []
        assert review((first + second).replace("Missing", "errors.Missing"))
        assert review(first + second.replace("Missing", "Denied")) == []
        assert review("raise\nraise\n") == []
        assert review("raise pending\nraise pending") == []

    def test_factory_and_guard_exemptions_do_not_hide_checks_inside_raises(self) -> None:
        source = "def raise_if_missing() -> None: raise Missing(cast(T, cast(object, key)))"
        assert violations("", source)[0].startswith("PY-CAST-001:1:")
        assert review("raise errors.build_missing(\n    key,\n)") == []
        assert review("raise errors.Missing(\n    key,\n)")

    def test_review_distinguishes_cleanup_from_nested_handlers(self) -> None:
        inner = wrap_in_handler("read()\n")
        pair = wrap_in_handler(inner)
        assert review(pair) == [
            "PY-READ-001:2: Review nested exception handling for separate recovery steps."
        ]
        assert review(wrap_in_handler("try: read()\nfinally: close()\n")) == []
        assert review(inner + inner) == []
        assert review(wrap_in_handler(pair))[1].startswith("PY-NEST-001:3:")

    def test_complex_raise_is_suggested_only_outside_a_named_guard(self) -> None:
        source = "def load() -> None:\n    raise Missing(\n        key,\n    )"
        assert review(source) == [
            "PY-READ-001:2: Review complex raises for a raise_if_ guard or typed factory."
        ]
        assert review(source.replace("load", "raise_if_missing")) == []
        assert review(source.replace("load", "_raise_if_missing")) == []
        assert (
            review("class Service:\n" + indent(source.replace("load", "raise_if_missing"), "    "))
            == []
        )
        assert review("raise Missing(\n    key)") == []

    def test_existing_checks_survive_new_visitor_scopes(self) -> None:
        source = """class Service:
    def load(self, key) -> None: pass
    @builtins.staticmethod
    def save(key): pass
"""
        assert violations("", source) == [
            "PY-TYPES-001:2: Annotate parameter key of load.",
            "PY-TYPES-001:4: Annotate parameter key of save.",
            "PY-TYPES-001:4: Annotate the return type of save.",
        ]
        assert len(violations(source, source.replace("Service", "Adapter"))) == 3
        handlers = "try: run()\nexcept KeyError: raise\nexcept BaseException: raise"
        assert violations("", handlers) == [
            "PY-ERROR-001:3: Catch specific failures instead of BaseException."
        ]
        assert violations("", "try: run()\nexcept: raise") == [
            "PY-ERROR-001:2: Replace bare except with specific exception types."
        ]
        sole = "try: run()\nexcept Exception: raise"
        assert violations(sole, sole.replace("run", "load")) == [
            "PY-ERROR-001:2: Catch Exception only as a final fallback after specific handlers."
        ]

    def test_only_new_third_and_deeper_exception_scopes_block(self) -> None:
        pair = wrap_in_handler(wrap_in_handler("read()\n"))
        triple = wrap_in_handler(pair)
        assert violations("", pair + pair) == []
        assert violations("", triple) == [
            "PY-NEST-001:3: Extract the third nested exception handler into a named operation."
        ]
        assert violations(triple, "\n" + triple) == []
        assert violations(triple, triple.replace("read()", "write()"))[0].startswith(
            "PY-NEST-001:3:"
        )
        assert len(violations(triple, wrap_in_handler(triple))) == 1

    def test_handler_depth_crosses_recovery_and_exception_groups(self) -> None:
        recovery = wrap_in_handler(wrap_in_handler("recover()\n"))
        source = "try: read()\nexcept* ValueError:\n" + indent(recovery, "    ")
        assert violations("", source)[0].startswith("PY-NEST-001:4:")

    def test_cleanup_and_local_declarations_do_not_add_handler_depth(self) -> None:
        pair = wrap_in_handler(wrap_in_handler("read()\n"))
        cleanup = "try:\n" + indent(pair, "    ") + "finally: close()\n"
        assert violations("", cleanup) == []
        for header in ("def read() -> None:", "async def read() -> None:", "class Reader:"):
            with self.subTest(header=header):
                assert violations("", wrap_in_handler(header + "\n" + indent(pair, "    "))) == []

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
                assert len(findings) == 1
                assert re.search("^PY-ERROR-001:3: .+", findings[0])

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
        assert [row.split(":")[:2] for row in violations("", source)] == [
            ["PY-ERROR-001", "5"],
            ["PY-ERROR-001", "11"],
        ]

    def test_deleting_specific_handler_rechecks_remaining_handler(self) -> None:
        specific = "except ValueError:\n    recover()\n"
        original = "try:\n    read()\n" + specific + "except Exception:\n    raise\n"
        assert violations("", original) == []
        assert re.search(
            "^PY-ERROR-001:3: .*Exception", violations(original, original.replace(specific, ""))[0]
        )

    def test_test_fixtures_and_variadic_parameters_require_annotations(self) -> None:
        source = (
            "@pytest.fixture\n"
            "async def client(user, /, *args, debug=False, **kwargs):\n"
            "    return create(user)\n"
        )
        results = violations("", source)
        assert len(results) == 5
        for name in ("user", "args", "debug", "kwargs", "return"):
            assert any(name in result for result in results)
        assert all(row.startswith("PY-TYPES-001:2: ") for row in results)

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
        assert [row.split(":")[:2] for row in violations("", source)] == [
            ["PY-TYPES-001", line] for line in ("3", "7", "8")
        ]

    def test_new_unconditional_test_decorators_block_the_change(self) -> None:
        for imports, decorator in (
            ("import pytest", '@pytest.mark.skip(reason="disabled")'),
            ("from pytest import mark as marker", '@marker.xfail(reason="known failure")'),
            ("import pytest as pt", "@pt.mark.xfail"),
            ("import pytest", "@pytest.mark.xfail(condition=True)"),
            ("import pytest", "@pytest.mark.skipif(True)"),
            ("from unittest import skip as disable", '@disable("disabled")'),
            ("import unittest", '@unittest.skipIf(True, "disabled")'),
            ("import unittest", '@unittest.skipUnless(False, "disabled")'),
            ("from unittest import expectedFailure as expected", "@expected"),
        ):
            with self.subTest(decorator=decorator):
                test = "\ndef test_value() -> None: assert total() == 2\n"
                before = imports + test
                after = f"{imports}\n{decorator}{test}"
                findings = violations(before, after)
                assert len(findings) == 1
                assert findings[0].startswith("QUALITY-001:2:")

    def test_moving_a_skip_to_another_test_is_a_new_violation(self) -> None:
        before = "def test_old() -> None:\n    pytest.skip()"
        assert violations(before, before.replace("test_old", "test_new")) == [
            "QUALITY-001:2: Restore required test execution. Review the new use of pytest.skip."
        ]

    def test_new_skip_calls_and_raises_block_the_change(self) -> None:
        for imports, statement in (
            ("from pytest import skip as disable", 'disable("disabled")'),
            ("import pytest as pt", 'pt.xfail("known failure")'),
            ("import unittest", 'raise unittest.SkipTest("disabled")'),
            ("from unittest import SkipTest as Disabled", "raise Disabled"),
        ):
            with self.subTest(statement=statement):
                prefix = f"{imports}\ndef test_value() -> None:\n    "
                findings = violations(prefix + "assert total() == 2", prefix + statement)
                assert len(findings) == 1
                assert findings[0].startswith("QUALITY-001:3:")

    def test_test_disabling_rule_preserves_baseline_and_ignores_unrelated_text(self) -> None:
        original = (
            'import pytest\n@pytest.mark.skip(reason="legacy")\n'
            "def test_legacy() -> None: assert total() == 2\n"
        )
        assert violations(original, "\n" + original) == []
        assert len(violations(original, original + original.replace("legacy", "new"))) == 1
        unrelated = (
            'from .pytest import skip\nexample = "pytest.skip()"\n'
            "def test_value() -> None: skip()\n"
        )
        assert violations("", unrelated) == []

    def test_nonconstant_or_false_test_conditions_require_manual_review(self) -> None:
        for decorator in (
            '@unittest.skipIf(missing_service, "requires the service")',
            '@unittest.skipUnless(True, "requires the service")',
            '@pytest.mark.skipif(missing_service, reason="requires the service")',
            '@pytest.mark.xfail(known_bug, reason="vendor issue")',
            "@pytest.mark.xfail(condition=False)",
        ):
            with self.subTest(decorator=decorator):
                source = (
                    f"import unittest\nimport pytest\n{decorator}\ndef test_value() -> None: ..."
                )
                assert violations("", source) == []

    def test_rejects_blanket_and_targeted_suppression_comments(self) -> None:
        for line in (
            "import os  # noqa: F401",
            "import os  #noqa",
            "import os  # needed for registration  # NOQA: F401",
            "send(value)  # type: ignore[arg-type]  # legacy client",
            "send(value)  # type: ignore",
            "send(value)  # pyright: ignore",
            "send(value)  # pyright: ignore[reportArgumentType]",
            "# pyright: strict, reportArgumentType=false",
            "# basedpyright: reportCallIssue=none",
            "# mypy: ignore_errors",
            "# mypy: ignore-missing-imports = True",
            "# mypy: no-ignore-errors=False",
            "# mypy: disallow-untyped-defs, disable-error-code=arg-type",
            "# ruff: noqa",
            "# ruff: noqa: F401",
            "# flake8: noqa",
            "# ruff: ignore[F401]",
            "# ruff: disable[E501]",
            "# ruff: file-ignore[F401]",
            "# pylint: disable=unused-import",
            "# pylint: disable-next=unused-import",
            "# pylint: skip-file",
            "# isort: skip_file",
            "import os  # isort: skip",
            "# isort: off",
            "# noinspection PyTypeChecker",
        ):
            assert violations("", f"# module\n{line}\n") == [
                "PY-IGNORE-001:2: Remove the suppression comment and fix the underlying issue."
            ], line

    def test_allows_literals_explanations_and_comments_that_keep_checks_enabled(self) -> None:
        source = '''example = "# noqa: F401"
message = """# type: ignore[arg-type]
# ruff: disable[E501]"""
count = 1  # type: int
# This explains why mypy rejected the previous argument.
# pyright: strict, reportArgumentType=error
# mypy: ignore_errors=False
# mypy: no-ignore-errors
# mypy: no-ignore-missing-imports
# mypy: disallow-untyped-defs, ignore-missing-imports=off
# mypy: disallow-untyped-defs
# ruff: enable[E501]
# pylint: enable=unused-import
# isort: on
'''
        assert violations("", source) == []

    def test_reports_only_new_instances_of_a_targeted_suppression(self) -> None:
        original = "import os  # noqa: F401\n"
        assert violations(original, "\n" + original) == []
        assert violations(original, "import sys  # noqa: F401\n") == [
            "PY-IGNORE-001:1: Remove the suppression comment and fix the underlying issue."
        ]
        assert violations(original, original * 2) == [
            "PY-IGNORE-001:2: Remove the suppression comment and fix the underlying issue."
        ]

    def test_typing_cast_cannot_supply_a_missing_dependency(self) -> None:
        for imports, expression in (
            ("from typing import cast", "cast(Repository, session)"),
            ("import typing", "typing.cast(Repository, session)"),
            ("import typing as t", "t.cast(Repository, session)"),
            ("from typing_extensions import cast as assume", "assume(Repository, session)"),
            ("import typing_extensions as te", "te.cast(typ=Repository, val=session)"),
        ):
            with self.subTest(expression=expression):
                original = f"{imports}\nservice = Service(SqlRepository(session))\n"
                changed = f"{imports}\nservice = Service({expression})\n"
                assert violations(original, changed) == [
                    "PY-CAST-001:2: Supply a value that satisfies the contract "
                    "instead of using typing.cast."
                ]
                assert violations(changed, original) == []
                assert violations(changed, "\n" + changed) == []

    def test_cast_in_a_test_cannot_disguise_a_mock(self) -> None:
        source = """from typing import cast as assume
def test_save() -> None:
    save(assume(Order, mock))
"""
        assert [row.split(":")[:2] for row in violations("", source)] == [["PY-CAST-001", "3"]]
        assert violations("", source.replace("assume(Order, mock)", "Order(id=1)")) == []
        changed = source.replace("mock", "another_mock")
        assert [row.split(":")[:2] for row in violations(source, changed)] == [["PY-CAST-001", "3"]]

    def test_runtime_conversions_and_unrelated_casts_are_allowed(self) -> None:
        source = """from sqlalchemy import cast
import sqlalchemy as sa
column = cast(orders.id, String)
label = sa.cast(orders.name, String)
view = buffer.cast("B")
order_id = int(raw_id)
if isinstance(order, Order):
    save(order)
"""
        assert violations("", source) == []

    def test_cast_alias_follows_the_current_binding(self) -> None:
        source = """import typing as t
import sqlalchemy as sql
cast = sql.cast
column = cast(orders.id, String)
convert = t.cast
order = convert(Order, raw)
convert = sql.cast
label = convert(orders.name, String)
import sqlalchemy as typing
amount = typing.cast(amount, Numeric)
import typing
save(typing.cast(Order, raw))
"""
        assert [row.split(":")[:2] for row in violations("", source)] == [
            ["PY-CAST-001", "6"],
            ["PY-CAST-001", "12"],
        ]

    def test_shadowing_cast_in_a_body_preserves_defaults_and_outer_calls(self) -> None:
        source = """from typing import cast
import typing as t
def display(t: Sql, cast: Converter, count: int = cast(int, raw)) -> None:
    show(t.cast(column, String), cast(price, Currency))
project = lambda cast=cast(Converter, raw): cast(column, String)
save(cast(Order, raw))
"""
        assert [row.split(":")[:2] for row in violations("", source)] == [
            ["PY-CAST-001", "3"],
            ["PY-CAST-001", "5"],
            ["PY-CAST-001", "6"],
        ]

    def test_local_cast_functions_and_shadowed_imports_are_allowed(self) -> None:
        source = """from typing import cast as convert
def cast(role: Role, actor: Actor) -> None:
    assign(role, actor)
def select_actor(convert: Converter) -> None:
    cast(lead, convert(first, last))
"""
        assert violations("", source) == []

    def test_wildcard_and_double_cast_are_detected_without_executing_code(self) -> None:
        source = """from typing import cast as convert
from package import *
assert False
x = convert(Foo, convert(object, value))
y = typing.cast(Bar, cast(object, x))
z = cast(Foo, cast(Bar, value))
"""
        assert [row.split(":")[:2] for row in violations("", source)] == [
            ["PY-IMPORT-001", "2"],
            ["PY-CAST-001", "4"],
            ["PY-CAST-001", "4"],
            ["PY-CAST-001", "5"],
            ["PY-CAST-001", "5"],
            ["PY-CAST-001", "6"],
            ["PY-CAST-001", "6"],
        ]

    def test_shifted_debt_and_duplicate_new_findings(self) -> None:
        original = "def legacy(x):\n    value = read()  # noqa\n"
        shifted = "import sys\n" + original
        assert violations(original, shifted) == []
        assert re.search(
            "^PY-IGNORE-001:4:", violations(original, shifted + "    value = read()  # noqa\n")[0]
        )

    def test_typing_one_parameter_does_not_hide_regression_in_another(self) -> None:
        original = "def work(x, y: int) -> int: return y\n"
        changed = "def work(x: int, y) -> int: return y\n"
        findings = violations(original, changed)
        assert len(findings) == 1
        assert re.search("^PY-TYPES-001:1: .*y", findings[0])

    def test_syntax_errors_are_reported_and_can_be_repaired(self) -> None:
        findings = violations("", "def broken(\n")
        assert len(findings) == 1
        assert re.search("^PY-SYNTAX-001:1: ", findings[0])
        assert violations("def broken(\n", "answer = 42\n") == []
