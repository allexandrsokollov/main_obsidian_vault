"""Turn prompt hints into bounded excerpts and paths from the existing maps."""

from __future__ import annotations

from pathlib import Path
import re

from vault_core import MAP_FILES, VaultIndex, get_section, route_context

MAX_CONTEXT = 5600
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


def _signals(prompt: str) -> dict[str, list[str]]:
    def mentions(pattern: str) -> bool:
        return re.search(rf"\b(?:{pattern})\b", prompt, re.IGNORECASE) is not None

    routes: dict[str, list[str]] = {}

    def select(name: str, signal: str) -> None:
        routes.setdefault(name, []).append(signal)

    depends_call = re.search(r"\bDepends\(", prompt) is not None
    python = (
        mentions(
            r"python3?|pytest|mypy|(?:based)?pyright|ruff|fastapi|django|drf|"
            r"sqlalchemy|faststream|httpx"
        )
        or re.search(r"\.pyi?\b", prompt, re.IGNORECASE) is not None
        or depends_call
    )
    bash = (
        mentions(r"bash|shellcheck|shfmt")
        or re.search(r"\.sh\b", prompt, re.IGNORECASE) is not None
    )
    project = mentions(r"hyperdrive(?:-\d+)?")
    tracing = mentions(TRACING)
    integration = mentions(
        r"shared[- ]librar(?:y|ies)|cross[- "
        r"]service|compatibility|transport|consumer update|shared[- ]contract"
    )
    delivery = mentions(
        r"git|github|gitlab|commit|push|worktree|(?:pull|merge)[- ]requests?|pr|mr|auto[- ]?merge"
    )
    rollout = mentions(r"deploy(?:ment|ing)?s?|argocd|rollout|live (?:acceptance|testing)")
    handoff = mentions(r"hand[- ]?off")
    if python:
        select("python", "Any Python change")
        # Test helpers and fixtures also introduce signatures.
        select("python", "New code, refactor, architecture")
        if mentions(r"module|file organization"):
            select("python", "New module, one-file organization, module refactor")
        if mentions(r"fastapi"):
            select("python", "FastAPI endpoint, settings, errors")
        if mentions(r"faststream"):
            select("python", "FastStream subscribers and RPC")
        if depends_call or mentions(
            r"dependency injection|dependency providers?|(?:generator|yield) dependenc(?:y|ies)|"
            r"(?:request|message)[- ]scoped|subscribers?|rpc (?:error|exception)s?"
        ):
            select("python", "Dependency injection and scoped providers")
        if mentions(r"django|drf"):
            select("python", "Django/DRF view, settings, errors")
        if mentions(r"logging|observability"):
            select("python", "Logging or diagnostic observability")
        if integration or mentions(
            r"logging|observability|canonical factory|dependency integration"
        ):
            select("python", "Shared library, canonical factory, dependency integration")
        if integration:
            select("python", "Cross-service transport or compatibility")
        if tracing:
            select("python", "Cross-service tracing or telemetry")
            for pattern, signal in TRACE_STACKS:
                if mentions(pattern):
                    select("python", signal)
    if bash:
        select("bash", "Any Bash change")
        if mentions("executable|refactor|script"):
            select("bash", "New executable or refactor")
        if mentions("portable|portability|interpreter"):
            select("bash", "Portability or interpreter change")
        if mentions("destructive|privileged|secret|untrusted"):
            select(
                "bash",
                "Destructive, privileged, secret-bearing, or untrusted-input script",
            )
    for language in ("python", "bash"):
        if language not in routes:
            continue
        if mentions(r"fix(?:es|ing)?|bug|behavior change|implement|feature|regression"):
            select(language, "Bug fix or behavior change")
        if mentions(r"tests?|testing|pytest|fixtures?"):
            select(language, "Test creation or test-quality review")
        if mentions("review"):
            select(language, "Code review")
    if project:
        # A ticket by itself gives no evidence of the implementation language.
        routes["hyperdrive"] = []
        if mentions(r"front[ -]?end|tsx|jsx"):
            select("hyperdrive", "Frontend implementation or review")
        if python:
            select("hyperdrive", "Python implementation or review")
        if integration or tracing:
            select(
                "hyperdrive",
                (
                    "Shared library, contract, cross-service, "
                    "compatibility, transport, or consumer update"
                ),
            )
        if delivery:
            select("hyperdrive", "Branch, worktree, push, or merge-request work")
        if rollout:
            select("hyperdrive", "Deployment or live Hyperdrive testing")
    if delivery:
        select("delivery", "Git delivery")
    if rollout:
        select("delivery", "Deployment or live acceptance")
    if mentions(r"test performance|benchmark tests?|speed up tests?|pytest speed"):
        select("delivery", "Test performance")
    if handoff:
        select("delivery", "Cross-chat handoff")
        select("codex", "Noisy exploration or handoff")
    if mentions(r"codex|agents\.md|retrospective"):
        select("codex", "Placement or personalization")
        if mentions(r"agents\.md|repository contract"):
            select("codex", "Repository contract")
        if mentions("plan|planning|prompt"):
            select("codex", "Task prompt or plan")
        if mentions("retrospective"):
            select("codex", "Retrospective")
    return routes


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
    routes = _signals(prompt)
    if not routes:
        return ""
    index = VaultIndex.build(vault)
    targets: dict[str, list[str]] = {}
    if routes.keys() & {"python", "bash", "hyperdrive"}:
        gate = index.find_note("Workflow and Quality Gates")
        targets[gate.relative_path] = ["Before starting codebase work"]

    if (
        "hyperdrive" in routes
        and "python" not in routes
        and re.search(rf"\b(?:{TRACING})\b", prompt, re.IGNORECASE)
    ):
        targets[index.find_note("Distributed Tracing").relative_path] = []
        targets[index.find_note("Tracing Acceptance").relative_path] = []

    for name, signals in routes.items():
        if not signals:
            targets[index.find_note(MAP_FILES[name]).relative_path] = []
            continue
        for source in route_context(index, name, tuple(signals)).sources:
            if source.reason == "Code review":
                if (
                    source.path.endswith("Test Quality Rubric.md")
                    and "Test creation or test-quality review" not in signals
                ):
                    continue
                if (
                    source.path.endswith("Python Module Organization.md")
                    and "New module, one-file organization, module refactor" not in signals
                ):
                    continue
            if source.heading is None:
                targets[source.path] = []
            elif source.path not in targets or targets[source.path]:
                headings = targets.setdefault(source.path, [])
                if source.heading not in headings:
                    headings.append(source.heading)

    lines = [
        (
            "Vault guidance. Read applicable sources below. Confirm "
            "scope before acting. Routing grants no permission."
        )
    ]
    for source_path, headings in targets.items():
        lines.append(source_path + (" #" + " / ".join(headings) if headings else ""))
    for title, heading, prefix in EXCERPTS:
        path = next((p for p in targets if Path(p).stem == title), None)
        if not path or (targets[path] and heading not in targets[path]):
            continue
        section = get_section(index.find_note(path), heading)
        for match in re.finditer(r"^- [^\n]+(?:\n +[^\n]+)*", section.content, re.MULTILINE):
            bullet = match.group()
            if bullet.startswith("- " + prefix):
                excerpt = f"{heading} — {' '.join(bullet[2:].split())}"
                if excerpt not in lines and len("\n".join([*lines, excerpt])) <= MAX_CONTEXT:
                    lines.append(excerpt)
                break
    return "\n".join(lines)[:MAX_CONTEXT]
