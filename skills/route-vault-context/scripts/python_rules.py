"""Compare Python source snapshots without importing or executing the target."""

from __future__ import annotations

import ast
from collections import Counter
from dataclasses import dataclass, field
import hashlib
import io
import re
import tokenize

_BROAD_IGNORE = re.compile(
    r"#\s*(?:(?:ruff:\s*|flake8:\s*)?noqa\b(?!\s*:\s*[a-z]+\d)"
    r"|(?:type|pyright):\s*ignore\b(?!\s*\[\s*\w))",
    re.IGNORECASE,
)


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


def regressions(baseline: list[str], after: str) -> list[str]:
    existing = Counter(baseline)
    reports: list[str] = []
    for finding in sorted(_inspect(after), key=lambda item: item.line):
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

    validator = _Validator()
    validator.visit(tree)
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT and _BROAD_IGNORE.search(token.string):
            validator.findings.append(
                _Finding(
                    "PY-IGNORE-001",
                    token.line.strip(),
                    "Remove the blanket suppression or specify the diagnostic code.",
                    token.start[0],
                )
            )
    return validator.findings


class _Validator(ast.NodeVisitor):
    def __init__(self) -> None:
        self.findings: list[_Finding] = []
        self._scope = ""
        self._in_class = False
        self._aliases: dict[str, str] = {}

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
                self._aliases[alias.asname or alias.name] = f"{node.module}.{alias.name}"

    def _visit_scope(self, node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        outer = self._scope, self._in_class, self._aliases
        self._scope += node.name + "."
        self._in_class = isinstance(node, ast.ClassDef)
        self._aliases = self._aliases.copy()
        self.generic_visit(node)
        self._scope, self._in_class, self._aliases = outer

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._visit_scope(node)

    def visit_FunctionDef(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        args = node.args
        positional = args.posonlyargs + args.args
        decorators = {self._symbol(expr) for expr in node.decorator_list}
        if self._in_class and not decorators.intersection(
            {"staticmethod", "builtins.staticmethod"}
        ):
            positional = positional[1:]
        for arg in [*positional, args.vararg, *args.kwonlyargs, args.kwarg]:
            if arg is not None and arg.annotation is None:
                self.findings.append(
                    _Finding(
                        "PY-TYPES-001",
                        self._scope + node.name,
                        f"Annotate parameter {arg.arg} of {node.name}.",
                        arg.lineno,
                    )
                )
        if node.returns is None:
            self.findings.append(
                _Finding(
                    "PY-TYPES-001",
                    self._scope + node.name,
                    f"Annotate the return type of {node.name}.",
                    node.lineno,
                )
            )
        self._visit_scope(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self.visit_FunctionDef(node)

    def _exceptions(self, expr: ast.expr) -> set[str]:
        if isinstance(expr, ast.Tuple):
            return {name for elem in expr.elts for name in self._exceptions(elem)}
        return {self._symbol(expr).removeprefix("builtins.")}

    def visit_Try(self, node: ast.Try | ast.TryStar) -> None:
        for index, handler in enumerate(node.handlers):
            if handler.type is None:
                reason = "Replace bare except with specific exception types."
            else:
                names = self._exceptions(handler.type)
                if "BaseException" in names:
                    reason = "Catch specific failures instead of BaseException."
                elif "Exception" in names and (index == 0 or index != len(node.handlers) - 1):
                    reason = "Catch Exception only as a final fallback after specific handlers."
                else:
                    continue
            self.findings.append(
                _Finding(
                    "PY-ERROR-001",
                    self._scope + ast.unparse(node.body[0]),
                    reason,
                    handler.lineno,
                )
            )
        self.generic_visit(node)

    def visit_TryStar(self, node: ast.TryStar) -> None:
        self.visit_Try(node)

    def _is_cast(self, expr: ast.expr) -> bool:
        return (
            isinstance(expr, ast.Call)
            and self._symbol(expr.func) in {"cast", "typing.cast", "typing_extensions.cast"}
            and len(expr.args) == 2
        )

    def visit_Call(self, node: ast.Call) -> None:
        if self._is_cast(node):
            inner = node.args[1]
            if (
                isinstance(inner, ast.Call)
                and self._is_cast(inner)
                and self._symbol(inner.args[0]) in {"object", "builtins.object"}
            ):
                self.findings.append(
                    _Finding(
                        "PY-CAST-001",
                        self._scope + ast.unparse(node),
                        "Fix the incompatible types instead of casting through object.",
                        node.lineno,
                    )
                )
        self.generic_visit(node)
