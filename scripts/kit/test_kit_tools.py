"""Tests for K3–K4 kit tools: red_evidence, pr_links, stale, flaky, and hotspots.
Run: uv run scripts/kit/test_kit_tools.py"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flaky as fl  # noqa: E402
import hotspots as hs  # noqa: E402
import pr_links as pl  # noqa: E402
import red_evidence as re_mod  # noqa: E402
import stale as st  # noqa: E402

def _sh(*args, cwd):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True)

def test_red_evidence_verdicts_and_git_repo():
    re_mod.self_test()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        r = Path(tmp, "repo")
        r.mkdir()
        _sh("git", "init", "-q", "-b", "main", cwd=r)
        _sh("git", "config", "user.email", "t@t", cwd=r)
        _sh("git", "config", "user.name", "t", cwd=r)
        (r / "app.py").write_text("def add(a, b):\n    raise NotImplementedError\n", encoding="utf-8")
        _sh("git", "add", "-A", cwd=r)
        _sh("git", "commit", "-qm", "init", cwd=r)
        _sh("git", "checkout", "-qb", "feat", cwd=r)

        # Case 1: stub raising NotImplementedError fails assertion-only check (via unittest/pytest-like probe)
        (r / "test_app.py").write_text("import app\n\ndef test_add():\n    assert app.add(1, 2) == 3\n", encoding="utf-8")
        _sh("git", "add", "-A", cwd=r)
        _sh("git", "commit", "-qm", "test(red): add failing test", cwd=r)

        # Run pytest only if pytest is importable in current interpreter; otherwise check pure git detection + trailer.
        has_pytest = subprocess.run([sys.executable, "-m", "pytest", "--version"], capture_output=True).returncode == 0
        if has_pytest:
            code, msg = re_mod.verify_red(r, base="main", head="HEAD", py_cmd=[sys.executable, "-m", "pytest"])
            assert code == 1 and "assertion evidence" in msg, msg

            # Case 2: real assertion failure passes red-evidence
            (r / "app.py").write_text("def add(a, b):\n    return 0\n", encoding="utf-8")
            _sh("git", "add", "-A", cwd=r)
            _sh("git", "commit", "-qm", "test(red): genuine wrong answer", cwd=r)
            # Test a fresh branch whose red commit has wrong return in base already:
            _sh("git", "checkout", "-qb", "feat2", "main", cwd=r)
            (r / "app.py").write_text("def add(a, b):\n    return 0\n", encoding="utf-8")
            _sh("git", "add", "-A", cwd=r)
            _sh("git", "commit", "-qm", "chore: wrong stub base", cwd=r)
            base2 = subprocess.check_output(["git", "-C", str(r), "rev-parse", "HEAD"], text=True).strip()
            (r / "test_app.py").write_text("import app\n\ndef test_add():\n    assert app.add(1, 2) == 3\n", encoding="utf-8")
            _sh("git", "add", "-A", cwd=r)
            _sh("git", "commit", "-qm", "test(red): assertion failure", cwd=r)
            code2, msg2 = re_mod.verify_red(r, base=base2, head="HEAD", py_cmd=[sys.executable, "-m", "pytest"])
            assert code2 == 0 and "PASS" in msg2, msg2

        # Case 3: exempt trailer passes without needing red commit
        _sh("git", "checkout", "-qb", "refactor", "main", cwd=r)
        (r / "test_app.py").write_text("def test_noop():\n    assert True\n", encoding="utf-8")
        _sh("git", "add", "-A", cwd=r)
        _sh("git", "commit", "-qm", "refactor: cleanup", "-m", "Red-Evidence: not-applicable (pure test rename)", cwd=r)
        code3, msg3 = re_mod.verify_red(r, base="main", head="HEAD")
        assert code3 == 0 and "skip" in msg3, msg3

def test_pr_links_and_followups():
    pl.self_test()
    assert pl.check_pr("feat: valid change", "Closes #5\n\n## Not fixed here\n- tracked in LOG-42", require_issue=True) == [
        "PR title 'feat: valid change' does not match 'type(scope): summary (#123)'"
    ]
    assert pl.check_pr("feat: valid change (#5)", "Closes #5\n\n## Not fixed here\n- tracked in LOG-42", require_issue=True) == []

def test_stale_sweep():
    st.self_test()
    lines = st.sweep(
        "2026-12-18",
        merged=[
            {"number": 10, "title": "a", "mergedAt": "2026-12-15T00:00:00Z", "body": ""},
            {"number": 11, "title": "b", "mergedAt": "2026-12-16T00:00:00Z", "body": ""},
            {"number": 12, "title": "c", "mergedAt": "2026-12-17T00:00:00Z", "body": ""},
        ],
        roadmap="### Start here\n**2026-12-14.** old handoff\n### Phase 0\n- [ ] **Check staging** (Owner)\n",
    )
    assert any("3 PRs merged since" in ln for ln in lines), lines
    assert "📋 Owner: Check staging" in lines, lines
    assert "📋 1 open owner checklist row(s)" in st.format_report(lines, brief=True)

def test_flaky_ledger_roundtrip():
    fl.self_test()
    with tempfile.TemporaryDirectory() as tmp:
        rep = Path(tmp, "pw.json")
        rep.write_text('{"suites":[{"specs":[{"file":"e2e.spec.ts","title":"slow","tests":[{"projectName":"chrome","status":"flaky"}]}]}]}', encoding="utf-8")
        led = Path(tmp, "flaky.log")
        old_env = os.environ.get("FLAKY_LEDGER")
        os.environ["FLAKY_LEDGER"] = str(led)
        try:
            for _ in range(3):
                found, (_, hot) = fl.record_files([rep], root=tmp, threshold=3)
                assert found == ["e2e.spec.ts > slow [chrome]"]
            assert hot == [("e2e.spec.ts > slow [chrome]", 3)]
        finally:
            if old_env is None:
                os.environ.pop("FLAKY_LEDGER", None)
            else:
                os.environ["FLAKY_LEDGER"] = old_env

def test_hotspots_ranking():
    hs.self_test()

if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
    print(f"{len(tests)} tests ok")
