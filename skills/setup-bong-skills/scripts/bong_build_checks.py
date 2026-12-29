"""Git plumbing and test runs for bong_build.py. Nothing here touches the records or the Authority."""
from __future__ import annotations

import ast
import contextlib
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path
from xml.etree import ElementTree

from bong_common import is_test_path

TEST_TIMEOUT_S = 600
CHECK_TIMEOUT_S = 1800


WORKTREE_NOISE = [":(exclude,glob)**/__pycache__/**", ":(exclude,glob)**/*.pyc"]
RUNNER = r'''
import importlib, json, sys, traceback, unittest
root, out, files = sys.argv[1], sys.argv[2], sys.argv[3:]
sys.path.insert(0, root)
results = []
def missing(exc):
    if isinstance(exc, ModuleNotFoundError):
        return {"kind": "module", "name": exc.name}
    if isinstance(exc, ImportError):
        return {"kind": "name", "name": exc.name, "file": exc.path}
    if isinstance(exc, AttributeError) and hasattr(exc, "obj"):
        owner = exc.obj if isinstance(exc.obj, (type, type(sys))) else type(exc.obj)
        module = owner if isinstance(owner, type(sys)) else sys.modules.get(owner.__module__)
        return {"kind": "attribute", "name": exc.name, "file": getattr(module, "__file__", None)}
    return None
asserts = [0]
def counted(method):
    def call(*args, **kwargs):
        asserts[0] += 1
        return method(*args, **kwargs)
    return call
for attribute in dir(unittest.TestCase):
    if attribute.startswith("assert") and callable(getattr(unittest.TestCase, attribute)):
        setattr(unittest.TestCase, attribute, counted(getattr(unittest.TestCase, attribute)))
def note(name, outcome, err=None, reason=None):
    item = {"test": name, "outcome": outcome, "asserts": asserts[0]}
    if err:
        traceback.print_exception(*err)
        item.update(type=err[0].__name__, message=str(err[1])[:2000], missing=missing(err[1]),
                    text="".join(traceback.format_exception(*err))[-4000:])
    if reason is not None:
        item["message"] = str(reason)
    results.append(item)
class Collector(unittest.TestResult):
    def startTest(self, test):
        asserts[0] = 0
        super().startTest(test)
    def addSuccess(self, test): note(test.id(), "pass")
    def addFailure(self, test, err): note(test.id(), "fail", err)
    def addError(self, test, err): note(test.id(), "error", err)
    def addSkip(self, test, reason): note(test.id(), "skip", reason=reason)
    def addExpectedFailure(self, test, err): note(test.id(), "expected_failure", err)
    def addUnexpectedSuccess(self, test): note(test.id(), "unexpected_success")
    def addSubTest(self, test, sub, err):  # Recorded under its test, once, so red and green name it alike.
        if err is not None and all(item["test"] != test.id() for item in results):
            note(test.id(), "fail" if issubclass(err[0], test.failureException) else "error", err)
suite = unittest.TestSuite()
for path in files:
    name = path[:-3].replace("/", ".")
    try:
        suite.addTests(unittest.defaultTestLoader.loadTestsFromModule(importlib.import_module(name)))
    except BaseException:
        note(name, "import_error", sys.exc_info())
suite.run(Collector())
with open(out, "w", encoding="utf-8") as handle:
    json.dump(results, handle)
'''


def sha(data) -> str:
    raw = data if isinstance(data, bytes) else json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


# --- Git -------------------------------------------------------------------------------------------

# Nothing Bong starts may wait for input: no stdin, and no Git or gh prompts.
QUIET = {"GIT_TERMINAL_PROMPT": "0", "GH_PROMPT_DISABLED": "1", "PYTHONDONTWRITEBYTECODE": "1"}


def quiet(args, cwd, **kwargs):
    return subprocess.run(args, cwd=str(cwd), env={**os.environ, **QUIET, **kwargs.pop("env", {})},
                          stdin=kwargs.pop("stdin", subprocess.DEVNULL), capture_output=True, **kwargs)


def git(cwd, *args, env=None, data=None, check=True, text=True):
    extra = {"stdin": None, "input": data} if data is not None else {}
    proc = quiet(["git", *args], cwd, env={"GIT_OPTIONAL_LOCKS": "0", **(env or {})}, text=text, **extra)
    if check and proc.returncode:
        error = proc.stderr if text else proc.stderr.decode(errors="replace")
        raise RuntimeError(f"git {' '.join(args)} failed: {error.strip()}")
    return proc.stdout.strip() if text else proc.stdout


def work_tree(cwd, exclude=()) -> tuple[str, str]:
    """Return (staged tree, working tree) without touching the real index or files."""
    index = Path(git(cwd, "rev-parse", "--git-path", "index"))
    index = index if index.is_absolute() else Path(cwd) / index
    with tempfile.TemporaryDirectory(prefix="bong-index-") as folder:
        temp = Path(folder) / "index"
        if index.exists():
            shutil.copy2(index, temp)  # Keeps the time, so Git still rehashes racily clean entries.
        env = {"GIT_INDEX_FILE": str(temp)}
        staged = git(cwd, "write-tree", env=env)
        git(cwd, "add", "-A", "--", ".", *exclude, env=env)
        return staged, git(cwd, "write-tree", env=env)


def changed(root, old, new) -> list[str]:
    out = git(root, "diff-tree", "-r", "--name-only", "--no-renames", "-z", old, new)
    return [name for name in out.split("\0") if name]


def is_commit(root, revision) -> bool:
    return quiet(["git", "cat-file", "-e", f"{revision}^{{commit}}"], root).returncode == 0


def blob(root, tree, path):
    return git(root, "rev-parse", "-q", "--verify", f"{tree}:{path}", check=False) or None


def commit(root, tree, parents, message) -> str:
    # user.useConfigOnly: Git refuses rather than guessing an author from the account and host name.
    return git(root, "-c", "user.useConfigOnly=true", "commit-tree", tree, *[x for p in parents for x in ("-p", p)],
               "-m", message)


def main_state(root) -> dict:
    staged, files = work_tree(root)
    return {"head": git(root, "rev-parse", "-q", "--verify", "HEAD", check=False),
            "branch": git(root, "symbolic-ref", "-q", "HEAD", check=False), "staged": staged, "files": files}


def backup(root, attempt, step) -> str:
    """Save the main checkout's uncommitted work, tracked and untracked, to a private ref."""
    state = main_state(root)
    saved = commit(root, state["files"], [state["head"]], f"Bong backup of the main checkout before {step}")
    git(root, "update-ref", f"refs/bong/backup/{attempt}/{step}", saved)
    return saved


@contextlib.contextmanager
def clean_checkout(root, revision, overlay=None):
    """Check out a commit in a temporary detached worktree, optionally replacing files from another tree."""
    folder = Path(tempfile.mkdtemp(prefix="bong-run-"))
    target = folder / "checkout"
    try:
        git(root, "-c", "core.hooksPath=/dev/null", "worktree", "add", "--detach", str(target), revision)
        for path, (tree, name) in (overlay or {}).items():
            (target / path).parent.mkdir(parents=True, exist_ok=True)
            (target / path).write_bytes(git(root, "cat-file", "blob", f"{tree}:{name}", text=False))
        yield folder, target
    finally:
        git(root, "worktree", "remove", "--force", str(target), check=False)
        shutil.rmtree(folder, ignore_errors=True)
        git(root, "worktree", "prune", check=False)


# --- Test runs -------------------------------------------------------------------------------------

def captured_run(args, checkout, timeout, capture):
    """Keep diagnostics separate from the verdict and the persisted evidence."""
    try:
        proc = quiet(args, checkout, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        if capture is not None:
            for stream in (exc.stdout, exc.stderr):
                if stream:
                    capture.append(stream.decode(errors="replace") if isinstance(stream, bytes) else stream)
        raise
    if capture is not None:
        capture.extend((proc.stdout, proc.stderr))
    return proc


def run_unittest(folder: Path, checkout: Path, tests: list, capture=None) -> dict:
    (folder / "runner.py").write_text(RUNNER, encoding="utf-8")
    out = folder / "result.json"
    try:
        proc = captured_run([sys.executable, str(folder / "runner.py"), str(checkout), str(out), *tests],
                            checkout, TEST_TIMEOUT_S, capture)
    except subprocess.TimeoutExpired:
        return {"crash": f"the test run did not finish in {TEST_TIMEOUT_S} seconds", "results": []}
    try:
        results = json.loads(out.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"crash": f"the test run stopped without a result (exit {proc.returncode}): "
                         + (proc.stderr or proc.stdout)[-2000:], "results": []}
    return {"crash": None, "results": results, "exit": proc.returncode}


def _source_matches(sources: list, rel: str) -> bool:
    import bong_contract
    for s in sources:
        clean = s.removeprefix("literal:").removeprefix("glob:")
        if any(ch in clean for ch in ("*", "?", "[")):
            try:
                if bong_contract.selector_matches("glob:" + clean, rel):
                    return True
            except ValueError:
                continue
        elif clean == rel:
            return True
    return False


def missing_in_sources(item: dict, sources: list, checkout: Path) -> bool:
    found = item.get("missing")
    if not found:  # Another runner: clear missing-name/symbol text naming an approved source file (new OR existing).
        text = f"{item.get('type') or ''}: {item.get('message') or ''}\n{item.get('text') or ''}"
        is_compiled = bool(COMPILED_MISSING.search(text))
        is_missing = bool(MISSING.search(text))
        if not (is_missing or is_compiled):
            return False
        if item.get("compiled_missing"):
            return True
        return any(
            re.search(re.escape(name) + r"(?![\w/])", text) for s in sources
            if is_compiled or not (checkout / s).exists()
            for stem in [s.rsplit(".", 1)[0] if "." in s.rsplit("/", 1)[-1] else s]
            for name in (s, stem, stem.replace("/", "."))
        )
    if found["kind"] == "module":
        name = found.get("name") or ""
        if not name:
            return False
        dotted = [s[:-3].replace("/", ".") for s in sources if s.endswith(".py") and not (checkout / s).exists()]
        if any(d == name or d.endswith("." + name) or d.startswith(name + ".") for d in dotted):
            return True
        mod_rel = name.replace(".", "/") + ".py"
        return _source_matches(sources, mod_rel) and not (checkout / mod_rel).exists()
    path = found.get("file")
    if not path:
        return False
    rel = os.path.relpath(os.path.realpath(path), os.path.realpath(checkout)).replace(os.sep, "/")
    return _source_matches(sources, rel)


def judge_red(run: dict, sources: list, checkout: Path, confirmed: bool = False) -> dict:
    """Accept an assertion failure, a missing name in the approved source files, or a failure the user confirmed.

    Skips, zero tests, all tests passing and a run without a result can never be confirmed."""
    if run["crash"]:
        return {"valid": False, "problem": "crash", "detail": run["crash"],
                **({"confirmable": True} if run.get("confirmable") else {})}
    results = run["results"]
    if not results:
        return {"valid": False, "problem": "zero tests", "detail": "the test files contain no tests"}
    for item in results:
        if item["outcome"] in ("skip", "expected_failure", "unexpected_success"):
            return {"valid": False, "problem": "skipped", "detail": f"{item['test']}: {item['outcome']} "
                                                                    f"{item.get('message', '')}".strip()}
        if item["outcome"] in ("error", "import_error") and not missing_in_sources(item, sources, checkout):
            if not confirmed:
                return {"valid": False, "problem": "error that is not an assertion failure", "confirmable": True,
                        "detail": item.get("text") or item.get("message")}
            item["confirmed"] = True
    failing = [item for item in results if item["outcome"] != "pass"]
    if not failing:
        return {"valid": False, "problem": "already passing", "detail": "every test passed before any source change"}
    kind = ("failure confirmed by the user" if any(item.get("confirmed") for item in failing) else "assertion"
            if any(item["outcome"] == "fail" for item in failing)
            else "missing symbol in approved source" if any(item.get("compiled_missing") for item in failing)
            else "missing name in approved source")
    return {"valid": True, "kind": kind, "failing": [item["test"] for item in failing],
            "reason": f"{failing[0]['type']}: {failing[0]['message']}"[:1000], "detail": failing[0].get("text")}


def bare_assert(checkout: Path, tests: list) -> bool:
    for path in tests:
        try:
            tree = ast.parse((checkout / path).read_text(encoding="utf-8"))
        except (OSError, SyntaxError, ValueError):
            continue
        if any(isinstance(node, ast.Assert) for node in ast.walk(tree)):
            return True
    return False


def judge_green(run: dict) -> dict:
    if run["crash"]:
        return {"passed": False, "problem": "crash", "detail": run["crash"]}
    results = run["results"]
    bad = [item for item in results if item["outcome"] != "pass"]
    if not results or bad:
        first = bad[0] if bad else {}
        return {"passed": False, "problem": "no tests ran" if not results else f"{len(bad)} test(s) did not pass",
                "detail": first.get("text") or f"{first.get('test', '')}: {first.get('outcome', '')}"}
    if run.get("runner_exit"):  # A configured runner whose own exit failed has not passed (e.g. a file did not load).
        return {"passed": False, "problem": f"the test command exited {run['runner_exit']}", "detail": run["tail"]}
    return {"passed": True, "count": len(results)}


def run_check(checkout: Path, line: str, capture=None) -> dict:
    try:
        proc = captured_run(shlex.split(line), checkout, CHECK_TIMEOUT_S, capture)
    except subprocess.TimeoutExpired:
        return {"exit": None, "passed": False, "timeout": True, "tail": f"did not finish in {CHECK_TIMEOUT_S} seconds"}
    except (OSError, ValueError) as exc:
        return {"exit": None, "passed": False, "tail": str(exc)}
    output = proc.stdout + proc.stderr
    tail = "\n".join(output.splitlines()[-30:])
    empty = empty_run(proc.returncode, output)
    if empty:  # Some runners exit 0 after running no tests or skipping every test.
        tail = f"{tail}\n{empty}"
    placeholders = NPM_PLACEHOLDER_RE.findall(output)  # npm's placeholder test scripts, by package, for a failing begin.
    return {"exit": proc.returncode, "passed": proc.returncode == 0 and not empty, "tail": tail,
            "empty": empty, **({"placeholders": placeholders} if placeholders else {})}


JS_NO_TESTS_RE = re.compile(r"(?m)^\s*(?:Error: no test specified$|No tests found, exiting with code 1\b|No test files found\b)")
NPM_PLACEHOLDER_RE = re.compile(r"(?m)^> (\S+) test\n> [^\n]*no test specified")
NPM_HEADER_RE = re.compile(r"(?m)^> (?:\S+@\S+ )?[\w:.-]+\n> ([^\n]*)$")  # `> name@version script`, then `> command`.
NPM_CALL_RE = re.compile(r"npm (?:run(?:-script)? )?[\w:.-]+(?: --?[\w-]+(?:=\S+)?)*")  # A command that only calls npm again.
COMMAND_MISSING_RE = re.compile(r"(?m)^\S*: (?:\d+: )?\S+: not found$|command not found$")  # sh and bash wording.
FAILURE_OR_CRASH_RE = re.compile(r"(?m)^\s*(?:FAIL\b|[✕✗×●✖])|\b\d+ (?:failed|failing)\b|\b[A-Za-z]+Error\b|"
                                 r"^\s*Error: (?!no test specified$)|^\s*not ok\b|\berror TS\d+\b|Traceback \(most recent|"
                                 r"Segmentation fault|Uncaught\b|core dumped")


def npm_sections(output: str) -> list[tuple[str, str]]:
    """Each npm script in the output as (command, text): from its `> name script` header to the next header."""
    found = list(NPM_HEADER_RE.finditer(output))
    return [(m.group(1), output[m.start(): found[i + 1].start() if i + 1 < len(found) else len(output)])
            for i, m in enumerate(found)]


# Frames that are not the project's: the interpreter's own standard library, installed packages, the frozen import
# bootstrap, Node's internals, and the runner Bong writes into its own temporary folder. Other frames are project code.
STDLIB_DIRS = tuple({os.path.normpath(path) + os.sep for path in (sysconfig.get_paths()["stdlib"],
                                                                  sysconfig.get_paths()["platstdlib"])})
RUNNER_FILE_RE = re.compile(r"(?:^|/)bong-run-[A-Za-z0-9_]+/runner\.py$")
PY_STDLIB_RE = re.compile(r"/lib/python\d\.\d+/")  # Any Python install keeps its standard library here.
RUN_CHECKOUT_RE = re.compile(r"""(?<![\w:./-])/[^\s"'()<>]*?/bong-run-[A-Za-z0-9_]+/checkout/""")
FILE_FRAME_RE = re.compile(r'^\s*File "([^"]*)"')
NODE_FRAME_RE = re.compile(r"^\s+at \S.*:\d+:\d+\)?\s*$")
# Node's own modules: node:internal/ anywhere, and the internal/ names Node has used for its modules. A project's own internal/
# folder is not in that list, so its frames stay.
NODE_INTERNAL_RE = re.compile(r"[(\s](?:node:internal/|internal/(?:modules/|process/|main/|timers|streams/))")
NODE_LOCATION_RE = re.compile(r"(?:\(|\bat )([^()]*?):\d+:\d+\)?\s*$")  # The file of a Node frame, before its line and column.
RUN_DEPENDENCY_DIRS = ("/site-packages/", "/dist-packages/", "/node_modules/")


def inside_run(path: str, folders) -> bool:
    """True when path is in this run's own folder: its worktree, or Bong's temporary checkout form."""
    if RUN_CHECKOUT_RE.search(path):
        return True
    return any(path.startswith(folder + os.sep) for folder in {os.path.normpath(f) for f in folders if f and os.path.isabs(f)})


def non_project_file(path: str, folders=()) -> bool:
    if inside_run(path, folders):  # A frame in the run's own folders stays, unless it is a dependency.
        return any(part in path for part in RUN_DEPENDENCY_DIRS)
    return (path.startswith("<frozen ") or path.startswith(STDLIB_DIRS) or PY_STDLIB_RE.search(path) is not None
            or "/site-packages/" in path or "/dist-packages/" in path or RUNNER_FILE_RE.search(path) is not None)


def node_frame_dropped(line: str, folders=()) -> bool:
    location = NODE_LOCATION_RE.search(line)
    path = location.group(1) if location else ""
    if inside_run(path, folders):
        return "/node_modules/" in path
    return NODE_INTERNAL_RE.search(line) is not None


def strip_run_folders(line: str, folders) -> str:
    """Remove only this run's own absolute folders, and Bong's temporary checkout form, from a path. A relative path or a
    URL has no such prefix and is left as it is."""
    line = RUN_CHECKOUT_RE.sub("", line)
    for folder in sorted({os.path.normpath(f) for f in folders if f and os.path.isabs(f)}, key=len, reverse=True):
        line = re.sub(r"(?<![\w:./-])" + re.escape(folder + os.sep), "", line)
    return line


def clean_failure_text(text: str, folders=()) -> str:
    """Failure text for briefs and coordinator output. Paths lose only the run's own folders (`folders`, absolute) and
    Bong's temporary checkout form. Stack frames outside the project go with their source and caret lines: the standard
    library, site-packages, the frozen bootstrap, Node internals and Bong's runner. Assertions, messages and project
    frames stay, and if every frame would go, the last one stays. The full log on disk is not changed."""
    items = []  # [is_frame, python_frame_open, lines, drop]
    for line in (text or "").splitlines():
        match = FILE_FRAME_RE.match(line)
        if match:
            items.append([True, True, [line], non_project_file(match.group(1), folders)])
        elif NODE_FRAME_RE.match(line):
            items.append([True, False, [line], node_frame_dropped(line, folders)])
        elif items and items[-1][1] and line.startswith("    "):  # Source and caret lines of the Python frame above.
            items[-1][2].append(line)
        else:
            items.append([False, False, [line], False])
    frames = [item for item in items if item[0]]
    if frames and all(item[3] for item in frames):
        frames[-1][3] = False
    out = []
    for _, _, lines, drop in items:
        if not drop:
            out.extend(strip_run_folders(line, folders) for line in lines)
    return "\n".join(out)


def empty_run(returncode: int, output: str) -> str | None:
    """Why a run proves that no tests ran, or None. Exit 5 counts only with pytest's or unittest's own no-tests line.
    Exit 1 counts only with no failure, crash or missing command in the output, no runner summary that ran tests, and
    the no-tests line of npm, Jest or Vitest. With npm script headers, every script that is not npm calling npm must
    show its own no-tests line. Exit 0 counts with the runners' zero-test summaries. Any other non-zero exit is a
    failure, whatever its output says."""
    if returncode == 5:
        if re.search(r"(?m)^(?:=+ )?no tests ran\b|^collected 0 items\b|^NO TESTS RAN$", output):
            return "The test runner collected no tests (exit 5). A run without tests never counts as a pass."
        return None
    if returncode == 1:
        if COMMAND_MISSING_RE.search(output) or FAILURE_OR_CRASH_RE.search(output) or None in summary_verdicts(output):
            return None
        scripts = npm_sections(output)
        if scripts:
            checked = [text for command, text in scripts if not NPM_CALL_RE.fullmatch(command.strip())]
            if not checked or not all(JS_NO_TESTS_RE.search(text) for text in checked):
                return None
        elif not JS_NO_TESTS_RE.search(output):
            return None
        return "The test runner found no tests (exit 1). A run without tests never counts as a pass."
    if returncode != 0:
        return None
    return runner_ran_nothing(output)


ZERO_TESTS = "Test runner ran 0 tests. A run without tests never counts as a pass."


def summary_verdicts(output: str) -> list[str | None]:
    """One verdict per runner summary in the output: None when tests ran in it, else the reason it shows none. Covers
    pytest, unittest, node:test, go test and cargo test."""
    verdicts: list[str | None] = []
    verdicts += [ZERO_TESTS for _ in re.findall(r"(?im)^collected 0 items\b|^no tests ran\b", output)]
    verdicts += [None for _ in re.findall(r"(?m)^=+ .*\b[1-9]\d* passed\b", output)]
    verdicts += ["pytest skipped every test. A run where every test was skipped never counts as a pass."
                 for n in re.findall(r"(?m)^=+\s*(\d+)\s+skipped\b(?![^=]*\bpassed\b)", output) if int(n) > 0]
    verdicts += ["node:test ran 0 tests. A run without tests never counts as a pass." if int(n) == 0 else None
                 for n in re.findall(r"(?m)^(?:#|ℹ)\s*tests\s+(\d+)\b", output)]
    verdicts += ["go test found no test files. A run without tests never counts as a pass."
                 for _ in re.findall(r"(?m)^\?\s+\S+\s+\[no test files\]", output)]  # Go separates fields with tabs.
    verdicts += [None for _ in re.findall(r"(?m)^ok\s+", output)]
    verdicts += ["cargo test ran 0 tests. A run without tests never counts as a pass." if int(p) == 0 else None
                 for p, _ in re.findall(r"(?m)^test result: ok\.\s+(\d+) passed;\s+0 failed;\s+(\d+) ignored;", output)]
    marks = list(re.finditer(r"(?m)^Ran (\d+) tests? in ", output))  # unittest: each run's own skip line follows it.
    for i, mark in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(output)
        skipped = re.search(r"(?m)^OK \(skipped=(\d+)\)", output[mark.end():end])
        count = int(mark.group(1))
        if count == 0:
            verdicts.append("unittest ran 0 tests. A run without tests never counts as a pass.")
        elif skipped and int(skipped.group(1)) == count:
            verdicts.append("unittest skipped every test. A run where every test was skipped never counts as a pass.")
        else:
            verdicts.append(None)
    return verdicts


def runner_ran_nothing(output: str) -> str | None:
    """Why the runner summaries show that no test ran (zero tests, or only skipped tests), or None. Each summary is judged
    on its own, and the output is empty only when every summary is empty. A chained run with one empty part (npm
    workspaces, `pytest a && pytest b`) therefore still counts as a run."""
    verdicts = summary_verdicts(output)
    reasons = [v for v in verdicts if v]
    return reasons[0] if verdicts and len(reasons) == len(verdicts) else None


_CONFLICT_RE = re.compile(r"^[+](<{7}|>{7})(\s|$)", re.M)
_SECRET_RES = (
    ("private key", re.compile(r"^\+.*-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----", re.M)),
    ("GitHub token", re.compile(r"^\+.*\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{22,})\b", re.M)),
    ("AWS access key", re.compile(r"^\+.*\bAKIA[0-9A-Z]{16}\b", re.M)),
    ("API key", re.compile(r"^\+.*\bsk-[A-Za-z0-9_-]{20,}\b", re.M)),
    ("URL credential", re.compile(r"^\+.*(?:postgres(?:ql)?|mysql|redis|mongodb)://[^/\s:@]+:[^/\s@]+@", re.M)),
)


def diff_hygiene_problems(diff_text: str) -> list[str]:
    """Check added diff lines for merge-conflict markers and high-confidence leaked credentials."""
    problems: list[str] = []
    if _CONFLICT_RE.search(diff_text):
        problems.append("diff contains unresolved merge-conflict marker (<<<<<<< / >>>>>>>)")
    for label, pattern in _SECRET_RES:
        if pattern.search(diff_text):
            problems.append(f"diff appears to contain a leaked {label}")
    return problems




def check_problem(root, head, line: str, installed: bool = True):
    """A command line must be one plain command whose program exists (unless a setup command installs it)."""
    try:
        lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        words = list(lexer)
    except ValueError as exc:
        return str(exc)
    operators = [w for w in words if w and set(w) <= set("();<>|&")]
    if operators:
        return "shell operators are not run: " + " ".join(operators)
    if not words:
        return "it is empty"
    program = words[0]
    if not installed:
        return None
    if "/" in program:
        return None if blob(root, head, program.removeprefix("./")) else f"{program} is not in the project"
    return None if shutil.which(program) else f"{program} is not installed"


def test_ids(checkout: Path, path: str) -> list:
    """unittest IDs of the test methods in one file, for a file that failed to import as a whole."""
    try:
        tree = ast.parse((checkout / path).read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return []
    module = path[:-3].replace("/", ".")
    return [f"{module}.{node.name}.{item.name}" for node in tree.body if isinstance(node, ast.ClassDef)
            for item in node.body if isinstance(item, ast.FunctionDef) and item.name.startswith("test")]


def unchanged_cases(root, base: str, tree: str, files: list, names: list) -> set:
    """Tests that were already in the base's version of their file with the same code: not evidence by name.

    Python tests are compared method by method. For other runners only the name is seen: a test whose name is
    in the base file counts as unchanged even if its body changed."""
    old = set()
    for path in files:
        if not blob(root, base, path):
            continue
        was, now = git(root, "show", f"{base}:{path}"), git(root, "show", f"{tree}:{path}")
        if not path.endswith(".py"):
            old |= {n for n in names if "::" in n and re.search(rf"\b{re.escape(case_name(n))}\b", was)}
            continue
        try:
            a, b = ({f"{c.name}.{f.name}": ast.dump(f) for c in ast.parse(text).body if isinstance(c, ast.ClassDef)
                     for f in c.body if isinstance(f, ast.FunctionDef)} for text in (was, now))
        except (SyntaxError, ValueError):
            continue
        old |= {f"{path[:-3].replace('/', '.')}.{k}" for k in b if a.get(k) == b[k]}
    return old


def cases_for(criterion: str, failing: list) -> list:
    """Failing tests whose method name holds the criterion ID: AC-1 as ac1 or ac_1, never ac10."""
    pattern = re.compile("[-_ ]?".join(re.findall(r"[a-z]+|[0-9]+", criterion.lower())) + r"(?![0-9])")
    return [name for name in failing if pattern.search(case_name(name).lower())]


def case_name(test_id: str) -> str:
    """The test's own name: after "::" for JUnit results, else the method after the last dot."""
    return test_id.rsplit("::", 1)[-1] if "::" in test_id else test_id.rsplit(".", 1)[-1]


ASSERTION = re.compile(r"assert|expect\(", re.I)  # In the failure's type or message.
ASSERTION_CAUSE = re.compile(r"AssertionError|ERR_ASSERTION")  # In its text, as Node reports it.
ERROR_CLASS = re.compile(r"(?:^|cause: )\s*([A-Za-z_][\w.]*(?:Error|Exception))\b", re.M)  # In a message or text.
MISSING = re.compile(r"cannot find module|module not found|no module named|ERR_MODULE_NOT_FOUND|failed to resolve|could not resolve|"
                     r"does not provide an export named|is not exported|no such file|undefined: |cannot find symbol|"
                     r"package \S+ does not exist|ClassNotFoundException|ModuleNotFoundError|cannot import name", re.I)
COMPILED_MISSING = re.compile(
    r"undefined:\s*\S+|\bTS230[45]\b|\bTS2339\b|\berror\[E04(?:25|32|33)\]|cannot find symbol|\berror CS01(?:03|17)\b",
    re.I,
)


def run_junit(folder: Path, checkout: Path, line: str, files: list, capture=None) -> dict:
    """Run the plan's Tests command and read its JUnit XML report, written outside the checkout."""
    report = folder / "report.xml"
    report.unlink(missing_ok=True)
    args = []
    for word in shlex.split(line):
        args += list(files) if word == "{files}" else [word.replace("{report}", str(report)).replace("{files}", " ".join(files))]
    try:
        proc = captured_run(args, checkout, TEST_TIMEOUT_S, capture)
    except subprocess.TimeoutExpired:
        return {"crash": f"the test run did not finish in {TEST_TIMEOUT_S} seconds", "results": []}
    except OSError as exc:
        return {"crash": f"the Tests command could not start: {exc}", "results": []}
    try:
        root = ElementTree.parse(report).getroot()
    except (OSError, ElementTree.ParseError) as exc:
        output = (proc.stderr or "") + "\n" + (proc.stdout or "")
        tail = output.strip()[-2000:]
        if proc.returncode != 0 and COMPILED_MISSING.search(output):
            return {
                "crash": None,
                "results": [{
                    "test": "compile::missing_symbol",
                    "outcome": "error",
                    "type": "CompileError",
                    "message": tail[:1000],
                    "text": tail,
                    "missing": None,
                    "compiled_missing": True,
                }],
                "runner_exit": proc.returncode,
                "tail": tail,
            }
        return {"crash": f"no JUnit report ({exc}); exit {proc.returncode}: " + tail,
                "results": [], "confirmable": proc.returncode != 0 and bool(tail)}
    if capture is not None:
        capture.append(ElementTree.tostring(root, encoding="unicode"))
    results = []
    for case in root.iter("testcase"):  # Also inside nested testsuites.
        item = {"test": f"{case.get('classname', '')}::{case.get('name', '')}", "outcome": "pass"}
        for tag, outcome in (("failure", "fail"), ("error", "error"), ("skipped", "skip")):
            found = case.find(tag)
            if found is not None:
                text = (found.text or "").strip()
                item.update(outcome=outcome, type=found.get("type") or tag, message=found.get("message") or text[:2000],
                            text=text[-4000:])
                break
        # The error class decides when one is named: in the type, as the message's prefix, or as Node's cause.
        named = item["outcome"] == "fail" and ERROR_CLASS.findall(f"{item['type']}\n{item['message']}\n{item['text']}")
        if item["outcome"] == "fail" and not ("assert" in named[0].lower() if named else (
                ASSERTION.search(f"{item['type']} {item['message']}") or ASSERTION_CAUSE.search(item["text"]))):
            item["outcome"] = "error"  # Many runners report any exception as a failure.
        results.append(item)
    return {"crash": None, "results": results, "runner_exit": proc.returncode, "tail": (proc.stderr or proc.stdout)[-2000:]}


DOCUMENTS = (".md", ".rst", ".txt", ".adoc")


def is_test(path: str) -> bool:
    return is_test_path(path)


_SKIP_TEST_RE = re.compile(
    r"(?:@unittest\.skip|@pytest\.mark\.skip|unittest\.skipIf|\b(?:it|test|describe)\.skip\s*\(|\bxit\s*\(|\bxdescribe\s*\(|\bt\.Skip\s*\()"
)
_TEST_FUNC_RE = re.compile(r"(?:^\s*(?:async\s+)?def\s+(test_\w+)\s*\(|^\s*(?:it|test)\s*\(\s*['\"]([^'\"]+)['\"])", re.M)
_ASSERT_RE = re.compile(r"(?:\bself\.assert\w*\s*\(|\bassert\s+|\bexpect\s*\(|\bassert\.|\bt\.(?:Error|Fatal)\w*\s*\()")
_PUBLIC_DEF_RE = re.compile(r"^(?:def\s+([A-Za-z][A-Za-z0-9_]*)\s*\(|class\s+([A-Za-z][A-Za-z0-9_]*)\b|export\s+(?:default\s+)?(?:async\s+)?(?:function|const|class)\s+([A-Za-z][A-Za-z0-9_]*)\b)")


def characterize_diff_problems(diff_text: str) -> list[str]:
    """Check that a characterize diff adds meaningful test content (never deletion-only or no-op)."""
    added_code = [
        ln[1:] for ln in diff_text.splitlines()
        if ln.startswith("+") and not ln.startswith("+++") and ln[1:].strip() and not ln[1:].strip().startswith("#")
    ]
    if not added_code:
        return ["Characterization ticket must add test assertions (deletion-only or comment-only diff rejected)."]
    return []


def test_integrity_report(test_diff: str, prod_diff: str = "") -> dict:
    """3-tier heuristic scan for Method: refactor (G23/R10). Never claims full semantic equivalence.

    Tier 1 (blocked): newly added skip/disable markers or deleted test functions without replacement.
    Tier 2 (review_required): reduced assertion count (e.g. parameterized consolidation) or public export changes.
    Tier 3 (informational): formatting, imports, or renames.
    """
    added_skips: list[str] = []
    removed_tests: list[str] = []
    added_tests: list[str] = []
    added_asserts = 0
    removed_asserts = 0
    export_changes: list[str] = []

    for line in test_diff.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            body = line[1:]
            if _SKIP_TEST_RE.search(body):
                added_skips.append(body.strip()[:120])
            m = _TEST_FUNC_RE.match(body)
            if m:
                added_tests.append(m.group(1) or m.group(2))
            added_asserts += len(_ASSERT_RE.findall(body))
        elif line.startswith("-") and not line.startswith("---"):
            body = line[1:]
            m = _TEST_FUNC_RE.match(body)
            if m:
                removed_tests.append(m.group(1) or m.group(2))
            removed_asserts += len(_ASSERT_RE.findall(body))

    for line in prod_diff.splitlines():
        if (line.startswith("+") and not line.startswith("+++")) or (line.startswith("-") and not line.startswith("---")):
            m = _PUBLIC_DEF_RE.match(line[1:])
            if m:
                name = m.group(1) or m.group(2) or m.group(3)
                if name and not name.startswith("_") and name not in export_changes:
                    export_changes.append(name)

    unreplaced_deleted = [t for t in removed_tests if t not in added_tests]
    all_deleted = bool(unreplaced_deleted and not added_tests and len(removed_tests) > 0)
    consolidated = bool(unreplaced_deleted and added_tests and len(removed_tests) > len(added_tests))
    tier1_blockers: list[str] = []
    if added_skips:
        tier1_blockers.append(f"added skip/disable marker(s): {added_skips[0]}")
    if all_deleted:
        tier1_blockers.append(f"deleted test function(s) without replacement: {', '.join(unreplaced_deleted[:5])}")

    tier2_warnings: list[str] = []
    if consolidated:
        tier2_warnings.append(
            f"test function count decreased ({len(removed_tests)} -> {len(added_tests)}); verify parameterized/consolidated coverage"
        )
    if added_asserts < removed_asserts:
        tier2_warnings.append(
            f"assertion count decreased ({removed_asserts} -> {added_asserts}); verify parameterized/consolidated coverage"
        )
    if export_changes:
        tier2_warnings.append(f"public interface/export changed: {', '.join(export_changes[:8])}")

    tier = 1 if tier1_blockers else (2 if (tier2_warnings or bool(test_diff.strip())) else 3)
    return {
        "tier": tier,
        "heuristic": True,
        "tier1_blockers": tier1_blockers,
        "tier2_warnings": tier2_warnings,
        "added_asserts": added_asserts,
        "removed_asserts": removed_asserts,
        "added_tests": added_tests,
        "removed_tests": removed_tests,
        "export_changes": export_changes,
    }


_ENV_EXAMPLE_NAMES = (".env.example", ".env.sample", ".env.template")
_AMBIENT_ENV_VARS = frozenset({
    "NODE_ENV", "CI", "PATH", "HOME", "USER", "PORT", "HOST", "TZ", "DEBUG",
    "PWD", "TMPDIR", "PYTHONDONTWRITEBYTECODE", "VIRTUAL_ENV",
})
_ENV_REF_RE = re.compile(
    r"(?:process\.env\.([A-Z][A-Z0-9_]*)|import\.meta\.env\.([A-Z][A-Z0-9_]*)|"
    r"os\.environ\[\s*['\"]([A-Z][A-Z0-9_]*)['\"]\s*\]|"
    r"os\.environ\.get\(\s*['\"]([A-Z][A-Z0-9_]*)['\"]|"
    r"os\.getenv\(\s*['\"]([A-Z][A-Z0-9_]*)['\"])"
)


def undocumented_env_vars(diff_text: str, repo_root: Path) -> list[str]:
    """Return sorted env var names referenced in added non-test diff lines but absent from .env.example (G9)."""
    example_path = next((repo_root / name for name in _ENV_EXAMPLE_NAMES if (repo_root / name).is_file()), None)
    if example_path is None:
        return []
    documented: set[str] = set()
    for line in example_path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"^\s*(?:export\s+)?([A-Z][A-Z0-9_]*)\s*=", line)
        if m:
            documented.add(m.group(1))
    missing: set[str] = set()
    cur_file = ""
    for raw in diff_text.splitlines():
        if raw.startswith("+++ b/"):
            cur_file = raw[6:].strip()
            continue
        if raw.startswith("+") and not raw.startswith("+++"):
            if cur_file and is_test_path(cur_file):
                continue
            for m in _ENV_REF_RE.finditer(raw[1:]):
                name = next(g for g in m.groups() if g)
                if name not in _AMBIENT_ENV_VARS and name not in documented:
                    missing.add(name)
    return sorted(missing)


_MIGRATION_PATH_RE = re.compile(r"(?:^|/)(?:migrations|alembic|patches)(?:/|$)", re.I)


def has_migration_paths(paths: list[str]) -> bool:
    return any(_MIGRATION_PATH_RE.search(p.removeprefix("literal:").removeprefix("glob:")) for p in paths)
