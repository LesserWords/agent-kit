# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Red-commit evidence gate: prove new or changed tests actually fail on an assertion before green.

Checks out the `test(red):` commit in a detached worktree so existing work isn't disturbed, runs
only the changed test files, and rejects stub/import/schema failures that do not prove a test ran.

  uv run scripts/kit/red_evidence.py [--base origin/dev] [--head HEAD] [--runner auto|pytest|vitest]
  uv run scripts/kit/red_evidence.py --self-test
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

RED_SUBJECT = re.compile(r"^test\(red\):")
EXEMPT_TRAILER = re.compile(r"^Red-Evidence: not-applicable \(.+\)$", re.MULTILINE)
EXEMPT_LABELS = {"chore", "ci", "dependencies"}
PYTEST_FILE = re.compile(r"(?:^|/)(?:test_[^/]*|[^/]*_test)\.py$")
VITEST_FILE = re.compile(r"\.(?:test|spec)\.[cm]?[jt]sx?$")
TEST_FILE = re.compile(r"(?:^|/)(?:tests?|__tests__|e2e)/(?!fixtures/)|(?:^|/)(?:test_[^/]*\.py|[^/]*_test\.py|[^/]*\.(?:test|spec)\.[cm]?[jt]sx?)$")
NOT_EVIDENCE = {
    "NotImplementedError",
    "ImportError",
    "ModuleNotFoundError",
    "AttributeError",
    "NameError",
    "SyntaxError",
    "IndentationError",
    "UndefinedTable",
    "UndefinedColumn",
    "NoMatchFound",
}
VITEST_BAD_MSG = re.compile(r"\b(?:NotImplementedError|Cannot find module|ReferenceError|SyntaxError)\b|is not a function")
PROBE = """import json, os

def pytest_runtest_makereport(item, call):
    if call.excinfo is not None:
        names = [cls.__name__ for cls in call.excinfo.type.__mro__]
        with open(os.environ["RED_PROBE_OUT"], "a", encoding="utf-8") as out:
            out.write(json.dumps([item.nodeid, names]) + "\\n")
"""

def _git(repo, *args):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or f"git {' '.join(args)} failed")
    return r.stdout

def test_files_in_range(repo, rev_range):
    names = _git(repo, "diff", "--name-only", "--diff-filter=AM", rev_range).splitlines()
    return [n for n in names if TEST_FILE.search(n)]

def find_red_commit(commits, labels=(), has_exempt_trailer=False, changed_tests=()):
    """(sha_or_None, skip_or_error_tuple): commits is list of (sha, subject)."""
    if set(labels) & EXEMPT_LABELS:
        return None, ("skip", "exempt PR label")
    if not changed_tests:
        return None, ("skip", "no test files changed")
    if has_exempt_trailer:
        return None, ("skip", "Red-Evidence: not-applicable trailer")
    for sha, subject in commits:
        if RED_SUBJECT.match(subject or ""):
            return sha, ("ok", "")
    return None, ("fail", "changed test files with no `test(red):` commit (or `Red-Evidence: not-applicable (...)` trailer)")

def pytest_verdict(returncode, failure_rows):
    """(ok, message): failure_rows is [(nodeid, [mro_names])]. Exit 1 with zero NOT_EVIDENCE failures passes."""
    if returncode == 0:
        return False, "tests passed on red commit: they must fail before implementation"
    if returncode != 1:
        return False, f"pytest exited {returncode}, not 1 (collection, syntax, or usage error)"
    non_evidence = [(nid, [c for c in mro if c in NOT_EVIDENCE]) for nid, mro in failure_rows if set(mro) & NOT_EVIDENCE]
    if non_evidence:
        detail = "; ".join(f"{nid} ({', '.join(cls)})" for nid, cls in non_evidence)
        return False, f"red failure is not assertion evidence: {detail}"
    if not failure_rows:
        return False, "pytest failed without recorded test failure rows"
    return True, "pytest red commit proved by assertion failure"

def vitest_verdict(report):
    """(ok, message): checks Vitest JSON output for genuine test failures rather than module load errors."""
    results = report.get("testResults") or []
    broken = [r.get("name", "?") for r in results if r.get("status") == "failed" and not (r.get("assertionResults") or [])]
    if broken:
        return False, f"vitest failed before running assertions: {', '.join(broken)}"
    failed_msgs = [
        (a.get("fullName") or a.get("title") or "?", " ".join(a.get("failureMessages") or []))
        for r in results for a in (r.get("assertionResults") or []) if a.get("status") == "failed"
    ]
    if not failed_msgs and report.get("numFailedTests", 0) == 0:
        return False, "vitest tests passed on red commit: they must fail before implementation"
    bad = [name for name, msg in failed_msgs if VITEST_BAD_MSG.search(msg)]
    if bad:
        return False, f"vitest failure is load/stub error, not assertion evidence: {', '.join(bad)}"
    return True, "vitest red commit proved by assertion failure"

def _run_pytest_red(tree, files, py_cmd=None):
    with tempfile.TemporaryDirectory() as td:
        Path(td, "_red_probe.py").write_text(PROBE, encoding="utf-8")
        report = Path(td, "failures.jsonl")
        report.touch()
        env = {
            **os.environ,
            "RED_PROBE_OUT": str(report),
            "PYTHONPATH": os.pathsep.join(filter(None, [td, str(tree), os.environ.get("PYTHONPATH")])),
        }
        cmd = [*(py_cmd or [sys.executable, "-m", "pytest"]), "-q", "-p", "no:cacheprovider", "-p", "_red_probe", *files]
        res = subprocess.run(cmd, cwd=tree, env=env, capture_output=True, text=True, encoding="utf-8")
        rows = [json.loads(line) for line in report.read_text(encoding="utf-8").splitlines() if line.strip()]
        ok, msg = pytest_verdict(res.returncode, rows)
        if not ok and (res.stdout or res.stderr):
            msg += "\n" + ((res.stdout or "") + (res.stderr or "")).strip()[-1000:]
        return ok, msg

def _run_vitest_red(tree, files):
    with tempfile.TemporaryDirectory() as td:
        out = Path(td, "vitest.json")
        cmd = ["npx", "vitest", "run", *files, "--reporter=json", f"--outputFile={out}"]
        res = subprocess.run(cmd, cwd=tree, shell=(os.name == "nt"), capture_output=True, text=True, encoding="utf-8")
        if not out.is_file():
            return False, f"vitest did not emit JSON report (exit {res.returncode}): {(res.stderr or res.stdout).strip()[-500:]}"
        report = json.loads(out.read_text(encoding="utf-8"))
        return vitest_verdict(report)

def verify_red(repo=".", base="origin/dev", head="HEAD", runner="auto", labels=(), py_cmd=None):
    """(exit_code, message): full red-commit verification."""
    rev_range = f"{base}..{head}"
    changed_tests = test_files_in_range(repo, rev_range)
    raw_log = _git(repo, "log", "--reverse", "--format=%H\t%s", rev_range)
    commits = [tuple(line.split("\t", 1)) for line in raw_log.splitlines() if "\t" in line]
    bodies = _git(repo, "log", "--format=%B", rev_range)
    sha, (state, detail) = find_red_commit(commits, labels=labels, has_exempt_trailer=bool(EXEMPT_TRAILER.search(bodies)), changed_tests=changed_tests)
    if state == "skip":
        return 0, f"red-evidence: skip ({detail})"
    if state == "fail":
        return 1, f"red-evidence: FAIL ({detail})"

    commit_tests = _git(repo, "diff-tree", "--no-commit-id", "--name-only", "-r", "--diff-filter=AM", sha).splitlines()
    py_tests = [f for f in commit_tests if PYTEST_FILE.search(f)]
    js_tests = [f for f in commit_tests if VITEST_FILE.search(f)]
    if runner == "pytest":
        js_tests = []
    elif runner == "vitest":
        py_tests = []
    if not py_tests and not js_tests:
        return 1, f"red-evidence: FAIL ({sha[:8]} changes no runnable pytest or vitest files)"

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tree = Path(tmp, "red")
        _git(repo, "worktree", "add", "-q", "--detach", str(tree), sha)
        try:
            msgs = []
            if py_tests:
                ok, msg = _run_pytest_red(tree, py_tests, py_cmd=py_cmd)
                msgs.append(msg)
                if not ok:
                    return 1, f"red-evidence: FAIL ({msg})"
            if js_tests:
                ok, msg = _run_vitest_red(tree, js_tests)
                msgs.append(msg)
                if not ok:
                    return 1, f"red-evidence: FAIL ({msg})"
            return 0, f"red-evidence: PASS {sha[:8]} ({'; '.join(msgs)})"
        finally:
            subprocess.run(["git", "-C", str(repo), "worktree", "remove", "--force", str(tree)], capture_output=True)

def self_test():
    ok, _ = pytest_verdict(1, [("t.py::test_a", ["AssertionError", "Exception"])])
    assert ok
    ok, msg = pytest_verdict(1, [("t.py::test_a", ["NotImplementedError", "Exception"])])
    assert not ok and "assertion evidence" in msg
    ok, msg = pytest_verdict(0, [])
    assert not ok and "passed" in msg
    ok, _ = vitest_verdict({"numFailedTests": 1, "testResults": [{"status": "failed", "assertionResults": [{"status": "failed", "title": "x", "failureMessages": ["AssertionError: expected 1 to be 2"]}]}]})
    assert ok
    ok, msg = vitest_verdict({"numFailedTests": 0, "testResults": [{"name": "a.test.ts", "status": "failed", "assertionResults": []}]})
    assert not ok and "before running assertions" in msg
    sha, st = find_red_commit([("abc", "test(red): fail first")], changed_tests=["tests/a.test.ts"])
    assert sha == "abc" and st[0] == "ok"
    print("red_evidence: self-test ok")

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--repo", default=".")
    p.add_argument("--base", default="origin/dev")
    p.add_argument("--head", default="HEAD")
    p.add_argument("--runner", choices=("auto", "pytest", "vitest"), default="auto")
    p.add_argument("--labels", default="", help="comma-separated PR labels")
    p.add_argument("--self-test", action="store_true")
    a = p.parse_args(argv)
    if a.self_test:
        self_test()
        return 0
    labels = [x.strip() for x in a.labels.split(",") if x.strip()]
    code, msg = verify_red(a.repo, a.base, a.head, a.runner, labels)
    print(msg)
    return code

if __name__ == "__main__":
    sys.exit(main())
