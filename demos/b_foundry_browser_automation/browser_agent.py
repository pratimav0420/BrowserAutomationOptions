"""
Demo B - Agentic browser automation with the Microsoft Foundry Browser Automation tool.

Architecture (the important part for the talk):

    +--------------+  task (text)   +-------------------------------+   MCP-style tool calls   +------------------------+
    | This script  | -------------> | Foundry Agent Service         | -----------------------> | Azure Playwright       |
    | (thin client)|                |  prompt agent                 |  create_browser_session  | Workspace (cloud       |
    |              | <------------- |  model: gpt-5.x / gpt-4.1 ... |  browser_navigate/click/ | browser, isolated      |
    +--------------+  stream of     |  tool:  browser_automation    |  type/fill_form/snapshot | session per run)       |
                      events +      +-------------------------------+ <----------------------- +------------------------+
                      final answer       the SERVICE runs the loop      accessibility snapshot            |
                                                                        (text), not pixels                v
                                                                                                    real website

Compared with Demo A (computer use) there is NO local browser and NO harness here: the agent
service owns the observe -> act -> verify loop and the browser runs in your Playwright Workspace.
Your code just sends the task and watches the event stream (and you can watch via Live View).

Usage:
    python demos/b_foundry_browser_automation/browser_agent.py
    python demos/b_foundry_browser_automation/browser_agent.py --task "..." --start-url https://blazedemo.com
    python demos/b_foundry_browser_automation/browser_agent.py --verbose   # print every stream event type
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path
import warnings
from typing import Any

from dotenv import load_dotenv

# The openai SDK doesn't know the Foundry-only "browser_automation" tool type and warns when echoing it.
warnings.filterwarnings("ignore", message="Pydantic serializer warnings")

REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(REPO_ROOT / ".env")

DEFAULT_START_URL = "https://blazedemo.com"
DEFAULT_TASK = (
    "Book the cheapest flight from Boston to London. "
    "Use passenger name 'Jane Tester', address '1 Demo Street', city 'Testville', "
    "state 'WA', zip '98000', card type Visa, card number '4111111111111111', "
    "name on card 'Jane Tester'. Complete the purchase and then tell me the "
    "confirmation Id, the flight number and the price you paid."
)
INSTRUCTIONS = """
You are a browser automation agent. Use the Browser Automation tool for every web interaction.
- Work only on the website you are given. Do not navigate to other domains.
- Create one browser session, reuse it for the whole task, and close it when you are done.
- Prefer clicking visible controls over guessing URLs. Re-read the page (snapshot) after each
  navigation and use the element refs from the latest snapshot.
- Call browser_snapshot WITHOUT a depth limit so buttons and inputs nested inside table rows or
  forms are visible; click the button/input element itself, not the row that contains it.
- Before choosing an option such as "the cheapest", list all options with their values and
  compare them explicitly.
- Use the normal browser tools (snapshot, click, type, fill form, select option). Do not run
  JavaScript/Playwright code.
- If the site shows a transient error (for example "Rate exceeded"), wait a few seconds and retry.
- Always call close_browser_session at the end, even if something failed.
- The data you are given is test data for a public demo site; it is safe to submit.
- Base your answer only on what the browser shows, not on prior knowledge.
- When the task is complete, reply with a short plain-text summary that includes any IDs/numbers shown.
"""

LIVE_VIEW_RE = re.compile(r"https://live\.playwright\.microsoft\.com/\S+", re.IGNORECASE)


def _get(obj: Any, name: str, default: Any = None) -> Any:
    """Read a field from either an SDK model object or a plain dict."""
    if isinstance(obj, dict):
        return obj.get(name, default)
    val = getattr(obj, name, None)
    if val is None and hasattr(obj, "model_extra") and obj.model_extra:
        val = obj.model_extra.get(name)
    return default if val is None else val


def _c(text: str, color: str) -> str:
    codes = {"dim": "2", "cyan": "36", "yellow": "33", "green": "32", "red": "31", "magenta": "35"}
    return f"\033[{codes[color]}m{text}\033[0m" if sys.stdout.isatty() else text


def _short(value: Any, limit: int = 140) -> str:
    s = value if isinstance(value, str) else json.dumps(value, default=str)
    s = s.replace("\n", " ")
    return s if len(s) <= limit else s[: limit - 3] + "..."


def build_agent_client():
    """Create/refresh a versioned prompt agent that has the Browser Automation tool attached."""
    from azure.ai.projects import AIProjectClient
    from azure.ai.projects.models import (
        BrowserAutomationTool,
        BrowserAutomationToolConnectionParameters,
        BrowserAutomationToolParameters,
        PromptAgentDefinition,
    )
    from azure.identity import DefaultAzureCredential

    endpoint = os.environ["FOUNDRY_PROJECT_ENDPOINT"]
    model = os.environ.get("BROWSER_AUTOMATION_MODEL_DEPLOYMENT_NAME") or os.environ["COMPUTER_USE_MODEL_DEPLOYMENT_NAME"]
    connection_id = os.environ["BROWSER_AUTOMATION_PROJECT_CONNECTION_ID"]
    agent_name = os.environ.get("BROWSER_AGENT_NAME", "browser-automation-demo")

    tool = BrowserAutomationTool(
        browser_automation=BrowserAutomationToolParameters(
            connection=BrowserAutomationToolConnectionParameters(project_connection_id=connection_id)
        )
    )
    # az CLI on Windows can take >10s (the default) to mint a token; be patient.
    credential = DefaultAzureCredential(process_timeout=60)
    project = AIProjectClient(endpoint=endpoint, credential=credential, allow_preview=True)
    agent = project.agents.create_version(
        agent_name=agent_name,
        definition=PromptAgentDefinition(model=model, instructions=INSTRUCTIONS, tools=[tool]),
        description="Prompt agent with the Foundry Browser Automation tool (Playwright Workspace) - demo.",
    )
    print(_c(f"Agent '{agent.name}' v{agent.version} on deployment '{model}' + browser_automation tool", "cyan"))
    # Browser runs can take minutes; give the HTTP client a generous timeout.
    openai = project.get_openai_client(agent_name=agent.name).with_options(timeout=900.0)
    return openai


def run(task: str, start_url: str, verbose: bool) -> None:
    run_dir = REPO_ROOT / "runs" / f"browser_{datetime.now():%Y%m%d_%H%M%S}"
    run_dir.mkdir(parents=True, exist_ok=True)
    trace = (run_dir / "events.jsonl").open("a", encoding="utf-8")

    full_task = f"Start at {start_url}. {task}"
    print(_c(f"Task: {full_task}\nTrace: {run_dir}", "cyan"))
    openai = build_agent_client()

    t0 = time.time()
    actions = 0
    final_text, usage, live_view, status = "", None, None, "unknown"
    pending: dict[str, float] = {}

    stream = openai.responses.create(input=full_task, stream=True, tool_choice="required")
    for event in stream:
        etype = _get(event, "type", "")
        if verbose:
            print(_c(f"   [{time.time() - t0:5.1f}s] {etype}", "dim"))

        if etype == "response.created":
            print(_c(f"Response {event.response.id} created - the agent service is now driving the browser", "dim"))

        elif etype == "response.output_item.added":
            item = event.item
            if _get(item, "type") == "remote_function_call":
                pending[_get(item, "call_id", "")] = time.time()

        elif etype == "response.output_item.done":
            item = event.item
            itype = _get(item, "type")
            data = item.model_dump() if hasattr(item, "model_dump") else dict(item)
            trace.write(json.dumps({"ts": time.time(), "item": data}, default=str) + "\n")
            trace.flush()
            if itype == "remote_function_call":
                actions += 1
                try:
                    args = json.loads(_get(item, "arguments") or "{}")
                except json.JSONDecodeError:
                    args = {"raw": _get(item, "arguments")}
                args.pop("browserSessionId", None)
                print(_c(f"\n-- action {actions}: {_get(item, 'name')}", "magenta") + "  " + _short(args))
            elif itype == "remote_function_call_output":
                out = _get(item, "output")
                started = pending.pop(_get(item, "call_id", ""), None)
                took = f" ({time.time() - started:.1f}s)" if started else ""
                text = out if isinstance(out, str) else json.dumps(out, default=str)
                # create_browser_session returns {"browserSessionId": ..., "liveViewUrl": ...}
                if not live_view and isinstance(out, dict) and out.get("liveViewUrl"):
                    live_view = out["liveViewUrl"]
                    print(_c(f"   LIVE VIEW (sensitive - open it to watch / take control): {live_view}", "yellow"))
                    text = "browser session created"
                print(_c(f"   result{took}: {_short(text, 160)}", "dim"))
            elif itype == "reasoning":
                for s in _get(item, "summary") or []:
                    if _get(s, "text"):
                        print(_c(f"   thinking: {_get(s, 'text')}", "dim"))
            elif itype not in ("message",):
                print(_c(f"   ({itype}) {_short(data, 160)}", "dim"))

        elif etype == "response.output_text.done":
            text = _get(event, "text", "")
            m = LIVE_VIEW_RE.search(text) if not live_view else None
            if m:
                live_view = m.group(0).rstrip(".,)")
                print(_c(f"\nLIVE VIEW (sensitive - do not share): {live_view}", "yellow"))
            final_text = text
            print(_c(f"\nAgent: {text}", "green"))

        elif etype in ("response.completed", "response.failed", "response.incomplete"):
            resp = event.response
            usage = _get(resp, "usage")
            status = _get(resp, "status", etype.split(".")[-1])
            if etype != "response.completed":
                print(_c(f"\nResponse {status}: {_get(resp, 'error') or _get(resp, 'incomplete_details')}", "red"))

        elif etype == "error":
            print(_c(f"\nStream error: {_get(event, 'message')} ({_get(event, 'code')})", "red"))
            status = "error"

    elapsed = time.time() - t0
    tin = _get(usage, "input_tokens", 0) or 0
    tout = _get(usage, "output_tokens", 0) or 0
    print(_c(f"\n== {status}: {actions} browser actions, {elapsed:.0f}s, tokens in/out {tin}/{tout} ==", "green"))
    print(_c(final_text or "(no final message)", "green"))
    trace.write(json.dumps({"ts": time.time(), "final": final_text, "status": status, "actions": actions,
                            "seconds": elapsed, "tokens_in": tin, "tokens_out": tout}) + "\n")
    trace.close()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--task", default=DEFAULT_TASK)
    ap.add_argument("--start-url", default=DEFAULT_START_URL)
    ap.add_argument("--verbose", action="store_true", help="print every stream event type")
    a = ap.parse_args()
    run(a.task, a.start_url, a.verbose)


if __name__ == "__main__":
    main()
