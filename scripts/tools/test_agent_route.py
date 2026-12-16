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

def test_models_per_environment():
    assert ar.model_for(REG, "claude-code", "default", "medium") == ("claude-sonnet-5-5", "medium")
    assert ar.model_for(REG, "agy", "heavy", "xhigh") == ("claude-opus-5-5-high", "high")  # clamped
    assert ar.model_for(REG, "agy", "fast", "low") == ("gemini-4-neon-low", "low")

def test_delegation():
    lookup = {**ar.DEFAULT_TAGS, "type": "lookup"}
    assert ar.delegable(REG, lookup, files=5)
    assert not ar.delegable(REG, lookup, files=1)
    assert not ar.delegable(REG, {**lookup, "risk": "medium"}, files=5)
    assert not ar.delegable(REG, {**ar.DEFAULT_TAGS, "type": "edit"}, files=5)

def test_detect_env():
    assert ar.detect_env(REG, environ={"CLAUDECODE": "1"}, which=lambda b: None) == "claude-code"
    assert ar.detect_env(REG, environ={}, which=lambda b: "/bin/agy" if b == "agy" else None) == "agy"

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
    try:
        ar.route(REG, {"type": "nonsense"})
    except SystemExit:
        return
    raise AssertionError("unknown tag value must exit")

if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
    print(f"{len(tests)} tests ok")
