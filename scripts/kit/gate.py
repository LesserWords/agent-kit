# /// script
# requires-python = ">=3.10"
# dependencies = ["pyyaml>=6.0"]
# ///
"""agent-kit gate: heavy checks on this machine before a push, essential checks in CI, and a receipt
of what passed here. CI that plans its jobs with `gate.py plan` (the seeded workflow) does not run again
the areas the receipt covers; CI that runs the whole suite on every PR does not read the receipt, and
the gate then only catches failures before the push. Kit-owned (`agent-route adopt --gate`); settings
live in .agents/project.yaml:

  base: main                      # branch PRs target; changed files are counted against it
  affected_cmd: "..."             # optional: prints affected package names (or `*`) for lockfile-only changes
  checks:
    essential: [...]              # CI on every ready PR; also first in every local run
    heavy: [...]                  # one area, "heavy", that every change touches
    deep: [...]                   # manual CI dispatch only
  areas:                          # optional: split the heavy work by path; `gate.py plan` skips the ones the receipt covers
    api: {paths: ["api/**"], run: ["make test-api"], ci: ["make test-api"],
          fast: ["make test-unit"], requires: "pg_isready -q", dep_files: ["uv.lock"], package: "api"}
    review: {paths: ["**"], run: ["<local review command>"], ci: []}
  ci:
    setup: [...]                  # shell commands CI runs before any check (install tools)

  gate.py run [--all] [--fast] [--plan]   before a push: essential, then each touched area; writes receipt
  gate.py post <sha>                      pre-push, background: posts receipt as commit status `agent-kit/gate`
  gate.py plan                            CI: touched areas minus covered ones, as JSON in $GITHUB_OUTPUT `areas`
                                          (every area when git cannot list the changed files, or lists none)
  gate.py ci <name>                       CI: setup, then `essential`, `deep` or one area's commands
  gate.py install-hook                    adds the pre-push hook (asks you to edit an existing one instead)

Env guards: GATE_LOCK_WAIT (default 3600s), GATE_MIN_FREE_GB (default 5), GATE_LOCK (override lock dir).
"""
from contextlib import contextmanager
import ctypes
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import yaml

CONTEXT = "agent-kit/gate"
HOOK = """#!/bin/sh
# agent-kit gate (.agents/gate.py): heavy checks before the push, then a receipt of what passed here.
# CI that plans with `gate.py plan` skips the areas the receipt covers; CI that runs everything ignores it.
# Bypass: git push --no-verify (no receipt, so a CI that plans with the gate runs every touched area).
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

def diff_names(*revs, cwd="."):
    """Paths that differ between revs, a moved file under both its paths. None when git fails or lists
    nothing (a base that is gone after a force-push, a commit with no change): no area is skipped on that.
    `-z` because git otherwise quotes a path with non-ASCII characters, and a quoted path matches no glob."""
    r = subprocess.run(["git", "diff", "--name-only", "--no-renames", "-z", *revs], cwd=cwd, capture_output=True,
                       text=True, encoding="utf-8", errors="surrogateescape")
    names = [n for n in r.stdout.split("\0") if n]
    if r.returncode == 0 and names:
        return names
    why = (r.stderr.strip().splitlines() or ["failed"])[-1] if r.returncode else "no changed file"
    print(f"[gate] git diff {' '.join(revs)}: {why}; no area is skipped on it")
    return None

def config(root="."):
    path = Path(root, ".agents", "project.yaml")
    return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}) if path.is_file() else {}

def areas(cfg):
    """{name: {paths, run, ci, ...}}: `checks.heavy` is the area "heavy", touched by every change."""
    out = {}
    if (cfg.get("checks") or {}).get("heavy"):
        out["heavy"] = {"paths": ["**"], "run": cfg["checks"]["heavy"]}
    for name, a in (cfg.get("areas") or {}).items():
        entry = {
            "paths": a.get("paths") or ["**"],
            "run": a.get("run") or [],
            "ci": a.get("ci", a.get("run") or []),
        }
        for opt in ("fast", "requires", "dep_files", "package"):
            if opt in a and a[opt] is not None:
                entry[opt] = a[opt]
        out[name] = entry
    for a in out.values():
        a.setdefault("ci", a["run"])
    return out

def _matches_any(globs, changed):
    return any(fnmatch.fnmatchcase(f, g) for f in changed for g in globs)

def touched(all_areas, changed):
    """Areas any changed file falls in; `*` and `**` both span folders."""
    return [n for n, a in all_areas.items() if _matches_any(a["paths"], changed)]

def resolve_todo(cfg, all_areas, changed, base_ref, root="."):
    """(todo_list, skip_reasons): handles lockfile-only dependency filtering via optional affected_cmd."""
    if changed is None:
        return list(all_areas), {}
    todo, skips = [], {}
    affected_cache = None
    for name, a in all_areas.items():
        if not _matches_any(a["paths"], changed):
            skips[name] = "not touched"
            continue
        dep_files = a.get("dep_files") or []
        pkg = a.get("package")
        cmd = cfg.get("affected_cmd")
        non_dep = [g for g in a["paths"] if g not in dep_files]
        if dep_files and pkg and cmd and not _matches_any(non_dep, changed):
            if affected_cache is None:
                env = {**os.environ, "GATE_BASE": base_ref or ""}
                r = subprocess.run(cmd, shell=True, cwd=root, env=env, capture_output=True, text=True, encoding="utf-8")
                affected_cache = set(re.split(r"[\s,]+", r.stdout.strip())) if r.returncode == 0 else {"*"}
            if "*" not in affected_cache and pkg not in affected_cache:
                skips[name] = "lockfile change outside its dependencies"
                continue
        todo.append(name)
    return todo, skips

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

def carried_areas(old, start, all_areas, dirty, root="."):
    """(areas, reason): reuse exact-commit passes, or ancestor passes for untouched areas on fix-up commits."""
    if not old or dirty:
        return set(), ""
    old_sha = old.get("sha") or ""
    old_areas = set(old.get("areas") or []) & set(all_areas)
    if not old_sha or not old_areas:
        return set(), ""
    if old_sha == start:
        return old_areas, "passed on this commit"
    anc = subprocess.run(["git", "merge-base", "--is-ancestor", old_sha, start], cwd=root, capture_output=True)
    if anc.returncode != 0:
        return set(), ""
    delta = diff_names(old_sha, start, cwd=root)
    if delta is None:
        return set(), ""
    re_touched = set(touched(all_areas, delta))
    kept = old_areas - re_touched
    return (kept, f"carried from {old_sha[:8]}") if kept else (set(), "")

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

def _pid_alive(pid):
    if pid <= 0:
        return False
    if os.name == "nt":
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259  # STILL_ACTIVE
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True

def check_disk_floor(root=".", min_gb=None):
    floor = float(os.environ.get("GATE_MIN_FREE_GB", "5")) if min_gb is None else float(min_gb)
    if floor <= 0:
        return True
    free_gb = shutil.disk_usage(root).free / (1024 ** 3)
    if free_gb < floor:
        print(f"[gate] {free_gb:.1f} GB free disk, under {floor:g} GB: free space or set GATE_MIN_FREE_GB", file=sys.stderr)
        return False
    return True

@contextmanager
def gate_lock(root=".", wait=None, poll=5):
    override = os.environ.get("GATE_LOCK")
    lock_dir = Path(override) if override else Path(root, git("rev-parse", "--git-common-dir", cwd=root) or ".git", "agent-kit-gate.lock")
    timeout = int(os.environ.get("GATE_LOCK_WAIT", "3600")) if wait is None else int(wait)
    waited = 0
    warned = False
    while True:
        try:
            lock_dir.mkdir(parents=True, exist_ok=False)
            (lock_dir / "owner").write_text(f"{os.getpid()} {Path(root).resolve()}\n", encoding="utf-8")
            break
        except FileExistsError:
            owner_txt = ""
            try:
                owner_txt = (lock_dir / "owner").read_text(encoding="utf-8").strip()
            except OSError:
                pass
            parts = owner_txt.split(" ", 1)
            pid = int(parts[0]) if parts and parts[0].isdigit() else 0
            where = parts[1] if len(parts) > 1 else "?"
            if pid and not _pid_alive(pid):
                print(f"[gate] stale gate lock (pid {pid} in {where} is gone): taking it over")
                shutil.rmtree(lock_dir, ignore_errors=True)
                continue
            if not warned:
                print(f"[gate] waiting for the gate in {where} (pid {pid or '?'}) to finish")
                warned = True
            if waited >= timeout:
                raise TimeoutError(f"[gate] timed out after {waited}s waiting for lock {lock_dir}")
            time.sleep(poll)
            waited += poll
    try:
        yield lock_dir
    finally:
        shutil.rmtree(lock_dir, ignore_errors=True)

def sh(cmds, root=".", env=None):
    merged_env = {**os.environ, **env} if env else None
    for cmd in cmds:
        print(f"  $ {cmd}", flush=True)
        if subprocess.run(cmd, shell=True, cwd=root, env=merged_env).returncode:  # commands come from the repo's own committed file
            return False
    return True

def _base_merge_base(cfg, root="."):
    base = cfg.get("base") or git("symbolic-ref", "--short", "refs/remotes/origin/HEAD", cwd=root).removeprefix("origin/")
    return git("merge-base", f"origin/{base}", "HEAD", cwd=root) if base else ""

def changed_files(cfg, root="."):
    """(files_or_None, merge_base): None when the base is unknown or git lists no file (then every area runs).
    A HEAD that is already in the base has nothing new to check: an up-to-date push or a branch delete
    runs no area."""
    mb = _base_merge_base(cfg, root)
    if mb and mb == git("rev-parse", "HEAD", cwd=root):
        return [], mb
    return (diff_names(mb, "HEAD", cwd=root) if mb else None), mb

def run(root=".", every=False, fast=False, dry_plan=False):
    cfg, start = config(root), git("rev-parse", "HEAD", cwd=root)
    all_areas = areas(cfg)
    changed, mb = (None, "") if every else changed_files(cfg, root)
    todo, skips = resolve_todo(cfg, all_areas, changed, mb, root)
    dirty = bool(git("status", "--porcelain", cwd=root))
    old = read_receipt(root)
    done, done_why = carried_areas(old, start, all_areas, dirty, root)
    same_commit_done = done if old and old.get("sha") == start else set()
    carried_only = done if old and old.get("sha") != start else set()

    if dry_plan:
        for name in all_areas:
            if name not in todo:
                print(f"skip  {name} ({skips.get(name, 'not touched')})")
            elif name in done:
                print(f"skip  {name} ({done_why})")
            else:
                print(f"run   {name}")
        return 0

    if not check_disk_floor(root):
        return 2
    try:
        lock_ctx = gate_lock(root)
        lock_ctx.__enter__()
    except TimeoutError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    try:
        print("[gate] essential")
        if not sh((cfg.get("checks") or {}).get("essential") or [], root):
            print("[gate] essential FAIL")
            return 1
        passed, partial, failed = set(), set(), []
        for name, a in all_areas.items():
            if name not in todo:
                print(f"[gate] {name} SKIP ({skips.get(name, 'not touched')})")
            elif name in done:
                print(f"[gate] {name} SKIP ({done_why})")
            else:
                req = a.get("requires")
                if req and subprocess.run(req, shell=True, cwd=root, capture_output=True).returncode != 0:
                    print(f"[gate] {name} PARTIAL (precheck skipped: {req})")
                    partial.add(name)
                    continue
                cmds = a.get("fast", a["run"]) if fast else a["run"]
                if sh(cmds, root):
                    print(f"[gate] {name} PASS")
                    passed.add(name)
                else:
                    print(f"[gate] {name} FAIL")
                    failed.append(name)
        if fast:
            print("[gate] no receipt (--fast proves less than CI)")
        else:
            head_now = git("rev-parse", "HEAD", cwd=root)
            dirty_now = bool(git("status", "--porcelain", cwd=root))
            covered_now = (passed | carried_only | same_commit_done) - partial - set(failed)
            receipt, why = receipt_for(start, head_now, dirty_now, covered_now)
            if receipt and (passed or carried_only):
                if old and old.get("sha") == start:
                    receipt = merge(old, receipt)
                if receipt["areas"]:
                    receipt_path(root).write_text(json.dumps(receipt) + "\n", encoding="utf-8")
                    print(f"[gate] receipt {receipt['sha'][:8]}: passed: {' '.join(receipt['areas'])}")
            elif why:
                print(f"[gate] no receipt ({why})")
        return 1 if failed else 0
    finally:
        lock_ctx.__exit__(None, None, None)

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
    cfg = config(root)
    all_areas = areas(cfg)
    changed = diff_names(f"{base}...{head}", cwd=root)
    todo, _ = resolve_todo(cfg, all_areas, changed, base, root)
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
        return run(every="--all" in rest, fast="--fast" in rest, dry_plan="--plan" in rest)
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
