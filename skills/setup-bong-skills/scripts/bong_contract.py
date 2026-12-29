"""Canonical assignment parsing shared by planning, tracker and coordinator.

Fingerprints identify content; they are not approvals. The authority store must
protect the approved snapshot and its project, parent and revision binding.
"""

from __future__ import annotations

import fnmatch
import functools
import hashlib
import json
import re
from pathlib import Path
from typing import Any

SCRIPT_VERSION = 10
VERSION = 1
_FIELD = re.compile(r"^\s*(?:-\s*)?(Parent|Blocked\s+by|Touches|Verification|Review\s+depth|Labels|Method|Design|Bootstrap|Contracts)\s*:\s*(.*?)\s*$", re.I)
_ALLOWED_CONTRACTS = frozenset({"api", "db-schema", "db-migration", "openapi", "shared-types", "auth", "jobs", "config"})
_HEADING = re.compile(r"^\s*(?:#{1,6}\s+(.+?)|\*\*([^*]+)\*\*)\s*$")
# A requirement reference in parentheses after the ID names the requirement the criterion serves. Never AC-n.
_REQUIREMENT_REF = r"(?!AC-)[A-Z][A-Z0-9]*(?:-[A-Z][A-Z0-9]*)*-[0-9]+(?:\.[0-9]+)*"
# One pattern for every accepted criterion form: '- [ ] AC-1: text', '- [ ] AC-1 (REQ-1): text', '(keeps)' before the colon.
# Groups: 1 ID, 2 requirement, 3 keeps. mark_keeps and the parser both use it, so they cannot disagree.
_CRITERION_HEAD = re.compile(rf"^\s*-\s*\[[ xX]\]\s*([A-Za-z][A-Za-z0-9._-]*)(?:\s*\(({_REQUIREMENT_REF})\))?(\s*\(keeps\))?\s*:")
_CRITERION = re.compile(_CRITERION_HEAD.pattern + r"\s*(\S.*)$")
_CRITERION_FORM = ("an acceptance condition must look like '- [ ] AC-1: text'. To name the requirement it serves, write "
                   "'- [ ] AC-1 (REQ-1): text'. A condition that already holds is '- [ ] AC-1 (keeps): text'.")
_CHECKBOX = re.compile(r"^\s*-\s*\[[ xX]\]")
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
_EMPTY = {"none", "n/a", "-"}
_STATES = {"ready-for-agent", "in-progress", "in-review", "blocked", "needs-human", "needs-grilling", "needs-triage"}


def _visible_lines(text: str) -> list[tuple[str, bool]]:
    """Mask comments and mark fenced lines, without interpreting their content."""
    out: list[tuple[str, bool]] = []
    comment = False
    fence = ""
    for original in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = ""
        rest = original
        while rest:
            if comment:
                end = rest.find("-->")
                if end < 0:
                    break
                rest = rest[end + 3:]
                comment = False
            else:
                start = rest.find("<!--")
                if start < 0:
                    line += rest
                    break
                line += rest[:start]
                rest = rest[start + 4:]
                comment = True
        match = _FENCE.match(line)
        inside = bool(fence)
        if match:
            marker = match.group(1)
            if not fence:
                fence = marker
                inside = True
            elif marker[0] == fence[0] and len(marker) >= len(fence):
                inside = True
                fence = ""
        out.append((line.rstrip(), inside))
    return out


def mark_keeps(text: str, ident: str) -> str:
    """Return the ticket markdown with criterion `ident` marked (keeps), keeping its other lines as they are.

    Raises ValueError when the criterion is absent from the text or already keeps, so a caller never reports a change
    that did not happen."""
    lines, changed, kept_already = [], False, False
    for line in text.split("\n"):
        head = _CRITERION_HEAD.match(line)
        if head and head.group(1) == ident and not changed and not kept_already:
            if head.group(3):
                kept_already = True
            else:
                colon = head.end() - 1  # The head ends at the colon.
                line = line[:colon].rstrip() + " (keeps)" + line[colon:]
                changed = True
        lines.append(line)
    if kept_already:
        raise ValueError(f"{ident} already keeps")
    if not changed:
        raise ValueError(f"{ident} is not an acceptance condition in the ticket file")
    return "\n".join(lines)


def parse_body(body: str) -> dict[str, Any]:
    """Return single-valued controls and named sections; reject blank or repeated controls."""
    fields: dict[str, str] = {}
    sections: dict[str, list[str]] = {"description": []}
    section = "description"
    for line, fenced in _visible_lines(body):
        field = None if fenced else _FIELD.match(line)
        if field:
            name = re.sub(r"\s+", "_", field.group(1).lower())
            value = field.group(2).strip()
            if name in fields:
                raise ValueError(f"repeated {name.replace('_', ' ')} field")
            if not value:
                raise ValueError(f"blank {name.replace('_', ' ')} field")
            fields[name] = value
            continue
        heading = None if fenced else _HEADING.match(line)
        if heading:
            section = " ".join((heading.group(1) or heading.group(2)).lower().split())
            if section in sections:
                raise ValueError(f"repeated {section} section")
            sections[section] = []
            continue
        if not fenced or section != "acceptance criteria":
            sections[section].append(line)
    cleaned = {key: "\n".join(value).strip() for key, value in sections.items()}
    criteria: list[dict[str, str]] = []
    ids: set[str] = set()
    for line in cleaned.pop("acceptance criteria", "").splitlines():
        match = _CRITERION.match(line)
        if match:
            ident, ref, keeps, text = match.groups()
            if ident in ids:
                raise ValueError(f"duplicate acceptance condition {ident}")
            ids.add(ident)  # A "(keeps)" criterion already holds and must keep holding; absent keeps the fingerprint.
            criteria.append({"id": ident, "text": text.strip(), **({"requirement": ref} if ref else {}),
                             **({"keeps": True} if keeps else {})})
        elif _CHECKBOX.match(line):
            raise ValueError(_CRITERION_FORM)
        elif line.strip():
            if not criteria or not line[:1].isspace():
                raise ValueError("unrecognized acceptance condition text")
            criteria[-1]["text"] += "\n" + line.strip()
    return {"fields": fields, "sections": cleaned, "criteria": criteria}


def validate_labels(labels: set[str] | list[str]) -> str:
    values = set(labels)
    states = values & _STATES
    if len(states) > 1:
        raise ValueError("conflicting workflow states")
    if {"spec", "ticket"} <= values:
        raise ValueError("a parent cannot be a child")
    if "prototype" in values and "ready-for-agent" in values:
        raise ValueError("a prototype cannot be ready for implementation")
    return next(iter(states), "none")


def validate_selector(selector: str) -> tuple[str, str]:
    kind, sep, pattern = selector.strip().partition(":")
    if not sep or kind not in {"literal", "glob"} or not pattern:
        raise ValueError("selector must begin literal: or glob:")
    parts = pattern.split("/")
    if (pattern.startswith("/") or re.match(r"^[A-Za-z]:", pattern) or "\\" in pattern or "\x00" in pattern
            or any(p in {"", ".", ".."} for p in parts) or (kind == "glob" and pattern == "**")):
        raise ValueError("selector must be a non-root, repository-relative path")
    if kind == "glob":
        for part in parts:
            if "**" in part and part != "**":
                raise ValueError("** must occupy an entire segment")
            if part.count("[") != part.count("]"):
                raise ValueError("unclosed glob character class")
    return kind, pattern


def is_bounded_touch_selector(selector: str) -> bool:
    """True when selector is literal:<path> or a glob:<dir>/... with a literal non-wildcard top directory."""
    try:
        kind, pattern = validate_selector(selector)
    except ValueError:
        return False
    if kind == "literal":
        return True
    parts = pattern.split("/")
    if len(parts) < 2:
        return False
    return not any(ch in parts[0] for ch in "*?[")


def selector_matches(selector: str, filepath: str) -> bool:
    kind, pattern = validate_selector(selector)
    if (not filepath or filepath.startswith("/") or re.match(r"^[A-Za-z]:", filepath)
            or "\\" in filepath or "\x00" in filepath or any(p in {"", ".", ".."} for p in filepath.split("/"))):
        return False
    if kind == "literal":
        return pattern == filepath
    pats, paths = pattern.split("/"), filepath.split("/")

    @functools.lru_cache(maxsize=None)
    def match(i: int, j: int) -> bool:
        if i == len(pats):
            return j == len(paths)
        if pats[i] == "**":
            return match(i + 1, j) or (j < len(paths) and match(i, j + 1))
        return j < len(paths) and fnmatch.fnmatchcase(paths[j], pats[i]) and match(i + 1, j + 1)

    return match(0, 0)


def contained_path(checkout: Path, name: str) -> bool:
    """Check containment and exclude the installed runtime, including symlink aliases."""
    if (not name or name.startswith("/") or re.match(r"^[A-Za-z]:", name) or "\\" in name or "\x00" in name
            or any(p in {"", ".", ".."} for p in name.split("/"))):
        return False
    if name == ".bong/runtime" or name.startswith(".bong/runtime/"):
        return False
    try:
        root = checkout.resolve()
        target = (checkout / name).resolve()
        target.relative_to(root)
        runtime = (checkout / ".bong" / "runtime").resolve()
        if target == runtime or target.is_relative_to(runtime):
            return False
        return True
    except (ValueError, OSError, RuntimeError):
        return False


def canonical_intent(title: str, body: str, dependencies: list[str]) -> dict[str, Any]:
    if not isinstance(title, str) or not title.strip():
        raise ValueError("assignment title is required")
    parsed = parse_body(body)
    fields = parsed["fields"]
    touches = [item.strip().strip("`") for item in fields.get("touches", "").split(",") if item.strip()]
    if len(touches) == 1 and touches[0].lower() in _EMPTY:
        touches = []
    for selector in touches:
        validate_selector(selector)
    if len(set(touches)) != len(touches):
        raise ValueError("duplicate selector")
    deps = [str(item).strip() for item in dependencies]
    if any(not item for item in deps) or len(deps) != len(set(deps)):
        raise ValueError("invalid or duplicate dependency")
    verification = fields.get("verification", "").strip().strip("`")
    method = {"method": fields["method"].strip().lower()} if "method" in fields else {}  # Absent keeps old fingerprints.
    if method and method["method"] not in ("tdd", "check", "inspection", "characterize", "refactor"):
        raise ValueError("method must be tdd, check, inspection, characterize or refactor")
    design_items = [item.strip().strip("`") for item in fields.get("design", "").split(",") if item.strip()]
    if len(design_items) == 1 and design_items[0].lower() in _EMPTY:
        design_items = []
    design = {"design": sorted(design_items)} if design_items else {}  # Absent keeps old fingerprints.
    bootstrap_raw = fields.get("bootstrap", "").strip().lower()
    if bootstrap_raw and bootstrap_raw not in ("true", "false", "yes", "no", "1", "0"):
        raise ValueError("bootstrap must be true or false")
    bootstrap = {"bootstrap": True} if bootstrap_raw in ("true", "yes", "1") else {}
    contracts_items = [item.strip().strip("`").lower() for item in fields.get("contracts", "").split(",") if item.strip()]
    if len(contracts_items) == 1 and contracts_items[0] in _EMPTY:
        contracts_items = []
    bad_contracts = [c for c in contracts_items if c not in _ALLOWED_CONTRACTS]
    if bad_contracts:
        raise ValueError(f"unknown contract(s): {', '.join(bad_contracts)}")
    contracts = {"contracts": sorted(set(contracts_items))} if contracts_items else {}
    return {**method, **design, **bootstrap, **contracts, "version": VERSION, "title": title.strip(),
            "sections": parsed["sections"],
            "criteria": sorted(parsed["criteria"], key=lambda item: item["id"]), "touches": sorted(touches),
            "dependencies": sorted(deps), "verification": verification,
            "review_depth": fields.get("review_depth", "standard").strip()}


def fingerprint(intent: dict[str, Any]) -> str:
    data = json.dumps(intent, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def intent_delta(approved: dict[str, Any], current: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {key: {"approved": approved.get(key), "current": current.get(key)}
            for key in sorted(approved.keys() | current.keys()) if approved.get(key) != current.get(key)}
