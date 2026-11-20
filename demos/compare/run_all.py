"""
Run every tier against the same task (headless, one after another) and print a comparison table.

    Tier 1  deterministic Playwright          demos/tier1_playwright/book_flight.py
    Tier 2  hybrid: Playwright + LLM extract  demos/c_ai_assisted/hybrid_extract.py
    Tier 2  Browser Use agent (Py >= 3.11)    demos/c_ai_assisted/browser_use_agent.py  (if .venv-browseruse exists)
    Tier 3  Foundry Browser Automation tool   demos/b_foundry_browser_automation/browser_agent.py  (if present)
    Tier 4  Computer Use (Foundry)            demos/a_cua_foundry/cua_browser.py

Each script is a subprocess; results are parsed from its `RESULT_JSON:` line or, for demos A/B,
from their `== ... tokens in/out X/Y ==` summary line. Writes runs/compare_<timestamp>.json and keeps
each run's stdout in runs/compare_<timestamp>/<name>.log.

Cost is an ESTIMATE from PRICE_INPUT_PER_1M_TOKENS / PRICE_OUTPUT_PER_1M_TOKENS (USD). Unset => placeholder
values of 1.00 / 1.00 are used and the column is labelled "placeholder". Cached-input discounts are ignored.

Usage:
    python demos/compare/run_all.py
    python demos/compare/run_all.py --only tier1 hybrid
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(REPO_ROOT / ".env")

VENV_PY = REPO_ROOT / ".venv" / "Scripts" / "python.exe"
if not VENV_PY.exists():  # non-Windows layout
    VENV_PY = REPO_ROOT / ".venv" / "bin" / "python"
BU_PY = REPO_ROOT / ".venv-browseruse" / "Scripts" / "python.exe"
if not BU_PY.exists():
    BU_PY = REPO_ROOT / ".venv-browseruse" / "bin" / "python"

PLACEHOLDER_PRICE = 1.00


def _price(name: str) -> tuple[float, bool]:
    raw = os.environ.get(name, "").strip()
    try:
        return float(raw), True
    except ValueError:
        return PLACEHOLDER_PRICE, False


def _c(text: str, color: str) -> str:
    codes = {"dim": "2", "cyan": "36", "yellow": "33", "green": "32", "red": "31", "magenta": "35"}
    return f"\033[{codes[color]}m{text}\033[0m" if sys.stdout.isatty() else text


# name, tier label, approach, python, script, args
DEMOS = [
    ("tier1", "1 Deterministic", "Playwright (selectors)", VENV_PY, "demos/tier1_playwright/book_flight.py", ["--headless"]),
    ("hybrid", "2 AI-assisted", "Playwright + LLM extract", VENV_PY, "demos/c_ai_assisted/hybrid_extract.py", ["--headless"]),
    ("browseruse", "2 AI-assisted", "Browser Use agent", BU_PY, "demos/c_ai_assisted/browser_use_agent.py", ["--headless"]),
    # Demo B (Foundry Browser Automation tool) - built separately; the browser runs server-side, so no --headless.
    ("demoB", "3 Agentic tool", "Foundry Browser Automation", VENV_PY,
     "demos/b_foundry_browser_automation/browser_agent.py", []),
    ("demoA", "4 Computer Use", "Foundry CUA (screenshots)", VENV_PY, "demos/a_cua_foundry/cua_browser.py",
     ["--headless", "--auto-approve"]),
]

DONE_A = re.compile(r"== Done in (\d+) steps, ([\d.]+)s, tokens in/out (\d+)/(\d+) ==")
DONE_B = re.compile(r"== (\w+): (\d+) browser actions, ([\d.]+)s, tokens in/out (\d+)/(\d+) ==")
CONF_ID = re.compile(r"confirmation\s*id\W{0,5}(\d{6,})", re.I)


def parse(name: str, out: str, rc: int) -> dict:
    m = re.search(r"^RESULT_JSON: (.*)$", out, re.M)
    if m:
        r = json.loads(m.group(1))
        return {"success": bool(r.get("success")) and rc == 0, "seconds": r.get("seconds"),
                "llm_calls": r.get("llm_calls", 0), "tokens_in": r.get("tokens_in", 0),
                "tokens_out": r.get("tokens_out", 0), "confirmation_id": r.get("confirmation_id"),
                "flight": r.get("flight"), "price": r.get("price"), "error": r.get("error"),
                "http_429_retries": r.get("http_429_retries")}
    conf = CONF_ID.search(out)
    if (m := DONE_A.search(out)):
        return {"success": rc == 0 and bool(conf), "seconds": float(m.group(2)), "llm_calls": int(m.group(1)),
                "tokens_in": int(m.group(3)), "tokens_out": int(m.group(4)),
                "confirmation_id": conf.group(1) if conf else None, "error": None if conf else "no confirmation id in output"}
    if (m := DONE_B.search(out)):
        ok = m.group(1).lower() in ("done", "completed") and rc == 0 and bool(conf)
        return {"success": ok, "seconds": float(m.group(3)), "llm_calls": int(m.group(2)),
                "tokens_in": int(m.group(4)), "tokens_out": int(m.group(5)),
                "confirmation_id": conf.group(1) if conf else None, "error": None if ok else f"status {m.group(1)}"}
    tail = [ln for ln in out.strip().splitlines() if ln.strip()][-1:] or ["(no output)"]
    return {"success": False, "error": f"rc={rc}; unparsed output: {tail[0][:160]}"}


def run_one(name: str, py: Path, script: str, args: list[str], log_dir: Path, timeout: int) -> dict:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
    t0 = time.time()
    try:
        p = subprocess.run([str(py), script, *args], cwd=REPO_ROOT, env=env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)
        out, rc = (p.stdout or "") + ("\n[stderr]\n" + p.stderr if p.stderr else ""), p.returncode
    except subprocess.TimeoutExpired as e:
        out, rc = (e.stdout or b"").decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or ""), -1
        out += f"\n[run_all] TIMEOUT after {timeout}s"
    wall = time.time() - t0
    (log_dir / f"{name}.log").write_text(out, encoding="utf-8")
    r = parse(name, out, rc) if rc != -1 else {"success": False, "error": f"timeout after {timeout}s"}
    r.update({"exit_code": rc, "wall_seconds": round(wall, 1)})
    return r


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="*", help=f"subset of: {', '.join(d[0] for d in DEMOS)}")
    ap.add_argument("--timeout", type=int, default=900, help="seconds per demo")
    a = ap.parse_args()

    ts = f"{datetime.now():%Y%m%d_%H%M%S}"
    log_dir = REPO_ROOT / "runs" / f"compare_{ts}"
    log_dir.mkdir(parents=True, exist_ok=True)
    p_in, real_in = _price("PRICE_INPUT_PER_1M_TOKENS")
    p_out, real_out = _price("PRICE_OUTPUT_PER_1M_TOKENS")
    priced = real_in and real_out

    rows = []
    for name, tier, approach, py, script, args in DEMOS:
        if a.only and name not in a.only:
            continue
        row = {"name": name, "tier": tier, "approach": approach, "script": script}
        if not (REPO_ROOT / script).exists():
            print(_c(f"-- {name}: skipped ({script} not found)", "yellow"))
            rows.append({**row, "skipped": f"{script} not found"})
            continue
        if not py.exists():
            print(_c(f"-- {name}: skipped (interpreter {py.relative_to(REPO_ROOT)} not found)", "yellow"))
            rows.append({**row, "skipped": f"interpreter {py.name} not found"})
            continue
        print(_c(f"-- {name}: running {script} {' '.join(args)}", "cyan"), flush=True)
        r = run_one(name, py, script, args, log_dir, a.timeout)
        tin, tout = r.get("tokens_in") or 0, r.get("tokens_out") or 0
        r["est_cost_usd"] = round(tin / 1e6 * p_in + tout / 1e6 * p_out, 5)
        rows.append({**row, **r})
        status = _c("PASS", "green") if r["success"] else _c(f"FAIL ({r.get('error')})", "red")
        print(f"   {status}  wall {r['wall_seconds']}s", flush=True)

    cost_hdr = "est.$" if priced else "est.$*"
    hdr = ["tier", "approach", "ok", "task s", "wall s", "LLM calls", "tokens in", "tokens out", cost_hdr, "429s", "conf. Id"]
    table = [hdr]
    for r in rows:
        if r.get("skipped"):
            table.append([r["tier"], r["approach"], "skip", "-", "-", "-", "-", "-", "-", "-", r["skipped"][:30]])
            continue
        table.append([r["tier"], r["approach"], "yes" if r["success"] else "NO",
                      f"{r['seconds']:.1f}" if isinstance(r.get("seconds"), (int, float)) else "-",
                      f"{r['wall_seconds']:.1f}", str(r.get("llm_calls", "-")), f"{r.get('tokens_in') or 0:,}",
                      f"{r.get('tokens_out') or 0:,}", f"{r['est_cost_usd']:.4f}",
                      "-" if r.get("http_429_retries") is None else str(r["http_429_retries"]),
                      str(r.get("confirmation_id") or (r.get("error") or "")[:30])])
    widths = [max(len(str(row[i])) for row in table) for i in range(len(hdr))]
    lines = ["  ".join(str(c).ljust(w) for c, w in zip(row, widths)) for row in table]
    lines.insert(1, "  ".join("-" * w for w in widths))
    print("\n" + "\n".join(lines))
    print("\n'task s' = time reported by the script itself; 'wall s' = whole subprocess incl. startup + Entra auth.")
    print("'429s' = HTTP 429 'Rate exceeded' responses from blazedemo.com retried by the harness (- = not tracked).")
    print("'LLM calls' = model round trips (tier 2 hybrid: extract calls; agents: steps/actions).")
    if not priced:
        print(_c(f"* PLACEHOLDER pricing ${p_in:.2f}/${p_out:.2f} per 1M in/out tokens - NOT real prices. "
                 "Set PRICE_INPUT_PER_1M_TOKENS / PRICE_OUTPUT_PER_1M_TOKENS in .env.", "yellow"))

    out_file = REPO_ROOT / "runs" / f"compare_{ts}.json"
    out_file.write_text(json.dumps({
        "timestamp": ts,
        "pricing": {"input_per_1m": p_in, "output_per_1m": p_out, "placeholder": not priced},
        "results": rows, "table": lines,
    }, indent=2, default=str), encoding="utf-8")
    print(_c(f"\nResults: {out_file}\nLogs:    {log_dir}", "cyan"))


if __name__ == "__main__":
    main()
