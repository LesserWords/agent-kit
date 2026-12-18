# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Shared cross-worktree flake ledger for Playwright and Vitest JSON reports.

Records retry-passed tests into `<git-common-dir>/flaky.log` (or `$FLAKY_LEDGER`) and alerts
once any test reaches `FIX_AT` (default 3).

  uv run scripts/kit/flaky.py record <report.json>...
  uv run scripts/kit/flaky.py [--threshold 3]
  uv run scripts/kit/flaky.py --self-test
"""
import argparse
import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

FIX_AT = 3

def flaky_from_report(report):
    """Extract flaky test labels from Playwright JSON or Vitest JSON reports."""
    out = []
    # Playwright format: suites -> specs -> tests[status == "flaky"]
    def walk_pw(suite):
        for spec in suite.get("specs") or []:
            for t in spec.get("tests") or []:
                if t.get("status") == "flaky":
                    out.append(f"{spec.get('file', '?')} > {spec.get('title', '?')} [{t.get('projectName', 'default')}]")
        for sub in suite.get("suites") or []:
            walk_pw(sub)

    for s in report.get("suites") or []:
        walk_pw(s)

    # Vitest format: testResults -> assertionResults with retryCount > 0 and status == "passed"
    for res in report.get("testResults") or []:
        fname = res.get("name", "?")
        for a in res.get("assertionResults") or []:
            meta = a.get("meta") or {}
            retries = a.get("retryCount") or meta.get("retryCount") or 0
            if a.get("status") == "passed" and retries > 0:
                out.append(f"{fname} > {a.get('fullName') or a.get('title') or '?'}")
    return out

def tally(text):
    """Count occurrences of `<ts_sha>\\t<test>` sorted most frequent first."""
    counts = {}
    for line in (text or "").splitlines():
        parts = line.split("\t", 1)
        if len(parts) == 2 and parts[1].strip():
            test = parts[1].strip()
            counts[test] = counts.get(test, 0) + 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))

def ledger_path(root="."):
    if os.environ.get("FLAKY_LEDGER"):
        return Path(os.environ["FLAKY_LEDGER"])
    r = subprocess.run(["git", "-C", str(root), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                       capture_output=True, text=True, encoding="utf-8")
    if r.returncode == 0 and r.stdout.strip():
        return Path(r.stdout.strip(), "flaky.log")
    return Path(root, ".git", "flaky.log")

def record_files(files, root=".", threshold=FIX_AT):
    found = []
    for f in files:
        p = Path(f)
        if p.is_file():
            found.extend(flaky_from_report(json.loads(p.read_text(encoding="utf-8"))))
    path = ledger_path(root)
    if found:
        r = subprocess.run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, encoding="utf-8")
        sha = r.stdout.strip() if r.returncode == 0 else "working"
        ts = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            for item in found:
                fh.write(f"{ts} {sha}\t{item}\n")
    return found, summarize(path, threshold=threshold)

def summarize(path, threshold=FIX_AT):
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    ranked = tally(text)
    hot = [(t, n) for t, n in ranked if n >= threshold]
    return ranked, hot

def self_test():
    pw = {"suites": [{"specs": [{"file": "a.spec.ts", "title": "race", "tests": [{"projectName": "chromium", "status": "flaky"}]}]}]}
    vt = {"testResults": [{"name": "x.test.ts", "assertionResults": [{"status": "passed", "title": "retry pass", "retryCount": 1}]}]}
    assert flaky_from_report(pw) == ["a.spec.ts > race [chromium]"]
    assert flaky_from_report(vt) == ["x.test.ts > retry pass"]
    assert tally("t s\tx\nt s\ty\nt s\tx\n") == [("x", 2), ("y", 1)]
    print("flaky: self-test ok")

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("args", nargs="*", help="`record <json>...`, or omit to show summary")
    p.add_argument("--repo", default=".")
    p.add_argument("--threshold", type=int, default=FIX_AT)
    p.add_argument("--self-test", action="store_true")
    a = p.parse_args(argv)
    if a.self_test:
        self_test()
        return 0
    if a.args and a.args[0] == "record":
        found, (ranked, hot) = record_files(a.args[1:], root=a.repo, threshold=a.threshold)
        if found:
            print(f"flaky: recorded {len(found)} flaky test(s): " + ", ".join(found))
    else:
        ranked, hot = summarize(ledger_path(a.repo), threshold=a.threshold)
    if not ranked:
        print("flaky: 0 recorded flakes")
        return 0
    for test, count in ranked[:20]:
        mark = "!" if count >= a.threshold else " "
        print(f"  [{mark}] {count:3d}x  {test}")
    if hot:
        print(f"flaky: {len(hot)} test(s) reached threshold >= {a.threshold} — fix before ignoring retries")
    return 0

if __name__ == "__main__":
    sys.exit(main())
