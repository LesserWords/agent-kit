# /// script
# requires-python = ">=3.10"
# dependencies = ["pyyaml>=6.0"]
# ///
"""agent-kit gate: heavy checks on this machine before a push, essential checks in CI, and a receipt
so CI does not run again what already passed here. Kit-owned (`agent-route adopt --gate`); settings
live in .agents/project.yaml:

  base: main                      # branch PRs target; changed files are counted against it
  checks:
    essential: [...]              # CI on every ready PR; also first in every local run
    heavy: [...]                  # one area, "heavy", that every change touches
    deep: [...]                   # manual CI dispatch only
  areas:                          # optional: split the heavy work by path; CI skips the ones the receipt covers
    api: {paths: ["api/**"], run: ["make test-api"], ci: ["make test-api"]}   # ci defaults to run
    review: {paths: ["**"], run: ["<local review command>"], ci: []}         # a review is an area too
  ci:
    setup: [...]                  # shell commands CI runs before any check (install tools)

  gate.py run [--all]       before a push: essential, then each touched area not yet passed on HEAD; writes the receipt
  gate.py post <sha>        pre-push, in the background: posts the receipt as commit status `agent-kit/gate`
  gate.py plan              CI: touched areas minus the covered ones, as JSON in $GITHUB_OUTPUT `areas`
  gate.py ci <name>         CI: setup, then `essential`, `deep` or one area's commands
  gate.py install-hook      adds the pre-push hook (asks you to edit an existing one instead)

Trust: a commit status is as trustworthy as a push. The receipt catches a forgotten or failed gate,
not a deliberate bypass; release/* PRs always run every area.
"""
import fnmatch
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import yaml

CONTEXT = "agent-kit/gate"
HOOK = """#!/bin/sh
# agent-kit gate (.agents/gate.py): heavy checks before the push; the receipt lets CI skip what passed here.
# Bypass: git push --no-verify (no receipt, so CI runs every touched area).
if command -v uv >/dev/null 2>&1; then gate="uv run --quiet .agents/gate.py"
elif command -v python3 >/dev/null 2>&1; then gate="python3 .agents/gate.py"; else gate="python .agents/gate.py"; fi
mode=""; shas=""
while read -r _ sha ref _; do
  case "$sha" in *[!0]*) ;; *) continue ;; esac
  case "$ref" in refs/heads/release/*) mode=--all ;; esac
  shas="$shas $sha"
done
$gate run $mode || exit 1
for sha in $shas; do nohup $gate post "$sha" </dev/null >/dev/null 2>&1 & done
exit 0
"""

def git(*args, cwd="."):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8").stdout.strip()

def config(root="."):
    path = Path(root, ".agents", "project.yaml")
    return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}) if path.is_file() else {}

def areas(cfg):
    """{name: {paths, run, ci}}: `checks.heavy` is the area "heavy", touched by every change."""
    out = {}
    if (cfg.get("checks") or {}).get("heavy"):
        out["heavy"] = {"paths": ["**"], "run": cfg["checks"]["heavy"]}
    for name, a in (cfg.get("areas") or {}).items():
        out[name] = {"paths": a.get("paths") or ["**"], "run": a.get("run") or [], "ci": a.get("ci", a.get("run") or [])}
    for a in out.values():
        a.setdefault("ci", a["run"])
    return out

def touched(all_areas, changed):
    """Areas any changed file falls in; `*` and `**` both span folders."""
    return [n for n, a in all_areas.items() if any(fnmatch.fnmatchcase(f, g) for f in changed for g in a["paths"])]

def receipt_for(start, head, dirty, passed):
    if dirty:
        return None, "uncommitted changes: the run did not test a commit"
    if head != start:
        return None, "HEAD moved during the run"
    return {"sha": head, "areas": sorted(passed)}, ""

def merge(old, new):
    """A rerun on the same commit adds its areas; another commit starts over."""
    if not old or old.get("sha") != new["sha"]:
        return new
    return {"sha": new["sha"], "areas": sorted(set(old["areas"]) | set(new["areas"]))}

def covered(statuses, release):
    """Areas the newest agent-kit/gate status covers (the API lists statuses newest first)."""
    if release:
        return []
    s = next((s for s in statuses if s.get("context") == CONTEXT), None)
    if not s or s.get("state") != "success" or not (s.get("description") or "").startswith("passed:"):
        return []
    return s["description"][len("passed:"):].split()

def receipt_path(root="."):
    return Path(root, git("rev-parse", "--git-dir", cwd=root), "agent-kit-receipt.json")

def read_receipt(root="."):
    try:
        return json.loads(receipt_path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None

def sh(cmds, root="."):
    for cmd in cmds:
        print(f"  $ {cmd}", flush=True)
        if subprocess.run(cmd, shell=True, cwd=root).returncode:  # commands come from the repo's own committed file
            return False
    return True

def changed_files(cfg, root="."):
    """Files changed on this branch, or None when the base is unknown (then every area runs)."""
    base = cfg.get("base") or git("symbolic-ref", "--short", "refs/remotes/origin/HEAD", cwd=root).removeprefix("origin/")
    mb = git("merge-base", f"origin/{base}", "HEAD", cwd=root) if base else ""
    return git("diff", "--name-only", mb, "HEAD", cwd=root).splitlines() if mb else None

def run(root=".", every=False):
    cfg, start = config(root), git("rev-parse", "HEAD", cwd=root)
    all_areas = areas(cfg)
    changed = None if every else changed_files(cfg, root)
    todo = list(all_areas) if changed is None else touched(all_areas, changed)
    old = read_receipt(root)
    done = set(old["areas"]) if old and old.get("sha") == start and not git("status", "--porcelain", cwd=root) else set()
    print("[gate] essential")
    if not sh((cfg.get("checks") or {}).get("essential") or [], root):
        print("[gate] essential FAIL")
        return 1
    passed, failed = set(), []
    for name in all_areas:
        if name not in todo:
            print(f"[gate] {name} SKIP (not touched)")
        elif name in done:
            print(f"[gate] {name} SKIP (passed on this commit)")
        elif sh(all_areas[name]["run"], root):
            print(f"[gate] {name} PASS")
            passed.add(name)
        else:
            print(f"[gate] {name} FAIL")
            failed.append(name)
    receipt, why = receipt_for(start, git("rev-parse", "HEAD", cwd=root), bool(git("status", "--porcelain", cwd=root)), passed)
    if receipt and passed:
        receipt = merge(old, receipt)
        receipt_path(root).write_text(json.dumps(receipt) + "\n", encoding="utf-8")
        print(f"[gate] receipt {receipt['sha'][:8]}: passed: {' '.join(receipt['areas'])}")
    elif why:
        print(f"[gate] no receipt ({why})")
    return 1 if failed else 0

def gh(*args):
    r = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        raise RuntimeError(r.stderr.strip())
    return r.stdout

def post(sha, root=".", tries=40):
    receipt = read_receipt(root)
    if not receipt or receipt["sha"] != sha:
        print(f"[gate] no receipt for {sha[:8]}: CI runs every touched area")
        return 0
    for _ in range(tries):
        try:
            gh("api", "-X", "POST", f"repos/{{owner}}/{{repo}}/statuses/{sha}", "-f", "state=success",
               "-f", f"context={CONTEXT}", "-f", f"description=passed: {' '.join(receipt['areas'])}")
            print(f"[gate] posted for {sha[:8]}")
            return 0
        except (OSError, RuntimeError):
            time.sleep(3)  # the push is still landing, or gh is missing
    print(f"[gate] could not post for {sha[:8]}: CI runs every touched area")
    return 1

def plan(environ=os.environ, statuses=None, root="."):
    head, base = environ["HEAD_SHA"], environ["BASE_SHA"]
    release = environ.get("HEAD_REF", "").startswith("release/")
    all_areas = areas(config(root))
    todo = touched(all_areas, git("diff", "--name-only", f"{base}...{head}", cwd=root).splitlines())
    if statuses is None and not release:
        for _ in range(int(environ.get("RECEIPT_WAIT", "60")) // 10 + 1):  # the hook posts just after the push
            statuses = json.loads(gh("api", f"repos/{environ['GITHUB_REPOSITORY']}/commits/{head}/statuses"))
            if any(s.get("context") == CONTEXT for s in statuses):
                break
            time.sleep(10)
    skip = set(covered(statuses or [], release))
    todo = [a for a in todo if a not in skip]
    print(f"[gate] CI runs {todo or 'no area'}; the receipt covers {sorted(skip) or 'nothing'}")
    if environ.get("GITHUB_OUTPUT"):
        with open(environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"areas={json.dumps(todo)}\n")
    return todo

def ci(name, root="."):
    cfg = config(root)
    cmds = (cfg.get("checks") or {}).get(name) or [] if name in ("essential", "deep") else (areas(cfg).get(name) or {}).get("ci")
    if cmds is None:
        print(f"[gate] no area or level {name!r} in .agents/project.yaml")
        return 2
    return 0 if sh((cfg.get("ci") or {}).get("setup") or [], root) and sh(cmds, root) else 1

def install_hook(root="."):
    hooks = Path(root, git("config", "core.hooksPath", cwd=root) or Path(git("rev-parse", "--git-common-dir", cwd=root), "hooks"))
    hook = hooks / "pre-push"
    if hook.is_file():
        if ".agents/gate.py" in hook.read_text(encoding="utf-8"):
            print(f"[gate] {hook} already runs the gate")
            return 0
        print(f"[gate] {hook} exists: add `.agents/gate.py run` and `.agents/gate.py post <sha>` to it (see HOOK in .agents/gate.py)")
        return 1
    hooks.mkdir(parents=True, exist_ok=True)
    hook.write_text(HOOK, encoding="utf-8", newline="\n")
    hook.chmod(0o755)
    print(f"[gate] installed {hook}")
    return 0

def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    cmd, rest = (args[0], args[1:]) if args else ("", [])
    if cmd == "run":
        return run(every="--all" in rest)
    if cmd == "post" and rest:
        return post(rest[0])
    if cmd == "plan":
        plan()
        return 0
    if cmd == "ci" and rest:
        return ci(rest[0])
    if cmd == "install-hook":
        return install_hook()
    print(__doc__)
    return 2

if __name__ == "__main__":
    sys.exit(main())
