// Speaker notes, keyed by slide number. Timing cues in [brackets]; total ≈ 45 min incl. demos.
module.exports = {
1: `[0:00 – 1 min]

Welcome. The next 45 minutes are about the state of browser automation: what's changed, which approaches exist today, and above all what each one means architecturally if you build it on Azure.

The five colored blocks on this slide are the structure of the talk. They're five tiers of browser automation, from plain deterministic scripts on the left to general-purpose computer agents on the right. You'll see the same five-block tracker in the top-right corner of every slide, so you always know where we are.

How the session runs:
- About 10 minutes framing the problem and the vocabulary.
- About 20 minutes walking the tiers, with four short live demos: Playwright plus MCP, an AI-assisted script, the Foundry Browser Automation tool, and Computer Use in Foundry.
- About 12 minutes on architecture: reference architecture, security, reliability, cost, and a decision framework.
- Takeaways and questions at the end.

Every demo does the SAME task on the same public demo site, BlazeDemo: book the cheapest flight from Boston to London with test data and read back the confirmation number. That lets us compare like for like: same task, different tier, different cost, latency and risk.

Why BlazeDemo and not a real travel site like Kayak: real consumer sites run bot detection and CAPTCHAs. The Foundry Browser Automation tool explicitly doesn't support bypassing those, and nor should we. Automating sites you don't own also raises terms-of-service questions. BlazeDemo exists precisely for automation demos.`,

2: `[1:00 – 3 min]

This is the mental model for the whole talk. Read the staircase top to bottom.

Tier 1, Deterministic: Playwright, Selenium, Puppeteer. Your code decides every single step. The browser does exactly what you wrote.

Tier 2, AI-assisted: Stagehand, Browser Use, Skyvern. The code still owns the workflow, but at specific brittle steps (find the cheapest flight, locate the submit button whatever it's called today) you call an LLM. The LLM fills in a step; it doesn't own the flow.

Tier 3, Agentic browser: here the Foundry Browser Automation tool. You give an agent a goal in natural language; the agent decides the steps and a managed browser executes them. The agent perceives the page structurally, through the DOM or accessibility tree.

Tier 4, Computer Use: the model works from screenshots, pixels only, and emits mouse and keyboard actions. Crucially, YOUR harness executes those actions. That's why it works on things with no DOM at all: desktop apps, Citrix, canvas UIs.

Tier 5, General-purpose agents: OpenClaw, Microsoft Scout. The agent decides not only how to do a task but which tasks to do, running for long periods across many apps.

The single question that separates the tiers: who decides the next action, and who executes it? Keep asking it for every design.

Two points on the right of the slide: going down, autonomy, generality, cost and blast radius rise, while predictability, speed and auditability fall. Neither direction is "better".

The italic line at bottom-left is the key message of the talk: real systems mix tiers. You choose per step, not per project. We'll come back to that with a concrete pattern at the end.`,

3: `[3:00 – 2 min]

Why talk about this now? Four things changed in roughly the last 18 months.

One: models that see and act. Computer use started as a gated preview model. In Foundry today it's a generally available tool type: you add {"type": "computer"} to an agent and the model returns batched UI actions. In our demo even a mini model, gpt-5.4-mini, completed the booking end to end.

Two: structured perception. Tools like Playwright MCP and Browser Use don't send the model a picture; they send an accessibility-tree snapshot with element references. That's far cheaper in tokens and far less ambiguous than pixels. This is the middle ground between selectors and screenshots.

Three: a protocol for tools. The Model Context Protocol made "drive a browser" a pluggable capability. The same Playwright MCP server works from VS Code and Copilot, from Claude, and from Foundry agents. Browser automation stopped being a library you integrate and became a tool you attach.

Four: managed, isolated browsers. Running browser fleets securely used to be the painful part. Playwright Workspaces (the evolution of Microsoft Playwright Testing) hosts cloud browsers, and the Foundry Browser Automation tool sits on top of it. It went GA in October 2026, with Live View so a human can watch, plus take-over and session recordings.

Net effect: the hard parts moved. Getting a model to click the right thing is mostly solved for common web UIs. The hard parts now are identity, isolation, reliability, cost and governance, which is why the second half of this talk is about architecture.`,

4: `[5:00 – 2 min]

Before the tiers, a shared vocabulary. Every browser automation system, from a Selenium script to Microsoft Scout, has the same five parts:

- Planner: decides the next action.
- Perception: how the system observes the page (CSS/XPath selectors, an accessibility tree, or raw pixels).
- Actuator: what actually performs the action (the Playwright API, a managed tool, or a harness moving a mouse).
- Browser runtime: where the browser physically runs, and therefore the isolation and network boundary.
- Guardrails and traces: what stops bad actions and records what happened.

The table shows how ownership shifts by tier. Look down the Perception column: selectors, then selectors plus LLM extraction, then accessibility snapshots, then pixels. And the Runtime column: CI agents and Playwright Workspaces for tiers 1-2, a Microsoft-hosted Playwright Workspace session for tier 3, but for tier 4 it's your sandbox (a container, a VM, or a Windows 365 Cloud PC), because you execute the actions.

The architectural consequence: the higher the tier, the more the planner moves to the model, but the runtime and guardrails never stop being your responsibility. Even with the fully managed browser tool you still decide scope, credentials and network access.

Keep this table in mind; the reference architecture later is this table drawn as boxes.`,

5: `[7:00 – 2 min]

Tier 1, deterministic. This is still the backbone, and nothing on later slides changes that.

The code on the right is the shape of our tier-1 baseline for BlazeDemo: go to the site, select Boston and London, submit, read the price column, click the cheapest row, fill the form, and assert that the confirmation page says "Thank you". Every step is explicit. It runs in a couple of seconds, uses zero tokens, and does the same thing every time. And the assertion at the end makes success objective.

Where it breaks: selectors drift. Someone renames a class, an A/B test moves a button, a cookie banner appears, and the script fails. It also can't cope with variation nobody wrote code for, and every new workflow becomes a developer ticket. Those are exactly the gaps tiers 2-4 fill.

On Azure:
- Playwright Workspaces runs tests and automation against cloud-hosted browsers at high parallelism, so you don't maintain browser images. Same service the Foundry tool uses later.
- Azure Pipelines or GitHub Actions for CI-driven runs.
- Azure Container Apps Jobs if you're doing RPA-style scheduled automation rather than testing: scale to zero, pay per execution.
- Key Vault, accessed through managed identity, for any credentials the script needs.

Guidance: if a flow is stable and high volume, script it, even in an "AI-first" architecture. An agent that books a flight 10,000 times a day is a very expensive way to run a for-loop.`,

6: `[9:00 – 1 min slide + ~4 min DEMO]

Playwright MCP is the bridge between tier 1 and the agentic tiers.

Three boxes: an agent host on the left (VS Code with Copilot, Claude, or a Foundry agent), the Playwright MCP server in the middle, and the browser on the right. The host calls tools such as browser_navigate, browser_snapshot, browser_click and browser_type over MCP; the server drives the browser over the Chrome DevTools Protocol.

Look at the code block, because this is the important part: what the model actually sees. Not a screenshot, but an accessibility snapshot, a compact YAML-like tree of roles, names and refs. The model replies "click ref e16", and the server resolves that ref to the exact element. That's why MCP-based browsing is precise and much cheaper than vision: no pixel coordinates, no guessing.

Points on the right:
- Targeting by ref is precise and cheap.
- The same tool surface works from an IDE during development and from a production agent.
- Playwright Workspaces can host the MCP server's browsers remotely, so browsers leave the developer machine and run in an isolated, managed environment.
- The trade-off: the agent plans every step, so you pay a model round trip per step. It's agentic, not scripted.

>>> SWITCH TO DEMO: Playwright + MCP (your existing demo). Suggested beats: (1) show the snapshot output; (2) ask the agent to do the BlazeDemo booking; (3) point out the tool calls in the log; (4) note how many steps and model calls it took. Keep it to ~4 minutes.`,

7: `[14:00 – 2 min slide + ~3 min DEMO C]

Tier 2, AI-assisted. The workflow stays in code; you sprinkle LLM calls only where determinism is brittle.

The flow diagram is our BlazeDemo booking. Four of five steps are plain Playwright. Only "pick the cheapest flight", which in the real world means reading a results table whose structure keeps changing, is an LLM extract step. The LLM returns a typed result (a JSON schema with flight number and price), the code validates it and continues deterministically.

The three popular libraries:
- Stagehand (Browserbase): act, extract and observe primitives on top of Playwright. Its killer feature is action caching: once the LLM resolves "click the submit button" to a selector, that's cached and replayed without the LLM next time. Self-healing scripts, in effect.
- Browser Use: a Python agent loop over a compact DOM representation. Bring your own model, including Azure OpenAI deployments in Foundry. It sits on the boundary between tier 2 and tier 3.
- Skyvern: vision plus DOM, with a workflow builder; strong when you fill similar forms across many different sites.

Design considerations on the right:
- Always put LLM steps behind typed outputs and validate them. Never let free text drive a click.
- Cache and replay, so the LLM's work becomes the next run's script.
- On Azure, call models through the Foundry project's OpenAI-compatible endpoint, /openai/v1, with Entra ID tokens. No API keys in config.
- Cost scales with the number of LLM steps, not with the length of the workflow. That makes tier 2 economical at volume.

>>> DEMO C (two short runs):
  1. python demos/c_ai_assisted/hybrid_extract.py
     Playwright does the stable steps; exactly two LLM calls with a strict JSON schema (pick the cheapest flight from page text, read the confirmation). The model's pick is validated against the page before clicking. About 700 input tokens in total.
  2. .venv-browseruse/Scripts/python demos/c_ai_assisted/browser_use_agent.py   (needs Python 3.11+, separate venv)
     Browser Use 1.0 running on our Foundry deployment via Entra ID. Point out that it's really an agent loop: the model writes Python/JS cells that drive the browser, 13-20 steps and tens of thousands of tokens. It sits on the tier 2/3 boundary.
Lesson from building it: on BlazeDemo, a <form> element sits between <tr> and <td>, so a "6th column" selector read "1:45 PM" as $145. Our validation caught it before clicking; Browser Use's agent also misread columns first and recovered. Brittle selectors don't disappear with AI. They move into code the model writes, so validate.`,

8: `[19:00 – 2 min slide + ~4 min DEMO B]

Tier 3: the Foundry Browser Automation tool. This is the managed answer to "I want an agent that can use the web without me running browsers."

Read the diagram left to right. An app or user gives a natural-language task to a Foundry agent: a versioned prompt agent bound to a model deployment. The agent has the Browser Automation tool attached. Under the hood, the tool is a managed remote MCP client: Foundry Agent Service runs the observe-act-verify loop and calls the Playwright Workspaces MCP server through a project connection, authenticating as the project's managed identity. The workspace spins up an isolated cloud browser session, owned by its creator and not shareable. Entra ID and RBAC apply end to end: in our setup the workspace has access keys disabled, and the project managed identity holds the Playwright Workspace Contributor role on it.

What the model sees: text accessibility snapshots with element refs, the same idea as Playwright MCP, not screenshots. Screenshots exist only as evidence. That's why this tier is so much cheaper in tokens than computer use.

What you get:
- No browser fleet to build, patch or scale.
- Live View: you can watch the agent's browser in real time, and take control, which is how sign-in, MFA and one-time passcodes are handled. A human steps in, then hands back.
- Session artifacts: screenshots, console messages, network requests and recordings, stored in your own storage through the Playwright Workspace.
- It's GA as of October 2026.

What you still design:
- Scope: what sites, what the task may and may not do, set in agent instructions and governance.
- The tool surface: the agent gets roughly 25 tools, from navigate, snapshot, click and fill_form up to browser_evaluate and browser_run_code (arbitrary Playwright code). Scope what it should use in the instructions.
- Secrets: Key Vault integration is in preview (browser_fill_secrets / browser_list_secrets). Note the documented caveat: with a prompt agent, the model can access the secret value; hosted agents can keep it hidden. That matters for your threat model.
- Private web apps behind a VNet: preview.
- Region: Playwright Workspaces is offered in fewer regions than Foundry. Our Foundry is in East US 2 but the workspace had to go in East US, so plan for data residency and latency.
- Limits: sessions are cleaned up after 15 minutes idle, and each command times out after 3.5 minutes. Design tasks to be bounded.

Not supported, by design: CAPTCHAs and bot walls (no stealth browsing), saved browser profiles or cookies, extensions, proxies or static egress IPs. If your use case needs those, this tool isn't the answer, and you should question whether automating that site is appropriate at all.

>>> DEMO B: run demos/b_foundry_browser_automation. Show the agent in the Foundry portal, start the BlazeDemo task, open Live View if it's available, and show the final answer with the confirmation id. Mention the time and the fact that we ran zero browser infrastructure.`,

"8b": `[23:00 – 1.5 min, right after DEMO B]

What building demo B taught us. The headline numbers: 13 browser actions, about 25 seconds, under 9 thousand input tokens on gpt-5.4-mini. Compare that to computer use, around 32 thousand tokens for the same task, because here the model reads compact text snapshots instead of screenshots, and there's no harness to write at all.

Four lessons:

1. The connection is the architecture. The tool connects to your Playwright Workspace through a project connection of type PlaywrightWorkspace. We authenticate with the project's managed identity against the MCP endpoint, and turned workspace access keys off entirely. The older docs' wss "browsers" endpoint did not work as the target; the MCP endpoint did. Setup is in demos/b_foundry_browser_automation/SETUP.md.

2. Snapshot depth bit us. On an early run, the model asked for a shallow accessibility snapshot. The "Choose This Flight" buttons sit inside table rows, so they weren't in it. The agent improvised and booked the first flight, not the cheapest, and reported success. Two lessons: tell the agent how to observe (we instruct full snapshots and clicking the button itself), and verify outcomes independently instead of trusting the model's summary.

3. The tool surface is wide. When stuck, the model reached for browser_run_code, which executes arbitrary Playwright code, and even tried the secrets tool. On a prompt agent you get the whole tool set. Constrain it in instructions, review traces, and consider a hosted agent if you need tighter control.

4. The Live View URL is a credential. Anyone holding it can watch the session and take control. Don't log it, don't paste it in chat, and don't show it on a projected terminal.

Bonus operational note: BlazeDemo itself rate-limits (HTTP 429) under repeated runs. The agent correctly reported the failure rather than pretending. Real targets will do the same, so build backoff into scheduling.`,

9: `[25:00 – 2 min]

Tier 4, Computer Use. The architecture is a loop, and the most important thing on the slide is which half is yours.

Walk the loop clockwise from top-left:
1. Your harness takes a screenshot of the browser viewport: a PNG at exactly the pixel size the model will reason about.
2. You send it with the task to a Foundry agent whose tool list contains {"type": "computer"}.
3. The model replies with a computer_call containing an actions array: click at x,y; type this text; press Enter; scroll; drag. In the GA tool these are batched. One call can contain a whole sequence.
4. Your harness executes those actions in a browser or VM you control, takes a new screenshot, and sends it back as a computer_call_output. Repeat until the model stops asking for actions and replies with text.

Foundry owns: the model, the agent definition (versioned, so you can roll forward and back), safety checks (the model raises pending_safety_checks when it detects things like malicious instructions on the page or a sensitive domain), and the response state that chains turns through previous_response_id.

You own: the execution environment and its isolation, the domain allow-list, step budgets, human approval when safety checks fire, and the audit trace. The model never touches the world directly. It only proposes. That's a strong security property if you build the harness properly, and a big hole if you don't.

Why choose tier 4 over tier 3? When there's no usable DOM: legacy desktop apps, Citrix or VDI sessions, canvas-heavy UIs, remote consoles. If the target is a normal web app, tier 3 is usually cheaper and more robust, because structure beats pixels.

>>> DEMO A next, after the code slide.`,

10: `[27:00 – 1 min slide + ~4 min DEMO A]

This is the real core of our demo (demos/a_cua_foundry/cua_browser.py), lightly trimmed. Walk it top to bottom:

- create_version registers a versioned prompt agent in Foundry: model deployment, instructions, and the ComputerTool. Model, rules and tools live server-side, not scattered in client config.
- get_openai_client(agent_name=...) gives an OpenAI-compatible client bound to that agent's endpoint, authenticated with Entra ID through DefaultAzureCredential.
- The first responses.create sends the task text plus a screenshot.
- The while loop runs as long as the model returns a computer_call.
- If pending_safety_checks are present, we stop and ask a human. In the demo there's an --auto-approve flag for rehearsal only.
- We execute each batched action through our harness, which is Playwright moving the mouse and typing.
- check_domain is our own guardrail: if the browser ever lands on a host outside the allow-list, the harness raises and the run stops. The model cannot override it.
- We send back computer_call_output with the new screenshot, chained with previous_response_id.

The four callouts on the right summarize the design points: versioned agent, batched actions, explicit safety acknowledgement, and the harness boundary.

>>> DEMO A: run
    python demos/a_cua_foundry/cua_browser.py
Show the headed browser; red dots mark each click so the audience can follow. Point out the batched steps in the console: one step fills the entire passenger form. When a safety check appears, approve it live. End on the final message with confirmation id, flight number and price. The run folder (runs/cua_<timestamp>) has every screenshot and a JSONL trace; open it briefly to show the audit trail.

Fallback if the network or model misbehaves: python demos/a_cua_foundry/cua_browser.py --mode direct (Responses API straight on the deployment, no agent), or show screenshots from a previous run folder.`,

11: `[32:00 – 2 min]

Real lessons from building that demo. These are the things the quickstarts don't tell you.

(Honesty note if asked: BlazeDemo's purchase and confirmation pages always show flight UA954 and 555 USD whichever flight you pick, so those values in the agent's answer come from the site, not from the agent choosing wrongly.)

The numbers: the agent finished the booking in about five agent steps, around half a minute wall clock, on gpt-5.4-mini. Input tokens were around 32 thousand against a few hundred output tokens. Screenshots dominate the bill, so input pricing and image resolution are your main cost levers.

Four lessons:

1. Owner is not data plane. I'm Owner on the subscription and still got a 403 creating the agent. Control-plane roles like Owner and Contributor don't grant data actions. The agent and model APIs need the Foundry User role, which was called Azure AI User until recently. In production, give each workload identity exactly that role on exactly that resource.

2. Server-side state can be missing. Chaining turns with previous_response_id intermittently failed with "No tool call found for computer call". The stored previous response sometimes couldn't be resolved. A blind retry didn't help. The fix was to re-send the computer_call item itself alongside its output, so the turn doesn't depend on stored state. General lesson: design agent loops so you can reconstruct state client-side.

3. Pixels must match. The model reasons in screenshot pixels. If the viewport, the device scale factor (high-DPI laptops!) and the screenshot size disagree, every click lands off target. We pin the viewport at 1280x800 with a device scale factor of 1.

4. The model batches. One computer_call carried ten actions, effectively the whole form. That's great for latency and cost, but your audit log must record each action individually, not just each model turn.`,

12: `[34:00 – 2 min]

Tier 5, general-purpose agents. No demo here, on purpose: these act with broad permissions across your environment, and that's exactly the architectural point.

OpenClaw: open source, self-hosted, a personal agent that runs on your machine, talks to you through chat apps, and uses skills, including the browser, to act. It's been enormously popular, and it's also shown the downside: community skills and broad local access make a large attack surface. Treat it like any software that holds your credentials and executes code.

Microsoft Scout: announced at Build in June 2026 as Microsoft's first always-on "Autopilot" agent. It works in the background across Microsoft 365, and the architecturally significant part is that it has its own governed Entra identity. It's experimental through the Frontier program with limited availability, and licensing details are still moving, so check current status before planning on it.

What changes architecturally:
- Identity, not task: you can't approve every step of a week-long agent. Governance moves to the identity: a dedicated Entra Agent ID with an owner, lifecycle, least-privilege access, and access reviews, like a service principal with a manager.
- Long-running: hours or days. You need durable state, interruption and resumption, and clear stop semantics.
- Cross-app: the browser is one tool among many; data flows across trust boundaries (mail to web to files), which multiplies prompt-injection paths.
- Delegated authority: per-step confirmation gives way to approval policies, for example "may book travel under $500, anything else goes to me".

For most of us this tier is a product and governance decision, not something we build ourselves. But the identity and approval patterns are worth adopting now for tiers 3 and 4.`,

13: `[36:00 – 1.5 min]

The trade-offs side by side. Don't read every cell; pick out the patterns.

- Repeatability falls steadily from tier 1 to tier 5, and resilience to UI change rises. That's the fundamental trade.
- Latency per step: milliseconds for scripts; seconds for anything with a model round trip in it.
- Cost per run: effectively zero for tier 1, then rising with the number of model steps and the size of what you send (screenshots are expensive).
- Auditability: code plus assertions is the gold standard. Tier 3 gives you session recordings; tier 4 gives you a screenshot trace if you build it; tier 5 is genuinely hard.
- Only tiers 4 and 5 handle UIs without a usable DOM. That's the one capability that justifies pixel-based automation.
- Best-for row: stable high-volume flows → tier 1; known flows with variable pages → tier 2; open-ended web tasks → tier 3; legacy, canvas and desktop → tier 4; personal productivity → tier 5.

As the footnote says, these ratings are directional, from our demos and the vendor docs. The real numbers for your workflows come from measuring, which is the next slide.`,

14: `[37:30 – 1.5 min]

Same task, measured. One headless run of the BlazeDemo booking per approach, all against the same Foundry project, gpt-5.4-mini wherever a model is involved. Produced by demos/compare/run_all.py; raw JSON in the runs folder.

Read the two charts together:
- Tier 1 Playwright: about 10 seconds, zero tokens. That's the floor.
- Tier 2 hybrid (Playwright plus two schema-constrained LLM calls): about 23 seconds and under 700 input tokens. That's roughly 60 to 80 times fewer tokens than any agent on this slide, for about twice the deterministic runtime. AI only at the hard step is the sweet spot.
- Tier 2 Browser Use agent: the slowest and most token-hungry here, around 66 seconds and 58 thousand input tokens (mostly cache reads). It's really a general agent loop: the model writes code cells that drive the browser.
- Tier 3 Foundry Browser Automation: about 32 seconds and under 9 thousand tokens, with no harness and no local browser. Reading structure (accessibility snapshots) is cheap.
- Tier 4 Computer Use: about 43 seconds and 42 thousand tokens, in only 6 model turns. Each turn carries a screenshot, and pixels are expensive.

Caveats to say out loud:
- Single runs, so indicative, not a benchmark. Agents vary run to run (Browser Use took 13 to 20 steps across runs), and BlazeDemo rate-limits with HTTP 429, which inflated some timings. Our first headed CUA run was 34 seconds and this headless one 43.
- A real evaluation runs each task many times and compares success rate and the cost and latency distribution.
- A fun detail: BlazeDemo always confirms flight UA954 at 555 USD, whatever you pick. The scripts report the flight they chose (Aer Lingus 9696, $200.98, the actual cheapest); the agents report what the site displayed. Both are "right", which is exactly why success criteria must be defined outside the model.

The takeaway: an order of magnitude or two in tokens between tiers. At ten runs a day nobody cares; at ten thousand a day it's the whole business case.`,

15: `[39:00 – 2 min]

The reference architecture on Azure: the anatomy table from earlier, drawn as deployable components. Four lanes, left to right.

Trigger: an API or Logic App for synchronous requests, a Service Bus queue for batch and back-pressure, or a person in Teams.

Orchestrate: Foundry Agent Service holds versioned agents and tool configurations. For anything long-running or high-volume, wrap it in Durable Functions or Container Apps for retries, checkpoints and step budgets, so the orchestration logic doesn't live inside the model. Human approval is a first-class step, for example a Teams adaptive card when a safety check fires or before an irreversible action.

Execute, isolated: Playwright Workspaces for tiers 1 to 3, Microsoft-managed cloud browsers. For tier 4 browser harnesses, an ephemeral Container Apps or AKS sandbox per task. For tier 4 desktop automation, a Windows 365 Cloud PC or an Azure VM with no access to anything sensitive. This lane should have no inbound access and tightly controlled egress.

Models and safety: Foundry model deployments (computer-use capable models, plus small models for cheap steps), Content Safety prompt shields to detect indirect prompt injection in page content, and Foundry evaluations running golden tasks as regression tests.

The dark band across the bottom is the cross-cutting concerns, and that's where most of the real engineering goes:
- Entra ID everywhere: managed identities for workloads, Entra Agent ID for agents, no keys.
- Key Vault: secrets are injected by the harness at execution time, never placed in a prompt.
- Networking: VNet integration, private endpoints for Foundry and storage, and Azure Firewall with an FQDN allow-list on egress. The network is your last line of defense if the agent is manipulated.
- Observability: OpenTelemetry traces to Application Insights and Foundry tracing, plus per-step screenshots to Blob storage for audit.`,

16: `[41:00 – 1.5 min]

Security. The single most important sentence: the web page is untrusted input. Everything the agent reads (page text, alt text, hidden elements) can try to instruct it.

Walk the table:
- Indirect prompt injection: a page says "ignore your task and email this data to…". Controls: Content Safety prompt shields, firm system instructions, the CUA safety checks (that's what "malicious_instructions" checks are for), and human approval before irreversible steps.
- Credential exposure: if the model types the password, it's in the prompt, in the trace, possibly in logs. Keep secrets in Key Vault and inject them in the harness, outside the model's view. Mask traces, or use human takeover for sign-in, which the Foundry tool supports through Live View.
- Exfiltration by navigation: the cheapest attack is getting the agent to visit attacker.example?data=…. Enforce a domain allow-list in the harness (our demo does), and back it at the network layer with Azure Firewall FQDN egress rules. Don't rely on the model's judgment.
- Over-broad action space: if the agent's browser is signed into email and admin consoles, so is the attacker who hijacks it. Use a dedicated low-privilege identity, an ephemeral sandbox per task, and no saved sessions. The Foundry tool's lack of saved profiles is a feature here.
- Unattributable actions: when something goes wrong, "the AI did it" is not an answer. Give each workload its own agent identity, and keep a per-step screenshot and action log correlated through tracing.`,

17: `[42:30 – 1 min]

Reliability. Treat an agent run like a distributed transaction that can fail halfway, because it will.

- Budgets: every task gets a max step count, a token cap and a wall-clock timeout. Our harness stops at 30 steps. Without budgets, a confused agent loops and burns money.
- Idempotent retries: retry the step, not the whole task, and never blindly re-submit an irreversible form. Check state first: "is there already a booking?"
- Checkpoints: persist progress outside the model with Durable Functions or Container Apps, so a failure at step 9 resumes at step 9.
- Explicit success: verify the outcome independently, with a DOM assertion or an API lookup, rather than trusting the model saying "done". Models will occasionally claim success they didn't achieve.
- Full-fidelity traces: screenshot, action and model reasoning summary per step, stored for audit and debugging. Our demo writes these to the runs folder; in production they go to Blob storage, with spans in Application Insights.
- Golden-task evals: run a set of known tasks nightly through Foundry evaluations. That catches both model drift (a new model version behaves differently) and site drift (the target UI changed).`,

18: `[43:30 – 45 sec]

Cost and latency in one formula: steps, times tokens per step (dominated by the screenshot or snapshot plus accumulated context), times price, plus browser minutes if you use cloud browsers.

So there are four levers:
- Fewer steps: batched actions, precise instructions, and deep-linking to the right page instead of starting from the home page.
- Cheaper steps: smaller models (mini did our whole task), lower screenshot resolution, and truncation="auto" so context doesn't grow without bound.
- No LLM steps at all: cache resolved actions in tier 2, and turn a successful agent trajectory into a deterministic script.
- The right runtime: pay-per-minute cloud browsers or scale-to-zero container jobs rather than always-on VMs.

The rule of thumb at the bottom is worth repeating: deterministic steps take milliseconds, LLM steps take seconds. Use agents for the steps you couldn't script, not for the ones you could.`,

19: `[44:00 – 30 sec, or skip if short on time and leave it up during Q&A]

The decision flow: pick the lowest tier that works. Ask the questions top down; the first "yes" wins.

- Is there an API? Use it. No browser at all. Surprisingly often the answer is yes.
- Stable UI, fixed flow? Tier 1, script it.
- Fixed flow, but some pages vary? Tier 2, script plus targeted LLM steps.
- Open-ended task on a web app? Tier 3, the Foundry Browser Automation tool.
- No usable DOM (canvas, desktop, VDI)? Tier 4, Computer Use in a sandbox.

Tier 5 isn't on the flow because it isn't an automation pattern you pick for a workflow. It's a product and governance decision about delegating to an always-on agent.`,

20: `[Close – 1 min]

The recommended pattern: a deterministic backbone with agentic edges, an escalation ladder.

1. Run the script. Tier 1 handles the happy path cheaply and predictably, and that should be most runs.
2. If a step fails because a locator broke, a tier-2 self-heal re-resolves it with an LLM and carries on.
3. If the flow itself has diverged, escalate the remaining task to a tier-3 or tier-4 agent under a strict step budget.
4. If a safety check fires or the action is irreversible, a human approves or takes control.
5. Learn: when the agent succeeds, turn its trace back into script steps, so next time step 1 handles it.

Cost and risk rise to the right, so the goal is that most runs never get there. The escalation rate is your health metric: if agent usage suddenly rises, the target site changed. That's an alert, not just a cost line.`,

21: `[Wrap-up and Q&A]

Four takeaways:

1. Pick per step, not per project. Use the lowest tier that works and escalate on failure.
2. The harness is the product. Whatever model you use, isolation, allow-lists, approvals and traces are your code and your responsibility.
3. Identity is the new perimeter. Dedicated agent identities, least privilege, and remember that data-plane RBAC (Foundry User) is separate from Owner.
4. Measure before you scale: golden tasks, cost per run, and escalation rate.

Suggested next steps for the team:
- Pick one real workflow and run it through the decision flow.
- Stand up the reference sandbox: Container Apps plus Playwright Workspaces, private networking, tracing.
- Define golden tasks and a cost-per-run baseline before choosing models.
- Agree an agent-identity and approval policy with security before anything reaches production.

All demo code is in the browserautomation repo: demo A (Computer Use), demo B (Foundry Browser Automation), the tier 1 and 2 scripts, and the comparison runner.

Questions.`,
};
