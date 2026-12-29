"""Detect the running harness and list the models that harness offers.

Everything harness-specific lives in HARNESSES. Detection reads marker names and
parent process names. Listing runs only the fixed commands below, never a
command from the project. Results help the user choose; they prove no identity.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

SCRIPT_VERSION = 10
LIST_TIMEOUT_S = 20
_MAX_ANCESTORS = 32


def _codex_models(text: str) -> list[dict[str, Any]]:
    data = json.loads(text)
    items = data.get("models") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise ValueError("unexpected model catalog")
    found: list[dict[str, Any]] = []
    for item in items:  # A malformed row makes the whole listing count as failed, like any other failed listing.
        if not isinstance(item, dict):
            raise ValueError("unexpected model row")
        if item.get("visibility") != "list":
            continue
        slug = item.get("slug")
        if not isinstance(slug, str) or not slug.strip():
            raise ValueError("model without a slug")
        levels = item.get("supported_reasoning_levels")
        efforts = [level["effort"] for level in levels or [] if isinstance(level, dict) and isinstance(level.get("effort"), str)]
        found.append({"id": slug.strip(), "efforts": efforts})
    return found


def _pi_models(text: str) -> list[dict[str, Any]]:
    rows = [line.split() for line in text.splitlines() if line.strip()]
    if not rows or rows[0][:2] != ["provider", "model"]:
        raise ValueError("unexpected model table")
    return [{"id": f"{row[0]}/{row[1]}"} for row in rows[1:] if len(row) >= 2]


def _copilot_models(text: str) -> list[dict[str, Any]]:
    """Read the quoted names under the `model` setting in the CLI's own help."""
    found: list[dict[str, Any]] = []
    inside = False
    for line in text.splitlines():
        if re.match(r"\s*`model`:", line):
            inside = True
        elif inside:
            match = re.fullmatch(r'\s*-\s+"([^"]+)"\s*', line)
            if match:
                found.append({"id": match.group(1)})
            elif line.strip():
                break
    if not found:
        raise ValueError("no model names in the help text")
    return found


_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


def _agy_models(text: str) -> list[dict[str, Any]]:
    """Rows of `agy models`: a slug, a tab, then the display name the subagent tool accepts (the second column only).
    Colour codes are removed first. Other lines are skipped."""
    found: list[dict[str, Any]] = []
    for line in text.splitlines():
        columns = _ANSI.sub("", line).split("\t")
        if len(columns) < 2:
            continue
        slug, name = columns[0].strip(), columns[1].strip()
        if re.fullmatch(r"[A-Za-z0-9._-]+", slug) and name:
            found.append({"id": name, "slug": slug})
    if not found:
        raise ValueError("no model rows")
    return found


# markers: any one present means the harness, or a parent of it, set the environment.
# weak: (variable, value prefix) used only when no harness has a marker. VS Code gives its built-in Codex the
#   Copilot value, so it must never outrank a real marker.
# surface: variable that may name the app or CLI. Desktop apps share the harness of their CLI.
# processes: names of the harness's own process, used when nested markers conflict.
# hides_parents: its command sandbox can hide parent processes.
# list: (arguments, parser), or None when the harness has no listing command.
HARNESSES: dict[str, dict[str, Any]] = {
    "claude-code": {
        "markers": ("CLAUDECODE",), "processes": ("claude",), "binary": "claude", "list": None,
        "aliases": ("fable", "opus", "sonnet", "haiku"), "resumable": True,
        "current": (None, "CLAUDE_EFFORT"), "surface": "CLAUDE_CODE_ENTRYPOINT",
        "delegate": "Agent tool with its model parameter",
    },
    "codex": {
        "markers": ("CODEX_THREAD_ID", "CODEX_SESSION_ID"), "processes": ("codex",), "binary": "codex",
        "hides_parents": True, "list": (("debug", "models"), _codex_models), "resumable": True,
        "current": (None, None),
        "delegate": "spawn_agent tool with its model parameter",
    },
    "copilot": {
        "markers": ("COPILOT_CLI", "COPILOT_AGENT_SESSION_ID"), "processes": ("copilot",), "binary": "copilot",
        "weak": (("AI_AGENT", "github_copilot_"), ("COPILOT_AGENT", "1")), "resumable": True,
        "list": (("help", "config"), _copilot_models),
        "current": (None, None),
        "delegate": "task tool, or runSubagent in VS Code, with its model parameter",
    },
    "pi": {
        "markers": ("PI_CODING_AGENT",), "processes": ("pi",), "binary": "pi",
        "list": (("--list-models",), _pi_models), "resumable": False,
        "current": ("PI_MODEL", "PI_REASONING_LEVEL"), "provider": "PI_PROVIDER",
        "delegate": None,  # no built-in subagent tool; start a fresh pi session instead
    },
    "antigravity": {
        "markers": ("ANTIGRAVITY_CONVERSATION_ID",),
        "processes": ("agy", "antigravity", "Antigravity", "language_server"), "binary": "agy",
        "weak": (("ANTIGRAVITY_AGENT", "1"),), "list": (("models",), _agy_models), "resumable": True,
        "aliases": ("inherit", "pro", "flash", "flash_lite"), "keep_on_list": ("inherit",),
        "current": (None, None),
        "delegate": "invoke_subagent tool with its Model parameter",
    },
}


def _records_base() -> Path:
    base = os.environ.get("BONG_BUILD_HOME")
    if base:
        return Path(base)
    if os.name == "posix" and os.uname().sysname == "Darwin":
        return Path.home() / "Library" / "Application Support" / "bong"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "bong"


def load_custom_harnesses(base: Path | None = None) -> dict[str, dict[str, Any]]:
    """Load optional user-defined harnesses from <records_base>/harnesses.json (never overrides built-ins)."""
    path = (base if base is not None else _records_base()) / "harnesses.json"
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    custom: dict[str, dict[str, Any]] = {}
    for name, spec in raw.items():
        if not isinstance(name, str) or name in HARNESSES or not isinstance(spec, dict):
            continue
        markers = spec.get("markers")
        if not isinstance(markers, list) or not markers or not all(isinstance(m, str) and m for m in markers):
            continue
        processes = spec.get("processes") if isinstance(spec.get("processes"), list) else []
        aliases = spec.get("aliases") if isinstance(spec.get("aliases"), list) else []
        custom[name] = {
            "markers": tuple(markers),
            "processes": tuple(p for p in processes if isinstance(p, str) and p),
            "binary": spec.get("binary") if isinstance(spec.get("binary"), str) else name,
            "list": None,
            "aliases": tuple(a for a in aliases if isinstance(a, str) and a),
            "resumable": bool(spec.get("resumable", False)),
            "current": (None, None),
            "delegate": spec.get("delegate") if isinstance(spec.get("delegate"), str) else None,
        }
    return custom


def all_harnesses() -> dict[str, dict[str, Any]]:
    return {**HARNESSES, **load_custom_harnesses()}


def is_resumable(name: str | None) -> bool:
    return bool(all_harnesses().get(name or "", {}).get("resumable", False))


def ancestors() -> list[str]:
    """Names of the parent processes, nearest first. Empty when the system cannot tell."""
    names: list[str] = []
    pid = os.getppid()
    proc = Path("/proc")
    for _ in range(_MAX_ANCESTORS):
        if pid <= 1:
            break
        try:
            if (proc / str(pid) / "stat").exists():
                names.append((proc / str(pid) / "comm").read_text(encoding="utf-8", errors="replace").strip())
                argv0 = (proc / str(pid) / "cmdline").read_bytes().split(b"\0")[0].decode("utf-8", "replace")
                if argv0:
                    names.append(os.path.basename(argv0.split(" ")[0]))
                stat = (proc / str(pid) / "stat").read_text(encoding="utf-8", errors="replace")
                pid = int(stat.rpartition(")")[2].split()[1])
            elif shutil.which("ps"):
                out = subprocess.run(["ps", "-o", "ppid=", "-o", "comm=", "-p", str(pid)], capture_output=True, text=True,
                                     timeout=5, check=True).stdout.strip()
                parent, _, command = out.partition(" ")
                names.append(os.path.basename(command.strip()))
                pid = int(parent)
            else:
                break
        except (OSError, ValueError, IndexError, subprocess.SubprocessError):
            break
    return names


def detect(env: Mapping[str, str], parents: list[str], chosen: str | None = None) -> dict[str, Any]:
    """Name the innermost harness, or report that the session must say which it is."""
    registry = all_harnesses()
    if chosen is not None:
        if chosen not in registry:
            raise ValueError(f"unknown harness {chosen!r}; known: {', '.join(registry)}")
        seen = detect(env, parents)["harness"]
        conflict = {"conflict": seen} if seen not in (None, chosen) else {}
        return {"harness": chosen, "basis": "chosen", **conflict}
    marked = [name for name, item in registry.items() if any(env.get(key) for key in item["markers"])]
    if len(marked) == 1:
        return {"harness": marked[0], "basis": "marker"}
    if not marked:
        weak = [name for name, item in registry.items()
                if any(env.get(key, "").startswith(prefix) for key, prefix in item.get("weak", ()))]
        if len(weak) == 1:
            return {"harness": weak[0], "basis": "weak-marker"}
        return {"harness": None, "basis": "none", "candidates": weak}
    # A harness started inside another inherits its markers. The nearest process decides.
    for parent in parents:
        for name in marked:
            if parent in registry[name]["processes"]:
                return {"harness": name, "basis": "process", "candidates": marked}
    hidden = [name for name in marked if registry[name].get("hides_parents")]
    if len(hidden) == 1:
        return {"harness": hidden[0], "basis": "hidden-parents", "candidates": marked}
    return {"harness": None, "basis": "ambiguous", "candidates": marked}


def _run(argv: list[str]) -> str:
    result = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                            errors="replace", timeout=LIST_TIMEOUT_S, check=True)
    return result.stdout


def models(name: str, env: Mapping[str, str], run: Callable[[list[str]], str] = _run) -> dict[str, Any]:
    """Models the harness itself reports. Listed does not mean the account can use it."""
    item = all_harnesses()[name]
    model_key, effort_key = item["current"]
    current = env.get(model_key) if model_key else None
    if current and item.get("provider") and env.get(item["provider"]):
        current = f"{env[item['provider']]}/{current}"
    result: dict[str, Any] = {"current": {"model": current or None, "effort": (env.get(effort_key) if effort_key else None) or None}}
    aliases = [{"id": alias} for alias in item.get("aliases", ())]
    if item["list"] is None:
        return {**result, "source": "aliases", "models": aliases,
                "note": "This harness has no listing command. Prefer the models its delegation tool offers, or type a full name."}
    args, parse = item["list"]
    binary = shutil.which(item["binary"])
    try:
        if binary is None:
            raise OSError(f"{item['binary']} is not on PATH")
        listed = parse(run([binary, *args]))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as exc:
        if aliases:  # The aliases still work when the listing does not.
            return {**result, "source": "aliases", "models": aliases,
                    "note": f"Listing failed: {type(exc).__name__}. Choose one of these aliases or type a full name."}
        return {**result, "source": "unavailable", "models": [], "note": f"Choose from the model picker or type a name. Listing failed: {type(exc).__name__}"}
    kept = [{"id": alias} for alias in item.get("keep_on_list", ())]
    return {**result, "source": " ".join((item["binary"], *args)), "models": [*listed, *kept]}


EFFORTS = frozenset({"low", "medium", "high", "xhigh", "max", "ultra", "persistent"})
NAME_FORMAT = 'Pass "<family> (<effort>)" with one listed effort, or "<family>" alone when that name is listed.'


def model_families(models: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group listed models into families, keeping the harness order. "Gemini Helium (High)" is family "Gemini
    Helium" with effort "High"; a trailing parenthesis that is not an effort word stays part of the name."""
    grouped: dict[str, list[str]] = {}
    bare: set[str] = set()  # families whose bare name is listed too; only they need the marker when efforts exist
    for model in models:
        match = re.fullmatch(r"(.*\S) \(([^()]+)\)", model["id"])
        family, effort = (match.group(1), match.group(2)) if match and match.group(2).lower() in EFFORTS else (model["id"], None)
        efforts = grouped.setdefault(family, [])
        if effort is None:
            bare.add(family)
        for item in [effort, *(model.get("efforts") or [])]:
            if item and item not in efforts:
                efforts.append(item)
    return [{"family": family, **({"efforts": efforts} if efforts else {}),
             **({"bare": True} if efforts and family in bare else {})} for family, efforts in grouped.items()]


def accepted_names(models: list[dict[str, Any]]) -> set[str]:
    """Names the harness list supports: each listed id, each slug, and each family with one of its efforts."""
    names = {model["id"] for model in models} | {model["slug"] for model in models if model.get("slug")}
    for item in model_families(models):
        names.update(f"{item['family']} ({effort})" for effort in item.get("efforts", []))
    return names


def surface(name: str, env: Mapping[str, str]) -> str:
    """The app or CLI the harness names for itself. Most harnesses do not say, so this is often unknown."""
    key = all_harnesses()[name].get("surface")
    return (env.get(key) if key else None) or "unknown"


def capabilities(chosen: str | None = None) -> dict[str, Any]:
    registry = all_harnesses()
    found = detect(os.environ, ancestors(), chosen)
    name = found["harness"]
    if name is None:
        return {"status": "unknown", **found, "known": list(registry),
                "next_action": "Pass --harness with the harness running this session, or continue by manual handoff."}
    if "conflict" in found:
        return {"status": "conflict", **found,
                "next_action": "The chosen harness differs from the detected one. Confirm with the user. Never mix harnesses."}
    return {"status": "ok", **found, "surface": surface(name, os.environ),
            "resumable": bool(registry[name].get("resumable", False)),
            "delegate": registry[name]["delegate"], **models(name, os.environ)}
