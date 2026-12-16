"""The agent-kit gate: areas, receipt, CI plan, hook. Run: uv run --with pyyaml scripts/kit/test_gate.py"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gate as g  # noqa: E402

PROJECT = """base: main
checks:
  essential: ["python -c \\"print('lint ok')\\""]
  heavy: ["python -c \\"print('heavy ok')\\""]
areas:
  api: {paths: ["api/**"], run: ["python -c \\"import os,sys; sys.exit(os.path.exists('fail-api'))\\""]}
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
    if subprocess.run(["sh", "-c", "true"], capture_output=True).returncode == 0:
        assert subprocess.run(["sh", "-n"], input=g.HOOK, text=True, capture_output=True).returncode == 0

if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
    print(f"{len(tests)} tests ok")
