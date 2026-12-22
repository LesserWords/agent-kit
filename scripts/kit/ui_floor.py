# /// script
# requires-python = ">=3.10"
# dependencies = ["playwright>=1.49", "axe-playwright-python>=0.1.4", "pyyaml>=6.0"]
# ///
"""Floor check for interfaces: the measured part of the `ui-quality` definition of done.

Opens each page of `.agents/ui.yaml` in a real browser at 375 and 1280 px, in light and dark, and reports:
sideways scroll of the page, accessibility violations (axe-core, WCAG 2 A and AA plus 2.2 AA), console errors,
requests to other hosts, a missing or repeated `h1` or `main`, and a body node count over the budget. A page
that does not load, or never goes quiet on the network within 30 s, is reported as `load`.
It fails on a finding that is not in the baseline, and on a baseline line that no longer fails. `load` is never
accepted as known. It gives no
score and compares no pixels: the screenshots it saves are evidence for the reviewer.

  uv run scripts/kit/ui_floor.py [--config .agents/ui.yaml] [--shots DIR]
  uv run scripts/kit/ui_floor.py --update-baseline --reason "why the new lines are accepted for now"

`.agents/ui.yaml`:
  base: http://127.0.0.1:3000        # the server must already be up
  pages: {home: /, board: /board}
  budget: {nodes: 1400}              # optional
  settle_ms: 1000                    # optional: wait after the network is idle
  baseline: ui-baseline.txt          # optional, beside the config file; `page|width|scheme|rule  # reason` per line
  channel: msedge                    # optional: msedge, chrome, or chromium for Playwright's own browser
  deadline_s: 480                    # optional: the whole run stops with exit 2 after this long

The browser is the one already installed (Edge, then Chrome), else Playwright's own (`playwright install chromium`).
Exit 0 clean, 1 new or stale findings, 2 cannot run.
"""
import argparse
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

WIDTHS = (375, 1280)
SCHEMES = ("light", "dark")
AXE_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]
NODE_BUDGET = 1400  # Lighthouse fails a page above about 1,400 body nodes
SHOT_MAX_HEIGHT = 4000
MEASURE = """() => ({over: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  nodes: document.body.querySelectorAll('*').length, h1: document.querySelectorAll('h1').length,
  main: document.querySelectorAll('main, [role=main]').length, height: document.documentElement.scrollHeight})"""

def compare(found, baseline):
    """Keys of `found` not in the baseline, keys in both, and baseline keys that no longer fail.

    A `load` finding is always new: the page was not measured, so nothing about it is known or stale."""
    unloaded = {k.rsplit("|", 1)[0] for k in found if k.endswith("|load")}
    known = sorted(k for k in found if k in baseline and not k.endswith("|load"))
    return (sorted(k for k in found if k not in known), known,
            sorted(k for k in baseline if k not in found and k.rsplit("|", 1)[0] not in unloaded))

def read_baseline(path):
    if not Path(path).is_file():
        return {}
    out = {}
    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        key, _, reason = line.partition("#")
        if key.strip():
            out[key.strip()] = reason.strip()
    return out

def write_baseline(path, entries):
    Path(path).write_text("".join(f"{k}  # {entries[k]}\n" for k in sorted(entries)), encoding="utf-8", newline="\n")

def launch(p, channel):
    last = None
    for ch in ([channel] if channel else ["msedge", "chrome", "chromium"]):
        try:
            return p.chromium.launch(headless=True, **({} if ch == "chromium" else {"channel": ch}))
        except Exception as e:  # that browser is not installed: try the next
            last = e
    raise RuntimeError(f"no browser to run ({str(last).splitlines()[0][:120]}); "
                       "install Edge or Chrome, or run `playwright install chromium`")

def measure(cfg, shots):
    """{`page|width|scheme|rule`: count} for every failing rule."""
    import axe_playwright_python
    from playwright.sync_api import sync_playwright

    axe = next(Path(axe_playwright_python.__file__).parent.rglob("axe.min.js")).read_text(encoding="utf-8")
    base, budget = cfg["base"].rstrip("/"), (cfg.get("budget") or {}).get("nodes", NODE_BUDGET)
    origin = urlsplit(base)[:2]  # scheme and host:port: a prefix test would take port 31900 for port 3190
    found = {}
    with sync_playwright() as p:
        browser = launch(p, cfg.get("channel"))
        for scheme in SCHEMES:
            for width in WIDTHS:
                ctx = browser.new_context(viewport={"width": width, "height": 812}, color_scheme=scheme)
                for name, path in cfg["pages"].items():
                    page, errors, outside = ctx.new_page(), [], []
                    # the browser's own /favicon.ico probe is skipped: the page did not ask for it and its timing varies
                    page.on("console", lambda m, e=errors: e.append(m.text) if m.type == "error"
                            and not (m.location or {}).get("url", "").endswith("/favicon.ico") else None)
                    page.on("pageerror", lambda e, errs=errors: errs.append(str(e)))
                    page.on("request", lambda r, o=outside: o.append(r.url)
                            if r.url.startswith("http") and urlsplit(r.url)[:2] != origin else None)
                    page.on("websocket", lambda w, o=outside: o.append(w.url) if urlsplit(w.url)[1] != origin[1] else None)
                    rules = {}
                    try:
                        page.goto(base + path, wait_until="networkidle")
                        page.wait_for_timeout(cfg.get("settle_ms", 1000))
                        m = page.evaluate(MEASURE)
                        # evaluate, not a script tag: it runs under the page's own security policy, left on
                        page.evaluate(axe)
                        res = page.evaluate("tags => axe.run(document, {runOnly: {type: 'tag', values: tags}})", AXE_TAGS)
                        rules = {f"axe:{v['id']}": len(v["nodes"]) for v in res["violations"]}
                        checks = {"overflow": (m["over"], m["over"] > 0), "nodes": (m["nodes"], m["nodes"] > budget),
                                  "h1": (m["h1"], m["h1"] != 1), "main": (m["main"], m["main"] != 1),
                                  "console": (len(errors), errors), "external": (len(outside), outside)}
                        rules.update({rule: count for rule, (count, failed) in checks.items() if failed})
                        page.screenshot(path=str(shots / f"{name}-{width}-{scheme}.png"), full_page=True,
                                        clip={"x": 0, "y": 0, "width": width, "height": min(m["height"], SHOT_MAX_HEIGHT)})
                    except Exception as e:
                        rules["load"] = 1
                        print(f"ui-floor: {name} at {width} {scheme}: {str(e).splitlines()[0][:160]}", file=sys.stderr)
                    found.update({f"{name}|{width}|{scheme}|{rule}": count for rule, count in rules.items()})
                    page.close()
                ctx.close()
        browser.close()
    return found

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=".agents/ui.yaml")
    ap.add_argument("--shots", help="folder for the screenshots (default: a new folder in the system temp dir)")
    ap.add_argument("--update-baseline", action="store_true", help="accept today's findings as known")
    ap.add_argument("--reason", help="why the new lines are accepted; required when --update-baseline adds any")
    a = ap.parse_args(argv)
    import yaml

    def cannot(why):
        print(f"ui-floor: {why}", file=sys.stderr)
        return 2

    cfg_path = Path(a.config)
    if not cfg_path.is_file():
        return cannot(f"no config at {cfg_path}")
    try:
        cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        return cannot(f"the config {cfg_path} is not valid YAML ({str(e).splitlines()[0]})")
    if not isinstance(cfg, dict) or not isinstance(cfg.get("base"), str) or not isinstance(cfg.get("pages"), dict) \
            or not cfg["pages"]:
        return cannot("the config needs `base` (a URL) and `pages` (name: path)")
    odd = [n for n in cfg["pages"] if not str(n) or set(str(n)) & set("|# \t")]
    if odd:
        return cannot(f"page names cannot hold `|`, `#` or spaces: {', '.join(map(str, odd))}")
    base_path = cfg_path.parent / cfg["baseline"] if cfg.get("baseline") else None
    baseline = read_baseline(base_path) if base_path else {}
    bare = [k for k, reason in baseline.items() if not reason]
    if bare:
        return cannot(f"{len(bare)} baseline line(s) have no reason after `#`: {', '.join(bare[:3])}")
    try:
        urllib.request.urlopen(cfg["base"], timeout=5).close()
    except urllib.error.HTTPError:
        pass  # the server answers; a page that fails shows up as a finding
    except OSError as e:
        return cannot(f"cannot reach {cfg['base']} ({e}); start the server first")
    shots = Path(a.shots) if a.shots else Path(tempfile.mkdtemp(prefix="ui-floor-"))
    shots.mkdir(parents=True, exist_ok=True)
    # ponytail: a hard exit on the deadline, so a hung browser cannot hold a caller's pipes open; no partial result
    deadline = threading.Timer(cfg.get("deadline_s", 480), lambda: (cannot("deadline reached, run stopped"), os._exit(2)))
    deadline.daemon = True
    deadline.start()
    try:
        found = measure(cfg, shots)
    except Exception as e:  # no browser, or the browser died: not a finding
        return cannot(str(e).splitlines()[0] if str(e) else type(e).__name__)
    deadline.cancel()
    new, known, stale = compare(found, baseline)
    if a.update_baseline:
        reason = " ".join((a.reason or "").split())
        unloaded = [k for k in new if k.endswith("|load")]
        if not base_path:
            return cannot("the config names no `baseline` file")
        if unloaded:
            return cannot(f"{len(unloaded)} page load(s) failed, nothing written: {', '.join(unloaded[:4])}")
        if new and not reason:
            return cannot(f"{len(new)} new line(s) need --reason \"why they are accepted for now\"")
        write_baseline(base_path, {**{k: baseline[k] for k in known}, **{k: reason for k in new}})
        print(f"ui-floor: baseline written, {len(new)} added, {len(stale)} removed, {len(known)} kept")
        return 0
    for k in new:
        print(f"NEW {k}|{found[k]}")
    for k in stale:
        print(f"STALE {k} (it no longer fails: remove the line from the baseline)")
    for k in known:
        print(f"known {k}|{found[k]}")
    print(f"ui-floor: {len(new)} new, {len(known)} known, {len(stale)} stale; screenshots in {shots}")
    return 1 if new or stale else 0

if __name__ == "__main__":
    sys.exit(main())
