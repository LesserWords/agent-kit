# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Join function complexity JSON and coverage JSON into a CRAP-score hotspot report.

CRAP(m) = comp(m)^2 * (1 - cov(m))^3 + comp(m)

  uv run scripts/kit/hotspots.py [complexity.json] [coverage.json] [out.json] [--top 10]
  uv run scripts/kit/hotspots.py --self-test
"""
import argparse
import json
import sys
from pathlib import Path

def crap_score(complexity, coverage_pct):
    """Compute CRAP(m) = comp(m)^2 * (1 - cov(m))^3 + comp(m)."""
    clamped = max(0.0, min(100.0, float(coverage_pct)))
    uncovered = 1.0 - (clamped / 100.0)
    return float((complexity ** 2) * (uncovered ** 3) + complexity)

def _lookup_coverage(item, files_cov):
    norm_item = str(item.get("path", "")).replace("\\", "/")
    fname = str(item.get("file_name", ""))
    fn_name = str(item.get("function_name", ""))
    for cov_path, cov_info in files_cov.items():
        norm_cov = cov_path.replace("\\", "/")
        if (norm_item and norm_item.endswith(norm_cov)) or (fname and norm_cov.endswith(fname)):
            fn_cov = (cov_info.get("functions") or {}).get(fn_name, {}).get("summary", {})
            if "percent_covered" in fn_cov:
                return float(fn_cov["percent_covered"])
            return float((cov_info.get("summary") or {}).get("percent_covered", 0.0))
    return 0.0

def rank_hotspots(complexity_items, coverage_data, top=10):
    """Return top `top` functions ordered by descending CRAP score."""
    files_cov = (coverage_data or {}).get("files", {})
    rows = []
    for item in complexity_items or []:
        comp = int(item.get("complexity", 0))
        cov_pct = _lookup_coverage(item, files_cov)
        rows.append({
            "file_name": str(item.get("file_name", "")),
            "function_name": str(item.get("function_name", "")),
            "complexity": comp,
            "coverage_pct": round(cov_pct, 2),
            "crap": round(crap_score(comp, cov_pct), 2),
        })
    rows.sort(key=lambda r: (float(r["crap"]), int(r["complexity"])), reverse=True)
    return rows[:top]

def self_test():
    assert crap_score(10, 100.0) == 10.0
    assert crap_score(10, 0.0) == 110.0
    items = [
        {"path": "pkg/a.py", "file_name": "a.py", "function_name": "hot", "complexity": 12},
        {"path": "pkg/b.py", "file_name": "b.py", "function_name": "covered", "complexity": 12},
    ]
    cov = {
        "files": {
            "pkg/a.py": {"summary": {"percent_covered": 0.0}},
            "pkg/b.py": {"summary": {"percent_covered": 100.0}},
        }
    }
    ranked = rank_hotspots(items, cov)
    assert ranked[0]["function_name"] == "hot" and ranked[0]["crap"] > ranked[1]["crap"]
    print("hotspots: self-test ok")

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("comp", nargs="?", default="artifacts/complexipy.json")
    p.add_argument("cov", nargs="?", default="artifacts/coverage.json")
    p.add_argument("out", nargs="?", default="artifacts/hotspots.json")
    p.add_argument("--top", type=int, default=10)
    p.add_argument("--self-test", action="store_true")
    a = p.parse_args(argv)
    if a.self_test:
        self_test()
        return 0
    comp_items = json.loads(Path(a.comp).read_text(encoding="utf-8")) if Path(a.comp).is_file() else []
    cov_data = json.loads(Path(a.cov).read_text(encoding="utf-8")) if Path(a.cov).is_file() else {}
    top = rank_hotspots(comp_items, cov_data, top=a.top)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(top, indent=2) + "\n", encoding="utf-8")
    for row in top[:5]:
        print(f"  CRAP {row['crap']:6.1f} | comp {row['complexity']:2d} | cov {row['coverage_pct']:5.1f}% | {row['file_name']}:{row['function_name']}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
