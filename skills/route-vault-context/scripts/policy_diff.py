"""Check Python changes against a Git revision without importing project code."""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys

from python_rules import fingerprints, regressions


def git(root: Path, *args: str) -> bytes:
    return subprocess.run(
        [
            "git",
            "-c",
            "core.fsmonitor=false",
            "-c",
            "core.hooksPath=/dev/null",
            "--no-pager",
            "--no-replace-objects",
            *args,
        ],
        cwd=root,
        capture_output=True,
        timeout=4,
        check=True,
    ).stdout


def revision(root: Path, base: str) -> str:
    return (
        git(root, "rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}")
        .decode()
        .strip()
    )


def debt(root: Path, base: str) -> dict[str, list[str]]:
    """Store finding fingerprints, never local source text, on files dirty at begin."""
    result: dict[str, list[str]] = {}
    for path in diff_paths(root, base):
        if path.is_file() and path.resolve() == path and path.stat().st_size <= 2**21:
            result[path.relative_to(root).as_posix()] = fingerprints(
                path.read_text(encoding="utf-8-sig")
            )
    return result


def findings(
    root: Path,
    paths: list[Path],
    base: str,
    baseline: dict[str, list[str]] | None = None,
    *,
    include_advice: bool = False,
) -> list[str]:
    """Compare regular worktree files only. Missing baselines mean a new file."""
    errors: list[str] = []
    for path in paths:
        name = path.relative_to(root).as_posix()
        if path.suffix not in {".py", ".pyi"} or not path.exists():
            continue
        if path.resolve() != path or not path.is_file() or path.stat().st_size > 2**21:
            errors.append(f"{name}: check unavailable for link, non-regular or oversized file")
            continue
        text = path.read_text(encoding="utf-8-sig")
        prior = _previous_findings(root, name, base, baseline)
        reports = regressions(prior, text, include_advice=include_advice)
        errors.extend(f"{name}: {issue}" for issue in reports)
    return errors


def _previous_findings(
    root: Path, name: str, base: str, baseline: dict[str, list[str]] | None
) -> list[str]:
    if baseline is not None and name in baseline:
        return baseline[name]
    return fingerprints(_read_original(root, name, base))


def _read_original(root: Path, name: str, base: str) -> str:
    if not base or not git(root, "ls-tree", "-z", base, "--", f":(literal){name}"):
        return ""
    return git(root, "cat-file", "blob", f"{base}:{name}").decode("utf-8-sig")


def diff_paths(root: Path, base: str) -> list[Path]:
    pattern = ["--", "*.py", "*.pyi"]
    names = (
        git(root, "ls-files", "--cached", "-z", *pattern)
        if not base
        else git(
            root,
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "--name-only",
            "-z",
            "--no-renames",
            "--diff-filter=ACMT",
            base,
            *pattern,
        )
    )
    names += git(root, "ls-files", "--others", "--exclude-standard", "-z", *pattern)
    return sorted({root / entry.decode() for entry in names.split(b"\0") if entry})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="HEAD", help="Trusted baseline commit or ref")
    opts = parser.parse_args()
    try:
        root = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").decode().rstrip("\n"))
        base = revision(root, opts.base)
        paths = diff_paths(root, base)
        errors = findings(root, paths, base)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.stderr.write(
            f"Check unavailable ({type(exc).__name__}). Check Git base, paths and encoding." + "\n"
        )
        return 2
    for message in errors:
        sys.stdout.write(message + "\n")
    sys.stdout.write(
        f"{len(paths)} Python files checked against {base[:12]}. {len(errors)} findings." + "\n"
    )
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
