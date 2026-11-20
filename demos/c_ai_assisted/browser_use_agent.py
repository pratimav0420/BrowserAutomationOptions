"""
Tier 2 - AI-assisted automation with Browser Use (open-source agent framework), model on Foundry.

You give the framework a natural-language task; it owns the loop (observe page -> ask model ->
act). Browser Use 1.0 is a *code-writing* agent: each step the model writes a Python cell that
drives the browser over raw CDP, the framework runs it and feeds the output back.

    task (text) --> Browser Use agent loop --> Pydantic AI --> OpenAI client --> Foundry /openai/v1
                          |                                   (Entra ID bearer token, no key)
                          v
                  local Chromium (CDP)

!! Requirements: browser-use >= 1.0 needs Python >= 3.11, and this repo's main .venv is 3.10.
   So this script runs from its own venv:
       python3.12 -m venv .venv-browseruse
       .venv-browseruse/Scripts/python -m pip install -r demos/c_ai_assisted/requirements-browseruse.txt

Usage:
    .venv-browseruse/Scripts/python demos/c_ai_assisted/browser_use_agent.py            # headed
    .venv-browseruse/Scripts/python demos/c_ai_assisted/browser_use_agent.py --headless
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(REPO_ROOT / ".env")
os.environ.setdefault("ANONYMIZED_TELEMETRY", "false")  # no usage telemetry from the framework during the demo

DEFAULT_START_URL = "https://blazedemo.com"
DEFAULT_TASK = (
    "Book the cheapest flight from Boston to London. "
    "Use passenger name 'Jane Tester', address '1 Demo Street', city 'Testville', "
    "state 'WA', zip '98000', card type Visa, card number '4111111111111111', "
    "name on card 'Jane Tester'. Complete the purchase and then tell me the "
    "confirmation Id, the flight number and the price you paid."
)
EXTRA_RULES = (
    "Work only on https://blazedemo.com (a public demo site; the data is test data and safe to submit). "
    "The site sometimes answers 'Rate exceeded' (HTTP 429): if so, wait a second and retry. "
    "End your final answer with one line exactly like: "
    "RESULT: confirmation_id=<id>; flight=<flight number you chose>; price=<price shown for that flight>"
)


def _c(text: str, color: str) -> str:
    codes = {"dim": "2", "cyan": "36", "yellow": "33", "green": "32", "red": "31", "magenta": "35"}
    return f"\033[{codes[color]}m{text}\033[0m" if sys.stdout.isatty() else text


def build_model():
    """Foundry's /openai/v1 endpoint is OpenAI-compatible, so plain AsyncOpenAI works - we just pass an
    Entra ID token provider where the API key would go. Browser Use 1.0 accepts any Pydantic AI model."""
    from azure.identity import DefaultAzureCredential, get_bearer_token_provider
    from openai import AsyncOpenAI
    from pydantic_ai.models.openai import OpenAIResponsesModel
    from pydantic_ai.providers.openai import OpenAIProvider

    endpoint = os.environ["FOUNDRY_PROJECT_ENDPOINT"].rstrip("/")
    deployment = os.environ.get("AI_ASSISTED_MODEL_DEPLOYMENT_NAME") or os.environ["COMPUTER_USE_MODEL_DEPLOYMENT_NAME"]
    sync_provider = get_bearer_token_provider(DefaultAzureCredential(), "https://ai.azure.com/.default")
    # Cache the token: the agent can fire requests concurrently, and on a dev box each uncached fetch shells
    # out to `az` (seconds each). Concurrent `az` calls timed out in testing -> ClientAuthenticationError.
    cache: dict = {"token": None, "at": 0.0}
    lock = asyncio.Lock()

    async def token() -> str:  # AsyncOpenAI wants an async callable
        async with lock:
            if cache["token"] is None or time.time() - cache["at"] > 30 * 60:  # Entra tokens live >= 60 min
                cache["token"] = await asyncio.to_thread(sync_provider)
                cache["at"] = time.time()
            return cache["token"]

    client = AsyncOpenAI(base_url=f"{endpoint}/openai/v1", api_key=token)
    return OpenAIResponsesModel(deployment, provider=OpenAIProvider(openai_client=client)), deployment


async def run(task: str, start_url: str, headless: bool, max_steps: int, judge: bool) -> int:
    from browser_use import Agent, Browser

    run_dir = REPO_ROOT / "runs" / f"browseruse_{datetime.now():%Y%m%d_%H%M%S}"
    run_dir.mkdir(parents=True, exist_ok=True)
    print(_c(f"Task: {task}\nStart: {start_url}   trace: {run_dir}", "cyan"))
    t0 = time.time()
    result: dict = {"success": False}
    try:
        model, deployment = build_model()
        print(_c(f"Browser Use agent, model: Foundry deployment '{deployment}' (Entra ID auth)", "cyan"))
        browser = Browser("chromium", headless=headless, allowed_domains=["blazedemo.com"])
        agent = Agent(
            f"Start at {start_url}. {task}",
            llm=model,
            browser=browser,
            extend_system_message=EXTRA_RULES,
            workspace=run_dir / "workspace",
            judge=judge,
        )
        h = await agent.run(max_steps=max_steps, timeout=600)
        text = h.text or ""
        m = re.search(r"confirmation_id=\s*(\d+).*?flight=\s*([^;\n]+).*?price=\s*([^\n;]+)", text, re.S)
        result = {
            "success": h.status == "completed" and bool(m),
            "status": h.status,
            "confirmation_id": m.group(1) if m else None,
            "flight": m.group(2).strip() if m else None,
            "price": m.group(3).strip() if m else None,
            "final_text": text,
            "llm_calls": h.usage.get("requests", h.steps),
            "steps": h.steps,
            "tokens_in": h.usage.get("input", 0),
            "tokens_out": h.usage.get("output", 0),
            "tokens_cache_read": h.usage.get("cache_read", 0),
            "framework_reported_seconds": round(h.duration_s, 2),
            "framework_cost_usd": h.cost_usd,
            "error": h.error,
        }
        # keep the transcript (model messages incl. the code cells it wrote) for the post-mortem
        try:
            from pydantic_ai.messages import ModelMessagesTypeAdapter

            (run_dir / "messages.json").write_bytes(ModelMessagesTypeAdapter.dump_json(h.messages, indent=1))
        except Exception as e:  # noqa: BLE001
            print(_c(f"   (could not save transcript: {e})", "dim"))
    except Exception as e:  # noqa: BLE001
        result = {"success": False, "error": f"{type(e).__name__}: {e}".splitlines()[0]}

    elapsed = time.time() - t0
    result.update({"tier": 2, "seconds": round(elapsed, 2)})
    result.setdefault("llm_calls", 0)
    result.setdefault("tokens_in", 0)
    result.setdefault("tokens_out", 0)
    (run_dir / "result.json").write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    if result["success"]:
        print(_c(f"\n== Done in {result['steps']} steps, {elapsed:.0f}s, "
                 f"tokens in/out {result['tokens_in']}/{result['tokens_out']} ==", "green"))
        print(_c(result["final_text"], "green"))
    else:
        print(_c(f"\n== FAILED after {elapsed:.0f}s: {result.get('error') or result.get('status')} ==", "red"))
        if result.get("final_text"):
            print(result["final_text"])
    print("RESULT_JSON: " + json.dumps(result, default=str))
    return 0 if result["success"] else 1


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--task", default=DEFAULT_TASK)
    ap.add_argument("--start-url", default=DEFAULT_START_URL)
    ap.add_argument("--headless", action="store_true")
    ap.add_argument("--max-steps", type=int, default=30)
    ap.add_argument("--judge", action="store_true", help="let Browser Use run its LLM judge on the result (extra tokens)")
    a = ap.parse_args()
    sys.exit(asyncio.run(run(a.task, a.start_url, a.headless, a.max_steps, a.judge)))


if __name__ == "__main__":
    main()
