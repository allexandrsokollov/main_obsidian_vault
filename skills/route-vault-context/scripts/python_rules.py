"""Compare Python source snapshots without importing or executing the target."""

from __future__ import annotations

import ast
from collections import Counter
from dataclasses import dataclass, field
import hashlib
import io
import re
import tokenize

_MYPY_IGNORE = r"ignore[-_](?:errors|missing[-_]imports)\b"
_FALSE_SETTING = r"\s*=\s*(?:false|no|off|0)\b"
_SUPPRESSION = re.compile(
    r"#\s*(?:"
    r"(?:(?:ruff|flake8)\s*:\s*)?noqa\b"
    r"|ruff\s*:\s*(?:ignore|file-ignore|disable)\["
    r"|(?:type|(?:based)?pyright)\s*:\s*ignore\b"
    r"|(?:based)?pyright\s*:[^#]*\breport\w+\s*=\s*(?:false|none)\b"
    r"|mypy\s*:(?:[^#]*,)?\s*(?:disable[-_]error[-_]code\s*="
    rf"|{_MYPY_IGNORE}(?!{_FALSE_SETTING})|no[-_]{_MYPY_IGNORE}{_FALSE_SETTING})"
    r"|pylint\s*:\s*(?:disable(?:-next)?\s*=|skip-file\b)"
    r"|isort\s*:\s*(?:skip(?:_file)?|off)\b"
    r"|noinspection\b)",
    re.IGNORECASE,
)

_TYPING_CASTS = {"cast", "typing.cast", "typing_extensions.cast"}
_CAST_BINDINGS = _TYPING_CASTS | {"typing", "typing_extensions"}

_DISABLE_TEST = {
    "pytest.skip",
    "pytest.xfail",
    "pytest.mark.skip",
    "unittest.skip",
    "unittest.expectedFailure",
}


@dataclass(frozen=True, slots=True)
class _Finding:
    rule: str
    context: str
    message: str
    # Moving an existing finding down a few lines is not a regression.
    line: int = field(compare=False)


def _key(issue: _Finding) -> str:
    identity = (issue.rule, issue.context, issue.message)
    return hashlib.sha256(repr(identity).encode("utf8")).hexdigest()


def fingerprints(source: str) -> list[str]:
    return [_key(issue) for issue in _inspect(source)]


def violations(before: str, after: str) -> list[str]:
    """Return only added findings, in source order, preserving duplicates."""
    if before == after:
        return []
    return regressions(fingerprints(before), after)


def regressions(baseline: list[str], after: str, *, include_advice: bool = False) -> list[str]:
    existing = Counter(baseline)
    reports: list[str] = []
    for finding in sorted(_inspect(after), key=lambda item: item.line):
        if finding.rule == "PY-READ-001" and not include_advice:
            continue
        key = _key(finding)
        if existing[key]:
            existing[key] -= 1
            continue
        reports.append(f"{finding.rule}:{finding.line}: {finding.message}")
    return reports


def _inspect(source: str) -> list[_Finding]:
    try:
        tree = ast.parse(source)
    except SyntaxError as error:
        return [_Finding("PY-SYNTAX-001", "", error.msg, error.lineno or 1)]

    validator = _Validator(set())
    validator.visit(tree)
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT and _SUPPRESSION.search(token.string):
            validator.findings.append(
                _Finding(
                    "PY-IGNORE-001",
                    token.line.strip(),
                    "Remove the suppression comment and fix the underlying issue.",
                    token.start[0],
                )
            )
    return validator.findings


def _estimate_logic_lines(node: ast.AST) -> int:
    """Count decisions and calculations, looking through calls and constructors."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
        return 0
    if isinstance(node, ast.AnnAssign):
        return _estimate_logic_lines(node.value) if node.value else 0
    if isinstance(node, (ast.BinOp, ast.Compare, ast.BoolOp, ast.UnaryOp, ast.AugAssign)):
        return 1
    return _count_embedded_logic(node)


def _count_embedded_logic(node: ast.AST) -> int:
    if isinstance(node, (ast.If, ast.While)):
        return 1 + sum(map(_estimate_logic_lines, node.body + node.orelse))
    if isinstance(node, ast.IfExp):
        return 1 + _estimate_logic_lines(node.body) + _estimate_logic_lines(node.orelse)
    decision = isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension, ast.match_case))
    return int(decision) + sum(map(_estimate_logic_lines, ast.iter_child_nodes(node)))


def _has_redundant_else(node: ast.If) -> bool:
    return bool(node.orelse) and isinstance(
        node.body[-1], (ast.Return, ast.Raise, ast.Continue, ast.Break)
    )


def _disable_conditions(call: ast.Call) -> list[ast.expr]:
    supplied = [keyword.value for keyword in call.keywords if keyword.arg == "condition"]
    return call.args + supplied


def _is_unconditional_disable(symbol: str, expression: ast.expr) -> bool:
    if symbol in _DISABLE_TEST:
        return True
    if symbol == "pytest.mark.xfail":
        return not isinstance(expression, ast.Call) or _pytest_xfail_applies(expression)
    if not isinstance(expression, ast.Call):
        return False
    return _skip_condition_applies(symbol, expression)


def _skip_condition_applies(symbol: str, call: ast.Call) -> bool:
    if symbol == "pytest.mark.skipif":
        return any(_bool_literal(arg, True) for arg in _disable_conditions(call))
    return _unittest_skip_applies(symbol, _disable_conditions(call))


def _pytest_xfail_applies(call: ast.Call) -> bool:
    conditions = _disable_conditions(call)
    if not conditions:
        return all(keyword.arg is not None for keyword in call.keywords)
    return any(_bool_literal(arg, True) for arg in conditions)


def _unittest_skip_applies(symbol: str, conditions: list[ast.expr]) -> bool:
    return (
        symbol in {"unittest.skipIf", "unittest.skipUnless"}
        and bool(conditions)
        and _bool_literal(conditions[0], symbol == "unittest.skipIf")
    )


def _bool_literal(node: ast.expr, value: bool) -> bool:
    return isinstance(node, ast.Constant) and node.value is value


class _Validator(ast.NodeVisitor):
    _scope = ""
    _in_class = False
    _handler_depth = 0

    def __init__(self, raised: set[str]) -> None:
        self.findings: list[_Finding] = []
        self._aliases: dict[str, str] = {}
        self._branches: list[int] = []
        self._raised = raised

    def _suggest(self, node: ast.stmt, message: str) -> None:
        self.findings.append(_Finding("PY-READ-001", self._scope, message, node.lineno))

    def _symbol(self, expr: ast.expr) -> str:
        if isinstance(expr, ast.Name):
            return self._aliases.get(expr.id, expr.id)
        if isinstance(expr, ast.Attribute):
            return f"{self._symbol(expr.value)}.{expr.attr}"
        return ""

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            if alias.asname:
                self._aliases[alias.asname] = alias.name
            elif alias.name in _CAST_BINDINGS:
                self._aliases.pop(alias.name, None)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            if alias.name == "*":
                self.findings.append(
                    _Finding(
                        "PY-IMPORT-001",
                        self._scope + ast.unparse(node),
                        "Import explicit names instead of *.",
                        node.lineno,
                    )
                )
            else:
                module = "." * node.level + (node.module or "")
                self._aliases[alias.asname or alias.name] = f"{module}.{alias.name}"

    def _visit_scope(self, node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        nested = self._nested_validator(node)
        nested._check_test_decorators(node.decorator_list)
        nested._visit_definition(node)
        self.findings.extend(nested.findings)
        self._bind_cast(node.name)

    def _visit_definition(
        self, node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
    ) -> None:
        # Defaults and decorators resolve names before the body binds parameters.
        for child in ast.iter_child_nodes(node):
            if not isinstance(child, ast.stmt):
                self.visit(child)
        if not isinstance(node, ast.ClassDef):
            self._bind_parameters(node.args)
        for statement in node.body:
            self.visit(statement)

    def _nested_validator(
        self, node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
    ) -> _Validator:
        nested = _Validator(self._raised)
        nested._scope = self._scope + node.name + "."
        nested._in_class = isinstance(node, ast.ClassDef)
        nested._aliases = self._aliases.copy()
        return nested

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._visit_scope(node)

    def visit_FunctionDef(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self._review_length(node)
        self._check_annotations(node)
        self._visit_scope(node)

    def _review_length(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        if node.name.startswith("test_"):
            return
        if sum(map(_estimate_logic_lines, node.body)) > 5:
            self._suggest(node, f"Review {node.name} for more than five lines of logic.")

    def _positional_parameters(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.arg]:
        positional = node.args.posonlyargs + node.args.args
        decorators = {self._symbol(expr) for expr in node.decorator_list}
        if self._in_class and not decorators.intersection(
            {"staticmethod", "builtins.staticmethod"}
        ):
            return positional[1:]
        return positional

    def _check_annotations(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self._check_parameters(node)
        if node.returns is None:
            self.findings.append(
                _Finding(
                    "PY-TYPES-001",
                    self._scope + node.name,
                    f"Annotate the return type of {node.name}.",
                    node.lineno,
                )
            )

    def _check_parameters(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        args = node.args
        for arg in [*self._positional_parameters(node), args.vararg, *args.kwonlyargs, args.kwarg]:
            if arg is not None and arg.annotation is None:
                self.findings.append(
                    _Finding(
                        "PY-TYPES-001",
                        self._scope + node.name,
                        f"Annotate parameter {arg.arg} of {node.name}.",
                        arg.lineno,
                    )
                )

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self.visit_FunctionDef(node)

    def _exceptions(self, expr: ast.expr) -> set[str]:
        if isinstance(expr, ast.Tuple):
            return {name for elem in expr.elts for name in self._exceptions(elem)}
        return {self._symbol(expr).removeprefix("builtins.")}

    def visit_Try(self, node: ast.Try | ast.TryStar) -> None:
        self._check_handlers(node)
        self._handler_depth += bool(node.handlers)
        self._visit_handler_scope(node)
        self._handler_depth -= bool(node.handlers)

    def _visit_handler_scope(self, node: ast.Try | ast.TryStar) -> None:
        if node.handlers and self._handler_depth >= 3:
            self.findings.append(
                _Finding(
                    "PY-NEST-001",
                    self._scope + ast.dump(node),
                    "Extract the third nested exception handler into a named operation.",
                    node.lineno,
                )
            )
        elif node.handlers and self._handler_depth == 2:
            self._suggest(node, "Review nested exception handling for separate recovery steps.")
        self.generic_visit(node)

    def _handler_problem(self, handler: ast.ExceptHandler, final_fallback: bool) -> str | None:
        if handler.type is None:
            return "Replace bare except with specific exception types."
        names = self._exceptions(handler.type)
        if "BaseException" in names:
            return "Catch specific failures instead of BaseException."
        if "Exception" in names and not final_fallback:
            return "Catch Exception only as a final fallback after specific handlers."
        return None

    def _check_handlers(self, node: ast.Try | ast.TryStar) -> None:
        for index, handler in enumerate(node.handlers):
            final_fallback = index > 0 and index == len(node.handlers) - 1
            reason = self._handler_problem(handler, final_fallback)
            if not reason:
                continue
            self.findings.append(
                _Finding(
                    "PY-ERROR-001",
                    self._scope + ast.unparse(node.body[0]),
                    reason,
                    handler.lineno,
                )
            )

    def visit_TryStar(self, node: ast.TryStar) -> None:
        self.visit_Try(node)

    def visit_If(self, node: ast.If) -> None:
        if _has_redundant_else(node):
            self._suggest(node, "Review the else or elif after an unconditional exit.")
        self._visit_branch(node)

    def _visit_branch(self, node: ast.stmt) -> None:
        # Python represents an elif as an If at the same indentation.
        if node.col_offset in self._branches:
            self.generic_visit(node)
            return
        self._enter_branch(node)
        self.generic_visit(node)
        self._branches.pop()

    def _enter_branch(self, node: ast.stmt) -> None:
        self._branches.append(node.col_offset)
        if len(self._branches) == 3:
            self._suggest(node, "Review nested control flow for guard clauses or extraction.")

    def visit_For(self, node: ast.For) -> None:
        self._visit_branch(node)

    def visit_AsyncFor(self, node: ast.AsyncFor) -> None:
        self._visit_branch(node)

    def visit_While(self, node: ast.While) -> None:
        self._visit_branch(node)

    def visit_Raise(self, node: ast.Raise) -> None:
        if node.exc is not None:
            self._check_raised_test_skip(node.exc)
        if isinstance(node.exc, ast.Call) and not re.search(
            r"(?:^|\.)_*raise_if_\w+\.$", self._scope
        ):
            self._review_raise(node, node.exc)
        self.generic_visit(node)

    def _check_raised_test_skip(self, expression: ast.expr) -> None:
        target = expression.func if isinstance(expression, ast.Call) else expression
        symbol = self._symbol(target)
        if symbol == "unittest.SkipTest":
            self._report_disabled_test(expression, symbol)

    def _check_test_decorators(self, decorators: list[ast.expr]) -> None:
        for item in decorators:
            if not isinstance(item, ast.Call):
                self._check_disabled_test(item, item)

    def _check_disabled_test(self, expression: ast.expr, target: ast.expr) -> None:
        symbol = self._symbol(target)
        if _is_unconditional_disable(symbol, expression):
            self._report_disabled_test(expression, symbol)

    def _report_disabled_test(self, expression: ast.expr, symbol: str) -> None:
        self.findings.append(
            _Finding(
                "QUALITY-001",
                self._scope + symbol,
                f"Restore required test execution. Review the new use of {symbol}.",
                expression.lineno,
            )
        )

    def _review_raise(self, node: ast.Raise, call: ast.Call) -> None:
        if self._symbol(call.func).split(".")[-1].startswith(("build_", "_build_")):
            return
        self._check_construction(node, ast.dump(call))

    def _check_construction(self, node: ast.Raise, key: str) -> None:
        if key in self._raised:
            self._suggest(node, "Review repeated raises for a raise_if_ guard or typed factory.")
        elif (node.end_lineno or node.lineno) - node.lineno >= 2:
            self._suggest(node, "Review complex raises for a raise_if_ guard or typed factory.")
        self._raised.add(key)

    def _bind_cast(self, name: str, symbol: str = "") -> None:
        if symbol in _CAST_BINDINGS or self._aliases.get(name, name) in _CAST_BINDINGS:
            self._aliases[name] = symbol

    def _bind_parameters(self, args: ast.arguments) -> None:
        for argument in ast.iter_child_nodes(args):
            if isinstance(argument, ast.arg):
                self._bind_cast(argument.arg)

    def visit_Lambda(self, node: ast.Lambda) -> None:
        self.visit(node.args)
        outer = self._aliases.copy()
        self._bind_parameters(node.args)
        self.visit(node.body)
        self._aliases = outer

    def visit_Assign(self, node: ast.Assign) -> None:
        self.generic_visit(node)
        symbol = self._symbol(node.value)
        for target in node.targets:
            if isinstance(target, ast.Name):
                self._bind_cast(target.id, symbol)

    def visit_Call(self, node: ast.Call) -> None:
        self._check_disabled_test(node, node.func)
        if self._symbol(node.func) in _TYPING_CASTS:
            self.findings.append(
                _Finding(
                    "PY-CAST-001",
                    self._scope + ast.unparse(node),
                    "Supply a value that satisfies the contract instead of using typing.cast.",
                    node.lineno,
                )
            )
        self.generic_visit(node)
