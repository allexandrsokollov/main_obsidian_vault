"""Acceptance decisions shared by the verification CLI and stop hooks."""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import takewhile
import re

# A narrower command may be useful for diagnosis. It cannot certify the full gate.
_BYPASS = {
    "--ignore",
    "--ignore-glob",
    "--extend-ignore",
    "--per-file-ignores",
    "--extend-per-file-ignores",
    "--deselect",
    "--exclude",
    "--extend-exclude",
    "--disable-error-code",
    "--ignore-errors",
    "--ignore-missing-imports",
    "--cov-fail-under",
    "--no-cov",
    "--no-cov-on-fail",
    "--exit-zero",
    "--isolated",
    "--select",
    "--config-file",
    "--config",
    "--override-ini",
    "-o",
}


@dataclass(slots=True)
class Verification:
    pending: list[str]
    failed: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    blocked: list[str] = field(default_factory=list)

    @property
    def outcome(self) -> str:
        if self.failed or self.issues:
            return "FAILED"
        if self.pending or self.blocked:
            return "BLOCKED"
        return "PASSED"


def _is_test_filter(tool: str, option: str) -> bool:
    if tool == "unittest":
        return option.startswith("-k")
    if tool != "pytest":
        return False
    if option in {
        "--lf",
        "--last-failed",
        "--sw",
        "--stepwise",
        "--sw-skip",
        "--stepwise-skip",
        "--sw-reset",
        "--stepwise-reset",
    }:
        return True
    return bool(re.match(r"^-[qvs]*[km]", option))


def require_project_policy(parts: list[str]) -> None:
    options = list(takewhile(lambda arg: arg != "--", parts[1:]))
    if parts[:2] == ["ruff", "check"] and "--no-fix" not in options:
        raise ValueError("Use ruff check --no-fix for verification")
    for option in options:
        if option.partition("=")[0] in _BYPASS or _is_test_filter(parts[0], option):
            raise ValueError("Use the canonical command without verification overrides")


def complete_test_run(tool: str, output: str) -> bool:
    if tool == "unittest":
        return bool(
            re.search(r"Ran [1-9]\d* tests?\b", output) and re.search(r"^OK$", output, re.MULTILINE)
        )
    if re.search(r"\b[1-9]\d* (?:skipped|xfailed|xpassed|deselected|failed|errors?)\b", output):
        return False
    return bool(re.search(r"\b[1-9]\d* passed\b", output))
