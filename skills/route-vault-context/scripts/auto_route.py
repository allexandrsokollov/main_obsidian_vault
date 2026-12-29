"""Turn prompt hints into bounded excerpts and paths from the existing maps."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
import re

from vault_core import MAP_FILES, RouteSource, VaultIndex, get_section, route_context

MAX_CONTEXT = 5600
BEHAVIOR = r"fix(?:es|ing)?|bug|behavior change|implement|feature|regression"
TESTING = r"tests?|testing|pytest|fixtures?"
TRACING = r"tracing|telemetry|opentelemetry|otel|signoz|traceparent"
TRACE_STACKS = (
    (r"fastapi|httpx", "FastAPI or HTTPX tracing"),
    (r"faststream|nats", "FastStream or NATS tracing"),
    (r"sqlalchemy|database", "SQLAlchemy or database tracing"),
    (r"collector|signoz", "Collector or SigNoz delivery and shutdown"),
    (
        r"native logging|execution context",
        "OpenTelemetry execution context or native logging",
    ),
    (r"acceptance|service.template", "Tracing acceptance or service-template approval"),
)


@dataclass(frozen=True, slots=True)
class RoutePlan:
    signals: dict[str, list[str]]
    hyperdrive_tracing: bool


def _agent_hook_review(mentions: Callable[[str], bool]) -> bool:
    if not mentions(r"hooks?") or mentions(r"react hooks?"):
        return False
    return mentions(r"agents?|sub[- ]?agents?|rulebook|vault")


def _select_frontend(mentions: Callable[[str], bool], signals: list[str]) -> None:
    if not mentions(r"front[ -]?end|tsx|jsx"):
        return
    signals.append("Frontend implementation or review")
    if mentions(BEHAVIOR) or mentions(TESTING):
        signals.append("Behavior change or test review")


def select_routes(prompt: str) -> RoutePlan:
    def mentions(pattern: str) -> bool:
        return re.search(rf"\b(?:{pattern})\b", prompt, re.IGNORECASE) is not None

    routes: dict[str, list[str]] = {}
    if _uses_python(prompt, mentions):
        routes["python"] = _python_signals(prompt, mentions)
    if mentions(r"bash|shellcheck|shfmt") or re.search(r"\.sh\b", prompt, re.IGNORECASE):
        routes["bash"] = _bash_signals(mentions)
    for signals in routes.values():
        _select_checks(mentions, signals)
    _select_hyperdrive(mentions, routes)
    _select_delivery(mentions, routes)
    _select_codex(mentions, routes)
    return RoutePlan(routes, _needs_tracing_notes(mentions, routes))


def _uses_python(prompt: str, mentions: Callable[[str], bool]) -> bool:
    return bool(
        mentions(
            r"python3?|pytest|mypy|(?:based)?pyright|ruff|fastapi|django|drf|"
            r"sqlalchemy|faststream|httpx"
        )
        or re.search(r"\.pyi?\b", prompt, re.IGNORECASE)
        or re.search(r"\bDepends\(", prompt)
    )


def _python_signals(prompt: str, mentions: Callable[[str], bool]) -> list[str]:
    # Test helpers and fixtures also introduce signatures.
    signals = ["Any Python change", "New code, refactor, architecture"]
    if mentions(r"module|file organization"):
        signals.append("New module, one-file organization, module refactor")
    _select_framework(prompt, mentions, signals)
    _select_integration(mentions, signals)
    _select_tracing(mentions, signals)
    return signals


def _select_framework(prompt: str, mentions: Callable[[str], bool], signals: list[str]) -> None:
    if mentions(r"fastapi"):
        signals.append("FastAPI endpoint, settings, errors")
    if mentions(r"faststream"):
        signals.append("FastStream subscribers and RPC")
    if re.search(r"\bDepends\(", prompt) or mentions(
        r"dependency injection|dependency providers?|(?:generator|yield) dependenc(?:y|ies)|"
        r"(?:request|message)[- ]scoped|subscribers?|rpc (?:error|exception)s?"
    ):
        signals.append("Dependency injection and scoped providers")
    if mentions(r"django|drf"):
        signals.append("Django/DRF view, settings, errors")


def _is_integration(mentions: Callable[[str], bool]) -> bool:
    return mentions(
        r"shared[- ]librar(?:y|ies)|cross[- ]service|compatibility|transport|"
        r"consumer update|shared[- ]contract"
    )


def _select_integration(mentions: Callable[[str], bool], signals: list[str]) -> None:
    integration = _is_integration(mentions)
    if mentions(r"logging|observability"):
        signals.append("Logging or diagnostic observability")
    if integration or mentions(r"logging|observability|canonical factory|dependency integration"):
        signals.append("Shared library, canonical factory, dependency integration")
    if integration:
        signals.append("Cross-service transport or compatibility")


def _select_tracing(mentions: Callable[[str], bool], signals: list[str]) -> None:
    if not mentions(TRACING):
        return
    signals.append("Cross-service tracing or telemetry")
    for pattern, signal in TRACE_STACKS:
        if mentions(pattern):
            signals.append(signal)


def _bash_signals(mentions: Callable[[str], bool]) -> list[str]:
    signals = ["Any Bash change"]
    if mentions("executable|refactor|script"):
        signals.append("New executable or refactor")
    if mentions("portable|portability|interpreter"):
        signals.append("Portability or interpreter change")
    if mentions("destructive|privileged|secret|untrusted"):
        signals.append("Destructive, privileged, secret-bearing, or untrusted-input script")
    return signals


def _select_checks(mentions: Callable[[str], bool], signals: list[str]) -> None:
    if mentions(BEHAVIOR):
        signals.append("Bug fix or behavior change")
    if mentions(TESTING):
        signals.append("Test creation or test-quality review")
    if mentions("review"):
        signals.append("Code review")


def _is_delivery(mentions: Callable[[str], bool]) -> bool:
    return mentions(
        r"git|github|gitlab|commit|push|worktree|(?:pull|merge)[- ]requests?|pr|mr|auto[- ]?merge"
    )


def _is_rollout(mentions: Callable[[str], bool]) -> bool:
    return mentions(r"deploy(?:ment|ing)?s?|argocd|rollout|live (?:acceptance|testing)")


def _select_hyperdrive(mentions: Callable[[str], bool], routes: dict[str, list[str]]) -> None:
    if not mentions(r"hyperdrive(?:-\d+)?"):
        return
    # A ticket by itself gives no evidence of the implementation language.
    signals: list[str] = []
    routes["hyperdrive"] = signals
    _select_frontend(mentions, signals)
    if "python" in routes:
        signals.append("Python implementation or review")
    if _is_integration(mentions) or mentions(TRACING):
        signals.append(
            "Shared library, contract, cross-service, compatibility, transport, or consumer update"
        )
    if _is_delivery(mentions):
        signals.append("Branch, worktree, push, or merge-request work")
    if _is_rollout(mentions):
        signals.append("Deployment or live Hyperdrive testing")


def _needs_tracing_notes(mentions: Callable[[str], bool], routes: dict[str, list[str]]) -> bool:
    return "hyperdrive" in routes and "python" not in routes and mentions(TRACING)


def _select_delivery(mentions: Callable[[str], bool], routes: dict[str, list[str]]) -> None:
    signals: list[str] = []
    if _is_delivery(mentions):
        signals.append("Git delivery")
    if _is_rollout(mentions):
        signals.append("Deployment or live acceptance")
    if mentions(r"test performance|benchmark tests?|speed up tests?|pytest speed"):
        signals.append("Test performance")
    if mentions(r"hand[- ]?off"):
        signals.append("Cross-chat handoff")
        routes["codex"] = ["Noisy exploration or handoff"]
    if signals:
        routes["delivery"] = signals


def _select_codex(mentions: Callable[[str], bool], routes: dict[str, list[str]]) -> None:
    agent_hooks = _agent_hook_review(mentions)
    if not mentions(r"codex|agents\.md|retrospective") and not agent_hooks:
        return
    signals = routes.setdefault("codex", [])
    signals.append("Placement or personalization")
    if mentions(r"agents\.md|repository contract"):
        signals.append("Repository contract")
    if mentions("plan|planning|prompt"):
        signals.append("Task prompt or plan")
    if mentions("retrospective") or agent_hooks:
        signals.append("Retrospective")


# Keep complete source bullets, including their wrapped lines. The map and
# section remain authoritative when an excerpt does not fit.
EXCERPTS = (
    (
        "Workflow and Quality Gates",
        "Before starting codebase work",
        "Check `list_projects`",
    ),
    ("Git and Review", "Required", "Leave formal approval"),
    ("Frontend Changes", "Before planning", "Identify the target checkout"),
    ("Workflow and Quality Gates", "Non-negotiable workflow", "Behavior fixes"),
    ("Bash Workflow and Quality Gates", "Non-negotiable workflow", "Behavior fixes"),
    ("Clean Code and Architecture", "Forbidden", "Bare `except`"),
    ("Clean Code and Architecture", "Forbidden", "Do not use `typing.cast`"),
    ("Code Readability", "Required", "Split production functions"),
    ("Dependency Injection", "Provider choice", "Prefer a single `yield`"),
    ("Typing and DTO Contracts", "Function signatures", "Type every argument"),
    ("Workflow and Quality Gates", "Non-negotiable workflow", "Applicable tests"),
    ("Bash Workflow and Quality Gates", "Non-negotiable workflow", "Applicable tests"),
    (
        "Distributed Tracing",
        "Ownership and propagation",
        "Identify one instrumentation",
    ),
    ("Delivery and Acceptance", "Before changing a target", "Immediately before"),
    ("Integration Boundaries", "Required", "For a shared-library"),
    ("Workflow and Quality Gates", "Non-negotiable workflow", "After implementing"),
)


def context(vault: Path, prompt: str) -> str:
    """Return advisory context only. A matched keyword never grants authority."""
    return render_routes(vault, select_routes(prompt))


def render_routes(vault: Path, plan: RoutePlan, *, index: VaultIndex | None = None) -> str:
    if not plan.signals:
        return ""
    index = index or VaultIndex.build(vault)
    targets = route_targets(index, plan)
    lines = _source_lines(targets)
    _append_excerpts(index, targets, lines)
    return "\n".join(lines)[:MAX_CONTEXT]


def route_targets(index: VaultIndex, plan: RoutePlan) -> dict[str, list[str]]:
    targets: dict[str, list[str]] = {}
    if plan.signals.keys() & {"python", "bash", "hyperdrive"}:
        gate = index.find_note("Workflow and Quality Gates")
        targets[gate.relative_path] = ["Before starting codebase work"]

    if plan.hyperdrive_tracing:
        targets[index.find_note("Distributed Tracing").relative_path] = []
        targets[index.find_note("Tracing Acceptance").relative_path] = []

    for name, signals in plan.signals.items():
        _add_map_targets(index, targets, name, signals)
    return targets


def _add_map_targets(
    index: VaultIndex, targets: dict[str, list[str]], name: str, signals: list[str]
) -> None:
    if not signals:
        targets[index.find_note(MAP_FILES[name]).relative_path] = []
        return
    for source in route_context(index, name, tuple(signals)).sources:
        if _applies(source, signals):
            _add_source(targets, source)


def _applies(source: RouteSource, signals: list[str]) -> bool:
    if source.reason != "Code review":
        return True
    if source.path.endswith("Test Quality Rubric.md"):
        return bool(
            {"Bug fix or behavior change", "Test creation or test-quality review"} & set(signals)
        )
    if source.path.endswith("Python Module Organization.md"):
        return "New module, one-file organization, module refactor" in signals
    return True


def _add_source(targets: dict[str, list[str]], source: RouteSource) -> None:
    if source.heading is None:
        targets[source.path] = []
        return
    if source.path in targets and not targets[source.path]:
        return
    headings = targets.setdefault(source.path, [])
    if source.heading not in headings:
        headings.append(source.heading)


def _source_lines(targets: dict[str, list[str]]) -> list[str]:
    lines = [
        (
            "Vault guidance. Read applicable sources below. Confirm "
            "scope before acting. Routing grants no permission."
        )
    ]
    for source_path, headings in targets.items():
        lines.append(source_path + (" #" + " / ".join(headings) if headings else ""))
    return lines


def _append_excerpts(index: VaultIndex, targets: dict[str, list[str]], lines: list[str]) -> None:
    for title, heading, prefix in EXCERPTS:
        path = next((p for p in targets if Path(p).stem == title), None)
        if not path or (targets[path] and heading not in targets[path]):
            continue
        section = get_section(index.find_note(path), heading)
        excerpt = _find_excerpt(section.content, heading, prefix)
        if excerpt and excerpt not in lines and len("\n".join([*lines, excerpt])) <= MAX_CONTEXT:
            lines.append(excerpt)


def _find_excerpt(content: str, heading: str, prefix: str) -> str:
    for match in re.finditer(r"^- [^\n]+(?:\n +[^\n]+)*", content, re.MULTILINE):
        bullet = match.group()
        if bullet.startswith("- " + prefix):
            return f"{heading} — {' '.join(bullet[2:].split())}"
    return ""
