# /// script
# requires-python = ">=3.9"
# dependencies = ["pyyaml>=6.0"]
# ///
"""Tests for agent_route.py against the live registry (see agent_route.REGISTRY).

Run: uv run scripts/tools/test_agent_route.py
"""
import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agent_route as ar  # noqa: E402

REG = ar.load_registry()

def test_routes():
    cases = [
        ({"type": "review", "size": "S", "complexity": "low"}, ("heavy", "high", True)),
        ({"type": "feature", "risk": "high"}, ("heavy", "high", False)),
        ({"type": "bugfix", "complexity": "high"}, ("heavy", "medium", False)),
        ({"type": "lookup", "size": "S"}, ("fast", "low", False)),
        ({"type": "docs", "complexity": "low"}, ("fast", "medium", False)),
        ({"type": "feature", "size": "M"}, ("default", "medium", False)),
        ({}, ("default", "medium", False)),
    ]
    for tags, want in cases:
        r = ar.route(REG, tags)
        assert (r["tier"], r["effort"], r["pin"]) == want, (tags, r)
    assert ar.route(REG, {})["catch_all"] and not ar.route(REG, {"type": "review"})["catch_all"]

def test_every_routed_rung_is_on_the_ladder():
    for rule in REG["routing"]:
        assert f"{rule['tier']}/{rule['effort']}" in REG["ladder"], rule

def test_escalate():
    assert ar.escalate(REG, "default/medium") == "default/high"
    assert ar.escalate(REG, "default/high") == "heavy/medium"
    assert ar.escalate(REG, "heavy/xhigh") is None

def exits(fn, *args):
    try:
        fn(*args)
    except SystemExit as e:
        return str(e)
    raise AssertionError(f"{fn.__name__}{args} must exit")

def test_models_per_provider():
    assert ar.model_for(REG, "anthropic", "default", "medium") == ("claude-sonnet-5-6", "medium")
    assert ar.model_for(REG, "antigravity", "heavy", "xhigh") == ("claude-opus-5-5-high", "high")  # clamped
    assert ar.model_for(REG, "openrouter", "fast", "max") == ("anthropic/claude-haiku-5.5", "high")
    assert ar.model_for(REG, "local", "fast", "low") == ("qwen3.5:latest", "low")

KEYS = {"ANTHROPIC_API_KEY": "x", "OPENROUTER_API_KEY": "x"}

def test_pick_per_harness():
    assert ar.pick(REG, "claude-code", "heavy", "high", "private", environ={}) == {
        "provider": "anthropic", "model": "claude-opus-5-6", "effort": "high",
        "launch": "claude --model claude-opus-5-6 --effort high"}
    assert ar.pick(REG, "opencode", "default", "medium", "private", environ=KEYS)["launch"] == (
        "opencode run -m openrouter/anthropic/claude-sonnet-5.6 --variant medium")
    assert ar.pick(REG, "claude-ai", "fast", "low", "personal", environ={})["launch"] is None
    # a routed agy implementation runs headless: it edits, the orchestrating session runs commands
    assert ar.pick(REG, "agy", "default", "medium", "open", environ={})["launch"].startswith("agy -p ")

def test_agy_route_prints_headless_prefix_and_fallback():
    # agy 1.6.1 has no search tool: a denied shell call ends the run with empty output (2026-12-21)
    import contextlib
    import io
    out, local, os.environ["AGENT_KIT_NO_LOG"] = io.StringIO(), ar.LOCAL, "1"
    try:
        ar.LOCAL = Path(tempfile.gettempdir(), "no-agent-kit-local.yaml")
        with contextlib.redirect_stdout(out):
            ar.main(["route", "--type", "feature", "--harness", "agy", "--egress", "open"])
    finally:
        ar.LOCAL = local
        del os.environ["AGENT_KIT_NO_LOG"]
    lines = out.getvalue().splitlines()
    assert lines[1].startswith('launch: agy -p "<brief>" ') and "--mode accept-edits" in lines[1], lines
    assert lines[2].startswith("brief prefix: Headless run with no shell") and "<files>" in lines[2], lines
    assert lines[3].startswith("fallback: response empty with denied_actions") and "implement on Claude" in lines[3], lines
    assert "brief_prefix" not in ar.pick(REG, "claude-code", "default", "medium", "private", environ={})

def test_egress_refuses_retaining_providers():
    assert ar.pick(REG, "agy", "fast", "low", "open", environ={})["model"] == "gemini-4-neon-low"
    assert "retains data policy not allowed for private code" in exits(ar.pick, REG, "agy", "fast", "low", "private", (), {})
    # personal code skips openrouter (zdr) and falls through to the next allowed, reachable provider
    assert ar.pick(REG, "opencode", "default", "medium", "personal", environ=KEYS)["provider"] == "anthropic"

def test_missing_key_and_missing_tier():
    msg = exits(ar.pick, REG, "pi", "heavy", "high", "private", (), {})
    assert "OPENROUTER_API_KEY is not set" in msg and "ANTHROPIC_API_KEY is not set" in msg and "local: no heavy model" in msg

def test_local_preference_orders_and_narrows():
    assert ar.pick(REG, "opencode", "fast", "low", "private", ("local", "openrouter"), KEYS)["provider"] == "local"
    assert "none of" in exits(ar.pick, REG, "claude-code", "fast", "low", "private", ("openrouter",), KEYS)

def test_repo_egress():
    with tempfile.TemporaryDirectory() as tmp:
        assert ar.repo_egress(REG, tmp) == ("private", False)
        Path(tmp, ".agents").mkdir()
        Path(tmp, ".agents", "project.yaml").write_text("egress: open\n", encoding="utf-8")
        assert ar.repo_egress(REG, tmp) == ("open", True)
        Path(tmp, ".agents", "project.yaml").write_text("egress: public\n", encoding="utf-8")
        assert "not one of" in exits(ar.repo_egress, REG, tmp)

def test_version_status():
    assert ar.version_status("2.1.319", "2.1.319") == "ok"
    assert ar.version_status("2.2.0", "2.1.319") == "newer"
    assert ar.version_status("1.9", "2.1.319") == "older"
    assert ar.version_status("0.5.0", None) == "untested"
    assert ar.version_status(None, "1.0") == "unreadable"

def test_subscription_counts_as_access():
    assert ar.has_access(REG, "anthropic", {}, "claude-code")
    assert not ar.has_access(REG, "anthropic", {}, "opencode")
    assert ar.has_access(REG, "antigravity", {})  # signed in through agy, no key

def test_registry_is_consistent():
    tiers = {r.split("/")[0] for r in REG["ladder"]}
    for name, prov in REG["providers"].items():
        assert prov["data_policy"] in {p for ps in REG["egress"].values() for p in ps}, name
        assert set(prov["tiers"]) <= tiers and set(prov["efforts"]) <= set(REG["efforts"]), name
    for name, h in REG["harnesses"].items():
        assert set(h["providers"]) <= set(REG["providers"]) and set(h.get("signs_in", [])) <= set(h["providers"]), name
    assert REG["default_egress"] in REG["egress"]
    assert REG["delegation"]["harness"] in REG["harnesses"] and REG["delegation"]["provider"] in REG["providers"]

def test_delegation():
    lookup = {**ar.DEFAULT_TAGS, "type": "lookup"}
    assert ar.delegable(REG, lookup, 5, "open")
    assert not ar.delegable(REG, lookup, 5, "private")  # the delegate retains data
    assert not ar.delegable(REG, lookup, 1, "open")
    assert not ar.delegable(REG, {**lookup, "risk": "medium"}, 5, "open")
    assert not ar.delegable(REG, {**ar.DEFAULT_TAGS, "type": "edit"}, 5, "open")
    assert ar.delegable(REG, {**lookup, "size": "M"}, 0, "open")  # no --files: size M stands for 3+ files
    assert not ar.delegable(REG, {**lookup, "size": "S"}, 0, "open")
    assert ar.subtask_hint(REG, {**ar.DEFAULT_TAGS, "type": "design"}, "open")
    assert ar.subtask_hint(REG, lookup, "open") is None
    assert ar.subtask_hint(REG, {**ar.DEFAULT_TAGS, "type": "design"}, "personal") is None

SHARE = {"implementer": {"open": "agy"}, "types": ["edit", "bugfix", "feature", "refactor", "docs"],
         "target": {"agy": 50, "claude-code": 50}}

def with_share(share=SHARE):
    return {**{k: v for k, v in REG.items() if k != "share"}, **({"share": share} if share else {})}

def test_share_moves_open_implementer_routes():
    reg = with_share()
    assert ar.share_harness(reg, ar.route(reg, {"type": "feature"}), "open") == "agy"
    assert ar.share_harness(reg, ar.route(reg, {"type": "bugfix", "risk": "high"}), "open") == "agy"
    assert ar.pick(reg, "agy", "default", "medium", "open", environ={})["model"] == "claude-sonnet-5-5-medium"
    for tags in ({"type": "review"}, {"type": "test"}, {"type": "orchestration"}):  # reviews, tests, gates stay put
        assert ar.share_harness(reg, ar.route(reg, tags), "open") is None, tags

def test_share_leaves_private_and_personal_routes():
    reg = with_share()
    for egress in ("private", "personal"):
        assert ar.share_harness(reg, ar.route(reg, {"type": "feature"}), egress) is None, egress

def test_no_share_setting_changes_nothing():
    reg = with_share(None)
    assert ar.share_harness(reg, ar.route(reg, {"type": "feature"}), "open") is None
    assert ar.share_line(reg) is None

def test_share_line_and_harness_counts():
    from datetime import datetime, timezone
    ev = [{"ts": "2026-12-30T10:00:00+00:00", "kind": "route", "repo": "a", "tier": "default", "harness": h}
          for h in ("agy", "agy", "claude-code")]
    st = ar.stats(ev, 30, datetime(2026, 12, 31, tzinfo=timezone.utc))
    assert st["harnesses"] == {"agy": 2, "claude-code": 1}
    line = ar.share_line(with_share(), st)
    assert "open → agy" in line and "target agy 50, claude-code 50" in line and "agy 2, claude-code 1" in line

def test_share_block_is_private_in_the_registry():
    """The owner's share preference must never reach the public kit: every line of the block carries the private mark."""
    text = ar.REGISTRY.read_text(encoding="utf-8")
    block = re.search(r"^share:.*?(?=^\S)", text, re.S | re.M)
    if block:
        lines = [ln for ln in block.group(0).splitlines() if ln.strip()]
        assert all(re.search(r"#\s*private\b", ln) for ln in lines), lines

def test_detect_harness():
    def which(*names):
        return lambda b: f"/bin/{b}" if b in names else None
    assert ar.detect_harness(REG, environ={"CLAUDECODE": "1"}, which=which("agy", "opencode")) == "claude-code"
    assert ar.detect_harness(REG, environ={}, which=which("agy")) == "agy"
    assert ar.detect_harness(REG, environ={}, which=which()) == "claude-ai"

def test_risky_grants():
    assert ar.risky_grants(["command(powershell)", "command(npx)", "command(uv)"]) == ["command(powershell)", "command(npx)", "command(uv)"]
    assert ar.risky_grants(["command(npx tsc --noEmit)", "command(uv run pytest)", "command(git status)"]) == []
    assert ar.risky_grants([r"write_file(app\.env)", r"write_file(app\.env.local)", r"write_file(app\env.py)"]) == [
        r"write_file(app\.env)",
        r"write_file(app\.env.local)",
    ]

def test_agent_drift_from_repo_files():
    with tempfile.TemporaryDirectory() as tmp:
        agents = Path(tmp, ".claude", "agents")
        agents.mkdir(parents=True)
        agents.joinpath("a.md").write_text("---\nname: reader\nmodel: haiku\n---\nbody model: opus\n", encoding="utf-8")
        agents.joinpath("b.md").write_text("---\nname: implementer\nmodel: claude-opus-5-6\n---\n", encoding="utf-8")
        agents.joinpath("c.md").write_text("---\nname: newbie\nmodel: sonnet\n---\n", encoding="utf-8")
        agents.joinpath("d.md").write_text("---\nname: entity-x\n---\n", encoding="utf-8")
        models = ar.agent_models(tmp)
    assert models == {"reader": "haiku", "implementer": "claude-opus-5-6", "newbie": "sonnet"}
    assert ar.agent_drift(REG, models) == [
        "implementer: model claude-opus-5-6 (heavy), registry default",
        "newbie: not in the registry's agents list",
    ]

def test_this_checkouts_agents_match():
    assert ar.agent_drift(REG, ar.agent_models(ar.ROOT)) == []

def test_labels():
    names = [n for n, _ in ar.label_specs(REG)]
    assert "type:feature" in names and "risk:high" in names and not any(n.startswith("status:") for n in names)
    assert len(names) == 11 + 3 + 3 + 3
    tags = ar.tags_from_labels(REG, ["type:bugfix", "size:L", "complexity:nope", "good first issue", "risk:high"])
    assert tags == {"type": "bugfix", "size": "L", "risk": "high"}

def test_bad_tag_exits():
    exits(ar.route, REG, {"type": "nonsense"})

def apply(repo, **kw):
    actions, problems = ar.adopt_plan(REG, repo, **kw)
    assert not problems, problems
    for _, rel, text in actions:
        ar.write(Path(repo, rel), text)
    return [(verb, rel) for verb, rel, _ in actions]

def test_adopt_empty_repo_then_rerun_is_a_no_op():
    with tempfile.TemporaryDirectory() as tmp:
        assert apply(tmp) == [("create", ".agents/rules/agent-kit.md"), ("create", ".agents/project.yaml"),
                              ("create", "AGENTS.md"), ("create", ".agents/kit.lock")]
        assert ar.repo_egress(REG, tmp) == ("private", True)
        assert ar.kit_state(tmp) == []
        assert ar.adopt_plan(REG, tmp) == ([], [])

def test_adopt_existing_python_repo():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "pyproject.toml").write_text('[dependency-groups]\ndev = ["ruff", "mypy", "pytest"]\n', encoding="utf-8")
        (root / "uv.lock").write_text("", encoding="utf-8")
        (root / "scripts").mkdir()
        (root / "scripts" / "check.sh").write_text("", encoding="utf-8")
        ar.write(root / "AGENTS.md", "# Repo\r\n\r\n@.agents/rules/a.md\r\n@.agents/rules/b.md\r\n\r\n## Later\r\n")
        apply(tmp, egress="open")
        assert ar.read(root / "AGENTS.md") == "# Repo\r\n\r\n@.agents/rules/a.md\r\n@.agents/rules/b.md\r\n@.agents/rules/agent-kit.md\r\n\r\n## Later\r\n"
        project = ar.load_yaml(root / ".agents" / "project.yaml")
        assert project == {"egress": "open", "checks": {
            "essential": ["uv run python -m ruff check .", "uv run python -m mypy", "uv run python -m pytest -q"],
            "heavy": ["sh scripts/check.sh"], "deep": []}}

def test_detect_node_with_makefile():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "Makefile").write_text("lint: ## x\n\truff\ntest:\n\tpytest\ncheck:\n\tsh x\n", encoding="utf-8")
        (root / "package.json").write_text('{"scripts": {"typecheck": "tsc", "lint": "biome"}}', encoding="utf-8")
        (root / "pnpm-lock.yaml").write_text("", encoding="utf-8")
        assert ar.detect_checks(tmp) == {"essential": ["make lint", "pnpm run typecheck", "make test"], "heavy": ["make check"], "deep": []}

def test_agents_md_without_imports_gets_a_section():
    with tempfile.TemporaryDirectory() as tmp:
        ar.write(Path(tmp, "AGENTS.md"), "# Repo\n\nRules.\n")
        apply(tmp)
        assert ar.read(Path(tmp, "AGENTS.md")).endswith("Rules.\n\n## Agent kit\n\nRules shared by every repo that uses the agent kit:\n\n@.agents/rules/agent-kit.md\n")

def test_edited_kit_file_is_never_overwritten():
    with tempfile.TemporaryDirectory() as tmp:
        apply(tmp)
        ar.write(Path(tmp, ".agents/rules/agent-kit.md"), "local change\n")
        assert ar.kit_state(tmp) == [".agents/rules/agent-kit.md edited in this repo"]
        actions, problems = ar.adopt_plan(REG, tmp)
        assert actions == [] and "edited in this repo" in problems[0]
        actions, problems = ar.adopt_plan(REG, tmp, force=True)
        assert problems == [] and [a[1] for a in actions] == [".agents/rules/agent-kit.md"]

def test_adopt_gate_adds_gate_and_ci_seed_and_tracks_drift():
    with tempfile.TemporaryDirectory() as tmp:
        apply(tmp)
        lock_before = ar.read(Path(tmp, ".agents/kit.lock"))
        assert ar.adopt_plan(REG, tmp) == ([], []), "a repo without the gate is not asked to add it"
        assert apply(tmp, gate=True) == [("create", ".agents/gate.py"), ("create", ".github/workflows/agent-kit.yml"),
                                         ("update", ".agents/kit.lock")]
        assert ".agents/gate.py" in ar.read(Path(tmp, ".agents/kit.lock")) and lock_before != ar.read(Path(tmp, ".agents/kit.lock"))
        ci = ar.read(Path(tmp, ".github/workflows/agent-kit.yml"))  # CI cost recipe of the seed
        assert "cancel-in-progress: true" in ci and ci.count("timeout-minutes:") == ci.count("runs-on:") > 0
        assert "ready_for_review" in ci and "!github.event.pull_request.draft" in ci
        assert ar.kit_state(tmp) == [] and ar.adopt_plan(REG, tmp) == ([], []), "the gate stays managed without --gate"
        ar.write(Path(tmp, ".github/workflows/agent-kit.yml"), "edited\n")
        assert ar.adopt_plan(REG, tmp, gate=True) == ([], []), "the CI workflow is the repo's after the seed"
        ar.write(Path(tmp, ".agents/gate.py"), "edited\n")
        assert ar.kit_state(tmp) == [".agents/gate.py edited in this repo"]

def test_onboard_seeds_local_yaml_and_pointers_then_is_a_no_op():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        (home / ".claude").mkdir()
        ar.write(home / ".claude" / "CLAUDE.md", "# mine\n")
        (home / ".gemini").mkdir()
        bins = {"git", "uv", "claude"}
        which = lambda b: f"/bin/{b}" if b in bins else None  # noqa: E731
        actions, notes = ar.onboard_plan(REG, home=home, which=which, environ={})
        assert ("ok", "git", ar.REQUIRED_BINS["git"]) in notes
        assert any(n[:2] == ("todo", "PATH") for n in notes)
        assert [(v, Path(p).relative_to(home).as_posix()) for v, p, _ in actions] == [
            ("create", ".config/agent-kit/local.yaml"), ("append", ".claude/CLAUDE.md"), ("create", ".gemini/GEMINI.md")]
        local = ar.yaml.safe_load(actions[0][2])
        assert local["harness"] == "claude-code" and "anthropic" in local["providers"]
        ar.apply_actions(actions)
        assert ar.read(home / ".claude" / "CLAUDE.md").startswith("# mine\n\n## Agent kit")
        assert ar.onboard_plan(REG, home=home, which=which, environ={})[0] == []
        missing = ar.onboard_plan(REG, home=home, which=lambda b: None, environ={})[1]
        assert ("MISS", "uv", ar.REQUIRED_BINS["uv"]) in missing

def test_protect_payload_and_codeowners():
    with tempfile.TemporaryDirectory() as tmp:
        p = ar.protection(tmp)
        assert p["required_status_checks"] is None and p["enforce_admins"] is False
        assert p["required_pull_request_reviews"]["require_code_owner_reviews"] is True
        assert p["allow_force_pushes"] is False and p["allow_deletions"] is False
        ar.write(Path(tmp, ar.CI_PATH), ar.read(ar.KIT_CI))
        assert ar.protection(tmp)["required_status_checks"] == {"strict": False, "contexts": ["essential"]}
    current ={"required_status_checks": {"strict": True, "contexts": ["test", "web"]},
               "required_pull_request_reviews": {"required_approving_review_count": 2, "dismiss_stale_reviews": False},
               "enforce_admins": {"enabled": True}, "required_linear_history": {"enabled": True},
               "restrictions": {"users": [{"login": "u"}], "teams": [], "apps": []}}
    ours = {**ar.protection("."), "required_status_checks": {"strict": False, "contexts": ["essential"]}}
    m = ar.merge_protection(current, ours)
    assert m["required_status_checks"] == {"strict": True, "contexts": ["essential", "test", "web"]}
    assert m["required_pull_request_reviews"]["required_approving_review_count"] == 2
    assert m["required_pull_request_reviews"]["dismiss_stale_reviews"] is True, "ours tightens"
    assert m["enforce_admins"] is True and m["required_linear_history"] is True and m["restrictions"]["users"] == ["u"]
    assert ar.merge_protection(None, ours) == ours
    assert ar.codeowners_seed(["@a", "@b/team"]).splitlines()[2:] == ["* @a @b/team", ".agents/ @a @b/team", ".github/ @a @b/team"]

def test_protect_requires_only_a_check_the_workflow_reports_on_pull_requests():
    job = "    runs-on: ubuntu-latest\n    steps: [{run: python3 .agents/gate.py ci essential}]\n"
    cases = {
        "on:\n  workflow_dispatch:\njobs:\n  deep:\n" + job: None,  # the repo's own workflow runs its PR checks
        "on:\n  workflow_dispatch:\njobs:\n  essential:\n" + job: None,  # never starts on a pull request
        "on: [push, pull_request_target]\njobs:\n  essential:\n" + job: None,
        "on: pull_request\njobs:\n  essential:\n" + job: ["essential"],
        "on: [push, pull_request]\njobs:\n  essential:\n    name: Essential checks\n" + job: ["Essential checks"],
        "not a workflow\n": None,
        # a filter can keep the workflow from starting, and GitHub then leaves a required check pending
        "on:\n  pull_request:\n    paths: [src/**]\njobs:\n  essential:\n" + job: None,
        "on:\n  pull_request:\n    branches: [dev]\njobs:\n  essential:\n" + job: None,
        "on:\n  pull_request:\n    types: [closed]\njobs:\n  essential:\n" + job: None,
        "on:\n  pull_request:\n    types: [opened, synchronize, reopened, ready_for_review]\njobs:\n  essential:\n" + job: ["essential"],
        # these jobs report under another name than their id
        "on: pull_request\njobs:\n  essential:\n    strategy: {matrix: {py: ['3.12']}}\n" + job: None,
        "on: pull_request\njobs:\n  essential:\n    uses: ./.github/workflows/checks.yml\n": None,
        "on: pull_request\njobs:\n  essential:\n    name: Essential ${{ github.ref }}\n" + job: None,
        "on: pull_request\njobs:\n  essential:\n    name: 12\n" + job: ["12"],
        "on: 5\njobs: [essential]\n": None,  # valid YAML, not a workflow
    }
    for text, contexts in cases.items():
        with tempfile.TemporaryDirectory() as tmp:
            ar.write(Path(tmp, ar.CI_PATH), text)
            got = ar.protection(tmp)["required_status_checks"]
            assert got == (contexts and {"strict": False, "contexts": contexts}), (text, got)

def test_protect_says_what_it_knows_about_a_required_essential_check():
    dispatch_only = "on:\n  workflow_dispatch:\njobs:\n  deep:\n    runs-on: ubuntu-latest\n    steps: [{run: python3 .agents/gate.py ci deep}]\n"

    def protect_output(workflow, required):
        view = {"nameWithOwner": "o/r", "defaultBranchRef": {"name": "main"}, "visibility": "PUBLIC"}
        current = {"required_status_checks": {"strict": False, "contexts": required}}
        real, out = ar.run, io.StringIO()
        ar.run = lambda cmd, timeout=30: (0, ar.json.dumps(view if cmd[1:3] == ["repo", "view"] else current))
        try:
            with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(out):
                if workflow:
                    ar.write(Path(tmp, ar.CI_PATH), workflow)
                assert ar.main(["protect", "--repo", tmp, "--github", "o/r", "--owners", "@a"]) == 0
        finally:
            ar.run = real
        return [line for line in out.getvalue().splitlines() if ar.CI_PATH in line]

    filtered = "on:\n  pull_request:\n    branches: [main]\njobs:\n  essential:\n    runs-on: ubuntu-latest\n    steps: [{run: 'true'}]\n"
    for workflow in (dispatch_only, filtered):  # the second one does report on every pull request into main
        stale = protect_output(workflow, ["essential"])
        assert len(stale) == 1 and stale[0].startswith("[warn]") and "If neither this workflow nor another one reports it" in stale[0], stale
    assert protect_output(None, ["essential"]) == [], "no gate workflow: the repo's own workflow reports the check"
    assert protect_output(ar.read(ar.KIT_CI), ["essential"]) == []
    quiet = protect_output(dispatch_only, [])
    assert len(quiet) == 1 and quiet[0].startswith("[note]"), quiet

def test_adopt_keeps_the_repos_egress():
    with tempfile.TemporaryDirectory() as tmp:
        apply(tmp, egress="open")
        assert "already sets egress open" in ar.adopt_plan(REG, tmp, egress="private")[1][0]

def test_run_checks():
    with tempfile.TemporaryDirectory() as tmp:
        ar.write(Path(tmp, ".agents/project.yaml"), 'checks:\n  essential: ["exit 0", "exit 3", "exit 0"]\n  heavy: []\n')
        assert ar.run_checks(tmp, "essential") == 3
        assert ar.run_checks(tmp, "heavy") == 0

def test_stats():
    from datetime import datetime, timezone
    now = datetime(2026, 12, 31, tzinfo=timezone.utc)
    ev = [
        {"ts": "2026-12-30T10:00:00+00:00", "kind": "route", "repo": "a", "tier": "default", "catch_all": True},
        {"ts": "2026-12-30T11:00:00+00:00", "kind": "route", "repo": "a", "tier": "heavy", "catch_all": False},
        {"ts": "2026-12-29T11:00:00+00:00", "kind": "route", "repo": "b", "tier": "default", "catch_all": True},
        {"ts": "2026-12-30T12:00:00+00:00", "kind": "escalate", "repo": "a", "from": "default/medium", "to": "default/high"},
        {"ts": "2026-10-01T12:00:00+00:00", "kind": "route", "repo": "old", "tier": "fast", "catch_all": False},
    ]
    st = ar.stats(ev, 30, now)
    assert (st["routes"], st["escalations"], st["escalation_rate"], st["catch_all_share"], st["heavy_share"]) == (3, 1, 0.33, 0.67, 0.33)
    assert st["repos"] == {"a": 2, "b": 1} and st["escalated_from"] == {"default/medium": 1}
    empty = ar.stats([], 30, now)
    assert empty["escalation_rate"] is None and empty["catch_all_share"] is None

def test_log_roundtrip():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp, "s", "routes.jsonl")
        ar.log_event({"kind": "route", "tier": "fast", "catch_all": False}, path)
        path.open("a", encoding="utf-8").write("not json\n")
        ev = ar.read_events(path)
        assert len(ev) == 1 and ev[0]["kind"] == "route" and "repo" in ev[0] and "ts" in ev[0]

def test_accepted_warning_is_not_a_warning():
    import contextlib
    import io
    out = io.StringIO()
    try:
        ar.ACCEPTED.update({"agy auto-exec"})
        with contextlib.redirect_stdout(out):
            ar.say("warn", "agy auto-exec", "runs commands")
            ar.say("warn", "agy grants", "remove: x")
            ar.say("ok", "agy auto-exec", "fine")
    finally:
        ar.ACCEPTED.clear()
    lines = out.getvalue().splitlines()
    assert lines[0].startswith("[accepted] agy auto-exec: runs commands"), lines
    assert lines[1] == "[warn] agy grants: remove: x" and lines[2] == "[ok] agy auto-exec: fine", lines

def test_lint_agents_rules_skills_and_paths():
    with tempfile.TemporaryDirectory() as tmp:
        ar.write(Path(tmp, "AGENTS.md"), "# Agent\n\n@.agents/rules/good.md\nSee `src/missing.py` and `tier/effort`.\n")
        ar.write(Path(tmp, ".agents/rules/good.md"), "# Good\n")
        ar.write(Path(tmp, ".agents/rules/orphan.md"), "# Orphan\n")
        ar.write(Path(tmp, ".agents/skills/s-one/SKILL.md"), "---\nname: wrong-name\ndescription: alpha beta gamma delta\n---\n")
        ar.write(Path(tmp, ".agents/skills/s-two/SKILL.md"), "---\nname: s-two\ndescription: alpha beta gamma delta\n---\n")
        ar.write(Path(tmp, ".agents/skills/s-two/AGENTS.md"), "shadow\n")
        ar.write(Path(tmp, "CLAUDE.md"), "# shadows\n")
        fails, warns, st = ar.lint_agents(tmp)
        assert st["skills"] == 2
        assert any("`src/missing.py` does not exist" in f for f in fails), fails
        assert not any("tier/effort" in f for f in fails), f"prose pair should not fail: {fails}"
        assert any("orphan.md" in f for f in fails), fails
        assert any("wrong-name" in f for f in fails), fails
        assert any("vendored AGENTS.md" in f for f in fails), fails
        assert any("CLAUDE.md exists" in w for w in warns), warns

def test_lint_agents_skips_placeholder_patterns():
    with tempfile.TemporaryDirectory() as tmp:
        ar.write(Path(tmp, "AGENTS.md"), "Posts go in `posts/NNN-YYYY-MM-DD-slug.md` and `posts/gone.md`.\n")
        Path(tmp, "posts").mkdir()
        fails, _, _ = ar.lint_agents(tmp)
        assert not any("NNN-YYYY" in f for f in fails), fails
        assert any("posts/gone.md" in f for f in fails), fails

def test_lint_agents_resolves_against_main_checkout_in_a_worktree():
    with tempfile.TemporaryDirectory() as tmp:
        main, wt = Path(tmp, "parent/main"), Path(tmp, "parent/main/.claude/worktrees/wt")
        ar.write(main / "AGENTS.md", "x\n")
        ar.write(Path(tmp, "parent/Sibling/readme.md"), "x\n")
        ar.write(main / ".git/sync.log", "x\n")
        ar.run(["git", "init", "-q", str(main)])
        ar.run(["git", "-C", str(main), "add", "AGENTS.md"])
        ar.run(["git", "-C", str(main), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"])
        ar.run(["git", "-C", str(main), "worktree", "add", "-q", str(wt)])
        ar.write(wt / "AGENTS.md", "See `../Sibling`, `.git/sync.log` and `../Nope/x.md`.\n")
        fails, _, _ = ar.lint_agents(wt)
        assert not any("Sibling" in f or "sync.log" in f for f in fails), fails
        assert any("../Nope/x.md" in f for f in fails), fails

def test_doctor_reads_the_shared_git_config_from_a_worktree():
    saved = {k: os.environ.pop(k) for k in list(os.environ) if k.startswith("GIT_")}  # a hook's GIT_DIR would hit the real repo
    try:
        with tempfile.TemporaryDirectory() as tmp:
            main, wt = Path(tmp, "main"), Path(tmp, "wt")
            git = lambda *a: subprocess.run(["git", *a], check=True, capture_output=True)  # noqa: E731
            git("init", "-q", str(main))
            git("-C", str(main), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "--no-verify", "-m", "i")
            git("-C", str(main), "worktree", "add", "-q", str(wt))
            config = (main / ".git" / "config").resolve()
            assert ar.shared_git_config(wt) == config and ar.shared_git_config(main) == config
            assert ar.git_config_problems(config) == []
            git("config", "--file", str(config), "core.bare", "true")
            git("config", "--file", str(config), "core.worktree", "elsewhere")
            before = config.read_bytes()
            assert ar.git_config_problems(ar.shared_git_config(wt)) == ["core.bare = true", "core.worktree = elsewhere"]
            out, real = io.StringIO(), ar.run
            # the real agy starts its MCP servers and leaves them running, inside this run's temporary folder
            ar.run = lambda cmd, **kw: (1, "") if Path(cmd[0]).stem == "agy" else real(cmd, **kw)
            try:
                with contextlib.redirect_stdout(out):
                    ar.doctor(REG, str(wt))
            finally:
                ar.run = real
            assert "[warn] shared git config:" in out.getvalue(), out.getvalue()
            assert config.read_bytes() == before
    finally:
        os.environ.update(saved)

def test_check_hygiene_finds_paths_uris_secrets_and_tokens():
    with tempfile.TemporaryDirectory() as tmp:
        ar.write(Path(tmp, ".agents/project.yaml"), "egress: open\nhygiene:\n  forbidden_tokens: [SecretBrand]\n  ignore_paths: [tests/**]\n")
        ar.write(Path(tmp, "src/bad.md"), "See file:" + "///C:/work/x and /" + "Users/alice/dev and SecretBrand docs\n")
        ar.write(Path(tmp, "tests/fixture.md"), "file:" + "///C:/work/x\n")
        findings = ar.check_hygiene(tmp)
        assert any("local_file_uri" in f for f in findings), findings
        assert any("local_home_path" in f for f in findings), findings
        assert any("SecretBrand" in f for f in findings), findings
        assert not any(f.startswith("tests/fixture.md") for f in findings), findings

if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
    print(f"{len(tests)} tests ok")
