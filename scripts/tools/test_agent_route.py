# /// script
# requires-python = ">=3.9"
# dependencies = ["pyyaml>=6.0"]
# ///
"""Tests for agent_route.py against the live registry (see agent_route.REGISTRY).

Run: uv run scripts/tools/test_agent_route.py
"""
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
    assert ar.model_for(REG, "anthropic", "default", "medium") == ("claude-sonnet-5-5", "medium")
    assert ar.model_for(REG, "antigravity", "heavy", "xhigh") == ("claude-opus-5-5-high", "high")  # clamped
    assert ar.model_for(REG, "openrouter", "fast", "max") == ("anthropic/claude-haiku-5.5", "high")
    assert ar.model_for(REG, "local", "fast", "low") == ("qwen3.5:latest", "low")

KEYS = {"ANTHROPIC_API_KEY": "x", "OPENROUTER_API_KEY": "x"}

def test_pick_per_harness():
    assert ar.pick(REG, "claude-code", "heavy", "high", "private", environ={}) == {
        "provider": "anthropic", "model": "claude-opus-5-5", "effort": "high",
        "launch": "claude --model claude-opus-5-5 --effort high"}
    assert ar.pick(REG, "opencode", "default", "medium", "private", environ=KEYS)["launch"] == (
        "opencode run -m openrouter/anthropic/claude-sonnet-5.5 --variant medium")
    assert ar.pick(REG, "claude-ai", "fast", "low", "personal", environ={})["launch"] is None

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
        agents.joinpath("b.md").write_text("---\nname: implementer\nmodel: claude-opus-5-5\n---\n", encoding="utf-8")
        agents.joinpath("c.md").write_text("---\nname: newbie\nmodel: sonnet\n---\n", encoding="utf-8")
        agents.joinpath("d.md").write_text("---\nname: entity-x\n---\n", encoding="utf-8")
        models = ar.agent_models(tmp)
    assert models == {"reader": "haiku", "implementer": "claude-opus-5-5", "newbie": "sonnet"}
    assert ar.agent_drift(REG, models) == [
        "implementer: model claude-opus-5-5 (heavy), registry default",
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

if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
    print(f"{len(tests)} tests ok")
