"""Deterministic UI design contract parser, fingerprint checker, and zero-LLM diff linter.

Standard library only. Enforces approved design docs (`docs/design.md`), committed
token-first prototypes (`docs/prototypes/`), versioned design iterations (v1 -> v2),
and strict off-palette / anti-slop checks at `bong_build.py green`.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path, PurePosixPath
from typing import Any

from bong_build_checks import blob, git
from bong_common import is_test_path, masked_lines

UI_EXTENSIONS = (".html", ".htm", ".css", ".scss", ".sass", ".less", ".jsx", ".tsx", ".vue", ".svelte")
_HEX_RE = re.compile(r"(?<![&\w/-])#([0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{4}|[0-9a-fA-F]{3})\b")
_RGB_RE = re.compile(r"\brgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})(?:\s*[,/]\s*[\d.]+%?)?\s*\)", re.I)
_HSL_RE = re.compile(r"\bhsla?\(\s*([\d.]+)(?:deg)?\s*,\s*([\d.]+)%\s*,\s*([\d.]+)%(?:\s*[,/]\s*[\d.]+%?)?\s*\)", re.I)
_CSS_ID_SEL_RE = re.compile(r"(?:^|[,}\s])#[A-Za-z][A-Za-z0-9_-]*(?=\s*(?:[,{.:#\[\>+~]|::))")
_NON_COLOR_CTX_RE = re.compile(r"(?:id|href|for|src|data-[\w-]+)\s*=\s*['\"]?$", re.I)
_CSS_VAR_RE = re.compile(r"(--[A-Za-z0-9_-]+)\s*:\s*([^;]+);")
_FONT_CTX_RE = re.compile(r"(?:font-family\s*:|\bfont\s*:|\bfontFamily\s*:|fonts\.googleapis\.com|@import\b|font-\[)", re.I)
_OUTLINE_NONE_RE = re.compile(r"\boutline\s*:\s*(?:0|none)\b", re.I)
_IMG_TAG_RE = re.compile(r"<img\b([^>]*)>", re.I)
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_APPROVED_VAL_RE = re.compile(r"^(?:draft|approved|none|superseded|pending|\d{4}-\d{2}-\d{2})$", re.I)
_FORBIDDEN_PROTO_PARTS = frozenset({".bong", ".git", "node_modules"})


def _sha(data: Any) -> str:
    raw = data if isinstance(data, bytes) else json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def composite_revision(markdown_rev: str, designs: dict[str, Any] | None) -> str:
    """Return composite approval revision covering plan Markdown + sorted bound design hashes (G1/H1)."""
    if not designs:
        return markdown_rev
    pairs = sorted((k, str(v.get("sha256", ""))) for k, v in designs.items())
    return _sha({"plan": markdown_rev, "designs": pairs})


def is_ui_path(path: str) -> bool:
    clean = path.strip().removeprefix("literal:").removeprefix("glob:").lower()
    if clean.startswith("docs/prototypes/") or is_test_path(path):
        return False
    return clean.endswith(UI_EXTENSIONS)


def is_design_doc(path: str, text: str | None = None) -> bool:
    lower = path.strip().removeprefix("./").lower()
    if lower in ("design.md", "docs/design.md") or (lower.startswith("docs/design/") and lower.endswith(".md")):
        return True
    if text:
        if re.search(r"(?mi)^#\s+UI Design Contract\b|^##\s+Screen:\s+\S+|^Strict-Tokens:\s*", text):
            return True
    return False


def _strip_comments_and_fences(text: str) -> list[str]:
    no_comments = _COMMENT_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text)
    return masked_lines(no_comments.splitlines())


def _normalize_hex(raw: str) -> str:
    h = raw.lstrip("#").lower()
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    elif len(h) == 4:
        h = "".join(c * 2 for c in h[:3])
    elif len(h) == 8:
        h = h[:6]
    return "#" + h


def _rgb_to_hex(r: int, g: int, b: int) -> str:
    return f"#{max(0, min(255, r)):02x}{max(0, min(255, g)):02x}{max(0, min(255, b)):02x}"


def _hsl_to_hex(h: float, s: float, lightness: float) -> str:
    import colorsys
    r, g, b = colorsys.hls_to_rgb((h % 360.0) / 360.0, max(0.0, min(1.0, lightness / 100.0)), max(0.0, min(1.0, s / 100.0)))
    return _rgb_to_hex(round(r * 255), round(g * 255), round(b * 255))


def _nearest_token_hint(norm_hex: str, allowed_hexes: set[str], var_by_hex: dict[str, str]) -> str:
    if not allowed_hexes or len(norm_hex) != 7:
        return ""
    try:
        r1, g1, b1 = int(norm_hex[1:3], 16), int(norm_hex[3:5], 16), int(norm_hex[5:7], 16)
    except ValueError:
        return ""
    best_dist = None
    best_hex = ""
    for cand in allowed_hexes:
        if len(cand) != 7:
            continue
        try:
            r2, g2, b2 = int(cand[1:3], 16), int(cand[3:5], 16), int(cand[5:7], 16)
        except ValueError:
            continue
        dist = (r1 - r2) ** 2 + (g1 - g2) ** 2 + (b1 - b2) ** 2
        if best_dist is None or dist < best_dist:
            best_dist, best_hex = dist, cand
    if not best_hex:
        return ""
    var_name = var_by_hex.get(best_hex)
    return f" Nearest approved: {var_name} ({best_hex})." if var_name else f" Nearest approved: {best_hex}."


def _extract_hexes(text: str) -> set[str]:
    return {_normalize_hex(m.group(1)) for m in _HEX_RE.finditer(text)}


def _split_csv(value: str) -> list[str]:
    out = []
    for item in value.split(","):
        cleaned = item.strip().strip("`\"'")
        if cleaned and cleaned.lower() not in ("none", "n/a", "-"):
            out.append(cleaned)
    return out


def parse_design_doc(text: str) -> dict[str, Any]:
    """Parse structured header, Design Tokens, and Screen blocks from a design document."""
    lines = text.splitlines()
    visible = _strip_comments_and_fences(text)
    header: dict[str, str] = {}
    first_h2 = next((i for i, ln in enumerate(visible) if re.match(r"^\s*##\s+", ln)), len(lines))
    for ln in visible[:first_h2]:
        m = re.match(r"^\s*([A-Za-z][A-Za-z0-9 -]*):\s*(.+?)\s*$", ln)
        if m:
            header[m.group(1).strip().lower()] = m.group(2).strip().strip("`")

    status = header.get("status", "").lower()
    strict_raw = header.get("strict-tokens", "true").lower()
    strict_tokens = strict_raw not in ("false", "0", "no", "off")

    # Locate level-2 sections only so ### subsections never prematurely cut off Design Tokens or Screen blocks.
    headings: list[tuple[int, int, str]] = []
    for i, ln in enumerate(visible):
        m = re.match(r"^\s*(##)\s+(.+?)\s*$", ln)
        if m:
            headings.append((i, len(m.group(1)), m.group(2).strip()))

    def section_slice(idx: int) -> tuple[str, list[str]]:
        start, depth, _ = headings[idx]
        end = next((headings[j][0] for j in range(idx + 1, len(headings)) if headings[j][1] <= depth), len(lines))
        raw = "\n".join(lines[start:end]).strip()
        vis = visible[start + 1 : end]
        return raw, vis

    tokens_file: str | None = None
    palette: set[str] = set()
    fonts: list[str] = []
    disallow_fonts: list[str] = []
    disallow_patterns: list[str] = []
    raw_tokens_section = ""
    legacy_prototypes: list[str] = []
    screens: dict[str, dict[str, Any]] = {}

    for idx, (_, _, title) in enumerate(headings):
        t_low = title.lower()
        raw_sec, vis_lines = section_slice(idx)
        if t_low == "design tokens":
            raw_tokens_section = raw_sec
            for ln in vis_lines:
                fm = re.match(r"^\s*(?:-\s*)?([A-Za-z][A-Za-z0-9 -]*):\s*(.+?)\s*$", ln)
                if fm:
                    key = fm.group(1).strip().lower()
                    val = fm.group(2).strip()
                    if key == "strict-tokens":
                        strict_tokens = val.strip("`").lower() not in ("false", "0", "no", "off")
                        continue
                    if key == "tokens-file":
                        cleaned = val.strip("`")
                        if cleaned.lower() not in ("none", "n/a", "-", "pending"):
                            tokens_file = cleaned
                        continue
                    elif key == "palette":
                        palette.update(_extract_hexes(val))
                        continue
                    elif key == "fonts":
                        fonts.extend(_split_csv(val))
                        continue
                    elif key == "disallow-fonts":
                        disallow_fonts.extend(_split_csv(val))
                        continue
                    elif key == "disallow-patterns":
                        disallow_patterns.extend(_split_csv(val))
                        continue
                # Exclude Disallow-* lines from approved palette extraction.
                if not re.match(r"^\s*(?:-\s*)?disallow[-a-z]*\s*:", ln, re.I):
                    palette.update(_extract_hexes(ln))
        elif t_low == "approved prototype":
            for ln in vis_lines:
                for p in re.findall(r"`([^`\s]+\.(?:html?|tsx?|jsx?|svg))`", ln, re.I):
                    legacy_prototypes.append(p)
        elif t_low.startswith("screen:"):
            screen_id = title.split(":", 1)[1].strip().strip("`")
            if not screen_id:
                continue
            fields: dict[str, str] = {}
            for ln in vis_lines:
                fm = re.match(r"^\s*(?:-\s*)?([A-Za-z][A-Za-z0-9 -]*):\s*(.+?)\s*$", ln)
                if fm:
                    fields[fm.group(1).strip().lower()] = fm.group(2).strip().strip("`")
            screens[screen_id] = {
                "id": screen_id,
                "version": fields.get("version", ""),
                "status": fields.get("status", "").lower(),
                "prototype": fields.get("prototype", ""),
                "approved": fields.get("approved", ""),
                "supersedes": fields.get("supersedes", ""),
                "raw": raw_sec,
            }
            # Include screen-level palette hexes if specified inside the screen block.
            for color_key in ("palette", "colors", "colours", "tokens"):
                if color_key in fields:
                    palette.update(_extract_hexes(fields[color_key]))

    return {
        "status": status,
        "strict_tokens": strict_tokens,
        "surface": header.get("surface", "").lower(),
        "density": header.get("density", "").lower(),
        "motion": header.get("motion", "").lower(),
        "tokens_file": tokens_file,
        "palette": sorted(palette),
        "fonts": fonts,
        "disallow_fonts": disallow_fonts,
        "disallow_patterns": disallow_patterns,
        "raw_tokens_section": raw_tokens_section,
        "legacy_prototypes": legacy_prototypes,
        "screens": screens,
    }


def extract_css_tokens(css_text: str) -> tuple[set[str], set[str]]:
    """Return (css_variable_names, normalized_hex_colors) defined in a tokens stylesheet."""
    vars_found: set[str] = set()
    hexes: set[str] = set()
    for m in _CSS_VAR_RE.finditer(css_text):
        vars_found.add(m.group(1))
        hexes.update(_extract_hexes(m.group(2)))
    hexes.update(_extract_hexes(css_text))
    return vars_found, hexes


def extract_css_var_hex_map(css_text: str) -> dict[str, str]:
    """Map normalized hex -> first CSS custom property name for nearest-token lint hints."""
    out: dict[str, str] = {}
    for m in _CSS_VAR_RE.finditer(css_text):
        var_name, val = m.group(1), m.group(2)
        for hm in _HEX_RE.finditer(val):
            out.setdefault(_normalize_hex(hm.group(1)), var_name)
    return out


def parse_design_refs(raw: str | list[str] | None) -> list[tuple[str, str | None]]:
    """Parse Design: values such as 'docs/design.md#loans' into (doc_path, screen_id_or_None)."""
    if not raw:
        return []
    items = raw if isinstance(raw, list) else [x.strip() for x in raw.split(",") if x.strip()]
    out: list[tuple[str, str | None]] = []
    for item in items:
        clean = item.strip().strip("`")
        if not clean or clean.lower() in ("none", "n/a", "-") or clean.lower().startswith("none ("):
            continue
        if "#" in clean:
            doc, _, screen = clean.partition("#")
            out.append((doc.strip(), screen.strip() or None))
        else:
            out.append((clean, None))
    return out


def design_omission_reason(raw: str | list[str] | None) -> str | None:
    """Return explicit reason when a ticket declares `- Design: none (<reason>)`."""
    if not raw:
        return None
    text = raw if isinstance(raw, str) else ", ".join(str(x) for x in raw)
    m = re.match(r"^\s*none\s*\((.+?)\)\s*$", text.strip().strip("`"), re.I)
    return m.group(1).strip() if m and m.group(1).strip() else None


def _read_text(root: Path, ref: str | None, rel: str) -> str | None:
    if ref:
        oid = blob(root, ref, rel)
        if not oid:
            return None
        return git(root, "cat-file", "blob", oid)
    full = root / rel
    if not full.is_file():
        return None
    return full.read_text(encoding="utf-8", errors="replace")


def _blob_sha(root: Path, ref: str | None, rel: str) -> str | None:
    if ref:
        oid = blob(root, ref, rel)
        if not oid:
            return None
        return _sha(git(root, "cat-file", "blob", oid, text=False))
    full = root / rel
    if not full.is_file():
        return None
    return _sha(full.read_bytes())


def _is_forbidden_prototype_path(rel: str) -> bool:
    raw = (rel or "").strip()
    if not raw or raw.startswith("/") or "\\" in raw or "\x00" in raw or re.match(r"^[A-Za-z]:", raw):
        return True
    norm = raw
    while norm.startswith("./"):
        norm = norm[2:]
    if not norm:
        return True
    posix = PurePosixPath(norm)
    if posix.is_absolute() or ".." in posix.parts:
        return True
    if posix.parts and posix.parts[0] in _FORBIDDEN_PROTO_PARTS:
        return True
    return False


def compute_binding(root: Path, ref: str | None, doc_path: str, screen_id: str | None) -> tuple[dict[str, Any] | None, str | None]:
    """Compute a single verified design binding and fingerprint against ref (or live disk if ref is None)."""
    text = _read_text(root, ref, doc_path)
    if text is None:
        return None, f"Design document '{doc_path}' is not committed or missing."
    parsed = parse_design_doc(text)
    if parsed["status"] != "active":
        return None, (
            f"Design document '{doc_path}' has Status: {parsed['status'] or 'missing'} (must be 'Status: active' "
            "after explicit bong-prototype approval)."
        )
    tokens_file = parsed["tokens_file"]
    tokens_sha = None
    if tokens_file:
        if _is_forbidden_prototype_path(tokens_file):
            return None, f"Tokens-File '{tokens_file}' cannot live under '.bong/', '.git/', 'node_modules/', or outside the project; use docs/prototypes/."
        tokens_sha = _blob_sha(root, ref, tokens_file)
        if not tokens_sha:
            return None, f"Tokens-File '{tokens_file}' referenced by {doc_path} is missing or uncommitted."
    prototype_path = ""
    prototype_sha = None
    version = ""
    screen_raw = ""
    if screen_id and screen_id != "tokens":
        screen = parsed["screens"].get(screen_id)
        if not screen:
            return None, f"Screen '{screen_id}' was not found under '## Screen: {screen_id}' in {doc_path}."
        if screen["status"] != "approved":
            return None, f"Screen '{screen_id}' in {doc_path} has Status: {screen['status'] or 'missing'} (must be 'approved')."
        approved_val = (screen.get("approved") or "").strip()
        if approved_val and not _APPROVED_VAL_RE.match(approved_val):
            return None, f"Screen '{screen_id}' in {doc_path} has invalid Approved value '{approved_val}' (use YYYY-MM-DD, draft, approved, none, or superseded)."
        version = screen["version"]
        if not version or version.lower() in ("pending", "tbd", "none"):
            return None, f"Screen '{screen_id}' in {doc_path} must declare a concrete Version (e.g. v1)."
        prototype_path = screen["prototype"]
        if not prototype_path or prototype_path.lower() in ("pending", "tbd", "none"):
            return None, f"Screen '{screen_id}' in {doc_path} must declare a committed Prototype path."
        if _is_forbidden_prototype_path(prototype_path):
            return None, f"Prototype '{prototype_path}' cannot live under '.bong/', '.git/', 'node_modules/', or outside the project; store it in docs/prototypes/."
        prototype_sha = _blob_sha(root, ref, prototype_path)
        if not prototype_sha:
            return None, f"Prototype '{prototype_path}' for screen '{screen_id}' is missing or uncommitted."
        screen_raw = screen["raw"]
    else:
        # H3: #tokens / doc-level binding hashes header + Design Tokens + tokens_sha, excluding screen prose.
        for sc in parsed["screens"].values():
            if sc["status"] == "approved" and sc["prototype"]:
                if _is_forbidden_prototype_path(sc["prototype"]):
                    return None, f"Prototype '{sc['prototype']}' cannot live under '.bong/', '.git/', 'node_modules/', or outside the project; move it to docs/prototypes/."
                if not _blob_sha(root, ref, sc["prototype"]):
                    return None, f"Prototype '{sc['prototype']}' for approved screen '{sc['id']}' is missing or uncommitted."
        for lp in parsed["legacy_prototypes"]:
            if _is_forbidden_prototype_path(lp):
                return None, f"Prototype '{lp}' cannot live under '.bong/', '.git/', 'node_modules/', or outside the project; move it to docs/prototypes/."
            if not _blob_sha(root, ref, lp):
                return None, f"Prototype '{lp}' referenced by {doc_path} is missing or uncommitted."
        screen_raw = ""

    fp_payload = {
        "doc": doc_path,
        "screen": screen_id,
        "version": version,
        "tokens_section": parsed["raw_tokens_section"],
        "tokens_sha": tokens_sha,
        "screen_raw": screen_raw,
        "prototype": prototype_path,
        "prototype_sha": prototype_sha,
        "strict_tokens": parsed["strict_tokens"],
        "palette": parsed["palette"],
        "fonts": parsed["fonts"],
        "disallow_fonts": parsed["disallow_fonts"],
        "disallow_patterns": parsed["disallow_patterns"],
    }
    key = f"{doc_path}#{screen_id}" if screen_id else doc_path
    return {
        "key": key,
        "doc": doc_path,
        "screen": screen_id,
        "version": version,
        "prototype": prototype_path,
        "tokens_file": tokens_file,
        "strict_tokens": parsed["strict_tokens"],
        "sha256": _sha(fp_payload),
    }, None


def analyze_plan_designs(
    root: Path,
    checkout_head: str | None,
    current_sources: dict[str, Path],
    ticket_intents: dict[str, dict[str, Any]],
    *,
    contract_version: int = 1,
) -> tuple[dict[str, dict[str, Any]], dict[str, list[str]], list[tuple[str, str, str]], list[str], dict[str, str]]:
    """Validate design docs and ticket Design: bindings for accept / plan lint.

    Returns (bindings_by_key, ticket_binding_keys, problems, warnings, design_omitted_by_ticket).
    """
    problems: list[tuple[str, str, str]] = []
    warnings: list[str] = []
    bindings: dict[str, dict[str, Any]] = {}
    ticket_keys: dict[str, list[str]] = {}
    design_omitted: dict[str, str] = {}
    checked_keys: set[str] = set()

    # Check whether default docs/design.md explicitly declares Status: none.
    default_design_path = root / "docs" / "design.md"
    default_status = ""
    if default_design_path.is_file():
        default_status = parse_design_doc(default_design_path.read_text(encoding="utf-8", errors="replace"))["status"]

    # 1. Validate any design document listed as `current` in ## Sources.
    for rel, full in current_sources.items():
        if not full.is_file():
            continue
        text = full.read_text(encoding="utf-8", errors="replace")
        if not is_design_doc(rel, text):
            continue
        if checkout_head:
            entry, err = compute_binding(root, checkout_head, rel, None)
            if err:
                problems.append((err, "Approve and commit the design contract via bong-prototype, then re-preview.", "design"))
            elif entry:
                bindings[entry["key"]] = entry
                checked_keys.add(entry["key"])

    # 2. Validate explicit Design: bindings on every ticket.
    for ref, intent in ticket_intents.items():
        content = intent.get("content", intent)
        raw_design = content.get("design") or []
        omission = design_omission_reason(raw_design)
        if omission:
            design_omitted[ref] = omission
            continue
        refs = parse_design_refs(raw_design)
        keys_for_ticket: list[str] = []
        for doc_path, screen_id in refs:
            if doc_path not in current_sources:
                problems.append((
                    f"Ticket {ref} binds Design '{doc_path}', which is not listed as '| current' in ## Sources.",
                    f"Add `- {doc_path} | current` under ## Sources and commit it before accepting.",
                    "design",
                ))
                continue
            key = f"{doc_path}#{screen_id}" if screen_id else doc_path
            keys_for_ticket.append(key)
            if key in checked_keys or not checkout_head:
                continue
            entry, err = compute_binding(root, checkout_head, doc_path, screen_id)
            if err:
                problems.append((f"Ticket {ref}: {err}", "Approve and commit the design + prototype via bong-prototype.", "design"))
            elif entry:
                bindings[key] = entry
                checked_keys.add(key)
        if keys_for_ticket:
            ticket_keys[ref] = keys_for_ticket
        else:
            touches = content.get("touches", [])
            if any(is_ui_path(t) for t in touches):
                if default_status == "pending":
                    problems.append((
                        f"Ticket {ref} touches UI files while docs/design.md is still Status: pending.",
                        "Run bong-prototype to iterate/approve the UI design (setting Status: active) or set Status: none if no UI contract applies.",
                        "design",
                    ))
                elif default_status == "none":
                    warnings.append(
                        f"Ticket {ref} touches UI files while docs/design.md declares Status: none (no UI contract enforced)."
                    )
                elif contract_version >= 2 and default_design_path.is_file() and default_status == "active":
                    problems.append((
                        f"Ticket {ref} touches UI files without an explicit `- Design:` binding while docs/design.md is active.",
                        "Add `- Design: docs/design.md#<screen>` (or `#tokens`), or `- Design: none (<reason>)` if intentionally exempt.",
                        "design",
                    ))
    return bindings, ticket_keys, problems, warnings, design_omitted


def validate_plan_designs(
    root: Path,
    checkout_head: str | None,
    current_sources: dict[str, Path],
    ticket_intents: dict[str, dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], dict[str, list[str]], list[tuple[str, str, str]]]:
    """Backwards-compatible 3-tuple wrapper around analyze_plan_designs."""
    bindings, ticket_keys, problems, _, _ = analyze_plan_designs(
        root, checkout_head, current_sources, ticket_intents, contract_version=1,
    )
    return bindings, ticket_keys, problems


def check_design_drift(root: Path, expected_bindings: dict[str, dict[str, Any]]) -> list[str]:
    """Compare live checkout (and HEAD) against accepted design bindings; return human-readable drift list."""
    if not expected_bindings:
        return []
    drifts: list[str] = []
    head = git(root, "rev-parse", "-q", "--verify", "HEAD", check=False)
    for key, expected in expected_bindings.items():
        doc_path = expected["doc"]
        screen_id = expected.get("screen")
        live, live_err = compute_binding(root, None, doc_path, screen_id)
        if live_err or not live or live["sha256"] != expected["sha256"]:
            ver_before = expected.get("version") or "accepted"
            ver_after = (live or {}).get("version") or "modified"
            drifts.append(f"{key} changed in working checkout ({ver_before} -> {ver_after})")
            continue
        if head:
            committed, head_err = compute_binding(root, head, doc_path, screen_id)
            if head_err or not committed or committed["sha256"] != expected["sha256"]:
                drifts.append(f"{key} changed in HEAD since the plan was accepted")
    return drifts


def scoped_design_excerpt(folder: Path | str, binding_keys: list[str], max_bytes: int = 2400, *,
                          design_ref: str | None = None) -> str:
    """Render ONLY the compact design header, Design Tokens, and bound Screen section(s) for a UI ticket."""
    if not binding_keys:
        return ""
    root = Path(folder)
    by_doc: dict[str, list[str | None]] = {}
    for key in binding_keys:
        if "#" in key:
            doc, _, screen = key.partition("#")
            by_doc.setdefault(doc, []).append(screen)
        else:
            by_doc.setdefault(key, []).append(None)

    chunks: list[str] = []
    for doc, screen_ids in by_doc.items():
        text = _read_text(root, design_ref, doc)
        if text is None:
            continue
        parsed = parse_design_doc(text)
        meta = [f"doc={doc}", f"strict_tokens={str(parsed['strict_tokens']).lower()}"]
        for k in ("surface", "density", "motion"):
            if parsed[k]:
                meta.append(f"{k}={parsed[k]}")
        part = ["Approved UI Design Contract (" + ", ".join(meta) + "):"]
        if parsed["raw_tokens_section"]:
            part.append(parsed["raw_tokens_section"])
        for sid in screen_ids:
            if sid and sid in parsed["screens"]:
                part.append(parsed["screens"][sid]["raw"])
        chunks.append("\n".join(part))
    if not chunks:
        return ""
    combined = "\n\n".join(chunks)
    encoded = combined.encode("utf-8")
    if len(encoded) > max_bytes:
        combined = encoded[:max_bytes].decode("utf-8", errors="ignore") + "\n...[truncated; read full design doc at path above]"
    return combined + "\n"


def git_ui_diff(root: Path | str, base: str, head: str) -> str:
    """Deterministic unified diff immune to user git diff config, colors, or external diff tools."""
    return git(Path(root), "diff", "--no-ext-diff", "--no-color", "--src-prefix=a/", "--dst-prefix=b/", "-U0", base, head, check=False)


def lint_ui_diff(diff_text: str, folder: Path | str, binding_keys: list[str], *,
                 design_ref: str | None = None) -> tuple[list[dict[str, Any]], bool]:
    """Deterministic zero-LLM UI diff linter against bound docs/design.md contract(s).

    Returns (violations, strict_mode). Violations block `green` when strict_mode is True.
    """
    if not binding_keys or not diff_text:
        return [], True
    root = Path(folder)
    docs_seen: set[str] = set()
    allowed_hexes: set[str] = set()
    var_by_hex: dict[str, str] = {}
    approved_fonts: set[str] = set()
    disallow_fonts: set[str] = set()
    disallow_patterns: list[str] = ["lorem ipsum"]
    tokens_files: set[str] = set()
    strict_mode = False

    for key in binding_keys:
        doc = key.split("#", 1)[0]
        if doc in docs_seen:
            continue
        docs_seen.add(doc)
        text = _read_text(root, design_ref, doc)
        if text is None:
            continue
        parsed = parse_design_doc(text)
        if parsed["strict_tokens"]:
            strict_mode = True
        allowed_hexes.update(parsed["palette"])
        approved_fonts.update(f.lower() for f in parsed["fonts"])
        disallow_fonts.update(f.lower() for f in parsed["disallow_fonts"])
        for pat in parsed["disallow_patterns"]:
            if pat.lower() not in [p.lower() for p in disallow_patterns]:
                disallow_patterns.append(pat)
        if parsed["tokens_file"]:
            tokens_files.add(parsed["tokens_file"].lstrip("./"))
            css_text = _read_text(root, design_ref, parsed["tokens_file"])
            if css_text is not None:
                _, css_hexes = extract_css_tokens(css_text)
                allowed_hexes.update(css_hexes)
                var_by_hex.update(extract_css_var_hex_map(css_text))

    # Disallowed fonts never override explicitly approved fonts.
    disallow_fonts -= approved_fonts

    # Parse unified diff into per-file added lines: {file: [(lineno, text), ...]}
    added_by_file: dict[str, list[tuple[int, str]]] = {}
    current_file: str | None = None
    lineno = 0
    for raw_line in diff_text.splitlines():
        if raw_line.startswith("+++ b/"):
            current_file = raw_line[6:].strip()
            continue
        if raw_line.startswith("+++ "):
            current_file = None
            continue
        if raw_line.startswith("@@ "):
            m = re.search(r"\+(\d+)", raw_line)
            lineno = int(m.group(1)) if m else 0
            continue
        if current_file is None:
            continue
        if raw_line.startswith("+") and not raw_line.startswith("+++"):
            added_by_file.setdefault(current_file, []).append((lineno, raw_line[1:]))
            lineno += 1
        elif not raw_line.startswith("-"):
            lineno += 1

    violations: list[dict[str, Any]] = []
    for path, lines in added_by_file.items():
        if not is_ui_path(path) or path.lstrip("./") in tokens_files:
            continue
        joined_lower = "\n".join(text for _, text in lines).lower()
        has_focus_visible = ":focus-visible" in joined_lower or "focus-visible:" in joined_lower
        for num, line in lines:
            low = line.lower()
            # 1. Off-palette hardcoded colors (hex, rgb/rgba, hsl/hsla), skipping CSS ID selectors.
            if allowed_hexes:
                id_spans = [m.span() for m in _CSS_ID_SEL_RE.finditer(line)]
                for m in _HEX_RE.finditer(line):
                    prefix = line[: m.start()]
                    if _NON_COLOR_CTX_RE.search(prefix):
                        continue
                    if any(s <= m.start() < e for s, e in id_spans):
                        continue
                    norm = _normalize_hex(m.group(1))
                    if norm not in allowed_hexes:
                        hint = _nearest_token_hint(norm, allowed_hexes, var_by_hex)
                        violations.append({
                            "file": path,
                            "line": num,
                            "rule": "off-palette-color",
                            "message": f"Hardcoded color {m.group(0)} is not in approved design palette/tokens "
                                       f"({', '.join(sorted(allowed_hexes)[:6])}). Use approved CSS token variables or palette values.{hint}",
                        })
                for rm in _RGB_RE.finditer(line):
                    norm = _rgb_to_hex(int(rm.group(1)), int(rm.group(2)), int(rm.group(3)))
                    if norm not in allowed_hexes:
                        hint = _nearest_token_hint(norm, allowed_hexes, var_by_hex)
                        violations.append({
                            "file": path,
                            "line": num,
                            "rule": "off-palette-color",
                            "message": f"Hardcoded color {rm.group(0)} ({norm}) is not in approved design palette/tokens.{hint}",
                        })
                for hm in _HSL_RE.finditer(line):
                    norm = _hsl_to_hex(float(hm.group(1)), float(hm.group(2)), float(hm.group(3)))
                    if norm not in allowed_hexes:
                        hint = _nearest_token_hint(norm, allowed_hexes, var_by_hex)
                        violations.append({
                            "file": path,
                            "line": num,
                            "rule": "off-palette-color",
                            "message": f"Hardcoded color {hm.group(0)} ({norm}) is not in approved design palette/tokens.{hint}",
                        })
            # 2. Disallowed fonts
            if disallow_fonts and _FONT_CTX_RE.search(line):
                for bad_font in sorted(disallow_fonts):
                    if re.search(rf"(?<![\w-]){re.escape(bad_font)}(?![\w-])", low):
                        violations.append({
                            "file": path,
                            "line": num,
                            "rule": "disallowed-font",
                            "message": f"Disallowed font '{bad_font}' used; use approved fonts ({', '.join(sorted(approved_fonts)) or 'from docs/design.md'}).",
                        })
            # 3. Disallowed AI-slop patterns
            for pat in disallow_patterns:
                if pat.lower() in low:
                    violations.append({
                        "file": path,
                        "line": num,
                        "rule": "disallowed-pattern",
                        "message": f"Disallowed design pattern '{pat}' found in UI code.",
                    })
            # 4. Accessibility: outline: none / 0 without :focus-visible
            if _OUTLINE_NONE_RE.search(line) and not has_focus_visible:
                violations.append({
                    "file": path,
                    "line": num,
                    "rule": "a11y-focus-outline",
                    "message": "Removed focus outline (`outline: none/0`) without a `:focus-visible` indicator.",
                })
            # 5. Accessibility: <img> without alt attribute (ignore dynamic JSX spread)
            for img_m in _IMG_TAG_RE.finditer(line):
                attrs = img_m.group(1)
                if not re.search(r"\balt\s*=", attrs, re.I) and "{..." not in attrs:
                    violations.append({
                        "file": path,
                        "line": num,
                        "rule": "a11y-img-alt",
                        "message": "<img> element is missing an `alt` attribute.",
                    })
    return violations, strict_mode
