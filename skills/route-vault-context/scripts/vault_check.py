"""Explicit verification receipts per checkout. Hooks only inspect local evidence."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile

if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_commands import verification_command
from policy_diff import debt, findings
from quality_gates import Verification, complete_test_run, require_project_policy

MODES = ("change", "fix", "feature")
REQUIRED = ("test", "format", "lint", "mypy", "basedpyright")
COMMANDS = {
    "red": ("pytest",),
    "test": ("pytest", "unittest"),
    "related": ("pytest",),
    "suite": ("pytest",),
    "lint": ("ruff check",),
    "format": ("ruff format",),
    "mypy": ("mypy",),
    "basedpyright": ("basedpyright",),
    "mutation": ("mutmut run", "make mutation"),
}
CONFIG = {
    ".coveragerc",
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
    failed: dict[str, str] = field(default_factory=dict)
    blocked: dict[str, str] = field(default_factory=dict)
    node: str = ""
    red_hash: str = ""
    owner: str = ""
    suite: list[str] = field(default_factory=list)
    resolved: dict[str, str] = field(default_factory=dict)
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
        or not isinstance(state.failed, dict)
        or not isinstance(state.blocked, dict)
        or not re.fullmatch("[a-f0-9]{32}", state.nonce)
        or not isinstance(state.owner, str)
        or not isinstance(state.suite, list)
        or not isinstance(state.resolved, dict)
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
    if state.owner and state.owner != "local-cli":
        remember_checkout(path.parent.parent / "vault-hook-state", state.owner, root)


def remember_checkout(directory: Path, actor: str, root: Path) -> None:
    home = actor_directory(directory, actor)
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    marker = home / hashlib.sha256(os.fsencode(root)).hexdigest()
    if not marker.exists():
        marker.write_text(str(root), encoding="utf-8")


def actor_directory(directory: Path, actor: str) -> Path:
    return directory / ("checks-" + hashlib.sha256(actor.encode()).hexdigest())


def _git(root: Path, *args: str) -> str:
    if not (root / ".git").exists():
        raise ValueError("Run at the root of a Git checkout")
    cmd = ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", *args]
    return subprocess.check_output(cmd, cwd=root, stderr=subprocess.DEVNULL, timeout=4).decode()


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


def verification_input(name: str) -> bool:
    filename = Path(name).name
    return (
        filename in CONFIG
        or name.endswith((".py", ".pyi", ".lock"))
        or filename.startswith(("requirements", "constraints"))
    )


def _snapshot(root: Path) -> dict[str, str]:
    names = _git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
    files: dict[str, str] = {}
    for name in names.split("\0"):
        path = root / name
        if not name:
            continue
        if not path.is_file():
            continue
        if path.resolve() != path:
            raise ValueError("Symlinked inputs require separate verification")
        with path.open("rb") as stream:
            files[name] = hashlib.file_digest(stream, "sha256").hexdigest()
    return files


def _digest(root: Path, files: dict[str, str]) -> str:
    # Bind even unchanged file contents to the reviewed revision and active policy.
    identity = (str(root), _head(root), files, _policy_version(), _environment(root))
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


def _policy_version() -> str:
    folder = Path(__file__).resolve().parent
    digest = hashlib.sha256()
    for script in sorted(folder.glob("*.py")):
        if not script.name.startswith("test_"):
            digest.update(script.name.encode())
            digest.update(script.read_bytes())
    return digest.hexdigest()


def _environment(root: Path) -> list[str]:
    # The checkout snapshot already covers locks, constraints and tracked configuration.
    env = root / ".venv"
    config = env / "pyvenv.cfg"
    if not config.is_file():
        return []
    versions = sorted(path.name for path in env.glob("lib/python*/site-packages/*.dist-info"))
    return [hashlib.sha256(config.read_bytes()).hexdigest(), *versions]


def owner(root: Path) -> str:
    state = _read(root)
    return state.owner if state else ""


def owns(root: Path, session: str) -> bool:
    return bool(session and owner(root) == session)


def report_violation(root: Path, task: str, reason: str) -> None:
    """Post-tool findings must also invalidate the parent's final receipts."""
    with _record_path(root).with_suffix(".lock").open("a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = _read(root)
        if state is not None and state.nonce == task:
            _report(root, state, "failed", reason)


def _identity() -> str:
    return os.environ.get("CODEX_THREAD_ID") or "local-cli"


def _delta(state: Record, files: dict[str, str]) -> list[str]:
    return sorted(
        key for key in state.files.keys() | files.keys() if state.files.get(key) != files.get(key)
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
    return [path for path in changed_inputs(root) if path.suffix in {".py", ".pyi"}]


def changed_inputs(root: Path) -> list[Path]:
    try:
        state = _read(root)
        if not state:
            return []
        root = root.resolve()
        return [root / name for name in _delta(state, _snapshot(root))]
    except READ_ERRORS:
        return []


def _remaining(root: Path, state: Record, files: dict[str, str]) -> list[str]:
    key = _digest(root, files)
    gates: list[str] = list(REQUIRED)
    if state.kind in {"fix", "feature"}:
        gates.append("related")
    if state.suite:
        gates.append("suite")
    missing = [gate for gate in gates if state.receipts.get(gate, {}).get("digest") != key]
    if state.kind in {"fix", "feature"}:
        if not state.node:
            missing.insert(0, "red")
        elif "review red" not in state.receipts:
            missing.insert(0, "review red")
        elif (
            state.red_hash != files.get(state.node.split("::")[0])
            and state.receipts.get("review red-test", {}).get("digest") != key
        ):
            missing.append("review changed RED test")
    if state.kind == "feature" or "mutation" in state.receipts:
        if state.receipts.get("mutation", {}).get("digest") != key:
            missing.append("mutation")
        elif state.receipts.get("review mutation", {}).get("digest") != key:
            missing.append("review mutation results")
    if state.receipts.get("review requirements", {}).get("digest") != key:
        missing.append("review requirements")
    return missing


def pending(root: Path) -> list[str]:
    try:
        state = _read(root)
        return _remaining(root, state, _snapshot(root.resolve())) if state else ["begin"]
    except READ_ERRORS:
        return ["verification unavailable"]


def _inspect_change(root: Path, state: Record, files: dict[str, str]) -> Verification:
    paths = [root / name for name in _delta(state, files)]
    result = Verification(
        pending=_remaining(root, state, files),
        failed=list(state.failed.values()),
        blocked=list(state.blocked.values()),
    )
    for issue in findings(root, paths, state.base, state.baseline_findings):
        target = result.blocked if ": check unavailable" in issue else result.issues
        target.append(issue)
    return result


def status(root: Path) -> Verification:
    try:
        state = _read(root)
        if not state:
            return Verification(["begin"])
        return _inspect_change(root, state, _snapshot(root.resolve()))
    except READ_ERRORS as error:
        return Verification(["verification unavailable"], blocked=[type(error).__name__])


def _tool(gate: str, argv: list[str]) -> list[str]:
    parts = verification_command(argv)
    if len(parts) >= 2 and re.fullmatch(r"python(?:3(?:\.\d+)?)?", parts[0]) and parts[1] == "-m":
        parts = parts[2:]
    elif parts[:1] == ["unittest"]:
        raise ValueError("Use python -m unittest")
    if not any(parts[: len(prefix.split())] == prefix.split() for prefix in COMMANDS[gate]):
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
    require_project_policy(parts)
    if gate == "format" and "--check" not in parts:
        raise ValueError("Use ruff format --check")
    if os.environ.get("PYTHONPATH"):
        raise ValueError("Remove PYTHONPATH before canonical verification")
    return parts


def _red_target(state: Record, files: dict[str, str], parts: list[str]) -> str:
    nodes = [arg for arg in parts if "::" in arg and not arg.startswith("-")]
    if state.kind not in {"fix", "feature"} or len(nodes) != 1:
        raise ValueError("RED requires begin fix or feature and a single pytest node")
    name = nodes[0].split("::")[0]
    path = Path(name)
    if (
        name not in files
        or path.suffix != ".py"
        or not (
            "tests" in path.parts or path.name.startswith("test_") or path.name.endswith("_test.py")
        )
        or _delta(state, files) != [name]
    ):
        raise ValueError("RED requires only the targeted test file to change since begin")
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
    sys.stdout.write(result.stdout)
    return result.returncode, re.sub(r"\x1b\[[0-9;]*m", "", result.stdout)


def _validate_red(node: str, code: int, output: str) -> bool:
    return bool(
        code == 1
        and re.search(rf"^FAILED {re.escape(node)}(?: -|$)", output, re.MULTILINE)
        and re.search(r"^E\s+(?:assert |AssertionError)", output, re.MULTILINE)
        and not re.search(r"\b(?:ERROR|ImportError|ModuleNotFoundError)\b", output)
    )


def _verify(root: Path, state: Record, gate: str, argv: list[str]) -> int:
    if gate == "red" and state.kind not in {"fix", "feature"}:
        raise ValueError("RED requires begin fix or feature")
    if gate == "red" and state.node:
        raise ValueError("RED is already recorded. Review any subsequent test changes.")
    try:
        return _execute_gate(root, state, gate, argv)
    except READ_ERRORS as error:
        reason = str(error) if isinstance(error, ValueError) else type(error).__name__
        _invalidate(state)
        state.blocked[gate] = f"{gate}: {reason}"
        _save(root, state)
        raise


def _invalidate(state: Record) -> None:
    # A test-only RED checkpoint is historical and must never be replayed.
    state.receipts = {
        key: value for key, value in state.receipts.items() if key in {"red", "review red"}
    }


def _start_gate(root: Path, state: Record, gate: str, files: dict[str, str]) -> None:
    missing = _remaining(root, state, files)
    if gate != "red" and {"red", "review red", "review changed RED test"}.intersection(missing):
        raise ValueError("Missing RED or changed RED test. Review the test-only baseline.")
    if gate == "mutation" and {"test", "related", "suite"}.intersection(missing):
        raise ValueError("Run tests first")
    if gate == "mutation":
        state.receipts.pop("review mutation", None)
    state.receipts.pop("review requirements", None)
    state.receipts.pop(gate, None)
    _save(root, state)


def _require_focused_test(gate: str, node: str, parts: list[str]) -> None:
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


def _static_targets(parts: list[str]) -> list[Path]:
    args = parts[2:] if parts[0] == "ruff" else parts[1:]
    return [Path(arg).resolve() for arg in args if not arg.startswith("-")]


def _check_static_scope(parts: list[str], changed_files: list[str]) -> None:
    if parts[0] not in {"mypy", "basedpyright", "ruff"}:
        return
    targets = _static_targets(parts)
    if not targets:
        return  # Project-wide defaults still need the final configuration review.
    for path in map(Path, changed_files):
        if path.suffix not in {".py", ".pyi"} or not path.is_file():
            continue
        if not any(path.resolve().is_relative_to(target) for target in targets):
            raise ValueError(f"Static check omitted changed file {path}")


def _check_selection(state: Record, gate: str, parts: list[str]) -> None:
    if gate not in {"related", "suite"}:
        return
    paths = _suite_paths(parts)
    if gate == "suite":
        if not state.suite or sorted(paths) != sorted(state.suite):
            raise ValueError("Run the suite paths declared at begin")
        return
    focused = Path(state.node.split("::")[0])
    if not state.node or not any(focused.is_relative_to(folder) for folder in paths):
        raise ValueError("Run the related test file or its directory")


def _suite_paths(parts: list[str]) -> list[str]:
    paths = [arg for arg in parts[1:] if not arg.startswith("-")]
    options = {"-q", "-v", "-vv", "-x", "--disable-warnings", "--tb=short", "--tb=long"}
    if any(arg.startswith("-") and arg not in options for arg in parts[1:]):
        raise ValueError("Unexpected test selection option")
    if any("::" in arg for arg in paths):
        raise ValueError("A suite cannot select individual nodes")
    return paths


def _record_red(state: Record, files: dict[str, str], node: str) -> None:
    state.node = node
    state.red_hash = files[node.split("::")[0]]
    sys.stdout.write(
        "Confirm the failure reason and report the test-only diff before implementation.\n"
    )


def _record_failure(root: Path, state: Record, command_hash: str, reason: str) -> int:
    _invalidate(state)
    state.failed[command_hash] = reason
    _save(root, state)
    sys.stderr.write(reason + "\n")
    return 1


def _run_unchanged(
    root: Path, state: Record, argv: list[str], files: dict[str, str]
) -> tuple[int, str]:
    original = _digest(root, files)
    result = _run_tool(argv)
    if _digest(root, _snapshot(root)) != original or token(root) != state.nonce:
        raise ValueError("Inputs changed while checking. Rerun.")
    return result


def _validate_selection(state: Record, files: dict[str, str], gate: str, parts: list[str]) -> str:
    node = _red_target(state, files, parts) if gate == "red" else state.node
    _require_focused_test(gate, node, parts)
    _check_selection(state, gate, parts)
    _check_static_scope(parts, _delta(state, files))
    return node


def _selected_inputs(args: list[str]) -> str:
    return json.dumps(
        [arg for arg in args if not arg.startswith("-") and (Path(arg).exists() or "::" in arg)]
    )


def _execute_gate(root: Path, state: Record, gate: str, argv: list[str]) -> int:
    files = _snapshot(root)
    _start_gate(root, state, gate, files)
    parts = _tool(gate, argv)
    node = _validate_selection(state, files, gate, parts)
    code, output = _run_unchanged(root, state, argv, files)
    command_hash = hashlib.sha256(json.dumps(argv).encode()).hexdigest()
    state.blocked.pop(gate, None)
    if gate == "red":
        if not _validate_red(node, code, output):
            raise ValueError("Expected pytest assertion failure for the edited node")
        _record_red(state, files, node)
    elif code:
        return _record_failure(root, state, command_hash, f"{gate} failed (exit {code})")
    if gate in {"test", "related", "suite"} and not complete_test_run(parts[0], output):
        raise ValueError("Incomplete test run. Check for skipped or missing tests.")
    receipt = {
        "digest": _digest(root, files),
        "head": _head(root),
        "tool": parts[0],
        "selection": _selected_inputs(parts[1:]),
        "counts": ", ".join(re.findall(r"[0-9]+ (?:passed|failed|skipped|errors?)\b", output))
        if gate in {"red", "test", "suite", "related"}
        else "",
        "exit": str(code),
        "command_hash": command_hash,
    }
    _record_success(root, state, gate, receipt)
    return 0


def _record_success(root: Path, state: Record, gate: str, receipt: dict[str, str]) -> None:
    state.failed.pop(receipt["command_hash"], None)
    state.receipts[gate] = receipt
    _save(root, state)
    if gate == "mutation":
        sys.stdout.write("Review mutation results and survivor dispositions separately.\n")


def _review(root: Path, state: Record, args: argparse.Namespace) -> int:
    subject, reason = args.subject, args.reason
    files = _snapshot(root)
    label = {
        "red": "review red",
        "mutation": "review mutation results",
        "red-test": "review changed RED test",
        "requirements": "review requirements",
    }[subject]
    if label not in _remaining(root, state, files) or not reason.strip():
        raise ValueError("A pending review and a specific reason are required")
    if subject == "red-test" and state.node.split("::")[0] not in files:
        raise ValueError("Restore the RED test before reviewing the change")
    receipt = {"digest": _digest(root, files), "reason": reason.strip()}
    if subject == "red":
        if not args.report.strip() or receipt["digest"] != state.receipts["red"]["digest"]:
            raise ValueError("Review the unchanged test-only failure and provide --report")
        receipt["report"] = args.report.strip()
    if subject == "requirements":
        _confirm_requirements(root, state, files)
        receipt.update(_evidence(args, _delta(state, files)))
    state.receipts[f"review {subject}"] = receipt
    _save(root, state)
    return 0


def _confirm_requirements(root: Path, state: Record, files: dict[str, str]) -> None:
    result = _inspect_change(root, state, files)
    if result.pending != ["review requirements"] or result.issues:
        raise ValueError("Resolve violations and rerun all mandatory checks before review")
    if result.failed or result.blocked:
        raise ValueError("Verification remains incomplete")


def _evidence(args: argparse.Namespace, changes: list[str]) -> dict[str, str]:
    requirements = _references(args.requirement)
    reviews = _references(args.test_review)
    tests = {path for path in changes if _test_file(Path(path))}
    if not requirements or not args.scope.strip() or not tests.issubset(reviews):
        raise ValueError("Supply --scope, --requirement ID=ref and --test-review path=ref")
    return {
        "scope": args.scope.strip(),
        "requirements": json.dumps(requirements),
        "tests": json.dumps(reviews),
    }


def _references(values: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for value in values:
        key, _, detail = value.partition("=")
        if not key.strip() or not detail.strip() or key in result:
            raise ValueError("Expected distinct ID=evidence references")
        result[key] = detail.strip()
    return result


def _test_file(path: Path) -> bool:
    return path.suffix == ".py" and (
        "tests" in path.parts or path.name.startswith("test_") or path.name.endswith("_test.py")
    )


def _report(root: Path, state: Record, outcome: str, reason: str) -> str:
    if not reason.strip():
        raise ValueError("Describe the violation or unavailable check")
    _invalidate(state)
    reports = state.failed if outcome == "failed" else state.blocked
    item = "manual-" + secrets.token_hex(5)
    reports[item] = f"{item} {reason.strip()}"
    _save(root, state)
    return item


def _resolve(root: Path, state: Record, item: str, reason: str) -> int:
    manual = item == "manual" or item.startswith("manual-")
    if not manual or not reason.strip() or item not in state.failed | state.blocked:
        raise ValueError("Identify an open manual finding and its resolution")
    if _remaining(root, state, _snapshot(root)) != ["review requirements"]:
        raise ValueError("Rerun all mandatory checks before resolving a finding")
    finding = state.failed.pop(item, "") or state.blocked.pop(item)
    state.resolved[item] = f"{finding} -> {reason.strip()}"
    _save(root, state)
    return 0


def _raise_if_invalid_suite(paths: list[str]) -> None:
    for name in paths:
        if (
            not name
            or Path(name).is_absolute()
            or ".." in Path(name).parts
            or name.startswith("-")
            or "::" in name
        ):
            raise ValueError("Expected repository-relative suite paths")


def _begin(root: Path, args: argparse.Namespace) -> int:
    previous = _read(root)
    if previous and not args.replace:
        if (previous.owner, previous.kind, previous.suite) != (_identity(), args.kind, args.suite):
            raise ValueError("Active task. Inspect status, join it or explicitly replace it")
        sys.stdout.write(previous.nonce + "\n")
        return 0
    _raise_if_invalid_suite(args.suite)
    state = Record(
        args.kind,
        secrets.token_hex(16),
        _head(root),
        _snapshot(root),
        owner=_identity(),
        suite=args.suite,
    )
    state.baseline_findings = debt(root, state.base)
    if previous:
        _archive(root, previous, args.replace)
    _save(root, state)
    sys.stdout.write(state.nonce + "\n")
    return 0


def _archive(root: Path, previous: Record, expected: str) -> None:
    if previous.nonce != expected or previous.failed or previous.blocked:
        raise ValueError("Wrong task or unresolved findings. Preserve the record")
    if _git(root, "status", "--porcelain"):
        raise ValueError("Use a clean checkout when changing tasks")
    path = _record_path(root)
    archive = path.parent / "history"
    archive.mkdir(mode=0o700, exist_ok=True)
    destination = archive / f"{previous.nonce}.json"
    if destination.exists() and json.loads(destination.read_text(encoding="utf-8")) == asdict(
        previous
    ):
        return
    with destination.open("x", encoding="utf-8") as stream:
        json.dump(asdict(previous), stream)


def _owned_record(root: Path) -> Record:
    current = _read(root)
    if current is None:
        raise ValueError("Use begin before editing")
    if current.owner != _identity():
        raise ValueError("Only the baseline owner can record checks. Return results to the parent")
    return current


def _act(root: Path, args: argparse.Namespace) -> int:
    if args.action == "begin":
        return _begin(root, args)
    current = _owned_record(root)
    if args.action == "report":
        item = _report(root, current, args.outcome, args.reason)
        sys.stdout.write(item + "\n")
        return 0
    if args.action == "resolve":
        return _resolve(root, current, args.item, args.reason)
    if args.action == "review":
        return _review(root, current, args)
    return _verify(root, current, args.gate, args.command)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    begin = actions.add_parser("begin")
    begin.add_argument("kind", choices=MODES)
    begin.add_argument("--replace", metavar="PREVIOUS_TASK")
    begin.add_argument("--suite", action="append", default=[])
    run = actions.add_parser("run")
    run.add_argument("gate", choices=sorted(COMMANDS))
    run.add_argument("command", nargs=argparse.REMAINDER)
    review = actions.add_parser("review")
    review.add_argument("subject", choices=("red", "red-test", "mutation", "requirements"))
    review.add_argument("--reason", required=True)
    review.add_argument("--scope", default="")
    review.add_argument("--requirement", action="append", default=[])
    review.add_argument("--test-review", action="append", default=[])
    review.add_argument("--report", default="")
    resolve = actions.add_parser("resolve")
    resolve.add_argument("item")
    resolve.add_argument("--reason", required=True)
    report = actions.add_parser("report")
    report.add_argument("outcome", choices=("failed", "blocked"))
    report.add_argument("--reason", required=True)
    actions.add_parser("status")
    args = parser.parse_args(argv)
    root = Path.cwd().resolve()
    try:
        if args.action == "status":
            result = status(root)
            sys.stdout.write(
                json.dumps(
                    {
                        "outcome": result.outcome,
                        "task": token(root),
                        "base": base(root),
                        **asdict(result),
                    }
                )
                + "\n"
            )
            return int(result.outcome != "PASSED")
        path = _record_path(root)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with path.with_suffix(".lock").open("a", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return _act(root, args)
    except BlockingIOError:
        sys.stderr.write("A verification command is in progress. Run commands serially." + "\n")
        return 1
    except READ_ERRORS as error:
        sys.stderr.write(f"Verification unavailable: {error}" + "\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
