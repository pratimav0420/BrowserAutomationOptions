# Browser automation: five tiers, one task

Demos and deck for a 45-minute architect/developer session on the state of browser automation, from an Azure perspective.

Every demo runs the **same task** on the public demo site [BlazeDemo](https://blazedemo.com): book the cheapest Boston → London flight with test data and report the confirmation Id.

| Tier | Demo | Path |
|---|---|---|
| 1 Deterministic | Playwright script | `demos/tier1_playwright/` |
| 2 AI-assisted | Playwright + 2 schema-constrained LLM calls; Browser Use agent | `demos/c_ai_assisted/` |
| 3 Agentic browser | Foundry Browser Automation tool | `demos/b_foundry_browser_automation/` |
| 4 Computer use | Foundry Computer Use (CUA) agent + local Playwright harness | `demos/a_cua_foundry/` |
| all | Side-by-side comparison | `demos/compare/run_all.py` |
| all | Executed walkthrough notebook (outputs redacted) | `demo_walkthrough.ipynb` |
| deck | `deck/browser-automation.pptx` (speaker notes included) | `deck/` |

## Setup

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt     # Windows; use .venv/bin/python on macOS/Linux
.venv/Scripts/python -m playwright install chromium
cp .env.example .env    # then fill in your values
az login
```

**Azure prerequisites**
- A Foundry project and a model deployment that supports the `computer` tool (we used `gpt-5.4-mini`).
- Your identity needs the **Foundry User** role (formerly *Azure AI User*) on the Foundry resource. *Owner/Contributor alone return 403*, because they're control-plane roles.
- For tier 3: a Playwright Workspace plus a Browser Automation connection; see `demos/b_foundry_browser_automation/SETUP.md`.

## Demo A: Computer Use in Foundry

```bash
.venv/Scripts/python demos/a_cua_foundry/cua_browser.py                 # headed, asks before acknowledging safety checks
.venv/Scripts/python demos/a_cua_foundry/cua_browser.py --auto-approve  # rehearsal only
.venv/Scripts/python demos/a_cua_foundry/cua_browser.py --mode direct   # Responses API on the deployment, no agent
.venv/Scripts/python demos/a_cua_foundry/cua_browser.py --dry-run       # no Azure calls; tests the harness
```

How it works:
- Creates (or versions) a Foundry **prompt agent** with `ComputerTool()`.
- Sends the task and a screenshot, executes each `computer_call.actions[]` with Playwright, and returns a `computer_call_output` screenshot until the model answers in text.
- **Harness guardrails:** domain allow-list (`CUA_ALLOWED_HOSTS`), step budget (`--max-steps`), human approval of `pending_safety_checks`, and a red dot on every click for the audience.
- **Audit trail:** every screenshot plus `trace.jsonl` goes to `runs/cua_<timestamp>/`.
- **Known issue handled:** chaining with `previous_response_id` intermittently fails with *"No tool call found for computer call"*. The harness re-sends the `computer_call` item alongside its output.

Verified run (gpt-5.4-mini, eastus2): 5 agent steps, ~34 s, ~32.5k input / 570 output tokens.

## Other demos

```bash
.venv/Scripts/python demos/tier1_playwright/book_flight.py            # tier 1, add --headless / --slow-mo 300
.venv/Scripts/python demos/c_ai_assisted/hybrid_extract.py            # tier 2 hybrid (2 LLM calls)
.venv-browseruse/Scripts/python demos/c_ai_assisted/browser_use_agent.py   # tier 2 Browser Use (Python 3.11+, see requirements-browseruse.txt)
.venv/Scripts/python demos/b_foundry_browser_automation/browser_agent.py   # tier 3, see SETUP.md first
.venv/Scripts/python demos/compare/run_all.py                         # all of the above + demo A, prints a table
```

Last comparison run (single headless run each, gpt-5.4-mini):

| Approach | Task s | LLM calls / actions | Input tokens |
|---|---|---|---|
| 1 Playwright | 10 | 0 | 0 |
| 2 Playwright + LLM extract | 23 | 2 | 687 |
| 2 Browser Use agent | 66 | 13 | 58,088 |
| 3 Foundry Browser Automation | 32 | 13 actions | 8,777 |
| 4 Foundry Computer Use | 43 | 6 | 42,567 |

## Walkthrough notebook
`demo_walkthrough.ipynb` runs every tier in sequence, then shows each run's output, screenshots and artifact links, followed by a comparison table and chart. Every line of output goes through `redact()`, which masks endpoints, resource IDs, GUIDs, Live View URLs and local paths using values read from `.env`, so the saved notebook contains no environment details. Open it from the repo root with the `.venv` kernel, or re-execute it headless:

```bash
.venv/Scripts/python -m ipykernel install --sys-prefix --name browserautomation-venv   # once
.venv/Scripts/python -m nbconvert --to notebook --execute --inplace --ExecutePreprocessor.timeout=900 demo_walkthrough.ipynb
```

## Rehearsal tips
- BlazeDemo rate-limits (HTTP 429) under repeated runs; leave a few minutes between rehearsals.
- Demo B prints a **Live View URL**, which works like a credential. Don't project the terminal while it's on screen.
- BlazeDemo always confirms flight UA954 / 555 USD whatever you book; scripts report the flight they chose, agents report what the site shows.

## Deck
`deck/browser-automation.pptx` is generated by `deck/build.js` (content) and `deck/notes.js` (speaker notes). Rebuild and render previews with `bash deck/rebuild.sh` (needs Node and PowerPoint for previews).

## Notes
- `.env` and `runs/` are git-ignored. Don't commit real endpoints or IDs.
- BlazeDemo is a public test site built for automation. Don't point these demos at sites you don't own; consumer sites (e.g. travel aggregators) use bot detection, and their terms usually forbid automation.
