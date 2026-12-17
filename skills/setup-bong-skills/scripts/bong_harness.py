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
    return [{"id": item["slug"], "efforts": [level["effort"] for level in item.get("supported_reasoning_levels", [])]}
            for item in items if item.get("visibility") == "list"]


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
        "aliases": ("fable", "opus", "sonnet", "haiku"),
        "current": (None, "CLAUDE_EFFORT"), "surface": "CLAUDE_CODE_ENTRYPOINT",
        "delegate": "Agent tool with its model parameter",
    },
    "codex": {
        "markers": ("CODEX_THREAD_ID", "CODEX_SESSION_ID"), "processes": ("codex",), "binary": "codex",
        "hides_parents": True, "list": (("debug", "models"), _codex_models),
        "current": (None, None),
        "delegate": "spawn_agent tool with its model parameter",
    },
    "copilot": {
        "markers": ("COPILOT_CLI", "COPILOT_AGENT_SESSION_ID"), "processes": ("copilot",), "binary": "copilot",
        "weak": (("AI_AGENT", "github_copilot_"), ("COPILOT_AGENT", "1")),
        "list": (("help", "config"), _copilot_models),
        "current": (None, None),
        "delegate": "task tool, or runSubagent in VS Code, with its model parameter",
    },
    "pi": {
        "markers": ("PI_CODING_AGENT",), "processes": ("pi",), "binary": "pi",
        "list": (("--list-models",), _pi_models),
        "current": ("PI_MODEL", "PI_REASONING_LEVEL"), "provider": "PI_PROVIDER",
        "delegate": None,  # no built-in subagent tool; start a fresh pi session instead
    },
    "antigravity": {
        "markers": ("ANTIGRAVITY_CONVERSATION_ID",),
        "processes": ("agy", "antigravity", "Antigravity", "language_server"), "binary": "agy",
        "weak": (("ANTIGRAVITY_AGENT", "1"),), "list": None,
        "aliases": ("inherit", "pro", "flash", "flash_lite"),
        "current": (None, None),
        "delegate": "invoke_subagent tool with its Model parameter",
    },
}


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
    if chosen is not None:
        if chosen not in HARNESSES:
            raise ValueError(f"unknown harness {chosen!r}; known: {', '.join(HARNESSES)}")
        seen = detect(env, parents)["harness"]
        conflict = {"conflict": seen} if seen not in (None, chosen) else {}
        return {"harness": chosen, "basis": "chosen", **conflict}
    marked = [name for name, item in HARNESSES.items() if any(env.get(key) for key in item["markers"])]
    if len(marked) == 1:
        return {"harness": marked[0], "basis": "marker"}
    if not marked:
        weak = [name for name, item in HARNESSES.items()
                if any(env.get(key, "").startswith(prefix) for key, prefix in item.get("weak", ()))]
        if len(weak) == 1:
            return {"harness": weak[0], "basis": "weak-marker"}
        return {"harness": None, "basis": "none", "candidates": weak}
    # A harness started inside another inherits its markers. The nearest process decides.
    for parent in parents:
        for name in marked:
            if parent in HARNESSES[name]["processes"]:
                return {"harness": name, "basis": "process", "candidates": marked}
    hidden = [name for name in marked if HARNESSES[name].get("hides_parents")]
    if len(hidden) == 1:
        return {"harness": hidden[0], "basis": "hidden-parents", "candidates": marked}
    return {"harness": None, "basis": "ambiguous", "candidates": marked}


def _run(argv: list[str]) -> str:
    result = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                            errors="replace", timeout=LIST_TIMEOUT_S, check=True)
    return result.stdout


def models(name: str, env: Mapping[str, str], run: Callable[[list[str]], str] = _run) -> dict[str, Any]:
    """Models the harness itself reports. Listed does not mean the account can use it."""
    item = HARNESSES[name]
    model_key, effort_key = item["current"]
    current = env.get(model_key) if model_key else None
    if current and item.get("provider") and env.get(item["provider"]):
        current = f"{env[item['provider']]}/{current}"
    result: dict[str, Any] = {"current": {"model": current or None, "effort": (env.get(effort_key) if effort_key else None) or None}}
    if item["list"] is None:
        return {**result, "source": "aliases", "models": [{"id": alias} for alias in item["aliases"]],
                "note": "This harness has no listing command. Prefer the models its delegation tool offers, or type a full name."}
    args, parse = item["list"]
    binary = shutil.which(item["binary"])
    try:
        if binary is None:
            raise OSError(f"{item['binary']} is not on PATH")
        return {**result, "source": " ".join((item["binary"], *args)), "models": parse(run([binary, *args]))}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as exc:
        return {**result, "source": "unavailable", "models": [], "note": f"Choose from the model picker or type a name. Listing failed: {type(exc).__name__}"}


def surface(name: str, env: Mapping[str, str]) -> str:
    """The app or CLI the harness names for itself. Most harnesses do not say, so this is often unknown."""
    key = HARNESSES[name].get("surface")
    return (env.get(key) if key else None) or "unknown"


def capabilities(chosen: str | None = None) -> dict[str, Any]:
    found = detect(os.environ, ancestors(), chosen)
    name = found["harness"]
    if name is None:
        return {"status": "unknown", **found, "known": list(HARNESSES),
                "next_action": "Pass --harness with the harness running this session, or continue by manual handoff."}
    if "conflict" in found:
        return {"status": "conflict", **found,
                "next_action": "The chosen harness differs from the detected one. Confirm with the user. Never mix harnesses."}
    return {"status": "ok", **found, "surface": surface(name, os.environ),
            "delegate": HARNESSES[name]["delegate"], **models(name, os.environ)}
