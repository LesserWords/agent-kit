"""The agent-kit gate: areas, receipt, lock, disk floor, partial, carry-over, CI plan, hook.
Run: uv run --with pyyaml scripts/kit/test_gate.py"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gate as g  # noqa: E402

PROJECT = """base: main
checks:
  essential: ["python -c \\"print('lint ok')\\""]
  heavy: ["python -c \\"print('heavy ok')\\""]
areas:
  api: {paths: ["api/**"], run: ["python -c \\"import os,sys; sys.exit(os.path.exists('fail-api'))\\""], fast: ["python -c \\"print('api fast')\\""]}
  web: {paths: ["web/**", "package.json"], run: ["python -c \\"print('web ok')\\""], ci: []}
"""

def sh(*args, cwd):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True)

def repo(tmp):
    """A clone whose branch changes api/ only, with origin/main as base."""
    origin, work = Path(tmp, "origin"), Path(tmp, "work")
    origin.mkdir()
    sh("git", "init", "-q", "-b", "main", cwd=origin)
    sh("git", "config", "user.email", "gate-test", cwd=origin)
    sh("git", "config", "user.name", "t", cwd=origin)
    (origin / ".agents").mkdir()
    (origin / ".agents" / "project.yaml").write_text(PROJECT, encoding="utf-8")
    (origin / "README").write_text("x\n", encoding="utf-8")
    sh("git", "add", "-A", cwd=origin)
    sh("git", "commit", "-qm", "init", cwd=origin)
    sh("git", "clone", "-q", str(origin), str(work), cwd=tmp)
    sh("git", "config", "user.email", "gate-test", cwd=work)
    sh("git", "config", "user.name", "t", cwd=work)
    sh("git", "checkout", "-qb", "feat", cwd=work)
    (work / "api").mkdir()
    (work / "api" / "a.py").write_text("x = 1\n", encoding="utf-8")
    sh("git", "add", "-A", cwd=work)
    sh("git", "commit", "-qm", "api change", cwd=work)
    return work

def test_areas_and_touched():
    cfg = g.yaml.safe_load(PROJECT)
    a = g.areas(cfg)
    assert list(a) == ["heavy", "api", "web"]
    assert a["api"]["ci"] == a["api"]["run"] and a["web"]["ci"] == []
    assert g.touched(a, ["api/x/y.py"]) == ["heavy", "api"]
    assert g.touched(a, ["package.json"]) == ["heavy", "web"]
    assert g.touched(a, ["xapi/a.py"]) == ["heavy"], "globs anchor at the root"
    assert g.touched(a, []) == []

def test_receipt_rules():
    assert g.receipt_for("a1", "a1", False, {"api", "heavy"}) == ({"sha": "a1", "areas": ["api", "heavy"]}, "")
    assert "uncommitted" in g.receipt_for("a1", "a1", True, {"api"})[1]
    assert "moved" in g.receipt_for("a1", "b2", False, {"api"})[1]
    assert g.merge({"sha": "a1", "areas": ["web"]}, {"sha": "a1", "areas": ["api"]}) == {"sha": "a1", "areas": ["api", "web"]}
    assert g.merge({"sha": "a1", "areas": ["web"]}, {"sha": "b2", "areas": ["api"]}) == {"sha": "b2", "areas": ["api"]}

def test_covered_reads_newest_status():
    ok = {"context": g.CONTEXT, "state": "success", "description": "passed: api heavy"}
    assert g.covered([ok], release=False) == ["api", "heavy"]
    assert g.covered([ok], release=True) == [], "release PRs run every area"
    assert g.covered([], release=False) == []
    assert g.covered([{**ok, "state": "failure"}, ok], release=False) == [], "the newest status wins"
    assert g.covered([{**ok, "context": "ci"}], release=False) == []

def test_run_writes_receipt_and_reruns_only_what_failed():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = repo(tmp)
        (work / "fail-api").write_text("", encoding="utf-8")
        assert g.run(work) == 1
        assert g.read_receipt(work) is None, "a dirty tree earns no receipt"
        (work / "fail-api").unlink()
        sha = g.git("rev-parse", "HEAD", cwd=work)
        assert g.run(work) == 0
        assert g.read_receipt(work) == {"sha": sha, "areas": ["api", "heavy"]}, "web was not touched"
        assert g.run(work) == 0, "a rerun on the same commit skips what passed"

def test_fast_mode_and_plan():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = repo(tmp)
        buf = io.StringIO()
        with redirect_stdout(buf):
            assert g.run(work, dry_plan=True) == 0
        out = buf.getvalue()
        assert "run   heavy" in out and "run   api" in out and "skip  web (not touched)" in out, out
        assert g.read_receipt(work) is None
        assert g.run(work, fast=True) == 0
        assert g.read_receipt(work) is None, "--fast never writes a receipt"

def test_ancestor_carry_over():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = repo(tmp)
        sha1 = g.git("rev-parse", "HEAD", cwd=work)
        assert g.run(work) == 0
        assert g.read_receipt(work) == {"sha": sha1, "areas": ["api", "heavy"]}
        # Fix-up commit touching only web/: api receipt carries over, heavy and web run.
        (work / "web").mkdir()
        (work / "web" / "w.ts").write_text("export const w = 1;\n", encoding="utf-8")
        sh("git", "add", "-A", cwd=work)
        sh("git", "commit", "-qm", "web fixup", cwd=work)
        sha2 = g.git("rev-parse", "HEAD", cwd=work)
        assert g.run(work) == 0
        assert g.read_receipt(work) == {"sha": sha2, "areas": ["api", "heavy", "web"]}

def test_requires_partial_omits_area_from_receipt():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = repo(tmp)
        (work / ".agents" / "project.yaml").write_text(
            "base: main\nchecks:\n  essential: [\"python -c \\\"print('ok')\\\"\"]\n"
            "areas:\n  api: {paths: [\"api/**\"], requires: \"python -c \\\"import sys; sys.exit(1)\\\"\", run: [\"python -c \\\"print('run')\\\"\"]}\n",
            encoding="utf-8",
        )
        sh("git", "add", "-A", cwd=work)
        sh("git", "commit", "-qm", "add requires", cwd=work)
        assert g.run(work) == 0
        assert g.read_receipt(work) is None, "PARTIAL area stays out of receipt"

def test_lockfile_affected_cmd_skips_unrelated_package():
    cfg = {
        "affected_cmd": "python -c \"print('@repo/web')\"",
        "areas": {
            "api": {"paths": ["api/**", "pnpm-lock.yaml"], "dep_files": ["pnpm-lock.yaml"], "package": "@repo/api", "run": ["echo api"]},
            "web": {"paths": ["web/**", "pnpm-lock.yaml"], "dep_files": ["pnpm-lock.yaml"], "package": "@repo/web", "run": ["echo web"]},
        },
    }
    a = g.areas(cfg)
    todo, skips = g.resolve_todo(cfg, a, ["pnpm-lock.yaml"], "main", ".")
    assert todo == ["web"] and skips == {"api": "lockfile change outside its dependencies"}

def test_disk_floor_and_stale_lock():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = repo(tmp)
        assert not g.check_disk_floor(work, min_gb=9999999)
        lock = Path(work, g.git("rev-parse", "--git-common-dir", cwd=work), "agent-kit-gate.lock")
        lock.mkdir(parents=True, exist_ok=True)
        (lock / "owner").write_text("99999999 /nonexistent\n", encoding="utf-8")
        with g.gate_lock(work, wait=1, poll=0.05) as acquired:
            assert acquired.is_dir() and str(os.getpid()) in (acquired / "owner").read_text(encoding="utf-8")
        assert not lock.exists()

def test_plan_without_receipt_runs_every_touched_area_and_with_one_skips():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = repo(tmp)
        env = {"BASE_SHA": g.git("rev-parse", "origin/main", cwd=work), "HEAD_SHA": g.git("rev-parse", "HEAD", cwd=work), "HEAD_REF": "feat"}
        assert g.plan(env, statuses=[], root=work) == ["heavy", "api"]
        receipt = [{"context": g.CONTEXT, "state": "success", "description": "passed: api heavy"}]
        assert g.plan(env, statuses=receipt, root=work) == []
        partial = [{"context": g.CONTEXT, "state": "success", "description": "passed: heavy"}]
        assert g.plan(env, statuses=partial, root=work) == ["api"]
        assert g.plan({**env, "HEAD_REF": "release/1.0"}, statuses=receipt, root=work) == ["heavy", "api"]
        out = Path(tmp, "out")
        g.plan({**env, "GITHUB_OUTPUT": str(out)}, statuses=partial, root=work)
        assert out.read_text(encoding="utf-8") == 'areas=["api"]\n'

EVERY = ["heavy", "api", "web"]

def test_unreadable_or_empty_diff_runs_every_area():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = repo(tmp)
        head = g.git("rev-parse", "HEAD", cwd=work)
        env = {"HEAD_SHA": head, "HEAD_REF": "feat"}
        assert g.plan({**env, "BASE_SHA": "0" * 40}, statuses=[], root=work) == EVERY, "a base git cannot read (force-push)"
        assert g.plan({**env, "BASE_SHA": head}, statuses=[], root=work) == EVERY, "a PR that changes no file"
        assert g.run(work) == 0
        receipt = g.read_receipt(work)
        assert receipt == {"sha": head, "areas": ["api", "heavy"]}
        sh("git", "commit", "-q", "--allow-empty", "-m", "empty", cwd=work)
        start = g.git("rev-parse", "HEAD", cwd=work)
        assert g.carried_areas(receipt, start, g.areas(g.config(work)), False, work) == (set(), ""), "no file list, nothing carried"
        sh("git", "update-ref", "refs/remotes/origin/main", head, cwd=work)
        assert g.changed_files(g.config(work), work) == (None, head), "an empty commit on top of the base"
        sh("git", "update-ref", "refs/remotes/origin/main", "HEAD", cwd=work)
        assert g.changed_files(g.config(work), work) == ([], start), "HEAD is already in the base: nothing new to check"

def test_moved_file_touches_the_area_it_left():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = repo(tmp)
        base = g.git("rev-parse", "HEAD", cwd=work)
        sh("git", "update-ref", "refs/remotes/origin/main", "HEAD", cwd=work)  # api/a.py is now in the base
        (work / "web").mkdir()
        sh("git", "mv", "api/a.py", "web/a.py", cwd=work)
        sh("git", "commit", "-qm", "move a.py", cwd=work)
        head = g.git("rev-parse", "HEAD", cwd=work)
        cfg = g.config(work)
        assert g.changed_files(cfg, work) == (["api/a.py", "web/a.py"], base)
        assert g.plan({"BASE_SHA": base, "HEAD_SHA": head, "HEAD_REF": "feat"}, statuses=[], root=work) == EVERY
        old = {"sha": base, "areas": ["api", "heavy", "web"]}
        assert g.carried_areas(old, head, g.areas(cfg), False, work) == (set(), ""), "api lost a file: its pass is not carried"

def test_non_ascii_path_touches_its_area():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = repo(tmp)
        base = g.git("rev-parse", "HEAD", cwd=work)
        sh("git", "update-ref", "refs/remotes/origin/main", "HEAD", cwd=work)
        (work / "api" / "ação.py").write_text("x = 2\n", encoding="utf-8")
        sh("git", "add", "-A", cwd=work)
        sh("git", "commit", "-qm", "accented name", cwd=work)
        assert g.changed_files(g.config(work), work) == (["api/ação.py"], base), "git quotes such a path unless asked not to"
        env = {"BASE_SHA": base, "HEAD_SHA": g.git("rev-parse", "HEAD", cwd=work), "HEAD_REF": "feat"}
        assert g.plan(env, statuses=[], root=work) == ["heavy", "api"]

def test_ci_runs_setup_level_and_area():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = repo(tmp)
        assert g.ci("essential", work) == 0
        assert g.ci("web", work) == 0, "ci: [] runs nothing and passes"
        assert g.ci("deep", work) == 0
        assert g.ci("nope", work) == 2

def test_install_hook_once_and_never_over_another():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = repo(tmp)
        assert g.install_hook(work) == 0
        hook = work / ".git" / "hooks" / "pre-push"
        assert hook.read_text(encoding="utf-8") == g.HOOK
        assert g.install_hook(work) == 0
        hook.write_text("#!/bin/sh\nmake check\n", encoding="utf-8")
        assert g.install_hook(work) == 1
        assert hook.read_text(encoding="utf-8") == "#!/bin/sh\nmake check\n"

def test_hook_is_valid_sh():
    sh_bin = shutil.which("sh")
    if sh_bin and subprocess.run([sh_bin, "-c", "true"], capture_output=True).returncode == 0:
        assert subprocess.run([sh_bin, "-n"], input=g.HOOK, text=True, capture_output=True).returncode == 0

if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
    print(f"{len(tests)} tests ok")
