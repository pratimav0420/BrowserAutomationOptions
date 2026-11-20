# Demo B setup - Foundry Browser Automation tool + Playwright Workspace

Everything below is CLI-only (no portal clicks). Run in Git Bash; on Windows set
`export MSYS_NO_PATHCONV=1` first so resource IDs starting with `/subscriptions/...` aren't
rewritten into Windows paths.

## What you need

| Thing | Notes |
| --- | --- |
| Foundry account + project | Any region where Browser Automation is listed (East US 2 works). |
| Model deployment | One the tool supports, e.g. `gpt-5.4-mini`, `gpt-5.4`, `gpt-4.1`, `gpt-4o`, `o3`, `o4-mini`. Note: `gpt-5-mini`, `gpt-5.1`, `gpt-5.2` are **not** supported. Check the "Tool support by region and model" table. |
| Playwright Workspace | Only in **East US, West US 3, West Europe, East Asia, Japan East, Australia East, Switzerland North**. It does not need to be in the Foundry region. |

## Roles

| Who | Role | Scope | Why |
| --- | --- | --- | --- |
| You (setup only) | Contributor (or Owner) | resource group | create the Playwright Workspace |
| You (setup only) | Foundry Project Manager (or Owner) | Foundry project | create the project connection |
| You (setup only) | User Access Administrator / Owner | Playwright workspace | assign the role below |
| **Foundry project managed identity** | **Playwright Workspace Contributor** (or a narrower custom role) | Playwright workspace | the tool calls Playwright **as the project MI** |
| You / the app (runtime) | Foundry User | Foundry project/account | create agent versions and call responses |

## 1. Variables

```bash
export MSYS_NO_PATHCONV=1
SUB=<subscription-id>
RG=<resource-group>
FOUNDRY=<foundry-account-name>
PROJECT=<foundry-project-name>
PW_NAME=<playwright-workspace-name>      # 3-24 chars, letters/digits/hyphens
PW_REGION=eastus                         # one of the Playwright Workspace regions
CONN_NAME=<your-connection-name>         # e.g. browser-automation-pw
```

## 2. Register the provider (once per subscription)

```bash
az provider register -n Microsoft.LoadTestService --wait
```

## 3. Create the Playwright Workspace

```bash
PW_ID=/subscriptions/$SUB/resourceGroups/$RG/providers/Microsoft.LoadTestService/playwrightWorkspaces/$PW_NAME
az rest -m put -u "$PW_ID?api-version=2025-09-01" \
  --body "{\"location\":\"$PW_REGION\",\"properties\":{\"regionalAffinity\":\"Enabled\",\"localAuth\":\"Disabled\"}}"

# grab the workspace GUID (used in the endpoint URLs)
PW_GUID=$(az rest -m get -u "$PW_ID?api-version=2025-09-01" --query properties.workspaceId -o tsv)
```

`localAuth: Disabled` = no access tokens; everything uses Entra ID. Optional properties
(newer API versions): `sessionArtifacts`/`storageUri`/`storageIdentity` (session recordings to
your own storage account), `subnetId` (VNet injection for private sites; can't be changed later).

## 4. Let the Foundry project's managed identity use the workspace

```bash
PROJECT_MI=$(az rest -m get \
  -u "/subscriptions/$SUB/resourceGroups/$RG/providers/Microsoft.CognitiveServices/accounts/$FOUNDRY/projects/$PROJECT?api-version=2025-06-01" \
  --query identity.principalId -o tsv)

az role assignment create --assignee-object-id "$PROJECT_MI" --assignee-principal-type ServicePrincipal \
  --role "Playwright Workspace Contributor" --scope "$PW_ID"
```

## 5. Create the Browser Automation connection in the Foundry project

```bash
CONN_ID=/subscriptions/$SUB/resourceGroups/$RG/providers/Microsoft.CognitiveServices/accounts/$FOUNDRY/projects/$PROJECT/connections/$CONN_NAME
az rest -m put -u "$CONN_ID?api-version=2026-09-15-preview" --body "{
  \"properties\": {
    \"category\": \"PlaywrightWorkspace\",
    \"authType\": \"ProjectManagedIdentity\",
    \"audience\": \"https://mcp.playwright.microsoft.com\",
    \"target\": \"https://$PW_REGION.mcp.playwright.microsoft.com/playwrightworkspaces/$PW_GUID/mcp\",
    \"metadata\": { \"ResourceId\": \"$PW_ID\", \"Location\": \"$PW_REGION\" }
  }
}"
echo "BROWSER_AUTOMATION_PROJECT_CONNECTION_ID=$CONN_ID"
```

## 6. Configure and run

Add to the repo-root `.env` (see `.env.example`):

```
BROWSER_AUTOMATION_MODEL_DEPLOYMENT_NAME=<your-model-deployment>
BROWSER_AUTOMATION_PROJECT_CONNECTION_ID=<the CONN_ID printed above>
BROWSER_AGENT_NAME=browser-automation-demo
```

```bash
.venv/Scripts/python demos/b_foundry_browser_automation/browser_agent.py
```

## Gotchas we hit

- **Connection category isn't documented for ARM.** The portal calls it a "Browser Automation
  connection"; in ARM it's `category: PlaywrightWorkspace` (only accepted on recent API versions,
  e.g. `2026-09-15-preview`). Allowed `authType`s: `ApiKey`, `ProjectManagedIdentity`,
  `AgentUserImpersonation`, `AgentOnBehalfOfUser`, `AgenticIdentityToken`, `AgenticUser`.
  The old classic-agents way (`category: Serverless` + `ApiKey`) only takes API keys.
- **Target must be the MCP endpoint + audience.** With `target` = the `wss://.../browsers`
  endpoint shown in the portal and no `audience`, every run failed immediately with
  `tool_user_error: A user error occurred while executing a tool call`. Pointing `target` at
  `https://<region>.mcp.playwright.microsoft.com/playwrightworkspaces/<guid>/mcp` with
  `audience: https://mcp.playwright.microsoft.com` fixed it (re-verified by switching back:
  the `wss://` target still fails 40+ minutes after the role assignment, so it isn't RBAC lag).
  Under the hood the tool is a remote MCP client: stream items carry
  `label: remote_mcp_<connection-name>`.
- **Region mismatch is fine.** The Foundry project was in East US 2 (no Playwright Workspaces
  there); a workspace in East US worked.
- The openai Python SDK prints Pydantic serializer warnings because it doesn't know the
  Foundry-only `browser_automation` tool type - harmless (the script silences them).
- The Live View URL comes back in the `create_browser_session` tool output (`liveViewUrl`).
  Treat it like a password: anyone with it can watch **and take control** of the session.
- `DefaultAzureCredential` -> Azure CLI can take >10 s on Windows; the script sets `process_timeout=60`.
- The target website can rate-limit you. blazedemo.com returns `429 Rate exceeded` after many
  runs in a short time (from any IP, including your laptop) - wait a few minutes between rehearsals.
- Inactive browser sessions are cleaned up after 15 minutes; a tool command times out after 3.5 minutes.
- **Snapshot depth trap.** With `gpt-5.4-mini` the agent sometimes called `browser_snapshot`
  with `depth: 3-4`. That hid the "Choose This Flight" buttons nested inside table rows, so it
  clicked the *row*, nothing happened, and it fell back to `browser_run_code` and booked the
  first (not the cheapest) flight. Telling it in the instructions to snapshot without a depth
  limit and click the button itself fixed it (13 actions, ~25-30 s).
- The model will reach for `browser_run_code` / `browser_evaluate` when stuck. The prompt-agent
  tool exposes the full tool set; in production prefer an allow-listed MCP/toolbox setup with
  approvals, or at least instruct against code tools.
- BlazeDemo quirk: the purchase page always shows "Flight Number: UA954" and the confirmation
  always shows "555 USD", whichever flight you pick - that's the site, not the agent.

## Verify the workspace directly (optional)

```bash
TOKEN=$(az account get-access-token --resource https://mcp.playwright.microsoft.com --query accessToken -o tsv)
curl -s -X POST "https://$PW_REGION.mcp.playwright.microsoft.com/playwrightworkspaces/$PW_GUID/mcp" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"create_browser_session","arguments":{}}}'
```
(Close it again with `close_browser_session` + the returned `browserSessionId`.)

## Clean up

```bash
az rest -m delete -u "$CONN_ID?api-version=2026-09-15-preview"
az rest -m delete -u "$PW_ID?api-version=2025-09-01"
```
