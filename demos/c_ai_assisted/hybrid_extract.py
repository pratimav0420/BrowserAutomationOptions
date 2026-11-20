"""
Tier 2 - AI-assisted automation, the "hybrid" pattern (Playwright + one targeted LLM step).

The deterministic script (tier 1) is fast and cheap but brittle in exactly one kind of place:
*understanding* the page - "which row is the cheapest flight?" depends on table layout, column
order, currency formatting. That's the step we hand to a model. Everything stable (navigation,
form filling, submitting) stays plain Playwright.

    Playwright: open site, choose cities, search                  (deterministic)
    LLM:        page text -> JSON {flights[], cheapest}            (structured output, 1 call)
    Code:       VALIDATE the model's answer against the DOM        (never trust, verify)
    Playwright: click that row, fill form, purchase                (deterministic)
    LLM:        confirmation page text -> JSON {id, amount, ...}   (structured output, 1 call)

This is what Stagehand's act()/extract() and Browser Use's extraction tools do under the hood;
here it's hand-rolled with `responses.create` + a JSON schema so every token is visible.

Usage:
    python demos/c_ai_assisted/hybrid_extract.py            # headed
    python demos/c_ai_assisted/hybrid_extract.py --headless
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import Page, Route, expect, sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(REPO_ROOT / ".env")

DEFAULT_START_URL = "https://blazedemo.com"
PASSENGER = {
    "inputName": "Jane Tester",
    "address": "1 Demo Street",
    "city": "Testville",
    "state": "WA",
    "zipCode": "98000",
    "creditCardNumber": "4111111111111111",
    "nameOnCard": "Jane Tester",
}
TIMEOUT_MS = 45_000  # generous: the public site is rate-limited and sometimes slow

FLIGHTS_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["flights", "cheapest_flight_number", "reasoning"],
    "properties": {
        "flights": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["flight_number", "airline", "price_usd"],
                "properties": {
                    "flight_number": {"type": "string"},
                    "airline": {"type": "string"},
                    "price_usd": {"type": "number"},
                },
            },
        },
        "cheapest_flight_number": {"type": "string"},
        "reasoning": {"type": "string", "description": "one short sentence"},
    },
}
CONFIRMATION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["confirmation_page", "confirmation_id", "amount", "status"],
    "properties": {
        # NB: an earlier version asked "purchase_succeeded?" and the model answered False because the
        # status says 'PendingCapture'. Defensible! Ask the narrow factual question instead.
        "confirmation_page": {"type": "boolean", "description": "true if the page thanks the user for the purchase"},
        "confirmation_id": {"type": "string"},
        "amount": {"type": "string"},
        "status": {"type": "string"},
    },
}


def _c(text: str, color: str) -> str:
    codes = {"dim": "2", "cyan": "36", "yellow": "33", "green": "32", "red": "31", "magenta": "35"}
    return f"\033[{codes[color]}m{text}\033[0m" if sys.stdout.isatty() else text


RETRIES = {"429": 0}


def install_429_retry(page: Page, host_pattern: str = r"^https://blazedemo\.com/", attempts: int = 8) -> None:
    """blazedemo.com intermittently answers '429 Rate exceeded' - retry transparently (same as tier 1)."""

    def handler(route: Route) -> None:
        try:
            resp = None
            for i in range(attempts):
                resp = route.fetch()
                if resp.status != 429:
                    break
                RETRIES["429"] += 1
                time.sleep(min(0.3 * 1.6**i, 3.0))
            route.fulfill(response=resp)
        except Exception:  # page/browser closed while a request was in flight - nothing to do
            pass

    page.route(re.compile(host_pattern), handler)


class LLM:
    """Thin wrapper: Foundry project -> authenticated OpenAI client (Entra ID) -> structured output."""

    def __init__(self) -> None:
        from azure.ai.projects import AIProjectClient
        from azure.identity import DefaultAzureCredential

        self.model = os.environ.get("AI_ASSISTED_MODEL_DEPLOYMENT_NAME") or os.environ["COMPUTER_USE_MODEL_DEPLOYMENT_NAME"]
        project = AIProjectClient(endpoint=os.environ["FOUNDRY_PROJECT_ENDPOINT"], credential=DefaultAzureCredential())
        self.client = project.get_openai_client()
        self.calls = self.tokens_in = self.tokens_out = 0
        self.seconds = 0.0

    def extract(self, instruction: str, page_text: str, schema: dict, name: str) -> dict:
        t0 = time.time()
        r = self.client.responses.create(
            model=self.model,
            instructions="You extract structured data from web page text. Use only what the text says.",
            input=f"{instruction}\n\n--- PAGE TEXT ---\n{page_text}",
            text={"format": {"type": "json_schema", "name": name, "schema": schema, "strict": True}},
            reasoning={"effort": "low"},
        )
        dt = time.time() - t0
        self.calls += 1
        self.seconds += dt
        u = r.usage
        self.tokens_in += getattr(u, "input_tokens", 0) or 0
        self.tokens_out += getattr(u, "output_tokens", 0) or 0
        print(_c(f"   LLM[{name}] {dt:.1f}s, tokens in/out {u.input_tokens}/{u.output_tokens}", "dim"))
        return json.loads(r.output_text)


def book(page: Page, start_url: str, llm: LLM, run_dir: Path, log) -> dict:
    # --- deterministic: search ------------------------------------------------------------
    page.goto(start_url, wait_until="domcontentloaded")
    page.select_option("select[name='fromPort']", "Boston")
    page.select_option("select[name='toPort']", "London")
    page.click("input[type='submit']")
    page.wait_for_url("**/reserve.php", timeout=TIMEOUT_MS)
    expect(page.locator("table").first).to_be_visible()
    page.screenshot(path=str(run_dir / "step_01_flights.png"), full_page=True)
    print(_c("-- step 1 (Playwright): searched Boston -> London", "magenta"))

    # --- AI step: understand the results page ---------------------------------------------
    print(_c("-- step 2 (LLM extract): which flight is cheapest?", "magenta"))
    page_text = page.locator("body").inner_text()
    data = llm.extract("List every flight on this results page and identify the cheapest one by price.",
                       page_text, FLIGHTS_SCHEMA, "flights")
    log("llm_extract_flights", data)
    for f in data["flights"]:
        print(_c(f"   {f['flight_number']:>6}  {f['airline']:<18} ${f['price_usd']}", "dim"))
    pick = str(data["cheapest_flight_number"]).strip()
    print(_c(f"   model says cheapest: {pick}  ({data['reasoning']})", "cyan"))

    # --- guardrail: verify the model's answer against the DOM before acting on it ----------
    row = page.locator("table tbody tr").filter(has=page.locator("td", has_text=re.compile(rf"^\s*{re.escape(pick)}\s*$")))
    if row.count() != 1:
        raise AssertionError(f"model picked flight {pick!r} which matches {row.count()} rows in the DOM")
    dom_price = Decimal(re.sub(r"[^\d.]", "", row.locator("td").nth(5).inner_text()))
    rows = page.locator("table tbody tr")  # NB: <form> sits between <tr> and <td>, so no td:nth-child()
    all_prices = [Decimal(re.sub(r"[^\d.]", "", rows.nth(i).locator("td").nth(5).inner_text())) for i in range(rows.count())]
    claimed = next((Decimal(str(f["price_usd"])) for f in data["flights"] if f["flight_number"] == pick), None)
    verified = dom_price == min(all_prices) and claimed is not None and abs(claimed - dom_price) < Decimal("0.01")
    print(_c(f"   DOM check: row price ${dom_price}, min on page ${min(all_prices)} -> "
             f"{'VERIFIED' if verified else 'MISMATCH'}", "green" if verified else "red"))
    if not verified:
        raise AssertionError("model's cheapest flight failed DOM verification")
    airline = row.locator("td").nth(2).inner_text().strip()

    # --- deterministic: choose, fill, purchase --------------------------------------------
    row.locator("input[type='submit']").click()
    page.wait_for_url("**/purchase.php", timeout=TIMEOUT_MS)
    for field_id, value in PASSENGER.items():
        page.fill(f"#{field_id}", value)
    page.select_option("#cardType", "visa")
    page.screenshot(path=str(run_dir / "step_03_purchase.png"), full_page=True)
    print(_c("-- step 3 (Playwright): filled passenger + payment form", "magenta"))
    page.click("input[type='submit'][value='Purchase Flight']")
    page.wait_for_url("**/confirmation.php", timeout=TIMEOUT_MS)
    page.screenshot(path=str(run_dir / "step_04_confirmation.png"), full_page=True)

    # --- AI step: read the confirmation ---------------------------------------------------
    print(_c("-- step 4 (LLM extract): read the confirmation", "magenta"))
    conf = llm.extract("Is this a purchase confirmation page? Extract the confirmation Id, the amount and the status.",
                       page.locator("body").inner_text(), CONFIRMATION_SCHEMA, "confirmation")
    log("llm_extract_confirmation", conf)
    if not conf["confirmation_page"] or not re.fullmatch(r"\d+", conf["confirmation_id"]):
        raise AssertionError(f"confirmation not recognised: {conf}")
    if conf["confirmation_id"] not in page.locator("body").inner_text():  # cheap hallucination check
        raise AssertionError("confirmation id from model not present on page")
    return {"success": True, "confirmation_id": conf["confirmation_id"], "flight": pick, "airline": airline,
            "price": str(dom_price), "site_charged_amount": conf["amount"], "status": conf["status"]}


def run(start_url: str, headless: bool) -> int:
    run_dir = REPO_ROOT / "runs" / f"hybrid_{datetime.now():%Y%m%d_%H%M%S}"
    run_dir.mkdir(parents=True, exist_ok=True)
    trace = (run_dir / "trace.jsonl").open("a", encoding="utf-8")

    def log(kind: str, data: dict) -> None:
        trace.write(json.dumps({"ts": time.time(), "kind": kind, **data}, default=str) + "\n")
        trace.flush()

    print(_c(f"Tier 2 hybrid (Playwright + LLM extract)  start: {start_url}   trace: {run_dir}", "cyan"))
    t0 = time.time()
    llm = None
    result: dict = {"success": False}
    try:
        llm = LLM()
        print(_c(f"Responses API on deployment '{llm.model}' (Entra ID auth)", "cyan"))
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=headless)
            page = browser.new_context(viewport={"width": 1280, "height": 800}).new_page()
            page.set_default_timeout(TIMEOUT_MS)
            install_429_retry(page)
            try:
                result = book(page, start_url, llm, run_dir, log)
            finally:
                page.unroute_all(behavior="ignoreErrors")
                browser.close()
    except Exception as e:  # noqa: BLE001
        result = {"success": False, "error": f"{type(e).__name__}: {e}".splitlines()[0]}

    elapsed = time.time() - t0
    result.update({
        "tier": 2, "seconds": round(elapsed, 2),
        "llm_calls": llm.calls if llm else 0, "llm_seconds": round(llm.seconds, 2) if llm else 0,
        "tokens_in": llm.tokens_in if llm else 0, "tokens_out": llm.tokens_out if llm else 0,
        "http_429_retries": RETRIES["429"],
    })
    log("final", result)
    (run_dir / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    if result["success"]:
        print(_c(f"\n== Done in {elapsed:.1f}s ({result['llm_seconds']:.1f}s in LLM), {result['llm_calls']} LLM calls, "
                 f"tokens in/out {result['tokens_in']}/{result['tokens_out']} ==", "green"))
        print(_c(f"Confirmation Id: {result['confirmation_id']}. Flight number: {result['flight']} "
                 f"({result['airline']}). Price: ${result['price']}. (Site charged {result['site_charged_amount']}.)", "green"))
    else:
        print(_c(f"\n== FAILED after {elapsed:.1f}s: {result['error']} ==", "red"))
    print("RESULT_JSON: " + json.dumps(result))
    return 0 if result["success"] else 1


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start-url", default=DEFAULT_START_URL)
    ap.add_argument("--headless", action="store_true")
    a = ap.parse_args()
    sys.exit(run(a.start_url, a.headless))


if __name__ == "__main__":
    main()
