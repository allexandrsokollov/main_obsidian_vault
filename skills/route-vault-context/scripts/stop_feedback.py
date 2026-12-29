"""Keep Stop feedback concise and independent of the verification record."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from contextlib import suppress
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from textwrap import shorten

from auto_route import select_routes
from check_commands import reports_unsuccessful_end
from quality_gates import Verification

_SHORT_REASONS = {
    "Check ownership of shell edits outside the assigned files.": "Check shell edit ownership",
    "Production changes observed before the test-only RED review.": "Edit before RED review",
}

_SUCCESS = re.compile(
    r"^\s*[*#\s]*(?:passed|done|completed|finished|success)\b"
    r"|\b(?:all (?:mandatory |required )?checks passed|ready (?:to|for) (?:merge|review|delivery)"
    r"|overall passed|verification passed|(?:everything|all checks|all tests) (?:is |are )?green"
    r"|(?:task|work|implementation|feature|fix|delivery)"
    r" (?:is )?(?:done|complete|finished|passed))\b",
    re.IGNORECASE,
)
_DELIVERY = re.compile(
    r"^(?:please\s+)?(?:push|commit|open|create|submit|publish)\b", re.IGNORECASE
)
_VERIFY = re.compile(
    r"^(?:please\s+)?(?:verify|validate|ship)\b"
    r"|^(?:please\s+)?(?:check|confirm|run|rerun|report)\s+"
    r"(?:(?:the|all|mandatory|required|final|quality)\s+)*(?:checks|gates|verification|acceptance)\b",
    re.IGNORECASE,
)
_LOCAL_WORK = re.compile(
    r"\b(?:fix(?:es|ing)?|implement|edit|write|refactor|code|tests?|checks?|gates?|"
    r"verification|quality|delivery|handoff|commit|push|merge)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class Gap:
    root: Path | None
    task: str
    result: Verification
    revision: str = ""


def claims_success(reply: str) -> bool:
    positive = re.sub(r"\b(?:not|never|isn't|aren't)\s+ready\b", "", reply, flags=re.IGNORECASE)
    return bool(_SUCCESS.search(positive))


def remember_request(
    state: Path, turn: object, prompt: str, collect: Callable[[], list[Gap]]
) -> None:
    """Keep only digests of a request or the evidence predating an unrelated turn."""
    if not isinstance(turn, str) or not turn.strip():
        return
    with suppress(OSError):
        path = _request_path(state)
        if _requests_verification(prompt.strip()):
            _save(path, _digest(turn))
            return
        path.unlink(missing_ok=True)
        if state.is_dir() and _ordinary_prompt(prompt):
            _remember_gaps(path, turn, collect())


def _ordinary_prompt(prompt: str) -> bool:
    if not prompt.strip() or _LOCAL_WORK.search(prompt):
        return False
    routes = select_routes(prompt).signals
    return not (routes.keys() & {"python", "bash"}) and "Git delivery" not in routes.get(
        "delivery", []
    )


def _remember_gaps(path: Path, turn: str, gaps: list[Gap]) -> None:
    if gaps and all(_comparable(gap) for gap in gaps):
        _save(path, _digest(turn) + "\n" + _gap_digest(gaps))


def _comparable(gap: Gap) -> bool:
    if not gap.task or gap.root is None:
        return False
    if gap.revision:
        return True
    return gap.result.blocked == ["Checkout unavailable"] and not gap.root.exists()


def _requests_verification(prompt: str) -> bool:
    if _VERIFY.match(prompt):
        return True
    if not _DELIVERY.match(prompt):
        return False
    return "Git delivery" in select_routes(prompt).signals.get("delivery", [])


def _request_path(state: Path) -> Path:
    return state.with_name("request-" + state.name)


def _digest(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


def _save(path: Path, digest: str) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as folder:
        draft = Path(folder) / "digest"
        draft.write_text(digest, encoding="ascii")
        draft.replace(path)


def _matches(path: Path, digest: str) -> bool:
    return path.is_file() and path.read_bytes() == digest.encode("ascii")


def is_acceptance(state: Path, message: dict[str, object]) -> bool:
    if claims_success(str(message.get("last_assistant_message", ""))):
        return True
    turn = message.get("turn_id")
    if not turn:
        return False
    try:
        return _matches(_request_path(state), _digest(turn))
    except OSError:
        return True


def feedback(state: Path, gaps: list[Gap], message: dict[str, object], *, acceptance: bool) -> str:
    """Always check the current verdict. Cache only a digest of displayed evidence."""
    notice = state.with_name("stop-" + state.name)
    if not gaps:
        with suppress(OSError):
            notice.unlink(missing_ok=True)
        return ""
    if message.get("stop_hook_active"):
        return ""
    reply = str(message.get("last_assistant_message", ""))
    if (
        reply.strip()
        and _already_seen(state, notice, gaps, message.get("turn_id"))
        and not acceptance
    ):
        return ""
    return _assess(reply, gaps)


def _assess(reply: str, gaps: list[Gap]) -> str:
    outcome = "FAILED" if any(gap.result.outcome == "FAILED" for gap in gaps) else "BLOCKED"
    return "" if _accurate_report(reply, outcome, gaps) else _render(outcome, gaps)


def _gap_digest(gaps: list[Gap]) -> str:
    return _digest([asdict(gap) for gap in gaps])


def _already_seen(state: Path, notice: Path, gaps: list[Gap], turn: object) -> bool:
    digest = _gap_digest(gaps)
    turn_key = _digest(turn) if turn else ""
    try:
        path = _request_path(state)
        prior = path.read_bytes() if path.is_file() else b""
        previous_turn, separator, baseline = prior.partition(b"\n")
        if turn_key and separator and previous_turn == turn_key.encode():
            return _matches_baseline(notice, digest, turn_key, baseline)
        return _seen_on_earlier_turn(notice, digest, turn_key)
    except OSError:
        return False


def _matches_baseline(notice: Path, digest: str, turn_key: str, baseline: bytes) -> bool:
    if baseline == digest.encode():
        return True
    _save(notice, digest + "\n" + turn_key)
    return False


def _seen_on_earlier_turn(notice: Path, digest: str, turn_key: str) -> bool:
    prior = notice.read_bytes() if notice.is_file() else b""
    previous, _, previous_turn = prior.partition(b"\n")
    if previous != digest.encode() or not re.fullmatch(rb"(?:[0-9a-f]{64})?", previous_turn):
        _save(notice, digest + "\n" + turn_key)
        return False
    return not turn_key or previous_turn != turn_key.encode()


def _accurate_report(reply: str, outcome: str, gaps: list[Gap]) -> bool:
    if not reports_unsuccessful_end(reply) or claims_success(reply):
        return False
    if not reply.lstrip("* \t\r\n").upper().startswith(outcome):
        return False
    return all(_mentions_failure(reply.casefold(), gap.result) for gap in gaps)


def _mentions_failure(reply: str, result: Verification) -> bool:
    if result.outcome != "FAILED":
        return True
    first = (result.issues or result.failed)[0]
    if first.startswith("manual-"):
        return _mentions_manual_reason(reply, first)
    return _mentions_diagnostic(reply, first.casefold())


def _mentions_manual_reason(reply: str, first: str) -> bool:
    item, _, reason = first.partition(" ")
    if item in reply or (reason and reason.casefold() in reply):
        return True
    label = _SHORT_REASONS.get(reason)
    return bool(label and re.search(r"\b" + re.escape(label.casefold()) + r"\b", reply))


def _mentions_diagnostic(reply: str, first: str) -> bool:
    name, _, detail = first.partition(": ")
    if name.endswith((".py", ".pyi")):
        return Path(name).name in reply or detail.partition(":")[0] in reply
    return bool(name and re.search(r"\b" + re.escape(name.split()[0]) + r"\b", reply))


def _render(outcome: str, gaps: list[Gap]) -> str:
    names = Counter(gap.root.name for gap in gaps if gap.root)
    summary = _describe(gaps[0], names) if len(gaps) == 1 else _multiple(gaps, names)
    return (
        f"QUALITY-001: {outcome}. {summary}\n"
        "Run vault_check.py status in each available checkout. Reconcile findings and "
        f"rerun required checks. If stopping, report {outcome} with causes and gaps."
    )


def _multiple(gaps: list[Gap], names: Counter[str]) -> str:
    lines = [_checkout_list(gaps, names), *_combined_details(gaps)]
    return "\n".join(line for line in lines if line)


def _combined_details(gaps: list[Gap]) -> list[str]:
    combined = Verification([])
    for gap in gaps:
        combined.failed.extend(gap.result.issues + gap.result.failed)
        combined.blocked.extend(gap.result.blocked)
        combined.pending.extend(gap.result.pending)
    return _details(combined)


def _checkout_list(gaps: list[Gap], names: Counter[str]) -> str:
    missing = [_label(gap.root, names) for gap in gaps if _unavailable(gap)]
    active = [
        f"{_label(gap.root, names)} ({gap.result.outcome})" for gap in gaps if not _unavailable(gap)
    ]
    return _checkout_names(active, missing)


def _unavailable(gap: Gap) -> bool:
    return "Checkout unavailable" in gap.result.blocked


def _checkout_names(active: list[str], missing: list[str]) -> str:
    lines = []
    if active:
        lines.append("Checkouts: " + ", ".join(active))
    if missing:
        lines.append("Unavailable: " + ", ".join(missing) + ". Inspect task history.")
    return "\n".join(shorten(line, 320, placeholder=" …") for line in lines)


def _describe(gap: Gap, names: Counter[str]) -> str:
    result = gap.result
    label = _label(gap.root, names)
    return f"{label}: {result.outcome}. " + " | ".join(_details(result))


def _details(result: Verification) -> list[str]:
    sections = [
        _summarize("Failures", result.issues + result.failed),
        _summarize("Blocked", result.blocked),
        _summarize("Pending", result.pending),
    ]
    return [section for section in sections if section]


def _label(root: Path | None, names: Counter[str]) -> str:
    if root is None:
        return "Unknown checkout"
    name = str(Path(root.parent.name, root.name)) if names[root.name] > 1 else root.name
    return shorten(name, 100, placeholder="…")


def _summarize(label: str, entries: list[str]) -> str:
    if not entries:
        return ""
    grouped = Counter(re.sub(r"^manual-[0-9a-f]{10} ", "", item) for item in entries)
    details = [_detail(reason, count) for reason, count in grouped.most_common()]
    return f"{label} ({len(entries)}): " + shorten(", ".join(details), 140, placeholder=" …")


def _detail(reason: str, count: int) -> str:
    text = shorten(_SHORT_REASONS.get(reason, reason), 100, placeholder="…")
    return f"{text} (x{count})" if count > 1 else text
