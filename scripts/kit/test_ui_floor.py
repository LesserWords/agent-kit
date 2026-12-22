"""Tests for ui_floor.py at its command line: a config goes in, finding lines and an exit code come out.

  uv run --with playwright --with axe-playwright-python --with pyyaml scripts/kit/test_ui_floor.py

The browser test serves one clean page and one page with planted faults from a throwaway local server.
Without Playwright (CI of a repo that has no browser) it is skipped and only the comparison is tested.
"""
import importlib.util
import json
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ui_floor as uf  # noqa: E402

# no icon link: the browser asks for /favicon.ico on its own and gets a 404, which is not a finding
GOOD = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Good</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>body{margin:16px;font:16px system-ui;color:#111;background:#fff}</style></head>
<body><main><h1>Good page</h1><p>Plain text that fits. <img alt="" src="/i.gif"></p></main></body></html>"""
# planted: two h1 and no main; a 900 px box (sideways scroll at 375); grey text at 2.8:1; one console error;
# one image from another origin (OTHER is replaced by the second server)
BAD = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Bad</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="data:,">
<style>body{margin:0;font:16px system-ui;color:#111;background:#fff}.wide{width:900px;height:20px}
.faint{color:#999;background:#fff}</style></head>
<body><h1>One</h1><h1>Two</h1><div class="wide"></div><p class="faint">Faint text on white.</p><img alt="" src="OTHER/i.gif">
<script>console.error("boom")</script></body></html>"""

GIF = b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"

class Pages(BaseHTTPRequestHandler):
    other = ""  # origin of the second server

    def do_GET(self):
        path = self.path.removeprefix("/app")  # the same pages are also served under a base with a path
        if path == "/drop":  # no answer at all: the page cannot load
            self.close_connection = True
            return
        if path == "/hang":  # answers long after any deadline the test sets
            time.sleep(40)
        body = {"/good": GOOD, "/bad": BAD.replace("OTHER", self.other),
                "/ws": GOOD.replace("</main>", f'</main><script>new WebSocket("{self.other.replace("http", "ws")}/s")</script>')}.get(path)
        self.send_response(200 if body or path == "/i.gif" else 404)
        self.send_header("content-type", "image/gif" if path == "/i.gif" else "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(GIF if path == "/i.gif" else (body or "").encode())

    def log_message(self, *args):
        pass

def cli(cfg, *args):
    r = subprocess.run([sys.executable, str(HERE / "ui_floor.py"), "--config", str(cfg), "--shots", str(cfg.parent / "shots"),
                        *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, r.stdout + r.stderr

def test_compare_new_known_and_stale():
    found = {"a|375|light|overflow": 742, "a|375|light|axe:color-contrast": 3}
    baseline = {"a|375|light|overflow": "five fixed columns", "a|1280|dark|h1": "fixed long ago"}
    new, known, stale = uf.compare(found, baseline)
    assert new == ["a|375|light|axe:color-contrast"], new
    assert known == ["a|375|light|overflow"], known
    assert stale == ["a|1280|dark|h1"], stale

def test_baseline_file_roundtrip_keeps_reasons():
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp, "ui-baseline.txt")
        uf.write_baseline(p, {"a|375|light|overflow": "five fixed columns", "b|375|dark|h1": "two titles"})
        assert uf.read_baseline(p) == {"a|375|light|overflow": "five fixed columns", "b|375|dark|h1": "two titles"}
        assert uf.read_baseline(Path(tmp, "missing.txt")) == {}

def test_compare_never_accepts_a_page_that_did_not_load():
    found = {"a|375|light|load": 1, "b|375|light|h1": 2}
    baseline = {"a|375|light|load": "accepted by mistake", "a|375|light|overflow": "wide table", "b|375|dark|h1": "gone"}
    new, known, stale = uf.compare(found, baseline)
    assert new == ["a|375|light|load", "b|375|light|h1"], new
    assert known == [], known
    assert stale == ["b|375|dark|h1"], stale  # a|375|light was not measured, so its lines are not stale

def test_command_line_exits_2_on_a_config_or_baseline_it_cannot_use():
    if importlib.util.find_spec("yaml") is None:
        print("skip: config test needs pyyaml")
        return
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        cfg = Path(tmp, "ui.yaml")
        for text, word in (("base: [", "config"), ('{"base": "http://127.0.0.1:9", "pages": ["/"]}', "pages"),
                           ('{"base": "http://127.0.0.1:9", "pages": {"a#1": "/"}}', "a#1")):
            cfg.write_text(text, encoding="utf-8")
            code, out = cli(cfg)
            assert code == 2 and word in out and "Traceback" not in out, (text, code, out)
        cfg.write_text('{"base": "http://127.0.0.1:9", "pages": {"a": "/"}, "baseline": "b.txt"}', encoding="utf-8")
        Path(tmp, "b.txt").write_text("a|375|light|overflow\n", encoding="utf-8")
        code, out = cli(cfg)
        assert code == 2 and "reason" in out, (code, out)

def test_command_line_finds_planted_faults_and_honours_the_baseline():
    if any(importlib.util.find_spec(m) is None for m in ("playwright", "axe_playwright_python", "yaml")):
        print("skip: browser test needs playwright, axe-playwright-python and pyyaml")
        return
    server, second = ThreadingHTTPServer(("127.0.0.1", 0), Pages), ThreadingHTTPServer(("127.0.0.1", 0), Pages)
    Pages.other = f"http://127.0.0.1:{second.server_port}"
    for s in (server, second):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            cfg = Path(tmp, "ui.yaml")
            cfg.write_text(json.dumps({"base": f"http://127.0.0.1:{server.server_port}", "settle_ms": 100,
                                       "pages": {"good": "/good", "bad": "/bad"}, "baseline": "ui-baseline.txt"}),
                           encoding="utf-8")
            code, out = cli(cfg)
            if code == 2 and "no browser" in out:
                print("skip: no browser installed")
                return
            assert code == 1, out
            lines = set(out.splitlines())
            for want in ("NEW bad|375|light|overflow|525", "NEW bad|375|dark|overflow|525", "NEW bad|375|light|h1|2",
                         "NEW bad|1280|dark|main|0", "NEW bad|1280|light|console|1", "NEW bad|375|dark|external|1",
                         "NEW bad|375|light|axe:color-contrast|1"):
                assert want in lines, f"{want!r} not in:\n{out}"
            assert "NEW bad|1280|light|overflow" not in out, out  # 900 px fits in 1280
            assert "good|" not in out, out
            assert "ui-floor: " in out and " new, 0 known, 0 stale" in out, out
            assert any(Path(tmp, "shots").glob("bad-375-light.png")), "no screenshot saved"

            code, out = cli(cfg, "--update-baseline")  # a new line needs a reason
            assert code == 2 and "--reason" in out, out
            code, out = cli(cfg, "--update-baseline", "--reason", "planted by\nthe test")  # one line per entry
            assert code == 0, out
            assert uf.read_baseline(Path(tmp, "ui-baseline.txt"))["bad|375|light|overflow"] == "planted by the test"
            code, out = cli(cfg)
            assert code == 0 and "ui-floor: 0 new," in out and "NEW" not in out, out

            with Path(tmp, "ui-baseline.txt").open("a", encoding="utf-8") as f:
                f.write("good|375|light|overflow  # no longer true\n")
            code, out = cli(cfg)
            assert code == 1 and "STALE good|375|light|overflow" in out and " 1 stale" in out, out

            base = f"http://127.0.0.1:{server.server_port}"
            # a base with a path: the page's own host is not "another host"; 4 body nodes against a budget of 2
            cfg.write_text(json.dumps({"base": base + "/app", "settle_ms": 100, "pages": {"good": "/good"},
                                       "budget": {"nodes": 2}}), encoding="utf-8")
            code, out = cli(cfg)
            assert code == 1 and "external" not in out, out
            assert {ln for ln in out.splitlines() if ln.startswith("NEW ")} == {
                f"NEW good|{w}|{s}|nodes|4" for w in (375, 1280) for s in ("light", "dark")}, out

            # a page that does not load is never accepted as known, and hides no line of its own
            cfg.write_text(json.dumps({"base": base, "settle_ms": 100, "pages": {"gone": "/drop"}, "baseline": "gone.txt"}),
                           encoding="utf-8")
            code, out = cli(cfg)
            assert code == 1 and "NEW gone|375|light|load|1" in out, out
            code, out = cli(cfg, "--update-baseline", "--reason", "accept it")
            assert code == 2 and "load" in out and not Path(tmp, "gone.txt").exists(), out
            Path(tmp, "gone.txt").write_text("gone|375|light|load  # by hand\ngone|375|light|h1  # two titles\n", encoding="utf-8")
            code, out = cli(cfg)
            assert code == 1 and "NEW gone|375|light|load|1" in out and "STALE" not in out, out

            # a socket to another host counts as an outside request, whether or not it connects
            cfg.write_text(json.dumps({"base": base, "settle_ms": 100, "pages": {"ws": "/ws"}}), encoding="utf-8")
            code, out = cli(cfg)
            assert code == 1 and "NEW ws|375|light|external|1" in out and "NEW ws|1280|dark|external|1" in out, out

            # a run that hangs ends at the deadline with exit 2 and gives the caller its pipes back
            cfg.write_text(json.dumps({"base": base, "pages": {"slow": "/hang"}, "deadline_s": 3}), encoding="utf-8")
            start = time.monotonic()
            code, out = cli(cfg)
            took = time.monotonic() - start
            assert code == 2 and "deadline" in out, out
            assert took < 25, f"the caller waited {took:.0f} s for a run with a 3 s deadline"

            cfg.write_text(json.dumps({"base": base, "pages": {"good": "/good"}, "channel": "nope"}), encoding="utf-8")
            code, out = cli(cfg)
            assert code == 2 and "no browser" in out, out
            cfg.write_text(json.dumps({"base": "http://127.0.0.1:9", "pages": {"x": "/"}}), encoding="utf-8")
            code, out = cli(cfg)
            assert code == 2 and "cannot reach" in out, out
    finally:
        server.shutdown()
        second.shutdown()

if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
    print(f"{len(tests)} tests ok")
