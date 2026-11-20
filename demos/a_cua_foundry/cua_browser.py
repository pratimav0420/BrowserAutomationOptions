"""
Demo A - Computer Use (CUA) in Microsoft Foundry, driving a real local browser.

Architecture (the important part for the talk):

    +-------------------+   screenshot + task    +----------------------------+
    |  This script      | ---------------------> | Foundry Agent Service      |
    |  (the "harness")  |                        |  prompt agent              |
    |                   | <--------------------- |  model: computer-use model |
    |  Playwright       |   computer_call:       |  tool:  {"type":"computer"}|
    |  Chromium (local) |   actions[] (click,    +----------------------------+
    +-------------------+   type, scroll, ...)
            |
            v   the harness, NOT the model, executes every action.
        real website  (default: https://blazedemo.com - a public demo booking site)

The model only ever sees pixels and only ever proposes actions. Execution, isolation,
allow-listing, approvals and logging are all the harness's responsibility.

Usage:
    python demos/a_cua_foundry/cua_browser.py
    python demos/a_cua_foundry/cua_browser.py --task "..." --start-url https://blazedemo.com
    python demos/a_cua_foundry/cua_browser.py --dry-run        # no Azure calls; tests the harness
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from dotenv import load_dotenv
from playwright.sync_api import Page, sync_playwright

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
You are a browser automation agent operating a Chromium browser through screenshots.
- Work only on the website you are given. Do not navigate to other domains.
- Prefer clicking visible controls over guessing URLs.
- The data you are given is test data for a demo site; it is safe to submit.
- When the task is complete, stop calling the computer tool and reply with a short
  plain-text summary of the result (include any IDs/numbers shown on screen).
"""

VIEWPORT = {"width": 1280, "height": 800}

# CUA key names -> Playwright key names
KEY_MAP = {
    "ENTER": "Enter", "RETURN": "Enter", "TAB": "Tab", "ESC": "Escape", "ESCAPE": "Escape",
    "SPACE": " ", "BACKSPACE": "Backspace", "DELETE": "Delete", "DEL": "Delete",
    "UP": "ArrowUp", "DOWN": "ArrowDown", "LEFT": "ArrowLeft", "RIGHT": "ArrowRight",
    "ARROWUP": "ArrowUp", "ARROWDOWN": "ArrowDown", "ARROWLEFT": "ArrowLeft", "ARROWRIGHT": "ArrowRight",
    "HOME": "Home", "END": "End", "PAGEUP": "PageUp", "PAGEDOWN": "PageDown",
    "CTRL": "Control", "CONTROL": "Control", "ALT": "Alt", "SHIFT": "Shift",
    "CMD": "Meta", "META": "Meta", "SUPER": "Meta", "WIN": "Meta",
}


# --------------------------------------------------------------------------- helpers
def _get(obj: Any, name: str, default: Any = None) -> Any:
    """Read a field from either an SDK model object or a plain dict."""
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _c(text: str, color: str) -> str:
    codes = {"dim": "2", "cyan": "36", "yellow": "33", "green": "32", "red": "31", "magenta": "35"}
    return f"\033[{codes[color]}m{text}\033[0m" if sys.stdout.isatty() else text


class Harness:
    """Owns the browser. Executes model-proposed actions and returns screenshots."""

    def __init__(self, page: Page, run_dir: Path, allowed_hosts: set[str]):
        self.page = page
        self.run_dir = run_dir
        self.allowed_hosts = allowed_hosts
        self.shot_no = 0
        self.trace = (run_dir / "trace.jsonl").open("a", encoding="utf-8")
        page.context.on("page", self._on_new_page)  # follow links that open new tabs

    def _on_new_page(self, new_page: Page) -> None:
        new_page.set_viewport_size(VIEWPORT)
        self.page = new_page
        self.log("harness", {"event": "switched_to_new_tab"})

    def log(self, kind: str, data: dict) -> None:
        self.trace.write(json.dumps({"ts": time.time(), "kind": kind, **data}, default=str) + "\n")
        self.trace.flush()

    # -- guardrail: domain allow-list enforced by the harness, not the model
    def check_domain(self) -> None:
        host = urlparse(self.page.url).hostname or ""
        if self.allowed_hosts and not any(host == h or host.endswith("." + h) for h in self.allowed_hosts):
            raise PermissionError(f"Blocked: navigated to non-allow-listed host '{host}'")

    def _marker(self, x: int, y: int) -> None:
        """Draw a short-lived red dot where we click - purely for the live audience."""
        try:
            self.page.evaluate(
                """([x, y]) => { const d = document.createElement('div');
                Object.assign(d.style, {position:'fixed', left:(x-10)+'px', top:(y-10)+'px', width:'20px',
                  height:'20px', borderRadius:'50%', background:'rgba(255,0,0,.55)', border:'2px solid red',
                  zIndex:2147483647, pointerEvents:'none'});
                document.body.appendChild(d); setTimeout(() => d.remove(), 900); }""",
                [x, y],
            )
        except Exception:
            pass

    def execute(self, action: Any) -> str:
        t = _get(action, "type")
        x, y = _get(action, "x"), _get(action, "y")
        p = self.page
        if t == "click":
            button = _get(action, "button", "left") or "left"
            if button == "back":
                p.go_back()
            elif button == "forward":
                p.go_forward()
            else:
                self._marker(x, y)
                p.mouse.click(x, y, button={"wheel": "middle"}.get(button, button))
            desc = f"click {button} @ ({x},{y})"
        elif t == "double_click":
            self._marker(x, y)
            p.mouse.dblclick(x, y)
            desc = f"double_click @ ({x},{y})"
        elif t == "type":
            text = _get(action, "text", "")
            p.keyboard.type(text, delay=20)
            desc = f"type {text!r}"
        elif t in ("keypress", "key"):
            keys = [KEY_MAP.get(str(k).upper(), str(k)) for k in (_get(action, "keys") or [])]
            p.keyboard.press("+".join(keys))
            desc = f"keypress {'+'.join(keys)}"
        elif t == "scroll":
            sx, sy = _get(action, "scroll_x", 0) or 0, _get(action, "scroll_y", 0) or 0
            p.mouse.move(x, y)
            p.mouse.wheel(sx, sy)
            desc = f"scroll ({sx},{sy}) @ ({x},{y})"
        elif t == "move":
            p.mouse.move(x, y)
            desc = f"move ({x},{y})"
        elif t == "drag":
            path = [(_get(pt, "x"), _get(pt, "y")) for pt in (_get(action, "path") or [])]
            if path:
                p.mouse.move(*path[0])
                p.mouse.down()
                for pt in path[1:]:
                    p.mouse.move(*pt)
                p.mouse.up()
            desc = f"drag {path}"
        elif t == "wait":
            time.sleep(2)
            desc = "wait 2s"
        elif t == "screenshot":
            desc = "screenshot"
        else:
            desc = f"UNSUPPORTED action {t!r} (ignored)"
        try:
            p.wait_for_load_state("domcontentloaded", timeout=5000)
        except Exception:
            pass
        time.sleep(0.4)  # let the UI settle before we capture
        self.check_domain()
        self.log("action", {"action": t, "desc": desc, "url": self.page.url})
        return desc

    def screenshot_data_url(self) -> str:
        # A click can trigger navigation; capturing mid-load raises "Unable to capture screenshot".
        for attempt in range(4):
            try:
                self.page.wait_for_load_state("load", timeout=10000)
                png = self.page.screenshot(full_page=False)
                break
            except Exception:
                if attempt == 3:
                    raise
                time.sleep(1.0)
        self.shot_no += 1
        (self.run_dir / f"step_{self.shot_no:02d}.png").write_bytes(png)
        return "data:image/png;base64," + base64.b64encode(png).decode()


def approve_safety_checks(checks: list, auto_approve: bool) -> bool:
    """Human-in-the-loop gate. The model raises these; a human must acknowledge them."""
    if not checks:
        return True
    print(_c("\n!! The model raised safety checks:", "red"))
    for c in checks:
        print(_c(f"   [{_get(c, 'code')}] {_get(c, 'message')}", "red"))
    if auto_approve:
        print(_c("   --auto-approve set: acknowledging (do NOT do this in production)", "yellow"))
        return True
    return input("   Acknowledge and continue? [y/N] ").strip().lower() in ("y", "yes")


def print_model_output(response: Any) -> str:
    """Print reasoning summaries and assistant text; return the final text."""
    final = []
    for item in _get(response, "output") or []:
        it = _get(item, "type")
        if it == "reasoning":
            for s in _get(item, "summary") or []:
                txt = _get(s, "text")
                if txt:
                    print(_c(f"   thinking: {txt}", "dim"))
        elif it == "message":
            for part in _get(item, "content") or []:
                txt = _get(part, "text") or _get(part, "refusal")
                if txt:
                    final.append(txt)
    return "\n".join(final)


def create_with_retry(openai: Any, fallback_input: list | None = None, **kwargs: Any) -> Any:
    """responses.create that survives a known intermittent issue: the stored previous response
    occasionally can't be resolved for chaining ("No tool call found for computer call ...").
    Fix: re-send the computer_call item itself next to its output so the server doesn't depend on
    stored state. Lesson for the deck: don't assume server-side conversation state is always there."""
    import openai as _oa
    try:
        return openai.responses.create(**kwargs)
    except _oa.BadRequestError as e:
        if "No tool call found" not in str(e) or not fallback_input:
            raise
        print(_c("   (stored call not found - re-sending call item with its output)", "yellow"))
        return openai.responses.create(**{**kwargs, "input": fallback_input})


# --------------------------------------------------------------------------- Foundry
def build_foundry_client(mode: str):
    """
    mode="agent"  -> Foundry Agent Service: a versioned prompt agent owns model+tools+instructions
                     (needs the 'Azure AI User' role on the Foundry resource).
    mode="direct" -> Responses API straight against the model deployment; the caller passes
                     model/tools/instructions on every call (inference rights only).
    Returns (openai_client, extra_kwargs merged into every responses.create call).
    """
    from azure.ai.projects import AIProjectClient
    from azure.ai.projects.models import ComputerTool, PromptAgentDefinition
    from azure.identity import DefaultAzureCredential

    endpoint = os.environ["FOUNDRY_PROJECT_ENDPOINT"]
    model = os.environ["COMPUTER_USE_MODEL_DEPLOYMENT_NAME"]
    agent_name = os.environ.get("CUA_AGENT_NAME", "cua-browser-demo")

    project = AIProjectClient(endpoint=endpoint, credential=DefaultAzureCredential())
    if mode == "direct":
        print(_c(f"Direct Responses API on deployment '{model}' (no agent)", "cyan"))
        return project.get_openai_client(), {
            "model": model, "tools": [{"type": "computer"}], "instructions": INSTRUCTIONS,
            "reasoning": {"summary": "concise"},
        }
    agent = project.agents.create_version(
        agent_name=agent_name,
        definition=PromptAgentDefinition(model=model, instructions=INSTRUCTIONS, tools=[ComputerTool()]),
        description="Computer-use agent driving a local Playwright browser (demo).",
    )
    print(_c(f"Agent '{agent.name}' v{agent.version} on deployment '{model}'", "cyan"))
    # Bind the OpenAI client to the agent's own endpoint (Agent Service holds model/tools/instructions).
    agent_project = AIProjectClient(endpoint=endpoint, credential=DefaultAzureCredential(), allow_preview=True)
    return agent_project.get_openai_client(agent_name=agent.name), {}


def run(task: str, start_url: str, max_steps: int, auto_approve: bool, headless: bool, dry_run: bool, mode: str) -> None:
    run_dir = REPO_ROOT / "runs" / f"cua_{datetime.now():%Y%m%d_%H%M%S}"
    run_dir.mkdir(parents=True, exist_ok=True)
    allowed = {h.strip() for h in os.environ.get("CUA_ALLOWED_HOSTS", urlparse(start_url).hostname or "").split(",") if h.strip()}

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=headless, args=["--disable-extensions", "--disable-file-system"])
        context = browser.new_context(viewport=VIEWPORT, device_scale_factor=1)  # 1:1 pixels <-> coordinates
        page = context.new_page()
        page.goto(start_url)
        h = Harness(page, run_dir, allowed)
        print(_c(f"Task: {task}\nStart: {start_url}   allow-list: {sorted(allowed)}   trace: {run_dir}", "cyan"))

        if dry_run:
            return _dry_run(h)

        openai, extra = build_foundry_client(mode)
        t0 = time.time()
        response = create_with_retry(
            openai,
            input=[{"role": "user", "content": [
                {"type": "input_text", "text": task},
                {"type": "input_image", "image_url": h.screenshot_data_url(), "detail": "original"},
            ]}],
            **extra,
            truncation="auto",
        )
        usage_in = usage_out = 0
        for step in range(1, max_steps + 1):
            u = _get(response, "usage")
            usage_in += _get(u, "input_tokens", 0) or 0
            usage_out += _get(u, "output_tokens", 0) or 0
            text = print_model_output(response)

            calls = [o for o in (_get(response, "output") or []) if _get(o, "type") == "computer_call"]
            if not calls:
                print(_c(f"\n== Done in {step - 1} steps, {time.time() - t0:.0f}s, "
                         f"tokens in/out {usage_in}/{usage_out} ==", "green"))
                print(_c(text or "(no final message)", "green"))
                h.log("final", {"text": text, "steps": step - 1, "tokens_in": usage_in, "tokens_out": usage_out})
                break

            call = calls[0]
            actions = _get(call, "actions") or ([_get(call, "action")] if _get(call, "action") else [])
            checks = _get(call, "pending_safety_checks") or []
            if not approve_safety_checks(checks, auto_approve):
                print(_c("Stopped by user at safety check.", "red"))
                break

            print(_c(f"\n-- step {step}: {len(actions)} action(s)", "magenta"))
            for a in actions:
                print("   " + h.execute(a))

            ack = [{"id": _get(c, "id"), "code": _get(c, "code"), "message": _get(c, "message")} for c in checks]
            call_output = {
                "type": "computer_call_output",
                "call_id": _get(call, "call_id"),
                "acknowledged_safety_checks": ack,
                "output": {"type": "computer_screenshot", "image_url": h.screenshot_data_url(), "detail": "original"},
            }
            response = create_with_retry(
                openai,
                fallback_input=[call.model_dump(exclude_none=True), call_output],
                previous_response_id=response.id,
                input=[call_output],
                **extra,
                truncation="auto",
            )
        else:
            print(_c(f"Reached max steps ({max_steps}).", "yellow"))

        if not headless:
            input("\nPress Enter to close the browser...")
        browser.close()


def _dry_run(h: Harness) -> None:
    """Exercise the executor with scripted actions (no model) to validate the harness."""
    scripted = [
        {"type": "click", "x": 640, "y": 300, "button": "left"},
        {"type": "screenshot"},
        {"type": "scroll", "x": 640, "y": 400, "scroll_x": 0, "scroll_y": 300},
        {"type": "keypress", "keys": ["CTRL", "HOME"]},
        {"type": "wait"},
    ]
    for a in scripted:
        print("   " + h.execute(a))
        h.screenshot_data_url()
    print(_c(f"Dry run OK - {h.shot_no} screenshots in {h.run_dir}", "green"))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--task", default=DEFAULT_TASK)
    ap.add_argument("--start-url", default=DEFAULT_START_URL)
    ap.add_argument("--max-steps", type=int, default=30)
    ap.add_argument("--auto-approve", action="store_true", help="auto-acknowledge safety checks (rehearsal only)")
    ap.add_argument("--headless", action="store_true")
    ap.add_argument("--mode", choices=["agent", "direct"], default=os.environ.get("CUA_MODE", "agent"),
                    help="agent = Foundry Agent Service prompt agent; direct = Responses API on the deployment")
    ap.add_argument("--dry-run", action="store_true", help="no Azure calls; test the Playwright harness only")
    a = ap.parse_args()
    run(a.task, a.start_url, a.max_steps, a.auto_approve, a.headless, a.dry_run, a.mode)


if __name__ == "__main__":
    main()
