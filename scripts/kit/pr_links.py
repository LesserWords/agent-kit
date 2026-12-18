# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""PR link and follow-up discipline check for agent-kit repos.

Checks Conventional Commit PR title, linked issue/tracker references, and fails if any
`## Follow-ups` or `## Not fixed here` section omits an issue reference (#N or TEAM-123).

  uv run scripts/kit/pr_links.py [--require-issue]
  uv run scripts/kit/pr_links.py --self-test
"""
import argparse
import json
import os
import re
import subprocess
import sys

EXEMPT_LABELS = {"chore", "ci", "dependencies"}
TITLE_RE = re.compile(r"^(feat|fix|refactor|perf|test|docs|chore|ci|build|revert)(?:\([\w./-]+\))?!?: \S.*$")
ISSUE_IN_TITLE = re.compile(r"\(#\d+\)$|\([A-Z]{2,8}-\d+\)$")
FOLLOWUP_HEADING = re.compile(r"^(follow-?ups?|not fixed here)\b", re.I)
ISSUE_REF = re.compile(r"#\d+|/issues/\d+|\b[A-Z]{2,8}-\d+\b")
CLOSE_LINK = re.compile(r"\b(?:closes|fixes|resolves|refs)\s+(?:#\d+|\b[A-Z]{2,8}-\d+\b|https?://\S+/issues/\d+)", re.I)

def unfiled_followup(body):
    """True when a Follow-ups / Not fixed here section contains no issue or tracker ID."""
    lines = (body or "").splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if not m or not FOLLOWUP_HEADING.search(m.group(2)):
            continue
        depth = len(m.group(1))
        end = len(lines)
        for j in range(i + 1, len(lines)):
            nm = re.match(r"^(#{1,6})\s", lines[j])
            if nm and len(nm.group(1)) <= depth:
                end = j
                break
        section = "\n".join(lines[i:end])
        if not ISSUE_REF.search(section):
            return True
    return False

def check_pr(title, body="", labels=(), head="", author="", require_issue=False):
    """Return list of PR organization problems (empty = valid)."""
    if head.startswith("release/") or author.startswith("dependabot"):
        return []
    problems = []
    t = (title or "").strip()
    if not TITLE_RE.match(t) or (require_issue and not ISSUE_IN_TITLE.search(t)):
        fmt = "type(scope): summary (#123)" if require_issue else "type(scope): summary"
        problems.append(f"PR title {t!r} does not match {fmt!r}")
    if unfiled_followup(body):
        problems.append('PR body has a "Follow-ups" / "Not fixed here" section with no issue ID (#N): file each follow-up first')
    if require_issue and not (set(labels) & EXEMPT_LABELS) and not CLOSE_LINK.search(body or ""):
        problems.append("PR body missing `Closes #N` / `Fixes #N` / `Refs #N` link")
    return problems

def _from_gh():
    r = subprocess.run(["gh", "pr", "view", "--json", "title,body,labels,headRefName,author"],
                       capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "gh pr view failed")
    d = json.loads(r.stdout)
    return {
        "title": d.get("title", ""),
        "body": d.get("body", ""),
        "labels": [x.get("name", "") for x in d.get("labels") or []],
        "head": d.get("headRefName", ""),
        "author": (d.get("author") or {}).get("login", ""),
    }

def self_test():
    assert check_pr("feat(gate): add lock", "Closes #12\n\n## Follow-ups\n- #13") == []
    assert check_pr("bad title", "")
    assert check_pr("feat(x): ok", "## Follow-ups\n- clean up later") == [
        'PR body has a "Follow-ups" / "Not fixed here" section with no issue ID (#N): file each follow-up first'
    ]
    assert check_pr("fix(api): edge (#12)", "Fixes #12", require_issue=True) == []
    assert check_pr("fix(api): edge", "No issue", require_issue=True)
    assert check_pr("release: v1.0", "", head="release/v1.0", require_issue=True) == []
    print("pr_links: self-test ok")

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--title", default=os.environ.get("PR_TITLE"))
    p.add_argument("--body", default=os.environ.get("PR_BODY"))
    p.add_argument("--labels", default=os.environ.get("PR_LABELS", ""))
    p.add_argument("--head", default=os.environ.get("PR_HEAD", ""))
    p.add_argument("--author", default=os.environ.get("PR_AUTHOR", ""))
    p.add_argument("--require-issue", action="store_true")
    p.add_argument("--self-test", action="store_true")
    a = p.parse_args(argv)
    if a.self_test:
        self_test()
        return 0
    if a.title is None:
        gh_data = _from_gh()
        title, body, labels, head, author = gh_data["title"], gh_data["body"], gh_data["labels"], gh_data["head"], gh_data["author"]
    else:
        title, body, head, author = a.title, a.body or "", a.head, a.author
        labels = [x.strip() for x in a.labels.split(",") if x.strip()]
    problems = check_pr(title, body, labels, head, author, require_issue=a.require_issue)
    for item in problems:
        print(f"[pr-links] {item}")
    return 1 if problems else 0

if __name__ == "__main__":
    sys.exit(main())
