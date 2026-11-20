"""
Tier 1 - Deterministic browser automation with plain Playwright.

Same task as every other demo (book the cheapest Boston -> London flight on blazedemo.com),
but here a human wrote every step in advance:

    selectors  ->  explicit waits  ->  parse the price column  ->  fill the form  ->  assert

No model, no tokens, ~seconds. The price you pay for that: every selector and every
assumption below is a hard-coded contract with the page. If the site changes its markup,
this script fails loudly (which is exactly what you want from a regression test).

Usage:
    python demos/tier1_playwright/book_flight.py            # headed (for the audience)
    python demos/tier1_playwright/book_flight.py --headless
    python demos/tier1_playwright/book_flight.py --slow-mo 300   # slow it down on stage
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import Page, Route, expect, sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(REPO_ROOT / ".env")

DEFAULT_START_URL = "https://blazedemo.com"
FROM_CITY, TO_CITY = "Boston", "London"
PASSENGER = {
    "inputName": "Jane Tester",
    "address": "1 Demo Street",
    "city": "Testville",
    "state": "WA",
    "zipCode": "98000",
    "creditCardNumber": "4111111111111111",
    "nameOnCard": "Jane Tester",
}
CARD_TYPE = "visa"
TIMEOUT_MS = 45_000  # generous: the public site is rate-limited and sometimes slow


def _c(text: str, color: str) -> str:
    codes = {"dim": "2", "cyan": "36", "yellow": "33", "green": "32", "red": "31", "magenta": "35"}
    return f"\033[{codes[color]}m{text}\033[0m" if sys.stdout.isatty() else text


def parse_money(text: str) -> Decimal:
    """'$1,234.50' / '555 USD' / '400' -> Decimal. Raises ValueError on garbage."""
    m = re.search(r"-?\d[\d,]*(?:\.\d+)?", text or "")
    if not m:
        raise ValueError(f"no amount in {text!r}")
    try:
        return Decimal(m.group(0).replace(",", ""))
    except InvalidOperation as e:
        raise ValueError(f"bad amount in {text!r}") from e


RETRIES = {"429": 0}


def install_429_retry(page: Page, host_pattern: str = r"^https://blazedemo\.com/", attempts: int = 8) -> None:
    """blazedemo.com sits behind a rate limiter that intermittently answers '429 Rate exceeded'.
    Retry those requests transparently (POST bodies included) so a flaky network doesn't
    masquerade as a broken script. Deterministic automation still needs resilience plumbing."""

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


class Trace:
    def __init__(self, run_dir: Path):
        self.run_dir = run_dir
        self.n = 0
        self.f = (run_dir / "trace.jsonl").open("a", encoding="utf-8")

    def step(self, page: Page, name: str, **data) -> None:
        self.n += 1
        page.screenshot(path=str(self.run_dir / f"step_{self.n:02d}_{name}.png"), full_page=True)
        self.f.write(json.dumps({"ts": time.time(), "step": name, "url": page.url, **data}, default=str) + "\n")
        self.f.flush()
        print(_c(f"-- step {self.n}: {name}", "magenta") + _c(f"  {page.url}", "dim"))


def book(page: Page, start_url: str, trace: Trace) -> dict:
    # 1. Search -----------------------------------------------------------------------------
    page.goto(start_url, wait_until="domcontentloaded")
    page.select_option("select[name='fromPort']", FROM_CITY)
    page.select_option("select[name='toPort']", TO_CITY)
    trace.step(page, "search_form", from_city=FROM_CITY, to_city=TO_CITY)
    page.click("input[type='submit'][value='Find Flights']")
    page.wait_for_url("**/reserve.php", timeout=TIMEOUT_MS)
    expect(page.locator("h3")).to_contain_text(f"Flights from {FROM_CITY} to {TO_CITY}")

    # 2. Pick the cheapest flight by parsing the price column -------------------------------
    rows = page.locator("table.table tbody tr")
    expect(rows.first).to_be_visible(timeout=TIMEOUT_MS)
    flights = []
    for i in range(rows.count()):
        cells = rows.nth(i).locator("td")
        shown_price = parse_money(cells.nth(5).inner_text())
        hidden = rows.nth(i).locator("input[name='price']")
        hidden_price = parse_money(hidden.get_attribute("value")) if hidden.count() else None
        flights.append({
            "row": i,
            "flight": cells.nth(1).inner_text().strip(),
            "airline": cells.nth(2).inner_text().strip(),
            "departs": cells.nth(3).inner_text().strip(),
            "arrives": cells.nth(4).inner_text().strip(),
            "price": shown_price,
            "form_price": hidden_price,
        })
    if not flights:
        raise AssertionError("no flights listed")
    for f in flights:
        print(_c(f"   {f['flight']:>6}  {f['airline']:<18} ${f['price']}", "dim"))
        if f["form_price"] is not None and f["form_price"] != f["price"]:
            print(_c(f"   ! flight {f['flight']}: shown ${f['price']} but form posts {f['form_price']}", "yellow"))

    cheapest_price = min(f["price"] for f in flights)
    ties = [f for f in flights if f["price"] == cheapest_price]
    chosen = ties[0]  # rule for ties: first listed (documented, deterministic)
    if len(ties) > 1:
        print(_c(f"   ! {len(ties)} flights tie at ${cheapest_price}; taking the first listed", "yellow"))
    print(_c(f"   cheapest: flight {chosen['flight']} ({chosen['airline']}) ${chosen['price']}", "cyan"))
    trace.step(page, "flights_listed", flights=flights, chosen=chosen)

    rows.nth(chosen["row"]).locator("input[type='submit']").click()
    page.wait_for_url("**/purchase.php", timeout=TIMEOUT_MS)

    # 3. Read what the purchase page claims we reserved (BlazeDemo ignores the choice!) -----
    body = page.locator("body").inner_text()
    m_flight = re.search(r"Flight Number:\s*(\S+)", body)
    m_price = re.search(r"\bPrice:\s*([\d.,]+)", body)
    m_total = re.search(r"Total Cost:\s*([\d.,]+)", body)
    purchase_page = {
        "flight": m_flight.group(1) if m_flight else None,
        "price": parse_money(m_price.group(1)) if m_price else None,
        "total": parse_money(m_total.group(1)) if m_total else None,
    }

    # 4. Fill the passenger + payment form --------------------------------------------------
    for field_id, value in PASSENGER.items():
        page.fill(f"#{field_id}", value)
    page.select_option("#cardType", CARD_TYPE)
    trace.step(page, "purchase_form_filled", purchase_page=purchase_page)
    page.click("input[type='submit'][value='Purchase Flight']")
    page.wait_for_url("**/confirmation.php", timeout=TIMEOUT_MS)

    # 5. Assert the confirmation ------------------------------------------------------------
    expect(page.locator("h1")).to_have_text("Thank you for your purchase today!")
    table = {}
    for r in page.locator("table.table tbody tr").all():
        tds = r.locator("td")
        if tds.count() >= 2:
            table[tds.nth(0).inner_text().strip()] = " ".join(tds.nth(1).inner_text().split())
    conf_id = table.get("Id", "")
    if not re.fullmatch(r"\d+", conf_id):
        raise AssertionError(f"confirmation Id missing/invalid: {conf_id!r}")
    trace.step(page, "confirmation", table=table)

    return {
        "success": True,
        "confirmation_id": conf_id,
        "flight": chosen["flight"],
        "airline": chosen["airline"],
        "price": str(chosen["price"]),
        "site_purchase_page_flight": purchase_page["flight"],
        "site_purchase_page_total": str(purchase_page["total"]) if purchase_page["total"] is not None else None,
        "site_charged_amount": table.get("Amount"),
        "status": table.get("Status"),
    }


def run(start_url: str, headless: bool, slow_mo: int) -> int:
    run_dir = REPO_ROOT / "runs" / f"tier1_{datetime.now():%Y%m%d_%H%M%S}"
    run_dir.mkdir(parents=True, exist_ok=True)
    print(_c(f"Tier 1 (deterministic Playwright)  start: {start_url}   trace: {run_dir}", "cyan"))
    t0 = time.time()
    result: dict = {"success": False}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=headless, slow_mo=slow_mo)
        page = browser.new_context(viewport={"width": 1280, "height": 800}).new_page()
        page.set_default_timeout(TIMEOUT_MS)
        install_429_retry(page)
        trace = Trace(run_dir)
        try:
            result = book(page, start_url, trace)
        except Exception as e:  # noqa: BLE001 - report any failure as a failed run
            result = {"success": False, "error": f"{type(e).__name__}: {e}".splitlines()[0]}
            try:
                page.screenshot(path=str(run_dir / "failure.png"), full_page=True)
            except Exception:
                pass
        finally:
            page.unroute_all(behavior="ignoreErrors")
            browser.close()

    elapsed = time.time() - t0
    result.update({"tier": 1, "seconds": round(elapsed, 2), "llm_calls": 0, "tokens_in": 0, "tokens_out": 0,
                   "http_429_retries": RETRIES["429"]})
    (run_dir / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    if result["success"]:
        print(_c(f"\n== Done in {elapsed:.1f}s, 0 LLM calls, tokens in/out 0/0 ==", "green"))
        print(_c(f"Confirmation Id: {result['confirmation_id']}. Flight number: {result['flight']} "
                 f"({result['airline']}). Price: ${result['price']}.", "green"))
        print(_c(f"Note: BlazeDemo ignores the chosen flight - its purchase page shows flight "
                 f"{result['site_purchase_page_flight']} (total {result['site_purchase_page_total']}) and the "
                 f"confirmation charges {result['site_charged_amount']}. We report the flight we chose.", "yellow"))
    else:
        print(_c(f"\n== FAILED after {elapsed:.1f}s: {result['error']} ==", "red"))
    print("RESULT_JSON: " + json.dumps(result))
    return 0 if result["success"] else 1


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start-url", default=DEFAULT_START_URL)
    ap.add_argument("--headless", action="store_true")
    ap.add_argument("--slow-mo", type=int, default=0, help="ms delay between Playwright actions (stage pacing)")
    a = ap.parse_args()
    sys.exit(run(a.start_url, a.headless, a.slow_mo))


if __name__ == "__main__":
    main()
