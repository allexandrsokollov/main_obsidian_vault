"""Explicit verification receipts per checkout. Hooks only inspect local evidence."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from policy_diff import debt

MODES = ("change", "fix", "feature")
REQUIRED = ("test", "format", "lint", "mypy", "basedpyright")
COMMANDS = {
    "red": ("pytest",),
    "test": ("pytest", "unittest"),
    "lint": ("ruff check",),
    "format": ("ruff format",),
    "mypy": ("mypy",),
    "basedpyright": ("basedpyright",),
    "mutation": ("mutmut run", "make mutation"),
}
CONFIG = {
    "setup.cfg",
    "tox.ini",
    "pyproject.toml",
    "pytest.ini",
    "mypy.ini",
    ".mypy.ini",
    "pyrightconfig.json",
    "basedpyrightconfig.json",
    "ruff.toml",
    ".ruff.toml",
    "Pipfile",
    "Makefile",
    ".python-version",
    "mutmut_config.py",
}
READ_ERRORS = (OSError, ValueError, TypeError, subprocess.SubprocessError)


@dataclass(slots=True)
class Record:
    kind: str
    nonce: str
    base: str
    files: dict[str, str]
    receipts: dict[str, dict[str, str]] = field(default_factory=dict)
    node: str = ""
    red_hash: str = ""
    baseline_findings: dict[str, list[str]] = field(default_factory=dict)


def _record_path(root: Path) -> Path:
    home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    key = hashlib.sha256(os.fsencode(root.resolve())).hexdigest()
    return home / "vault-checks" / f"{key}.json"


def _read(root: Path) -> Record | None:
    path = _record_path(root)
    if not path.is_file():
        return None
    state = Record(**json.loads(path.read_text(encoding="utf-8")))
    if (
        state.kind not in MODES
        or not re.fullmatch("(?:[a-f0-9]{40}(?:[a-f0-9]{24})?)?", state.base)
        or not isinstance(state.files, dict)
        or not isinstance(state.baseline_findings, dict)
        or not isinstance(state.receipts, dict)
        or not re.fullmatch("[a-f0-9]{32}", state.nonce)
        or not isinstance(state.node, str)
        or not isinstance(state.red_hash, str)
    ):
        raise ValueError("Invalid verification record")
    for name in state.files:
        if Path(name).is_absolute() or ".." in Path(name).parts:
            raise ValueError("Invalid baseline path")
    for result in state.receipts.values():
        if not isinstance(result, dict) or "digest" not in result:
            raise ValueError("Invalid receipt")
    return state


def _save(root: Path, state: Record) -> None:
    path = _record_path(root)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", dir=path.parent, delete=False, encoding="utf-8"
    ) as stream:
        json.dump(asdict(state), stream)
    os.replace(stream.name, path)


def _git(root: Path, *args: str) -> str:
    if not (root / ".git").exists():
        raise ValueError("Run at the root of a Git checkout")
    cmd = ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", *args]
    return subprocess.check_output(
        cmd, cwd=root, stderr=subprocess.DEVNULL, timeout=4
    ).decode()


def _head(root: Path) -> str:
    head = _git(root, "rev-parse", "--revs-only", "HEAD").strip()
    if head and not re.fullmatch("[a-f0-9]{40}(?:[a-f0-9]{24})?", head):
        raise ValueError("Expected HEAD commit")
    return head


def base(root: Path) -> str:
    try:
        state = _read(root)
        return state.base if state else ""
    except READ_ERRORS:
        return ""


def _snapshot(root: Path) -> dict[str, str]:
    names = _git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
    files: dict[str, str] = {}
    for name in names.split("\0"):
        path = root / name
        if not (
            path.name in CONFIG
            or name.endswith((".py", ".pyi", ".lock"))
            or path.name.startswith(("requirements", "constraints"))
        ):
            continue
        if not path.is_file():
            continue
        if path.resolve() != path:
            raise ValueError("Symlinked inputs require separate verification")
        with path.open("rb") as stream:
            files[name] = hashlib.file_digest(stream, "sha256").hexdigest()
    return files


def _digest(files: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def _delta(state: Record, files: dict[str, str]) -> list[str]:
    return sorted(
        key
        for key in state.files.keys() | files.keys()
        if state.files.get(key) != files.get(key)
    )


def token(root: Path) -> str:
    """One workflow identity. Starting a new task invalidates earlier receipts."""
    try:
        state = _read(root)
        return state.nonce if state else ""
    except READ_ERRORS:
        return ""


def baseline_findings(root: Path) -> dict[str, list[str]]:
    try:
        state = _read(root)
        return state.baseline_findings if state else {}
    except READ_ERRORS:
        return {}


def changed(root: Path) -> list[Path]:
    try:
        state = _read(root)
        if not state:
            return []
        root = root.resolve()
        return [
            root / n
            for n in _delta(state, _snapshot(root))
            if n.endswith((".py", ".pyi"))
        ]
    except READ_ERRORS:
        return []


def _remaining(state: Record, files: dict[str, str]) -> list[str]:
    key = _digest(files)
    missing = [
        gate for gate in REQUIRED if state.receipts.get(gate, {}).get("digest") != key
    ]
    if state.kind == "fix":
        if not state.node:
            missing.insert(0, "red")
        elif (
            state.red_hash != files.get(state.node.split("::")[0])
            and state.receipts.get("review red-test", {}).get("digest") != key
        ):
            missing.append("review changed RED test")
    if state.kind == "feature":
        if state.receipts.get("mutation", {}).get("digest") != key:
            missing.append("mutation")
        elif state.receipts.get("review mutation", {}).get("digest") != key:
            missing.append("review mutation results")
    return missing


def pending(root: Path) -> list[str]:
    try:
        state = _read(root)
        return _remaining(state, _snapshot(root.resolve())) if state else ["begin"]
    except READ_ERRORS:
        return ["verification unavailable"]


def _tool(gate: str, argv: list[str]) -> list[str]:
    parts = argv.copy()
    if parts:
        parts[0] = Path(parts[0]).name
    if parts[:2] == ["uv", "run"]:
        parts = parts[2:]
        while parts and parts[0] in {"--frozen", "--locked"}:
            parts.pop(0)
    if (
        len(parts) >= 2
        and re.fullmatch(r"python(?:3(?:\.\d+)?)?", parts[0])
        and parts[1] == "-m"
    ):
        parts = parts[2:]
    elif parts[:1] == ["unittest"]:
        raise ValueError("Use python -m unittest")
    if not any(
        parts[: len(prefix.split())] == prefix.split() for prefix in COMMANDS[gate]
    ):
        raise ValueError(f"Expected one of {COMMANDS[gate]}")
    excluded = {
        "-h",
        "-V",
        "--help",
        "--version",
        "--collect-only",
        "--co",
        "--fix",
        "--unsafe-fixes",
        "--fix-only",
        "--exit-zero",
        "--diff",
        "--statistics",
        "--show-files",
        "--show-settings",
        "--show-config",
        "--dry-run",
        "--exit-non-zero-on-fix",
        "--verifytypes",
        "--show-traceback",
        "--show-sources",
        "--writebaseline",
        "--createstub",
        "--plugins",
        "--fixtures",
        "--markers",
        "--trace-config",
        "--explain",
        "--init",
    }
    if any(arg.split("=")[0] in excluded for arg in parts):
        raise ValueError("Expected a non-mutating verification command")
    if parts[:2] == ["make", "mutation"] and len(parts) != 2:
        raise ValueError("Expected make mutation")
    if (
        parts[0] == "ruff"
        and "--config" in parts
        and any("=" in item for item in parts)
    ):
        raise ValueError("Verify with the project's effective Ruff policy")
    if gate == "format" and "--check" not in parts:
        raise ValueError("Use ruff format --check")
    if os.environ.get("PYTHONPATH"):
        raise ValueError("Remove PYTHONPATH before canonical verification")
    return parts


def _red_target(state: Record, files: dict[str, str], parts: list[str]) -> str:
    nodes = [arg for arg in parts if "::" in arg and not arg.startswith("-")]
    if state.kind != "fix" or len(nodes) != 1:
        raise ValueError("RED requires begin fix and a single pytest node")
    name = nodes[0].split("::")[0]
    path = Path(name)
    if (
        name not in files
        or path.suffix != ".py"
        or not (
            "tests" in path.parts
            or path.name.startswith("test_")
            or path.name.endswith("_test.py")
        )
        or _delta(state, files) != [name]
    ):
        raise ValueError(
            "RED requires only the targeted test file to change since begin fix"
        )
    return nodes[0]


def _run_tool(argv: list[str]) -> tuple[int, str]:
    result = subprocess.run(
        argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
        text=True,
        errors="replace",
    )
    print(result.stdout, end="")
    return result.returncode, re.sub(r"\x1b\[[0-9;]*m", "", result.stdout)


def _passed(parts: list[str], output: str) -> bool:
    if parts[0] == "unittest":
        return bool(
            re.search(r"Ran [1-9]\d* tests?\b", output)
            and re.search(r"^OK$", output, re.MULTILINE)
        )
    return bool(re.search(r"\b[1-9]\d* passed\b", output))


def _validate_red(node: str, code: int, output: str) -> bool:
    return bool(
        code == 1
        and re.search(rf"^FAILED {re.escape(node)}(?: -|$)", output, re.MULTILINE)
        and re.search(r"^E\s+(?:assert |AssertionError)", output, re.MULTILINE)
        and not re.search(r"\b(?:ERROR|ImportError|ModuleNotFoundError)\b", output)
    )


def _verify(root: Path, state: Record, gate: str, argv: list[str]) -> int:
    files = _snapshot(root)
    missing = _remaining(state, files)
    if gate != "red" and "red" in missing:
        raise ValueError(
            "Missing RED or changed RED test. Review the test-only baseline."
        )
    if gate == "mutation" and "test" in missing:
        raise ValueError("Run tests first")
    if gate == "red" and state.node:
        raise ValueError("RED is already recorded. Review any subsequent test changes.")
    if gate == "mutation":
        state.receipts.pop("review mutation", None)
    state.receipts.pop(gate, None)
    _save(root, state)
    parts = _tool(gate, argv)
    node = _red_target(state, files, parts) if gate == "red" else state.node
    if (
        gate in ("red", "test")
        and node
        and (
            parts[0] != "pytest"
            or parts[-1] != node
            or any(
                option
                not in {
                    "-q",
                    "-v",
                    "-vv",
                    "-x",
                    "--disable-warnings",
                    "--tb=short",
                    "--tb=long",
                    "--color=no",
                }
                for option in parts[1:-1]
            )
        )
    ):
        raise ValueError(f"Use one exact pytest node (e.g. pytest -q): {node}")
    code, output = _run_tool(argv)
    if _snapshot(root) != files or token(root) != state.nonce:
        raise ValueError("Inputs changed while checking. Rerun.")
    if gate == "red":
        if not _validate_red(node, code, output):
            raise ValueError("Expected pytest assertion failure for the edited node")
        state.node = node
        state.red_hash = files[node.split("::")[0]]
        print(
            "Confirm the failure reason and report the test-only diff before implementation."
        )
    elif code or (gate == "test" and not _passed(parts, output)):
        raise ValueError(f"{gate} did not pass (exit {code})")
    state.receipts[gate] = {
        "digest": _digest(files),
        "head": _head(root),
        "tool": parts[0],
        "exit": str(code),
        "command_hash": hashlib.sha256(json.dumps(argv).encode()).hexdigest(),
    }
    _save(root, state)
    if gate == "mutation":
        print("Review mutation results and survivor dispositions separately.")
    return 0


def _review(root: Path, state: Record, subject: str, reason: str) -> int:
    files = _snapshot(root)
    label = (
        "review mutation results"
        if subject == "mutation"
        else "review changed RED test"
    )
    if label not in _remaining(state, files) or not reason.strip():
        raise ValueError("A pending review and a specific reason are required")
    if subject == "red-test" and state.node.split("::")[0] not in files:
        raise ValueError("Restore the RED test before reviewing the change")
    state.receipts[f"review {subject}"] = {
        "digest": _digest(files),
        "reason": reason.strip(),
    }
    _save(root, state)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("begin").add_argument("kind", choices=MODES)
    run = actions.add_parser("run")
    run.add_argument("gate", choices=sorted(COMMANDS))
    run.add_argument("command", nargs=argparse.REMAINDER)
    review = actions.add_parser("review")
    review.add_argument("subject", choices=("red-test", "mutation"))
    review.add_argument("--reason", required=True)
    actions.add_parser("status")
    args = parser.parse_args(argv)
    root = Path.cwd().resolve()
    try:
        if args.action == "status":
            remaining = pending(root)
            print(json.dumps({"pending": remaining}))
            return int(bool(remaining))
        path = _record_path(root)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with path.with_suffix(".lock").open("a", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if args.action == "begin":
                state = Record(
                    args.kind, secrets.token_hex(16), _head(root), _snapshot(root)
                )
                state.baseline_findings = debt(root, state.base)
                _save(root, state)
                return 0
            current = _read(root)
            if current is None:
                raise ValueError("Use begin before editing")
            if args.action == "review":
                return _review(root, current, args.subject, args.reason)
            return _verify(root, current, args.gate, args.command)
    except BlockingIOError:
        print(
            "A verification command is in progress. Run commands serially.",
            file=sys.stderr,
        )
        return 1
    except READ_ERRORS as error:
        print(f"Verification unavailable: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
