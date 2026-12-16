# /// script
# requires-python = ">=3.9"
# dependencies = ["pyyaml>=6.0"]
# ///
"""Pick a model and effort for an agent task, escalate it, and check this machine.

Reads the ```yaml block under `## Registry` in the registry page: $AGENT_ROUTE_REGISTRY if set,
else `90 System/Agent models.md` (a knowledge-base page), else `AGENT_MODELS.md` of this checkout.
  agent-route doctor [--repo .]
  agent-route route --type feature --size M --complexity medium --risk low [--files 4] [--env agy] [--json]
  agent-route route --issue 42 [--repo owner/name]      # tags from the issue's GitHub labels
  agent-route escalate --from default/medium
  agent-route labels [--repo owner/name] [--apply]       # GitHub labels for the task tags; dry run by default
`agent-route` is the shim from scripts/install/install-agent-route.*; without it:
  uv run scripts/tools/agent_route.py <command>
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]  # checkout root
REGISTRY = Path(
    os.environ.get("AGENT_ROUTE_REGISTRY")
    or next((p for p in (ROOT / "90 System" / "Agent models.md", ROOT / "AGENT_MODELS.md") if p.is_file()), ROOT / "AGENT_MODELS.md")
)
HOME = Path.home()
DEFAULT_TAGS = {"type": "edit", "size": "M", "complexity": "medium", "risk": "low"}
MODEL_TIER = {"haiku": "fast", "sonnet": "default", "opus": "heavy"}  # matched as substrings of an agent's model:
LABEL_COLORS = {"type": "1d76db", "size": "5319e7", "complexity": "fbca04", "risk": "d93f0b"}  # status = issue state
REQUIRED_BINS = {"git": "version control", "uv": "runs the router"}
OPTIONAL_BINS = {"gh": "pull requests and CI", "node": "JS/TS repos", "docker": "compose stacks", "claude": "Claude Code CLI"}
# A grant on a bare interpreter or launcher prefix-matches any command it can run.
BROAD_COMMANDS = {"powershell", "pwsh", "cmd", "bash", "sh", "zsh", "npx", "bunx", "node", "python", "python3", "uv", "deno"}

def load_registry(path=REGISTRY):
    text = Path(path).read_text(encoding="utf-8")
    m = re.search(r"^## Registry\s*$.*?^```yaml\n(.*?)^```", text, re.S | re.M)
    if not m:
        sys.exit(f"no ```yaml block under '## Registry' in {path}")
    return yaml.safe_load(m.group(1))

def detect_env(reg, environ=os.environ, which=None):
    which = which or (lambda b: shutil.which(b) or find_bin(b))
    for name, env in reg["environments"].items():
        d = env.get("detect") or {}
        if any(v in environ for v in d.get("env", [])) or any(which(b) for b in d.get("bin", [])):
            return name
    return list(reg["environments"])[-1]  # last one is the manual, no-shell fallback

def check_tags(reg, tags):
    for key, value in tags.items():
        allowed = reg["task_tags"].get(key)
        if allowed is not None and value not in allowed:
            sys.exit(f"--{key} {value!r} is not one of {allowed}")

def route(reg, tags):
    tags = {**DEFAULT_TAGS, **{k: v for k, v in tags.items() if v}}
    check_tags(reg, tags)
    for rule in reg["routing"]:
        if all(tags.get(k) in vals for k, vals in rule["when"].items()):
            return {"tier": rule["tier"], "effort": rule["effort"], "pin": bool(rule.get("pin")), "tags": tags}
    sys.exit("no routing rule matched; the registry needs a catch-all rule with when: {}")

def model_for(reg, env, tier, effort):
    e = reg["environments"][env]
    efforts = e["efforts"]
    if effort not in efforts:  # clamp to what this environment accepts
        effort = efforts[-1] if _effort_rank(effort) > _effort_rank(efforts[-1]) else efforts[0]
    return e["tiers"][tier].replace("{effort}", effort), effort

def _effort_rank(effort):
    return ["low", "medium", "high", "xhigh", "max"].index(effort)

def delegable(reg, tags, files):
    d = reg["delegation"]
    risks = reg["task_tags"]["risk"]
    return tags["type"] in d["types"] and risks.index(tags["risk"]) <= risks.index(d["max_risk"]) and files >= d["min_files"]

def escalate(reg, rung):
    ladder = reg["ladder"]
    if rung not in ladder:
        sys.exit(f"{rung!r} is not on the ladder {ladder}")
    i = ladder.index(rung)
    return ladder[i + 1] if i + 1 < len(ladder) else None

# --- doctor ---------------------------------------------------------------

def find_bin(name):
    for d in (HOME / ".gemini" / "bin", HOME / ".local" / "bin"):
        for n in (f"{name}.exe", name):
            if (d / n).is_file():
                return str(d / n)
    return None

def run(cmd, timeout=30):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)

def risky_grants(allow):
    out = []
    for g in allow:
        m = re.fullmatch(r"command\((.+)\)", g.strip())
        if m and m.group(1).strip().lower() in BROAD_COMMANDS:
            out.append(g)
        elif g.startswith("write_file(") and re.search(r"\.env(\.[\w-]+)?\)$", g):
            out.append(g)
    return out

def agent_models(repo):
    """name -> model: from a repo's .claude/agents/*.md frontmatter; agents without a model are skipped."""
    out = {}
    for f in sorted(Path(repo, ".claude", "agents").glob("*.md")):
        head = f.read_text(encoding="utf-8").split("\n---", 1)[0]
        name, model = re.search(r"^name:\s*(\S+)", head, re.M), re.search(r"^model:\s*(\S+)", head, re.M)
        if name and model:
            out[name.group(1)] = model.group(1)
    return out

def agent_drift(reg, models):
    drift = []
    for name, model in models.items():
        have = next((t for k, t in MODEL_TIER.items() if k in model), None)
        want = reg["agents"].get(name)
        if not want:
            drift.append(f"{name}: not in the registry's agents list")
        elif have and want["tier"] != have:
            drift.append(f"{name}: model {model} ({have}), registry {want['tier']}")
    return drift

def tags_from_labels(reg, labels):
    tags = {}
    for label in labels:
        key, _, value = label.partition(":")
        if key in LABEL_COLORS and value in reg["task_tags"][key]:
            tags[key] = value
    return tags

def label_specs(reg):
    return [(f"{k}:{v}", color) for k, color in LABEL_COLORS.items() for v in reg["task_tags"][k]]

def gh_repo_args(repo):
    return ["--repo", repo] if repo else []

def say(level, name, detail):
    print(f"[{level}] {name}: {detail}")

def doctor(reg, repo="."):
    print(f"agent doctor · python {sys.version.split()[0]} · {sys.platform}")
    missing = 0
    for name, why in REQUIRED_BINS.items():
        ok = bool(shutil.which(name))
        missing += not ok
        say("ok" if ok else "MISS", name, why)
    for name, why in OPTIONAL_BINS.items():
        say("ok" if shutil.which(name) else "skip", name, why)
    say("ok", "environment", detect_env(reg))

    d = reg["delegation"]
    agy = shutil.which("agy") or find_bin("agy")
    delegate = None
    if not agy:
        say("skip", "agy", "Antigravity CLI not installed")
    else:
        code, usage = run([agy, "usage"])
        quota = re.findall(r"Gemini Models\s+(.+?)\s+(\d+)%", usage)
        if code != 0 or not quota:
            say("warn", "agy", "not signed in or quota unreadable; run `agy login`")
        elif any(int(p) < 10 for _, p in quota):
            say("warn", "agy", "Gemini quota under 10%; no delegation")
        elif d["model"] not in run([agy, "models"])[1]:
            say("warn", "agy", f"model {d['model']} not listed; update delegation.model in the registry")
        else:
            say("ok", "agy", ", ".join(f"{w} {p}%" for w, p in quota) + ("" if shutil.which("agy") else f" (not on PATH: {agy})"))
            cmd = "agy" if shutil.which("agy") else f'"{agy}"'
            delegate = f'{cmd} -p "<task>" --model {d["model"]} --output-format json --print-timeout 120s'

    cfg = HOME / ".gemini" / "config" / "config.json"
    if cfg.is_file():
        try:
            s = json.loads(cfg.read_text(encoding="utf-8")).get("userSettings", {})
            bad = risky_grants(s.get("globalPermissionGrants", {}).get("allow", []))
            say("warn" if bad else "ok", "agy grants", f"remove: {', '.join(bad)}" if bad else "no broad command or .env grants")
            if "EAGER" in str(s.get("autoExecutionPolicy", "")):
                say("warn", "agy auto-exec", "Antigravity IDE runs commands without review")
        except ValueError:
            say("warn", "agy grants", "config.json is not valid JSON")

    try:
        allow = json.loads((HOME / ".claude" / "settings.json").read_text(encoding="utf-8")).get("permissions", {}).get("allow", [])
    except (OSError, ValueError):
        allow = []
    if any(r.startswith(("Bash(agy -p", "PowerShell(agy -p")) for r in allow):
        say("ok", "claude allow", "agy -p allowed")
    elif agy:
        say("warn", "claude allow", "add Bash(agy -p:*) to ~/.claude/settings.json permissions.allow")

    models = agent_models(repo)
    drift = agent_drift(reg, models)
    if models:
        say("warn" if drift else "ok", f"agents in {Path(repo).resolve().name}", "; ".join(drift) if drift else f"{len(models)} match the registry")
    else:
        say("skip", "agents", f"no .claude/agents with a model: in {Path(repo).resolve()}")

    print(f"DELEGATE: {delegate}" if delegate else "DELEGATE: none; use a fast-tier Claude subagent for read-only work")
    return 1 if missing else 0

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("doctor")
    d.add_argument("--repo", default=".", help="repo whose .claude/agents to check; default: current folder")
    r = sub.add_parser("route")
    for key in DEFAULT_TAGS:
        r.add_argument(f"--{key}")
    r.add_argument("--status")
    r.add_argument("--issue", type=int, help="take tags from this GitHub issue's labels; flags still win")
    r.add_argument("--repo", help="owner/name for --issue; default: the current folder's repo")
    r.add_argument("--files", type=int, default=0, help="files the task reads; decides delegation")
    r.add_argument("--env", help="environment name; default: detected")
    r.add_argument("--json", action="store_true")
    e = sub.add_parser("escalate")
    e.add_argument("--from", dest="rung", required=True, help="tier/effort, e.g. default/medium")
    lb = sub.add_parser("labels")
    lb.add_argument("--repo", help="owner/name; default: the current folder's repo")
    lb.add_argument("--apply", action="store_true", help="create or update the labels with gh; default prints the commands")
    a = p.parse_args(argv)
    reg = load_registry()

    if a.cmd == "doctor":
        return doctor(reg, a.repo)
    if a.cmd == "escalate":
        nxt = escalate(reg, a.rung)
        print(nxt or "top of the ladder: stop and ask the owner")
        return 0
    if a.cmd == "labels":
        for name, color in label_specs(reg):
            cmd = ["gh", "label", "create", name, "--color", color, "--force", *gh_repo_args(a.repo)]
            if not a.apply:
                print(" ".join(cmd))
            elif run(cmd)[0] != 0:
                sys.exit(f"gh failed on {name}; check `gh auth status` and the repo")
        if a.apply:
            print(f"{len(label_specs(reg))} labels created or updated")
        return 0
    tags = {}
    if a.issue:
        code, out = run(["gh", "issue", "view", str(a.issue), "--json", "labels", "-q", ".labels[].name", *gh_repo_args(a.repo)])
        if code != 0:
            sys.exit(f"gh issue view {a.issue} failed: {out.strip()}")
        tags = tags_from_labels(reg, out.splitlines())
    tags.update({k: getattr(a, k) for k in (*DEFAULT_TAGS, "status") if getattr(a, k)})
    res = route(reg, tags)
    env = a.env or detect_env(reg)
    if env not in reg["environments"]:
        sys.exit(f"--env {env!r} is not one of {list(reg['environments'])}")
    model, effort = model_for(reg, env, res["tier"], res["effort"])
    res.update(env=env, model=model, effort=effort, next=escalate(reg, f"{res['tier']}/{res['effort']}"),
               delegate=delegable(reg, res["tags"], a.files))
    if a.json:
        print(json.dumps(res))
    else:
        print(f"{res['tier']}/{effort} → {model} ({env}){' · pinned' if res['pin'] else ''}")
        print(f"escalate to: {res['next'] or 'owner'}")
        if res["delegate"]:
            print(f"may delegate read-only to {reg['delegation']['env']} ({reg['delegation']['model']})")
    return 0

if __name__ == "__main__":
    sys.exit(main())
