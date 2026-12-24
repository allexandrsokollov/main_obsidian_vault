"""Recognize direct shell checks and explicit unsuccessful stop reports."""

from __future__ import annotations

from collections.abc import Iterator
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


def _is_uv_option(word: str, arguments: Iterator[str]) -> bool:
    if word in {"--locked", "--frozen", "--offline", "--no-sync"}:
        return True
    name, separator, value = word.partition("=")
    if name != "--extra":
        return False
    if not separator:
        value = next(arguments, "")
    return bool(value.strip()) and not value.startswith("-")


def _split_uv_run(argv: list[str]) -> tuple[list[str], list[str]]:
    """Consume only known wrapper options, leaving the tool arguments intact."""
    arguments = iter(argv[2:])
    options: list[str] = []
    for word in arguments:
        if word == "--":
            break
        if not _is_uv_option(word, arguments):
            return options, [word, *arguments]
        options.append(word)
    return options, list(arguments)


def _is_uv_run(argv: list[str]) -> bool:
    return Path(argv[0]).name == "uv" and argv[1:2] == ["run"]


def verification_command(argv: list[str]) -> list[str]:
    """Identify the tool without changing the command sent to the subprocess."""
    if not argv:
        return []
    if not _is_uv_run(argv):
        return [Path(argv[0]).name, *argv[1:]]
    options, tool = _split_uv_run(argv)
    if "--locked" not in options and "--frozen" not in options:
        raise ValueError("Use uv run --locked or --frozen for verification")
    if "--no-sync" in options or not tool or tool[0].startswith("-"):
        raise ValueError("Use uv run with supported options and a verification tool")
    return tool


def _check_command(argv: list[str]) -> list[str]:
    args = _split_uv_run(argv)[1] if _is_uv_run(argv) else argv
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
