# /// script
# requires-python = ">=3.9"
# dependencies = ["pyyaml>=6.0"]
# ///
"""Pick a model and effort for an agent task, escalate it, and check this machine.

Reads the ```yaml block under `## Registry` in the registry page: $AGENT_ROUTE_REGISTRY if set,
else `90 System/Agent models.md` (a knowledge-base page), else `AGENT_MODELS.md` of this checkout.
Per user: ~/.config/agent-kit/local.yaml (or $AGENT_KIT_LOCAL) with `providers:` (the ones you can use,
in order of preference), `harness:` (default tool) and `accept:` (doctor warnings you decided to live with,
by check name, e.g. "agy auto-exec": shown as [accepted], not counted). Per repo: .agents/project.yaml with `egress:`.
  agent-route doctor [--repo .]
  agent-route route --type feature --size M --complexity medium --risk low [--files 4] [--harness opencode]
                    [--egress private] [--json]
  agent-route route --issue 42 [--repo owner/name]      # tags from the issue's GitHub labels
  agent-route escalate --from default/medium
  agent-route labels [--repo owner/name] [--apply]       # GitHub labels for the task tags; dry run by default
  agent-route adopt [--repo .] [--egress open] [--gate] [--write]  # kit rules, project.yaml, lock (+ local gate, CI seed); dry run by default
  agent-route init  ...                                  # same as adopt, for a new repo
  agent-route check --level essential|heavy|deep [--repo .]
  agent-route stats [--days 30] [--json]                 # how routing went: escalation rate, catch-all share, tiers
route and escalate append one line to ~/.local/state/agent-kit/routes.jsonl ($AGENT_KIT_STATE; AGENT_KIT_NO_LOG=1 turns it off):
tags, tier, harness, provider and the repo folder name, never task text.
`agent-route` is the shim from scripts/install/install-agent-route.*; without it:
  uv run scripts/tools/agent_route.py <command>
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]  # checkout root
REGISTRY = Path(
    os.environ.get("AGENT_ROUTE_REGISTRY")
    or next((p for p in (ROOT / "90 System" / "Agent models.md", ROOT / "AGENT_MODELS.md") if p.is_file()), ROOT / "AGENT_MODELS.md")
)
HOME = Path.home()
STATE = Path(os.environ.get("AGENT_KIT_STATE") or HOME / ".local" / "state" / "agent-kit" / "routes.jsonl")
LOCAL = Path(os.environ.get("AGENT_KIT_LOCAL") or HOME / ".config" / "agent-kit" / "local.yaml")
DEFAULT_TAGS = {"type": "edit", "size": "M", "complexity": "medium", "risk": "low"}
MODEL_TIER = {"haiku": "fast", "sonnet": "default", "opus": "heavy"}  # matched as substrings of an agent's model:
LABEL_COLORS = {"type": "1d76db", "size": "5319e7", "complexity": "fbca04", "risk": "d93f0b"}  # status = issue state
REQUIRED_BINS = {"git": "version control", "uv": "runs the router"}
OPTIONAL_BINS = {"gh": "pull requests and CI", "node": "JS/TS repos", "docker": "compose stacks", "claude": "Claude Code CLI"}
# A grant on a bare interpreter or launcher prefix-matches any command it can run.
KIT_RULES = ROOT / "scripts" / "kit" / "agent-kit-rules.tmpl"
RULES_PATH = ".agents/rules/agent-kit.md"
IMPORT = "@" + RULES_PATH
GATE_PATH = ".agents/gate.py"
KIT_FILES = {RULES_PATH: KIT_RULES, GATE_PATH: ROOT / "scripts" / "kit" / "gate.py"}  # kit-owned, locked by sha
CI_PATH = ".github/workflows/agent-kit.yml"  # seeded once by adopt --gate, then the repo's own
KIT_CI = ROOT / "scripts" / "kit" / "agent-kit-ci.yml.tmpl"
LEVELS = ("essential", "heavy", "deep")
BROAD_COMMANDS = {"powershell", "pwsh", "cmd", "bash", "sh", "zsh", "npx", "bunx", "node", "python", "python3", "uv", "deno"}

def load_registry(path=REGISTRY):
    text = Path(path).read_text(encoding="utf-8")
    m = re.search(r"^## Registry\s*$.*?^```yaml\n(.*?)^```", text, re.S | re.M)
    if not m:
        sys.exit(f"no ```yaml block under '## Registry' in {path}")
    return yaml.safe_load(m.group(1))

def load_yaml(path):
    try:
        return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except OSError:
        return {}

def detect_harness(reg, environ=os.environ, which=None):
    """A harness's env marker beats any binary on PATH: several tools can be installed at once."""
    which = which or (lambda b: shutil.which(b) or find_bin(b))
    hs = reg["harnesses"]
    for key, found in (("env", lambda v: v in environ), ("bin", which)):
        for name, h in hs.items():
            if any(found(v) for v in (h.get("detect") or {}).get(key, [])):
                return name
    return list(hs)[-1]  # last one is the manual, no-shell fallback

def repo_egress(reg, repo="."):
    """(class, set_in_repo): from .agents/project.yaml, else the registry default."""
    value = load_yaml(Path(repo, ".agents", "project.yaml")).get("egress")
    if value and value not in reg["egress"]:
        sys.exit(f"egress {value!r} in .agents/project.yaml is not one of {list(reg['egress'])}")
    return (value, True) if value else (reg["default_egress"], False)

def allowed(reg, provider, egress):
    return reg["providers"][provider]["data_policy"] in reg["egress"][egress]

def has_access(reg, provider, environ=os.environ, harness=None):
    """No key_env, or the harness signs in to it (a subscription): access comes from the tool's own login."""
    key = reg["providers"][provider].get("key_env")
    signed = harness and provider in reg["harnesses"][harness].get("signs_in", [])
    return not key or signed or key in environ

def check_tags(reg, tags):
    for key, value in tags.items():
        allowed = reg["task_tags"].get(key)
        if allowed is not None and value not in allowed:
            sys.exit(f"--{key} {value!r} is not one of {allowed}")

def route(reg, tags):
    tags = {**DEFAULT_TAGS, **{k: v for k, v in tags.items() if v}}
    check_tags(reg, tags)
    for i, rule in enumerate(reg["routing"]):
        if all(tags.get(k) in vals for k, vals in rule["when"].items()):
            return {"tier": rule["tier"], "effort": rule["effort"], "pin": bool(rule.get("pin")), "tags": tags,
                    "rule": i, "catch_all": not rule["when"]}
    sys.exit("no routing rule matched; the registry needs a catch-all rule with when: {}")

def model_for(reg, provider, tier, effort):
    prov, rank = reg["providers"][provider], reg["efforts"].index
    efforts = prov["efforts"]
    if effort not in efforts:  # clamp to what this provider accepts
        effort = efforts[-1] if rank(effort) > rank(efforts[-1]) else efforts[0]
    return prov["tiers"][tier].replace("{effort}", effort), effort

def pick(reg, harness, tier, effort, egress, prefer=(), environ=os.environ):
    """First provider of the harness that the egress class allows, that this user can reach and that has the tier.
    `prefer` (local.yaml providers) narrows and orders the harness's list."""
    h = reg["harnesses"][harness]
    order = [p for p in prefer if p in h["providers"]] if prefer else h["providers"]
    why = []
    for p in order:
        if not allowed(reg, p, egress):
            why.append(f"{p}: {reg['providers'][p]['data_policy']} data policy not allowed for {egress} code")
        elif not has_access(reg, p, environ, harness):
            why.append(f"{p}: {reg['providers'][p]['key_env']} is not set")
        elif tier not in reg["providers"][p]["tiers"]:
            why.append(f"{p}: no {tier} model")
        else:
            model, eff = model_for(reg, p, tier, effort)
            cmd = h.get("launch")
            launch = cmd.format(provider=p, model=model, effort=eff) if cmd else None
            return {"provider": p, "model": model, "effort": eff, "launch": launch}
    sys.exit(f"no provider for {tier}/{effort} on {harness} ({egress} code): " + "; ".join(why or [f"none of {h['providers']} in your local.yaml"]))

def delegable(reg, tags, files, egress):
    d = reg["delegation"]
    risks = reg["task_tags"]["risk"]
    files = files or (d["min_files"] if tags.get("size") in ("M", "L") else 0)  # no --files: M and L mean "a few files" or more
    return (tags["type"] in d["types"] and risks.index(tags["risk"]) <= risks.index(d["max_risk"])
            and files >= d["min_files"] and allowed(reg, d["provider"], egress))

def subtask_hint(reg, tags, egress):
    """A task that may not delegate can still have read-only parts that may; say so when this repo allows delegation."""
    d = reg["delegation"]
    if tags["type"] in d["types"] or not allowed(reg, d["provider"], egress):
        return None
    return (f"read-only parts ({', '.join(d['types'])}) may still delegate: route each on its own, e.g. "
            f"--type {d['types'][1]} --size M --complexity low --risk low --files N")

def escalate(reg, rung):
    ladder = reg["ladder"]
    if rung not in ladder:
        sys.exit(f"{rung!r} is not on the ladder {ladder}")
    i = ladder.index(rung)
    return ladder[i + 1] if i + 1 < len(ladder) else None

# --- usage log ------------------------------------------------------------

def log_event(event, path=None):
    if os.environ.get("AGENT_KIT_NO_LOG"):
        return
    code, top = run(["git", "rev-parse", "--show-toplevel"])
    event = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "repo": Path(top.strip()).name if code == 0 else Path.cwd().name, **event}
    try:
        path = Path(path or STATE)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(event) + "\n")
    except OSError:
        pass  # the log is a convenience; routing never fails because of it

def read_events(path=None):
    try:
        lines = Path(path or STATE).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out

def stats(events, days=30, now=None):
    """Shares are None when there were no routes: no data is not the same as zero."""
    since = (now or datetime.now(timezone.utc)) - timedelta(days=days)
    recent = [e for e in events if datetime.fromisoformat(e["ts"]) >= since]
    routes = [e for e in recent if e.get("kind") == "route"]
    escal = [e for e in recent if e.get("kind") == "escalate"]
    n = len(routes)
    share = (lambda k: round(sum(1 for e in routes if k(e)) / n, 2) if n else None)
    tiers, repos, rungs = {}, {}, {}
    for e in routes:
        tiers[e["tier"]] = tiers.get(e["tier"], 0) + 1
        repos[e["repo"]] = repos.get(e["repo"], 0) + 1
    for e in escal:
        rungs[e["from"]] = rungs.get(e["from"], 0) + 1
    return {"days": days, "routes": n, "escalations": len(escal),
            "escalation_rate": round(len(escal) / n, 2) if n else None,
            "catch_all_share": share(lambda e: e.get("catch_all")), "heavy_share": share(lambda e: e["tier"] == "heavy"),
            "tiers": tiers, "repos": repos, "escalated_from": dict(sorted(rungs.items(), key=lambda kv: -kv[1]))}

# --- project kit ----------------------------------------------------------

def sha(text):
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()[:16]

def read(path):
    with open(path, encoding="utf-8", newline="") as f:  # keep the file's own line endings
        return f.read()

def write(path, text):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)

def detect_checks(repo):
    """Propose check commands from what the repo already has; the owner edits project.yaml afterwards."""
    root = Path(repo)
    make = set(re.findall(r"^([a-z][\w-]*):", read(root / "Makefile"), re.M)) if (root / "Makefile").is_file() else set()
    pkg = json.loads(read(root / "package.json")).get("scripts", {}) if (root / "package.json").is_file() else {}
    pm = next((m for f, m in (("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"), ("bun.lock", "bun"), ("bun.lockb", "bun"))
               if (root / f).is_file()), "npm")
    py = read(root / "pyproject.toml") if (root / "pyproject.toml").is_file() else ""
    essential, heavy = [], []
    for t in ("lint", "typecheck", "test"):
        if t in make:
            essential.append(f"make {t}")
        elif t in pkg:
            essential.append(f"{pm} run {t}")
    if py and not make:
        run = "uv run python -m" if (root / "uv.lock").is_file() else "python -m"  # uv script shims break on non-ASCII paths
        essential += [f"{run} {cmd}" for tool, cmd in (("ruff", "ruff check ."), ("mypy", "mypy"), ("pytest", "pytest -q")) if tool in py]
    if (root / "Cargo.toml").is_file():
        essential += ["cargo clippy -- -D warnings", "cargo test"]
    if (root / "go.mod").is_file():
        essential += ["go vet ./...", "go test ./..."]
    if (root / "scripts" / "check.sh").is_file():
        heavy.append("sh scripts/check.sh")
    elif "check" in make:
        heavy.append("make check")
    elif "check" in pkg:
        heavy.append(f"{pm} run check")
    return {"essential": essential, "heavy": heavy, "deep": []}

def project_seed(egress, checks):
    def block(level, why):
        cmds = checks[level]
        return f"  {level}:{' []' if not cmds else ''}   # {why}\n" + "".join(f"    - {json.dumps(c)}\n" for c in cmds)
    return ("# Read by agent-route (agent-kit). Owned by this repo: edit freely; `agent-route adopt` never overwrites it.\n"
            f"egress: {egress}   # open | private | personal: which model providers may see this repo's code\n"
            "checks:\n"
            + block("essential", "before each commit and in CI")
            + block("heavy", "before each push, on this machine")
            + block("deep", "on request or manual CI dispatch"))

def adopt_plan(reg, repo, egress=None, force=False, gate=False):
    """(actions, problems): files to create or update. Nothing here writes.
    `gate` adds the local gate (.agents/gate.py, kit-owned) and seeds the CI workflow (repo-owned)."""
    root, actions, problems = Path(repo), [], []
    lock_path = root / ".agents" / "kit.lock"
    lock = json.loads(read(lock_path)) if lock_path.is_file() else {}
    managed = [RULES_PATH] + ([GATE_PATH] if gate or GATE_PATH in lock.get("files", {}) else [])
    for rel in managed:
        text, dst, locked = read(KIT_FILES[rel]), root / rel, lock.get("files", {}).get(rel)
        if not dst.is_file():
            actions.append(("create", rel, text))
        elif sha(read(dst)) != sha(text):
            if locked and sha(read(dst)) != locked and not force:
                problems.append(f"{rel} was edited in this repo; move the change into the kit, or rerun with --force to replace it")
            else:
                actions.append(("update", rel, text))
    if gate and not (root / CI_PATH).is_file():
        actions.append(("create", CI_PATH, read(KIT_CI)))
    project = root / ".agents" / "project.yaml"
    if not project.is_file():
        egress = egress or reg["default_egress"]
        if egress not in reg["egress"]:
            sys.exit(f"--egress {egress!r} is not one of {list(reg['egress'])}")
        actions.append(("create", ".agents/project.yaml", project_seed(egress, detect_checks(root))))
    elif egress and repo_egress(reg, root)[0] != egress:
        problems.append(f".agents/project.yaml already sets egress {repo_egress(reg, root)[0]}; edit it there")
    agents = root / "AGENTS.md"
    if not agents.is_file():
        actions.append(("create", "AGENTS.md", f"# Agent instructions\n\nRules shared by every repo that uses the agent kit:\n\n{IMPORT}\n"))
    else:
        text = read(agents)
        if IMPORT not in text:
            nl = "\r\n" if "\r\n" in text else "\n"
            lines = text.splitlines(keepends=True)
            last = max((i for i, ln in enumerate(lines) if ln.startswith("@.agents/rules/")), default=None)
            if last is not None:  # next to the repo's other rule imports
                lines.insert(last + 1, IMPORT + nl)
                new = "".join(lines)
            else:
                new = text.rstrip("\r\n") + nl + nl + "## Agent kit" + nl + nl + "Rules shared by every repo that uses the agent kit:" + nl + nl + IMPORT + nl
            actions.append(("update", "AGENTS.md", new))
    want = {"version": reg["version"], "files": {rel: sha(read(KIT_FILES[rel])) for rel in managed}}
    if lock != want and not problems:
        actions.append(("update" if lock else "create", ".agents/kit.lock", json.dumps(want, indent=2) + "\n"))
    return actions, problems

def kit_state(repo):
    """Problems with this repo's kit files, for doctor."""
    root = Path(repo)
    if not (root / ".agents" / "kit.lock").is_file():
        return ["not adopted: run `agent-route adopt` here"]
    out, lock = [], json.loads(read(root / ".agents" / "kit.lock"))
    for rel in [RULES_PATH, *(r for r in lock["files"] if r != RULES_PATH and r in KIT_FILES)]:
        dst = root / rel
        if not dst.is_file():
            out.append(f"{rel} missing")
        elif sha(read(dst)) != lock["files"].get(rel):
            out.append(f"{rel} edited in this repo")
        elif lock["files"].get(rel) != sha(read(KIT_FILES[rel])):
            out.append(f"kit {'rules' if rel == RULES_PATH else 'gate'} changed: run `agent-route adopt --write`")
    if not (root / ".agents" / "project.yaml").is_file():
        out.append(".agents/project.yaml missing")
    if IMPORT not in (read(root / "AGENTS.md") if (root / "AGENTS.md").is_file() else ""):
        out.append(f"AGENTS.md does not import {RULES_PATH}")
    return out

def run_checks(repo, level):
    cmds = (load_yaml(Path(repo, ".agents", "project.yaml")).get("checks") or {}).get(level) or []
    if not cmds:
        print(f"no {level} checks in .agents/project.yaml")
        return 0
    for cmd in cmds:
        print(f"$ {cmd}", flush=True)
        code = subprocess.run(cmd, shell=True, cwd=repo).returncode  # commands come from the repo's own committed file
        if code:
            print(f"FAILED ({code}): {cmd}")
            return code
    print(f"{len(cmds)} {level} check(s) passed")
    return 0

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

def version_of(binary):
    code, out = run([binary, "--version"])
    m = re.search(r"\d+(?:\.\d+)+", out) if code == 0 else None
    return m.group(0) if m else None

def version_status(found, tested):
    """ok | untested | newer | older | unreadable: a version the adapter was not checked against is never assumed to work."""
    if not tested:
        return "untested"
    if not found:
        return "unreadable"
    f, t = (tuple(int(x) for x in v.split(".")) for v in (found, tested))
    return "ok" if f == t else "newer" if f > t else "older"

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

ACCEPTED = set()  # check names from local.yaml `accept:`; filled by doctor

def say(level, name, detail):
    if level == "warn" and name in ACCEPTED:
        level, detail = "accepted", f"{detail} (risk accepted in local.yaml)"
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
    local = load_yaml(LOCAL)
    ACCEPTED.clear()
    ACCEPTED.update(local.get("accept") or [])
    say("ok" if local else "skip", "local.yaml", str(LOCAL) if local else f"none at {LOCAL}; every provider in the registry is a candidate")
    say("ok", "harness", local.get("harness") or detect_harness(reg))
    for name, h in reg["harnesses"].items():
        binary = next((b for b in (shutil.which(x) or find_bin(x) for x in (h.get("detect") or {}).get("bin", [])) if b), None)
        if not binary:
            continue
        found = version_of(binary)
        st = version_status(found, h.get("tested"))
        detail = f"{found or '?'}" + ("" if st == "ok" else f" ({st}; adapter checked on {h.get('tested') or 'no version'}: verify its flags with --help)")
        say("ok" if st == "ok" else "warn", f"harness {name}", detail)
    for name, prov in reg["providers"].items():
        if local.get("providers") and name not in local["providers"]:
            continue
        reach = has_access(reg, name)
        signed = [h for h, v in reg["harnesses"].items() if name in v.get("signs_in", [])]
        say("ok" if reach else "skip", f"provider {name}", f"{prov['data_policy']}" + ("" if reach else
            f"; {prov['key_env']} not set" + (f" (reachable through {', '.join(signed)} sign-in)" if signed else "")))
        if reach and prov.get("requires"):
            say("note", f"provider {name}", f"requires {prov['requires']} (not checkable from here)")
    egress, explicit = repo_egress(reg, repo)
    say("ok" if explicit else "warn", "egress", egress if explicit else f"{egress} (default; set egress: in .agents/project.yaml)")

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

    kit = kit_state(repo)
    level = "skip" if kit and kit[0].startswith("not adopted") else "warn" if kit else "ok"
    say(level, "kit", "; ".join(kit) if kit else "rules, project.yaml and lock up to date")
    models = agent_models(repo)
    drift = agent_drift(reg, models)
    if models:
        say("warn" if drift else "ok", f"agents in {Path(repo).resolve().name}", "; ".join(drift) if drift else f"{len(models)} match the registry")
    else:
        say("skip", "agents", f"no .claude/agents with a model: in {Path(repo).resolve()}")

    if delegate and not allowed(reg, d["provider"], egress):
        say("skip", "delegation", f"{d['provider']} is not allowed for {egress} code")
        delegate = None
    print(f'DELEGATE (only when a route says "may delegate"): {delegate}' if delegate
          else "DELEGATE: none; use a fast-tier subagent for read-only work")
    return 1 if missing else 0

# --- onboard (a person's machine) and protect (a GitHub repo) -------------

GLOBAL_RULES = {"claude": ".claude/CLAUDE.md", "gemini": ".gemini/GEMINI.md", "codex": ".codex/AGENTS.md"}
POINTER = """
## Agent kit
Before multi-step work, pick the model and effort for the task: `agent-route route --type … --size … --complexity … --risk …`
(or `--issue <n>`), and `agent-route escalate --from <tier>/<effort>` when it gets stuck. `agent-route doctor` once per session.
Registry and terms: {registry}. In a repo with `.agents/project.yaml`, keep code inside its `egress` class and run its checks.
"""

def onboard_plan(reg, home=HOME, which=shutil.which, environ=os.environ):
    """(actions, notes): what a new machine needs. Actions are (verb, path, text); nothing here writes."""
    actions, notes = [], []
    for name, why in REQUIRED_BINS.items():
        notes.append(("ok" if which(name) else "MISS", name, why))
    local = Path(environ.get("AGENT_KIT_LOCAL") or home / ".config" / "agent-kit" / "local.yaml")
    if not local.is_file():
        reach = [n for n in reg["providers"] if has_access(reg, n, environ, detect_harness(reg, environ, which))]
        actions.append(("create", str(local),
                        "# agent-kit settings for this machine only (agent-route onboard). Edit freely.\n"
                        f"harness: {detect_harness(reg, environ, which)}   # the agent tool you use most: {', '.join(reg['harnesses'])}\n"
                        f"providers: {json.dumps(reach)}   # the ones you can use, in order of preference\n"))
    pointer = POINTER.format(registry=REGISTRY)
    for tool, rel in GLOBAL_RULES.items():
        path = home / rel
        if not path.parent.is_dir():
            continue  # tool not set up on this machine
        text = read(path) if path.is_file() else ""
        if "agent-route" not in text:
            actions.append(("append" if text else "create", str(path), pointer))
    if not which("agent-route"):
        script = "powershell -ExecutionPolicy Bypass -File scripts\\install\\install-agent-route.ps1" if os.name == "nt" else "sh scripts/install/install-agent-route.sh"
        notes.append(("todo", "PATH", f"`agent-route` is not on PATH: from {ROOT} run {script}"))
    if (ROOT / "AGENT_MODELS.md").is_file():  # a kit clone; the owner's own copy is indexed from their notes
        gbrain = which("gbrain")
        if not gbrain:
            notes.append(("skip", "gbrain", "not installed; agents read AGENT_MODELS.md directly"))
        elif str(ROOT) in run([gbrain, "sources", "list"])[1]:
            notes.append(("ok", "gbrain", "this kit clone is a source"))
        else:
            notes.append(("todo", "gbrain", f'index the kit in your own gbrain: gbrain sources add agent-kit "{ROOT}"'))
    return actions, notes

def apply_actions(actions):
    for verb, path, text in actions:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a" if verb == "append" else "w", encoding="utf-8", newline="\n") as f:
            f.write(text)

def codeowners_seed(owners):
    return ("# Who reviews what (agent-route protect). Owned by this repo: edit freely.\n"
            "# Agent settings and CI change how every agent and check here behaves.\n"
            f"* {' '.join(owners)}\n.agents/ {' '.join(owners)}\n.github/ {' '.join(owners)}\n")

def protection(repo_root, reviews=1):
    """Branch protection for the base branch: PRs only, code-owner review, no force pushes or deletions.
    With the kit's gate workflow, its `essential` job is a required check. Admins are not enforced, so a
    sole maintainer can still merge (gh pr merge --admin) until a second reviewer joins."""
    gate = Path(repo_root, CI_PATH).is_file()
    return {"required_status_checks": {"strict": False, "contexts": ["essential"]} if gate else None,
            "enforce_admins": False,
            "required_pull_request_reviews": {"required_approving_review_count": reviews,
                                              "require_code_owner_reviews": True, "dismiss_stale_reviews": True},
            "restrictions": None, "allow_force_pushes": False, "allow_deletions": False,
            "required_conversation_resolution": True}

def merge_protection(current, ours):
    """A branch already protected keeps everything it requires: its checks, a higher review count, enforced
    admins, restrictions and other locks. Ours only adds to it. `current` is GET .../protection, or None."""
    if not current:
        return ours
    out = json.loads(json.dumps(ours))
    on = lambda key: bool((current.get(key) or {}).get("enabled"))  # noqa: E731
    checks = current.get("required_status_checks") or {}
    contexts = sorted(set(checks.get("contexts") or []) | set((out["required_status_checks"] or {}).get("contexts") or []))
    if contexts:
        out["required_status_checks"] = {"strict": bool(checks.get("strict")), "contexts": contexts}
    reviews = current.get("required_pull_request_reviews") or {}
    mine = out["required_pull_request_reviews"]
    mine["required_approving_review_count"] = max(mine["required_approving_review_count"], reviews.get("required_approving_review_count") or 0)
    for key in ("require_code_owner_reviews", "dismiss_stale_reviews", "require_last_push_approval"):
        mine[key] = mine.get(key, False) or bool(reviews.get(key))
    out["enforce_admins"] = on("enforce_admins")
    r = current.get("restrictions")
    if r:
        out["restrictions"] = {"users": [u["login"] for u in r.get("users", [])], "teams": [t["slug"] for t in r.get("teams", [])],
                               "apps": [a["slug"] for a in r.get("apps", [])]}
    for key in ("required_linear_history", "block_creations", "lock_branch", "allow_fork_syncing"):
        if on(key):
            out[key] = True
    return out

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
    r.add_argument("--harness", help="tool the agent runs in; default: local.yaml, else detected")
    r.add_argument("--egress", help="data class of the code; default: .agents/project.yaml, else the registry default")
    r.add_argument("--json", action="store_true")
    e = sub.add_parser("escalate")
    e.add_argument("--from", dest="rung", required=True, help="tier/effort, e.g. default/medium")
    lb = sub.add_parser("labels")
    lb.add_argument("--repo", help="owner/name; default: the current folder's repo")
    lb.add_argument("--apply", action="store_true", help="create or update the labels with gh; default prints the commands")
    for name in ("adopt", "init"):
        ad = sub.add_parser(name)
        ad.add_argument("--repo", default=".")
        ad.add_argument("--egress", help="class for a new .agents/project.yaml; default: the registry default")
        ad.add_argument("--write", action="store_true", help="apply; default prints what would change")
        ad.add_argument("--force", action="store_true", help="replace a kit file edited in the repo")
        ad.add_argument("--gate", action="store_true", help="add the local gate (.agents/gate.py) and seed the CI workflow")
    stp = sub.add_parser("stats")
    stp.add_argument("--days", type=int, default=30)
    stp.add_argument("--json", action="store_true")
    ob = sub.add_parser("onboard")
    ob.add_argument("--write", action="store_true", help="create local.yaml and add the pointer to each tool's global rules")
    pr = sub.add_parser("protect")
    pr.add_argument("--repo", default=".", help="local checkout; default: current folder")
    pr.add_argument("--github", help="owner/name; default: the checkout's GitHub repo")
    pr.add_argument("--branch", help="default: base in .agents/project.yaml, else the GitHub default branch")
    pr.add_argument("--owners", nargs="+", help="CODEOWNERS entries (@user or @org/team); default: your gh login")
    pr.add_argument("--apply", action="store_true", help="write CODEOWNERS and set the protection; default prints both")
    ck = sub.add_parser("check")
    ck.add_argument("--level", choices=LEVELS, required=True)
    ck.add_argument("--repo", default=".")
    a = p.parse_args(argv)
    reg = load_registry()

    if a.cmd == "doctor":
        return doctor(reg, a.repo)
    if a.cmd == "onboard":
        actions, notes = onboard_plan(reg)
        for level, name, detail in notes:
            say(level, name, detail)
        for verb, path, _ in actions:
            say("write" if a.write else "todo", verb, path)
        if a.write:
            apply_actions(actions)
        if actions and not a.write:
            print("dry run: rerun with --write to apply")
        print()
        return doctor(reg, ".")
    if a.cmd == "protect":
        gh_args = gh_repo_args(a.github)
        code, info = run(["gh", "repo", "view", *gh_args, "--json", "nameWithOwner,defaultBranchRef,visibility"])
        if code:
            sys.exit(f"gh repo view failed: {info.strip()}")
        info = json.loads(info)
        name = info["nameWithOwner"]
        branch = a.branch or load_yaml(Path(a.repo, ".agents", "project.yaml")).get("base") or info["defaultBranchRef"]["name"]
        owners = a.owners or ["@" + run(["gh", "api", "user", "-q", ".login"])[1].strip()]
        co = next((Path(a.repo, d, "CODEOWNERS") for d in (".github", ".", "docs") if Path(a.repo, d, "CODEOWNERS").is_file()), None)
        if co:
            say("ok", "CODEOWNERS", f"{co} exists; left as it is")
        elif a.apply:
            write(Path(a.repo, ".github", "CODEOWNERS"), codeowners_seed(owners))
            say("write", "CODEOWNERS", ".github/CODEOWNERS: commit it")
        else:
            say("todo", "CODEOWNERS", ".github/CODEOWNERS:\n" + codeowners_seed(owners))
        code, current = run(["gh", "api", f"repos/{name}/branches/{branch}/protection"])
        current = json.loads(current) if code == 0 else None
        want = merge_protection(current, protection(a.repo))
        body = json.dumps(want)
        say("note", f"{name}@{branch}", "protected now: --apply keeps what it requires and adds the kit's rules" if current else "not protected now")
        if not a.apply:
            print(f"gh api -X PUT repos/{name}/branches/{branch}/protection --input - <<'EOF'\n{json.dumps(want, indent=2)}\nEOF")
            print("dry run: rerun with --apply to set it")
            return 0
        r = subprocess.run(["gh", "api", "-X", "PUT", f"repos/{name}/branches/{branch}/protection", "--input", "-"],
                           input=body, capture_output=True, text=True, encoding="utf-8")
        if r.returncode:
            plan_limit = "Upgrade to GitHub Pro" in r.stdout + r.stderr or "403" in r.stderr
            sys.exit(f"protection not set ({info['visibility'].lower()} repo): " + (
                "this plan has no branch protection for private repos; the local gate and CODEOWNERS still apply" if plan_limit else r.stderr.strip()))
        say("ok", f"{name}@{branch}", "protected: PRs only, code-owner review, no force pushes" + (", essential check required" if Path(a.repo, CI_PATH).is_file() else ""))
        return 0
    if a.cmd == "check":
        return run_checks(a.repo, a.level)
    if a.cmd in ("adopt", "init"):
        if a.cmd == "init":
            Path(a.repo).mkdir(parents=True, exist_ok=True)
        actions, problems = adopt_plan(reg, a.repo, a.egress, a.force, a.gate)
        for msg in problems:
            print(f"[stop] {msg}")
        for verb, rel, text in actions:
            print(f"[{verb}] {rel}")
            if rel.endswith("project.yaml") and not a.write:
                print("".join(f"    {ln}" for ln in text.splitlines(keepends=True)))
            if a.write and not problems:
                write(Path(a.repo, rel), text)
        if a.write and not problems and any(rel == GATE_PATH for _, rel, _ in actions):
            print("next: commit, then `python .agents/gate.py install-hook` on each machine (or `uv run .agents/gate.py install-hook`)")
        if not actions and not problems:
            print("up to date")
        elif not a.write:
            print("dry run: rerun with --write to apply")
        return 1 if problems else 0
    if a.cmd == "escalate":
        nxt = escalate(reg, a.rung)
        log_event({"kind": "escalate", "from": a.rung, "to": nxt})
        print(nxt or "top of the ladder: stop and ask the owner")
        return 0
    if a.cmd == "stats":
        st = stats(read_events(), a.days)
        if a.json:
            print(json.dumps(st))
            return 0
        if not st["routes"]:
            print(f"no routes logged in {a.days} days ({STATE})")
            return 0
        print(f"{st['routes']} routes, {st['escalations']} escalations in {a.days} days · escalation rate {st['escalation_rate']}"
              f" · catch-all {st['catch_all_share']} · heavy {st['heavy_share']}")
        print("tiers: " + ", ".join(f"{k} {v}" for k, v in st["tiers"].items()))
        print("repos: " + ", ".join(f"{k} {v}" for k, v in st["repos"].items()))
        if st["escalated_from"]:
            print("escalated from: " + ", ".join(f"{k} {v}" for k, v in st["escalated_from"].items()))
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
    local = load_yaml(LOCAL)
    harness = a.harness or local.get("harness") or detect_harness(reg)
    if harness not in reg["harnesses"]:
        sys.exit(f"harness {harness!r} is not one of {list(reg['harnesses'])}")
    egress = a.egress or repo_egress(reg)[0]
    if egress not in reg["egress"]:
        sys.exit(f"--egress {egress!r} is not one of {list(reg['egress'])}")
    res.update(harness=harness, egress=egress, **pick(reg, harness, res["tier"], res["effort"], egress, local.get("providers") or ()),
               next=escalate(reg, f"{res['tier']}/{res['effort']}"), delegate=delegable(reg, res["tags"], a.files, egress))
    log_event({"kind": "route", "tags": res["tags"], "tier": res["tier"], "effort": res["effort"], "rule": res["rule"],
               "catch_all": res["catch_all"], "harness": harness, "provider": res["provider"]})
    if a.json:
        print(json.dumps(res))
    else:
        print(f"{res['tier']}/{res['effort']} → {res['model']} via {res['provider']} on {harness} ({egress}){' · pinned' if res['pin'] else ''}")
        if res["launch"]:
            print(f"launch: {res['launch']}")
        print(f"escalate to: {res['next'] or 'owner'}")
        if res["delegate"]:
            d = reg["delegation"]
            print(f"may delegate read-only to {d['harness']} ({d['model']})")
        elif hint := subtask_hint(reg, res["tags"], egress):
            print(hint)
    return 0

if __name__ == "__main__":
    sys.exit(main())
