"""Recognize direct shell checks and explicit unsuccessful stop reports."""

from __future__ import annotations

from itertools import dropwhile, pairwise
from pathlib import Path
import re
import shlex


def shell_segments(command: str) -> list[tuple[list[str], str]]:
    """Pair direct commands with the following operator without evaluating shell code."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    segments: list[tuple[list[str], str]] = []
    arguments: list[str] = []
    try:
        for word in lexer:
            if not word or word.strip(";&|\n"):
                arguments.append(word)
                continue
            if arguments:
                segments.append((arguments, word.strip("\n")))
                arguments = []
    except ValueError:
        return []
    if arguments:
        segments.append((arguments, ""))
    return segments


def _unwrap_uv(argv: list[str]) -> list[str]:
    if Path(argv[0]).name != "uv" or argv[1:2] != ["run"]:
        return argv
    return list(dropwhile(lambda part: part in {"--locked", "--frozen"}, argv[2:]))


def _check_command(argv: list[str]) -> list[str]:
    args = _unwrap_uv(argv)
    if not args:
        return []
    program = Path(args[0]).name
    if not re.fullmatch(r"python(?:3(?:\.\d+)?)?", program):
        return [program, *args[1:]]
    python_args = list(dropwhile(lambda part: part in {"-B", "-I"}, args[1:]))
    if python_args[:1] == ["-m"]:
        return python_args[1:]
    if python_args and Path(python_args[0]).name == "vault_check.py":
        return ["vault_check.py", *python_args[1:]]
    return []


def _is_quality_check(args: list[str]) -> bool:
    if not args:
        return False
    if args[0] in {"pytest", "unittest", "ruff", "mypy", "basedpyright", "shellcheck", "shfmt"}:
        return True
    if args[:2] == ["git", "diff"]:
        return "--check" in args[2:]
    return args[:2] in (
        ["bash", "-n"],
        ["make", "mutation"],
        ["mutmut", "run"],
        ["vault_check.py", "run"],
        ["vault_check.py", "status"],
    )


def _masks_failure(args: list[str], operator: str, fallback: list[str]) -> bool:
    if not _is_quality_check(args):
        return False
    if args[:2] == ["ruff", "check"] and "--exit-zero" in args[2:]:
        return True
    return operator == "||" and fallback in (["true"], [":"], ["exit", "0"])


def masks_check_failure(segments: list[tuple[list[str], str]]) -> bool:
    return any(
        _masks_failure(_check_command(argv), operator, fallback)
        for (argv, operator), (fallback, _) in pairwise([*segments, ([], "")])
    )


def reports_unsuccessful_end(message: str) -> bool:
    outcome = r"(?:FAILED|BLOCKED)"
    punctuation = r"[:\u2013\u2014-]"
    separator = rf"(?:[ \t]*{punctuation}[ \t]*|[ \t]+)"
    bold_label = rf"\*\*{outcome}(?:{punctuation}\*\*[ \t]*|\*\*{separator})"
    label = rf"(?:{bold_label}|{outcome}{separator})"
    return bool(re.match(rf"\s*{label}[^\s*:\u2013\u2014-]", message, re.IGNORECASE))
