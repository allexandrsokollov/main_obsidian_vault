"""Keep reviewed policy metadata attached to its source, independent of line numbers."""

from __future__ import annotations

import argparse
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
import sys

from vault_core import FENCE_RE, Note, VaultError, parse_note

HEADER = "id\tpriority\tenforcement\tcontrol\tscope\tsource\tsection\tfingerprint"
PRIORITIES = {"required", "forbidden", "preference", "workflow", "routing", "reference"}
MODES = {"review", "validator+review", "evidence+review", "route", "reference"}
CONTROL_MODES = {
    "QUALITY-001": "evidence+review",
    "PY-NEST-001": "validator+review",
    "PY-READ-001": "validator+review",
    "PY-ERROR-001": "validator+review",
    "PY-TYPES-001": "validator+review",
    "PY-IMPORT-001": "validator+review",
    "PY-IGNORE-001": "validator+review",
    "PY-CAST-001": "validator+review",
    "FIX-RED-001": "evidence+review",
    "FEATURE-MUT-001": "evidence+review",
    "PY-CHECKS-001": "evidence+review",
    "HUMAN-MERGE-001": "validator+review",
}
SCRIPTS = Path(__file__).resolve().parent
ITEM = re.compile(r"^(?:[-*+] |\d+[.)] |\|)")


@dataclass(frozen=True, slots=True)
class Passage:
    note: Note
    section: str
    line: int
    text: str

    @property
    def key(self) -> str:
        scope = self.note.metadata.get("framework") or self.note.metadata.get("scope")
        language = scope[0] if scope else "vault"
        if self.section in {"Before starting codebase work", "Mandatory acceptance"}:
            language = "code"
        elif self.note.relative_path == "skills/route-vault-context/SKILL.md":
            language = "codex"
        normalized = self.text if FENCE_RE.match(self.text) else " ".join(self.text.split())
        digest = hashlib.sha256(normalized.encode()).hexdigest()[:16]
        return f"{language}\t{self.note.relative_path}\t{self.section}\t{digest}"


def passages(note: Note) -> Iterator[Passage]:
    """Group paragraphs, list items, table rows and fenced examples under their headings."""
    headings = {heading.line: heading for heading in note.headings}
    trail: dict[int, str] = {}
    lines = note.lines
    index = note.frontmatter_end_line
    while index < len(lines):
        start = index
        line = lines[index].strip()
        index += 1
        if index in headings:
            heading = headings[index]
            trail = {depth: title for depth, title in trail.items() if depth < heading.level}
            if heading.level > 1:
                trail[heading.level] = heading.title
            continue
        if not line or line.startswith("<!--"):
            continue
        marker = FENCE_RE.match(line)
        if marker:
            while index < len(lines) and not lines[index].strip().startswith(marker[1]):
                index += 1
            if index == len(lines):
                raise VaultError(f"Unclosed fence in {note.relative_path}:{start + 1}")
            index += 1
        elif line.startswith("|"):
            if index < len(lines) and re.fullmatch(r"\|[- :|]+", lines[index].strip()):
                index += 1
                continue
        else:
            while index < len(lines):
                following = lines[index].strip()
                if (
                    not following
                    or index + 1 in headings
                    or ITEM.match(following)
                    or FENCE_RE.match(following)
                    or following.startswith("Related:")
                ):
                    break
                index += 1
            if line.startswith("Related:"):
                continue
        yield Passage(
            note,
            " / ".join(trail.values()) or note.title,
            start + 1,
            "\n".join(lines[start:index]).strip(),
        )


def sources(root: Path) -> Iterator[Passage]:
    paths = [root / "AGENTS.md", root / "skills/route-vault-context/SKILL.md"]
    for directory in (
        "00 Maps",
        "10 Core",
        "20 Frameworks",
        "30 Playbooks",
        "90 Sources",
    ):
        paths.extend(sorted((root / directory).glob("*.md")))
    for path in paths:
        if not path.is_file():
            continue
        note = parse_note(path.relative_to(root).as_posix(), path.read_text(encoding="utf-8"))
        if note.frontmatter_errors:
            raise VaultError(f"{path.name}: {note.frontmatter_errors}")
        if path in paths[:2] or note.metadata.get("status") == ("active",):
            yield from passages(note)


def metadata(current: str) -> dict[str, str]:
    if not current:
        return {}
    header, *rows = current.splitlines()
    if header != HEADER:
        raise VaultError("Unexpected catalog header")
    result: dict[str, str] = {}
    seen: set[str] = set()
    for row in rows:
        if row.count("\t") != 7:
            raise VaultError(f"Invalid row {row}")
        rule, priority, mode, control, key = row.split("\t", 4)
        if not re.fullmatch(r"[A-Z0-9-]+", rule) or rule in seen or key in result:
            raise VaultError(f"Invalid or duplicate policy {rule}")
        if priority not in PRIORITIES | {"classify"} or mode not in MODES:
            raise VaultError(f"Invalid classification for {rule}")
        if (control == "-" and mode.endswith("+review")) or (
            control != "-" and CONTROL_MODES.get(control) != mode
        ):
            raise VaultError(f"Missing or misplaced control for {rule}")
        if (priority == "reference") != (mode == "reference") or (priority == "routing") != (
            mode == "route"
        ):
            raise VaultError(f"Priority disagrees with enforcement for {rule}")
        result[key] = f"{rule}\t{priority}\t{mode}\t{control}"
        seen.add(rule)
    return result


def sync(root: Path, write: bool, show: str | None) -> int:
    target = root / "policies/catalog.tsv"
    original = target.read_text(encoding="utf-8") if target.exists() else ""
    existing = metadata(original)
    rows = [HEADER]
    pending: list[str] = []
    selected: list[Passage] = []
    for entry in sources(root):
        key = entry.key
        prefix = existing.get(key)
        if prefix is None:
            identifier = "V-" + hashlib.sha256(key.encode()).hexdigest()[:12].upper()
            labels = "reference\treference" if FENCE_RE.match(entry.text) else "classify\treview"
            prefix = f"{identifier}\t{labels}\t-"
        rule, priority, _, control = prefix.split("\t")
        if priority == "classify":
            pending.append(rule)
        if show != "-" and show in (rule, control):
            selected.append(entry)
        rows.append(f"{prefix}\t{key}")
    rendered = "\n".join(rows) + "\n"
    _ = metadata(rendered)
    if len(rows) == 1:
        raise VaultError("No active policy sources")
    if write:
        target.parent.mkdir(exist_ok=True)
        _ = target.write_text(rendered, encoding="utf-8")
        sys.stdout.write(
            f"Updated {target}. Review {len(pending)} unclassified passages before committing."
            + "\n"
        )
    elif original != rendered:
        raise VaultError(
            "Stale catalog. Run with --write, then review the diff "
            "and restore IDs for equivalent rules."
        )
    elif show:
        if not selected:
            raise VaultError(f"Unknown ID {show}")
        for source in selected:
            sys.stdout.write(
                f"{source.note.relative_path}:{source.line}  {source.section}\n{source.text}" + "\n"
            )
    elif pending:
        raise VaultError(f"Classify {len(pending)} passages, starting with {pending[0]}")
    return 0


class Options(argparse.Namespace):
    vault: Path = SCRIPTS.parents[2]
    write: bool = False
    show: str | None = None


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--vault", type=Path, default=SCRIPTS.parents[2])
    mode = parser.add_mutually_exclusive_group()
    _ = mode.add_argument(
        "--write",
        action="store_true",
        help="Refresh sources and mark new obligations for review",
    )
    _ = mode.add_argument(
        "--show", metavar="ID", help="Print a passage or all sources for a control"
    )
    args = parser.parse_args(argv, namespace=Options())
    try:
        return sync(args.vault, args.write, args.show)
    except (VaultError, OSError) as error:
        sys.stderr.write(str(error) + "\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
