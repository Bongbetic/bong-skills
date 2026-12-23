"""Unified stdlib tracker CLI adapters for GitHub (gh), Gitea (gt / gitea-cli v2.1+), and GitLab (glab)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import quote

import bong_tracker

CLI_TIMEOUT = 60
TRACKERS = {"github": "gh", "gitea": "gt", "gitlab": "glab", "local": "git"}
PROVIDER_ENV = {
    "GH_PROMPT_DISABLED": "1",
    "GLAB_NO_PROMPT": "1",
    "GITEA_CLI_ERROR_FORMAT": "json",
    "GIT_TERMINAL_PROMPT": "0",
}


def _extract_remote_host(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        return ""
    if "://" in raw:
        from urllib.parse import urlparse
        parsed = urlparse(raw)
        return (parsed.hostname or "").lower()
    # SCP-like syntax: git@host:org/repo.git
    m = re.match(r"^(?:[^@/\s]+@)?([^:/\s]+):", raw)
    return m.group(1).lower() if m else ""


def detect_remote_kind(url: str) -> str:
    host = _extract_remote_host(url)
    if not host:
        return "local"
    if host == "github.com" or host.endswith(".github.com") or host.startswith("github."):
        return "github"
    if host == "gitlab.com" or host.endswith(".gitlab.com") or host.startswith("gitlab."):
        return "gitlab"
    if host in ("codeberg.org", "gitea.com") or host.startswith("gitea.") or host.endswith(".gitea.io"):
        return "gitea"
    return "local"


def parse_repo_slug(kind: str, url: str) -> str | None:
    if not url:
        return None
    raw = url.strip()
    if "://" in raw:
        from urllib.parse import urlparse
        parsed = urlparse(raw)
        path = (parsed.path or "").strip("/")
        path = re.sub(r"\.git$", "", path)
        return path if "/" in path else None
    if kind == "github":
        m = re.search(r"github\.com[:/]+([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", raw)
        if m:
            return "/".join(m.groups())
    # Generic SCP-like SSH remote slug for self-hosted GitHub Enterprise, Gitea, and GitLab (including nested groups).
    m = re.search(r"@[^/:]+:([\w./-]+?)(?:\.git)?/?$", raw)
    if not m:
        return None
    slug = m.group(1).strip("/")
    return slug if "/" in slug else None


def _decode_json_pages(raw: str) -> list[Any]:
    """Decode one or more concatenated JSON arrays/objects emitted by paginated API CLIs (e.g. glab api --paginate)."""
    text = (raw or "").strip()
    if not text:
        return []
    decoder = json.JSONDecoder()
    items: list[Any] = []
    pos = 0
    while pos < len(text):
        while pos < len(text) and text[pos].isspace():
            pos += 1
        if pos >= len(text):
            break
        obj, pos = decoder.raw_decode(text, pos)
        if isinstance(obj, list):
            items.extend(obj)
        else:
            items.append(obj)
    return items


def _run(argv: list[str], cwd: Path, *, body: str | None = None, timeout: int = CLI_TIMEOUT) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, **PROVIDER_ENV}
    kwargs: dict[str, Any] = {"stdin": None, "input": body} if body is not None else {"stdin": subprocess.DEVNULL}
    return subprocess.run(argv, cwd=str(cwd), env=env, capture_output=True, text=True, timeout=timeout, **kwargs)


class TrackerAdapter:
    kind: str = ""
    binary: str = ""
    pr_term: str = "pull request"

    def call(self, cwd: Path, *args: str, body: str | None = None) -> str:
        try:
            proc = _run([self.binary, *args], cwd, body=body, timeout=CLI_TIMEOUT)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError(f"{self.binary} did not answer: {type(exc).__name__}") from None
        if proc.returncode:
            err = (proc.stderr.strip() or proc.stdout.strip() or f"{self.binary} failed").splitlines()[-1][:300]
            raise RuntimeError(err)
        return proc.stdout

    def probe(self, cwd: Path, remote_url: str) -> dict[str, Any]:
        slug = parse_repo_slug(self.kind, remote_url)
        if not slug:
            return {"problem": f"the project has no {self.kind} remote named origin"}
        if not shutil.which(self.binary):
            return {"problem": f"{self.binary} is not installed"}
        return self.view_repo(cwd, slug)

    def view_repo(self, cwd: Path, repo: str) -> dict[str, Any]:
        raise NotImplementedError

    def ensure_labels(self, cwd: Path, repo: str, labels: dict[str, tuple[str, str]]) -> None:
        raise NotImplementedError

    def find_markers(self, cwd: Path, repo: str) -> dict[str, int]:
        raise NotImplementedError

    def create_issue(self, cwd: Path, repo: str, title: str, body: str, labels: list[str],
                     blocked_by: list[int] | None = None) -> int:
        raise NotImplementedError

    def edit_issue(self, cwd: Path, repo: str, number: str, title: str, body: str) -> None:
        raise NotImplementedError

    def set_label(self, cwd: Path, repo: str, number: str, add: str | None, remove: str | None) -> None:
        raise NotImplementedError

    def comment_issue(self, cwd: Path, repo: str, number: str, body: str) -> None:
        raise NotImplementedError

    def close_issue(self, cwd: Path, repo: str, number: str) -> None:
        raise NotImplementedError

    def sync_children(self, cwd: Path, repo: str, parent_entry: dict, children: list[dict],
                      removed: list[dict], plan_replaced: bool) -> None:
        # Default fallback: checklists in the parent body handle linking on any provider without native sub-issues.
        return

    def find_open_pr(self, cwd: Path, repo: str, branch: str) -> str | None:
        raise NotImplementedError

    def create_draft_pr(self, cwd: Path, repo: str, branch: str, base: str, title: str, body: str) -> str:
        raise NotImplementedError


class GitHubAdapter(TrackerAdapter):
    kind = "github"
    binary = "gh"
    pr_term = "draft pull request"

    def view_repo(self, cwd: Path, repo: str) -> dict[str, Any]:
        try:
            seen = json.loads(self.call(cwd, "repo", "view", repo, "--json", "nameWithOwner,visibility"))
        except (RuntimeError, ValueError) as exc:
            return {"problem": f"gh cannot read {repo}: {exc}"}
        return {"repository": seen["nameWithOwner"], "public": seen.get("visibility", "").upper() == "PUBLIC"}

    def ensure_labels(self, cwd: Path, repo: str, labels: dict[str, tuple[str, str]]) -> None:
        have = {x["name"] for x in json.loads(self.call(cwd, "label", "list", "-R", repo, "--json", "name", "--limit", "500"))}
        for name, (color, text) in labels.items():
            if name not in have:
                self.call(cwd, "label", "create", name, "-R", repo, "--color", color, "--description", text)

    def find_markers(self, cwd: Path, repo: str) -> dict[str, int]:
        lines = self.call(cwd, "api", "--paginate", f"repos/{repo}/issues?state=all&per_page=100",
                          "--jq", ".[] | select(.pull_request == null) | {number, body}").splitlines()
        return {m: item["number"] for item in map(json.loads, filter(None, lines))
                for m in re.findall(r"<!-- bong-issue \S+ -->", item.get("body") or "")}

    def create_issue(self, cwd: Path, repo: str, title: str, body: str, labels: list[str],
                     blocked_by: list[int] | None = None) -> int:
        out = self.call(cwd, "issue", "create", "-R", repo, "--title", title, "--body-file", "-",
                        *[x for label in labels for x in ("--label", label)], body=body)
        return bong_tracker.parse_created_issue_number("github", out)

    def edit_issue(self, cwd: Path, repo: str, number: str, title: str, body: str) -> None:
        self.call(cwd, "issue", "edit", number, "-R", repo, "--title", title, "--body-file", "-", body=body)

    def set_label(self, cwd: Path, repo: str, number: str, add: str | None, remove: str | None) -> None:
        args = ["issue", "edit", number, "-R", repo]
        if add:
            args += ["--add-label", add]
        if remove:
            args += ["--remove-label", remove]
        self.call(cwd, *args)

    def comment_issue(self, cwd: Path, repo: str, number: str, body: str) -> None:
        self.call(cwd, "issue", "comment", number, "-R", repo, "--body-file", "-", body=body)

    def close_issue(self, cwd: Path, repo: str, number: str) -> None:
        self.call(cwd, "issue", "close", number, "-R", repo)

    def sync_children(self, cwd: Path, repo: str, parent_entry: dict, children: list[dict],
                      removed: list[dict], plan_replaced: bool) -> None:
        base = f"repos/{repo}/issues"

        def read(entry: dict) -> int:
            issue = json.loads(self.call(cwd, "api", f"{base}/{entry['number']}"))
            if entry["marker"] not in (issue.get("body") or "") or "pull_request" in issue:
                raise ValueError(f"Check the mirror marker on #{entry['number']} before linking tickets")
            return issue["id"]

        read(parent_entry)
        endpoint = f"{base}/{parent_entry['number']}"
        rows = self.call(cwd, "api", "--paginate", endpoint + "/sub_issues?per_page=100", "--jq", ".[].id")
        linked = {int(row) for row in rows.splitlines() if row}
        for entry in removed:
            child = read(entry)
            if child in linked:
                self.call(cwd, "api", "-X", "DELETE", endpoint + "/sub_issue", "-F", f"sub_issue_id={child}")
        if plan_replaced:
            return
        failures = []
        for entry in children:
            child = read(entry)
            if child not in linked:
                try:
                    self.call(cwd, "api", "-X", "POST", endpoint + "/sub_issues", "-F", f"sub_issue_id={child}")
                except RuntimeError as exc:
                    failures.append(f"#{entry['number']} under #{parent_entry['number']}: {exc}")
        if failures:
            raise RuntimeError("Could not attach " + failures[0] + f" ({len(failures)} failed)")

    def find_open_pr(self, cwd: Path, repo: str, branch: str) -> str | None:
        args = [self.binary, "pr", "list", "--head", branch, "--state", "open", "--json", "url", "--jq", ".[0].url"]
        if repo:
            args[3:3] = ["-R", repo]
        proc = _run(args, cwd)
        return proc.stdout.strip() if proc.returncode == 0 and proc.stdout.strip() else None

    def create_draft_pr(self, cwd: Path, repo: str, branch: str, base: str, title: str, body: str) -> str:
        args = [self.binary, "pr", "create", "--draft", "--head", branch, "--base", base,
                "--title", title, "--body-file", "-"]
        if repo:
            args[3:3] = ["-R", repo]
        proc = _run(args, cwd, body=body)
        if proc.returncode:
            raise RuntimeError(proc.stderr.strip() or "gh pr create failed")
        return proc.stdout.strip().split("\n")[-1]


class GiteaAdapter(TrackerAdapter):
    """Official gitea-cli (`gt` v2.1+, Gitea 28+). Always uses --no-input and explicit -R OWNER/REPO."""

    kind = "gitea"
    binary = "gt"
    pr_term = "draft pull request"

    def view_repo(self, cwd: Path, repo: str) -> dict[str, Any]:
        try:
            auth_raw = self.call(cwd, "auth", "status", "--no-input", "--active", "--verify",
                                 "--json", "host,user,credential_available,verified,error")
            auth = json.loads(auth_raw)
            if isinstance(auth, list):
                auth = auth[0] if auth else {}
            if not auth.get("verified", auth.get("credential_available", False)):
                return {"problem": f"gt auth not verified: {auth.get('error') or 'missing credential'}"}
            seen = json.loads(self.call(cwd, "repo", "view", "-R", repo, "--no-input",
                                        "--json", "full_name,default_branch,private"))
        except (RuntimeError, ValueError) as exc:
            return {"problem": f"gt cannot read {repo}: {exc}"}
        return {"repository": seen.get("full_name", repo), "public": not bool(seen.get("private", True))}

    def ensure_labels(self, cwd: Path, repo: str, labels: dict[str, tuple[str, str]]) -> None:
        raw = self.call(cwd, "label", "list", "-R", repo, "-L", "500", "--no-input", "--json", "name,color")
        have = {x["name"] for x in json.loads(raw or "[]")}
        for name, (color, text) in labels.items():
            if name not in have:
                self.call(cwd, "label", "create", name, "-R", repo, "--no-input",
                          "--color", color if color.startswith("#") else f"#{color}", "--description", text)

    def find_markers(self, cwd: Path, repo: str) -> dict[str, int]:
        markers: dict[str, int] = {}
        page_size = 500
        for page in range(1, 51):
            args = ["issue", "list", "-R", repo, "--state", "all", "-L", str(page_size), "--no-input", "--json", "number,body"]
            if page > 1:
                args += ["--page", str(page)]
            raw = self.call(cwd, *args)
            items = json.loads(raw or "[]")
            if not isinstance(items, list) or not items:
                break
            for item in items:
                if isinstance(item, dict):
                    for m in re.findall(r"<!-- bong-issue \S+ -->", item.get("body") or ""):
                        markers[m] = int(item["number"])
            if len(items) < page_size:
                break
        return markers

    def create_issue(self, cwd: Path, repo: str, title: str, body: str, labels: list[str],
                     blocked_by: list[int] | None = None) -> int:
        args = ["issue", "create", "-R", repo, "--no-input", "--title", title, "--body-file", "-", "--json", "number,url"]
        for label in labels:
            args += ["--label", label]
        for dep in (blocked_by or []):
            args += ["--blocked-by", str(dep)]
        out = self.call(cwd, *args, body=body)
        return bong_tracker.parse_created_issue_number("gitea", out)

    def edit_issue(self, cwd: Path, repo: str, number: str, title: str, body: str) -> None:
        self.call(cwd, "issue", "edit", number, "-R", repo, "--no-input", "--title", title, "--body-file", "-", body=body)

    def set_label(self, cwd: Path, repo: str, number: str, add: str | None, remove: str | None) -> None:
        args = ["issue", "edit", number, "-R", repo, "--no-input"]
        if add:
            args += ["--add-label", add]
        if remove:
            args += ["--remove-label", remove]
        self.call(cwd, *args)

    def comment_issue(self, cwd: Path, repo: str, number: str, body: str) -> None:
        self.call(cwd, "issue", "comment", number, "-R", repo, "--no-input", "--body-file", "-", body=body)

    def close_issue(self, cwd: Path, repo: str, number: str) -> None:
        self.call(cwd, "issue", "close", number, "-R", repo, "--no-input")

    def find_open_pr(self, cwd: Path, repo: str, branch: str) -> str | None:
        try:
            raw = self.call(cwd, "pr", "list", "-R", repo, "--state", "open", "--no-input", "--json", "number,url,head")
            for pr in json.loads(raw or "[]"):
                head = pr.get("head")
                name = head.get("ref") if isinstance(head, dict) else head
                if name == branch and pr.get("url"):
                    return str(pr["url"])
        except (RuntimeError, ValueError):
            return None
        return None

    def create_draft_pr(self, cwd: Path, repo: str, branch: str, base: str, title: str, body: str) -> str:
        out = self.call(cwd, "pr", "create", "-R", repo, "--draft", "--no-input", "--yes",
                        "--base", base, "--head", branch, "--title", title, "--body-file", "-",
                        "--json", "number,url", body=body)
        try:
            data = json.loads(out)
            if isinstance(data, dict) and data.get("url"):
                return str(data["url"])
        except ValueError:
            pass
        return out.strip().splitlines()[-1]


class GitLabAdapter(TrackerAdapter):
    """GitLab CLI (`glab`) adapter using GLAB_NO_PROMPT=1."""

    kind = "gitlab"
    binary = "glab"
    pr_term = "draft merge request"

    def view_repo(self, cwd: Path, repo: str) -> dict[str, Any]:
        try:
            self.call(cwd, "auth", "status")
            seen = json.loads(self.call(cwd, "repo", "view", repo, "-F", "json"))
        except (RuntimeError, ValueError) as exc:
            return {"problem": f"glab cannot read {repo}: {exc}"}
        path = seen.get("path_with_namespace") or repo
        vis = str(seen.get("visibility") or "").lower()
        return {"repository": path, "public": vis == "public"}

    def ensure_labels(self, cwd: Path, repo: str, labels: dict[str, tuple[str, str]]) -> None:
        encoded = quote(repo, safe="")
        raw = self.call(cwd, "api", "--paginate", f"projects/{encoded}/labels?per_page=100")
        have = {x["name"] for x in _decode_json_pages(raw) if isinstance(x, dict) and "name" in x}
        for name, (color, text) in labels.items():
            if name not in have:
                self.call(cwd, "label", "create", "-R", repo, "--name", name,
                          "--color", color if color.startswith("#") else f"#{color}", "--description", text)

    def find_markers(self, cwd: Path, repo: str) -> dict[str, int]:
        encoded = quote(repo, safe="")
        raw = self.call(cwd, "api", "--paginate", f"projects/{encoded}/issues?state=all&per_page=100")
        items = _decode_json_pages(raw)
        return {m: int(item["iid"]) for item in items if isinstance(item, dict)
                for m in re.findall(r"<!-- bong-issue \S+ -->", item.get("description") or "")}

    def create_issue(self, cwd: Path, repo: str, title: str, body: str, labels: list[str],
                     blocked_by: list[int] | None = None) -> int:
        args = ["issue", "create", "-R", repo, "--yes", f"--title={title}", f"--description={body}"]
        if labels:
            args += ["--label", ",".join(labels)]
        out = self.call(cwd, *args)
        return bong_tracker.parse_created_issue_number("gitlab", out)

    def edit_issue(self, cwd: Path, repo: str, number: str, title: str, body: str) -> None:
        self.call(cwd, "issue", "update", number, "-R", repo, f"--title={title}", f"--description={body}")

    def set_label(self, cwd: Path, repo: str, number: str, add: str | None, remove: str | None) -> None:
        args = ["issue", "update", number, "-R", repo]
        if add:
            args += ["--label", add]
        if remove:
            args += ["--unlabel", remove]
        self.call(cwd, *args)

    def comment_issue(self, cwd: Path, repo: str, number: str, body: str) -> None:
        self.call(cwd, "issue", "note", number, "-R", repo, f"--message={body}")

    def close_issue(self, cwd: Path, repo: str, number: str) -> None:
        self.call(cwd, "issue", "close", number, "-R", repo)

    def find_open_pr(self, cwd: Path, repo: str, branch: str) -> str | None:
        try:
            raw = self.call(cwd, "mr", "list", "-R", repo, "--source-branch", branch, "-F", "json")
            for mr in _decode_json_pages(raw):
                if isinstance(mr, dict) and mr.get("web_url"):
                    return str(mr["web_url"])
        except (RuntimeError, ValueError):
            return None
        return None

    def create_draft_pr(self, cwd: Path, repo: str, branch: str, base: str, title: str, body: str) -> str:
        out = self.call(cwd, "mr", "create", "-R", repo, "--draft", "--yes", "--source-branch", branch,
                        "--target-branch", base, f"--title={title}", f"--description={body}")
        m = re.search(r"https?://\S+", out)
        return m.group(0) if m else out.strip().splitlines()[-1]


ADAPTERS: dict[str, TrackerAdapter] = {
    "github": GitHubAdapter(),
    "gitea": GiteaAdapter(),
    "gitlab": GitLabAdapter(),
}


def adapter_for(kind: str) -> TrackerAdapter:
    if kind not in ADAPTERS:
        raise ValueError(f"Unsupported tracker kind: {kind}")
    return ADAPTERS[kind]


def probe_all(cwd: Path) -> dict[str, dict[str, Any]]:
    """Report which tracker CLIs are installed (non-blocking, no network calls)."""
    return {
        kind: {"cli": binary, "installed": bool(shutil.which(binary))}
        for kind, binary in TRACKERS.items()
        if kind != "local"
    }
