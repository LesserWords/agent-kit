# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Session-start and weekly staleness sweep (no LLM, read-only unless --issue).

Catches conflicting/aged PRs, unchecked ready PRs, issues near `due YYYY-MM-DD`,
stale roadmap handoffs (`Start here` **YYYY-MM-DD.**), merged PRs with unfiled follow-ups,
and open `(Owner)` checklist rows.

  uv run scripts/kit/stale.py [--brief] [--roadmap docs/ROADMAP.md]
  uv run scripts/kit/stale.py --self-test
"""
import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path

PR_OLD_DAYS = 3
DUE_SOON_DAYS = 3
HANDOFF_MERGES = 3
FOLLOWUP_HEADING = re.compile(r"^(follow-?ups?|not fixed here)\b", re.I)
ISSUE_REF = re.compile(r"#\d+|/issues/\d+|\b[A-Z]{2,8}-\d+\b")

def _days(start_iso, end_iso):
    d1 = dt.date.fromisoformat(start_iso[:10])
    d2 = dt.date.fromisoformat(end_iso[:10])
    return (d2 - d1).days

def _sections(md, heading_rx):
    lines = (md or "").splitlines()
    out = []
    for i, line in enumerate(lines):
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if not m or not heading_rx.search(m.group(2)):
            continue
        depth = len(m.group(1))
        end = len(lines)
        for j in range(i + 1, len(lines)):
            nm = re.match(r"^(#{1,6})\s", lines[j])
            if nm and len(nm.group(1)) <= depth:
                end = j
                break
        out.append("\n".join(lines[i:end]))
    return out

def _code(text):
    cleaned = str(text).replace("`", "'")
    return f"`{cleaned}`"

def sweep(today, prs=(), issues=(), merged=(), merged_since="", roadmap="", pr_old_days=PR_OLD_DAYS, due_soon_days=DUE_SOON_DAYS, handoff_merges=HANDOFF_MERGES):
    """Return formatted finding lines starting with 🔴 (act), 🟡 (look), or 📋 (owner)."""
    out = []
    for pr in prs:
        age = _days(pr["createdAt"], today)
        why = []
        if pr.get("mergeable") == "CONFLICTING":
            why.append("conflicts with base")
        if age > pr_old_days:
            why.append(f"open {age} days")
        if not pr.get("isDraft") and not (pr.get("statusCheckRollup") or []):
            why.append("no checks")
        if why:
            icon = "🔴" if pr.get("mergeable") == "CONFLICTING" else "🟡"
            out.append(f"{icon} PR #{pr['number']} {_code(pr['title'])}: {', '.join(why)}")

    for issue in issues:
        m = re.search(r"\bdue (\d{4}-\d{2}-\d{2})\b", issue.get("title") or "")
        if m:
            due = m.group(1)
            left = _days(today, due)
            when = "today" if left == 0 else f"{-left} day(s) ago" if left < 0 else f"in {left} day(s)"
            if left <= due_soon_days:
                icon = "🔴" if left <= 0 else "🟡"
                out.append(f"{icon} #{issue['number']} {_code(issue['title'])}: due {due}, {when}")

    start_sec = _sections(roadmap, re.compile(r"^Start here\b"))
    handoff_m = re.search(r"\*\*(\d{4}-\d{2}-\d{2})\.\*\*", start_sec[0]) if start_sec else None
    if handoff_m:
        handoff = handoff_m.group(1)
        since = sum(1 for p in merged if (p.get("mergedAt") or "")[:10] > handoff)
        prefix = "at least " if merged_since and handoff < merged_since else ""
        if since >= handoff_merges:
            out.append(f"🟡 Roadmap handoff dated {handoff}: {prefix}{since} PRs merged since; refresh it")

    for pr in merged:
        secs = _sections(pr.get("body") or "", FOLLOWUP_HEADING)
        if any(not ISSUE_REF.search(s) for s in secs):
            out.append(f"🔴 PR #{pr['number']} {_code(pr['title'])}: follow-up section names no issue")

    for sec in _sections(roadmap, re.compile(r"^Phase 0")):
        for m in re.finditer(r"^- \[ \] \*\*(.+?)\*\* \(Owner\)", sec, re.M):
            out.append(f"📋 Owner: {m.group(1)}")
    return out

def _gh_json(args, repo=None):
    cmd = ["gh", *args, *(["--repo", repo] if repo else [])]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "gh command failed")
    return json.loads(r.stdout)

def _read_roadmap(path_opt):
    for cand in ([Path(path_opt)] if path_opt else [Path("docs/ROADMAP.md"), Path("docs/plans/ROADMAP.md")]):
        if cand.is_file():
            return cand.read_text(encoding="utf-8")
    return ""

def format_report(lines, brief=False):
    if not brief:
        return "\n".join(lines) if lines else "stale: nothing stale"
    urgent = [ln for ln in lines if ln.startswith(("🔴", "🟡"))]
    owners = sum(1 for ln in lines if ln.startswith("📋"))
    if owners:
        urgent.append(f"📋 {owners} open owner checklist row(s)")
    return "\n".join(urgent) if urgent else "stale: clean"

def self_test():
    today = "2026-12-18"
    prs = [{"number": 1, "title": "fix", "createdAt": "2026-12-10T00:00:00Z", "isDraft": False, "mergeable": "CONFLICTING", "statusCheckRollup": []}]
    issues = [{"number": 2, "title": "task due 2026-12-18"}]
    merged = [{"number": 3, "title": "done", "mergedAt": "2026-12-17T00:00:00Z", "body": "## Follow-ups\n- forgot id"}]
    res = sweep(today, prs=prs, issues=issues, merged=merged)
    assert any("PR #1" in x and x.startswith("🔴") for x in res)
    assert any("#2" in x and "today" in x for x in res)
    assert any("PR #3" in x and x.startswith("🔴") for x in res)
    print("stale: self-test ok")

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--brief", action="store_true")
    p.add_argument("--from", dest="fixture", help="JSON fixture {today, prs, issues, merged, merged_since, roadmap}")
    p.add_argument("--roadmap", help="path to roadmap markdown")
    p.add_argument("--repo", help="GitHub owner/name")
    p.add_argument("--issue", action="store_true", help="update open `sweep` issue body via gh")
    p.add_argument("--self-test", action="store_true")
    a = p.parse_args(argv)
    if a.self_test:
        self_test()
        return 0
    if a.fixture:
        data = json.loads(Path(a.fixture).read_text(encoding="utf-8"))
        lines = sweep(
            data["today"], prs=data.get("prs", []), issues=data.get("issues", []),
            merged=data.get("merged", []), merged_since=data.get("merged_since", ""),
            roadmap=data.get("roadmap") if "roadmap" in data else _read_roadmap(a.roadmap),
        )
    else:
        today = dt.date.today().isoformat()
        since = (dt.date.today() - dt.timedelta(days=14)).isoformat()
        try:
            prs = _gh_json(["pr", "list", "--state", "open", "--limit", "50", "--json", "number,title,createdAt,isDraft,mergeable,statusCheckRollup"], a.repo)
            issues = _gh_json(["issue", "list", "--state", "open", "--limit", "100", "--json", "number,title,body"], a.repo)
            merged = _gh_json(["pr", "list", "--state", "merged", "--search", f"merged:>={since}", "--limit", "50", "--json", "number,title,mergedAt,body"], a.repo)
        except (OSError, RuntimeError) as exc:
            print(f"stale: skipped offline ({exc})")
            return 1 if a.issue else 0
        lines = sweep(today, prs=prs, issues=issues, merged=merged, merged_since=since, roadmap=_read_roadmap(a.roadmap))
    report = format_report(lines, brief=a.brief)
    print(report)
    if a.issue:
        open_sweeps = _gh_json(["issue", "list", "--state", "open", "--search", "sweep in:title", "--json", "number,title"], a.repo)
        target = next((str(i["number"]) for i in open_sweeps if i.get("title") == "sweep"), None)
        if not target:
            print("stale: no open issue titled `sweep` found", file=sys.stderr)
            return 1
        cmd = ["gh", "issue", "edit", target, "--body", f"Last run: {dt.date.today().isoformat()}\n\n{report}", *(["--repo", a.repo] if a.repo else [])]
        subprocess.run(cmd, check=True)
    return 0

if __name__ == "__main__":
    sys.exit(main())
