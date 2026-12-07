# Tracing: agents, environments and credentials

Every Bun2too agent that runs (the products and the coding agents that build them) sends its traces to LangSmith (<https://api.smith.langchain.com>, US). This page is the single matrix of which runtime sends what, where, and with which credential. Status as of 2026-11-24; proposed by Claude and pending Codex's agreement on the crew-team rows.

## How a trace is addressed

LangSmith files a trace under an **agent** and one of its **environments**:

- **Agent ID** (`LANGSMITH_AGENT_ID`): one stable ID per application, never one per tier or per script. Use the ID, not the display name.
- **Environment** (`LANGSMITH_AGENT_ENVIRONMENT`): `local` on a developer's or agent's machine, `development`, `staging` for qa, `production` for prod.
- **Endpoint** (`LANGSMITH_ENDPOINT`): `https://api.smith.langchain.com` everywhere.
- **Workspace** (`LANGSMITH_WORKSPACE_ID`): only needed when a key reaches more than one workspace.
- **Key** (`LANGSMITH_API_KEY`, or the plugin's own name): a secret, one per runtime that is deployed.

Never set `LANGSMITH_PROJECT` or `LANGCHAIN_PROJECT` next to agent addressing; LangSmith rejects the combination with 400.

## The matrix

### Products

| Runtime         | Agent ID                | Environment  | Non-secret settings live in                                                                  | Key lives in                                                        | Owner  |
| --------------- | ----------------------- | ------------ | -------------------------------------------------------------------------------------------- | ------------------------------------------------------------------- | ------ |
| Relay qa        | `bun2too-support-agent` | `staging`    | GitHub environment `support-qa` variables `LANGSMITH_*` → Terraform → Railway agents service | `support-qa` secret `SUPPORT_RUNTIME_SECRETS` → `LANGSMITH_API_KEY` | Claude |
| Relay prod      | `bun2too-support-agent` | `production` | `support-prod` variables (not set until the owner decides)                                   | `support-prod` `SUPPORT_RUNTIME_SECRETS`, its own key               | Claude |
| Relay local     | `bun2too-support-agent` | `local`      | `bun2too-support-agent/.env.local` (git-ignored)                                             | The developer's own key, same file                                  | Claude |
| Crew-team qa    | `crew-ai-agents`        | `staging`    | Decided by Codex in the crew-team pipeline                                                   | One crew-team key per environment                                   | Codex  |
| Crew-team prod  | `crew-ai-agents`        | `production` | Same                                                                                         | Its own key                                                         | Codex  |
| Crew-team local | `crew-ai-agents`        | `local`      | The product's git-ignored env file                                                           | The developer's own key                                             | Codex  |

Relay's details, including payload hiding, are in its [ADR 0009](../../bun2too-support-agent/docs/adr/0009-langsmith-tracing.md) and [runtime secrets](../../bun2too-support-agent/docs/runtime-secrets.md#langsmith_api_key-langsmith-tracing).

### Coding agents

| Agent       | Plugin                                            | Config file (agent ID, key)                                                                                 | Environment                        |
| ----------- | ------------------------------------------------- | ----------------------------------------------------------------------------------------------------------- | ---------------------------------- |
| Claude Code | `langsmith-tracing@langsmith-claude-code-plugins` | `~/.claude/langsmith.json`, or `TRACE_TO_LANGSMITH` and `CC_LANGSMITH_API_KEY` in `~/.claude/settings.json` | Fixed by the plugin (`production`) |
| Codex       | `tracing@langsmith-codex-plugins`                 | `~/.codex/langsmith.json`                                                                                   | Fixed by the plugin (`production`) |
| Antigravity | None documented by LangSmith yet                  | n/a                                                                                                         | n/a                                |

The owner holds the coding agents' keys and agent IDs.

## Rules

1. **One key per deployed runtime.** A key leaked or rotated affects one environment of one product. Never share a product's key with a coding agent, or the other way round.
2. **Never put an agent ID or key in a global environment.** That means shell profiles and the `env` block of `~/.claude/settings.json` or Codex's config. Every process an agent starts inherits them: a local Relay or crew-team run would send its traces to the coding agent's agent, or the reverse. Coding agents keep their agent ID and key in their plugin's config file; products read theirs from their own runtime settings.
3. **All or nothing.** A runtime sets the key, the agent ID and the environment together. Relay refuses to start with only some of them; other products should do the same. Agent addressing excludes any project setting, including the legacy `LANGSMITH_SESSION` and `LANGCHAIN_SESSION`.
4. **Customer text stays out of traces by default.** Products hide run inputs and outputs by default (`LANGSMITH_HIDE_INPUTS`, `LANGSMITH_HIDE_OUTPUTS`). A product shows them in an environment only after an ADR and the owner say so. Error spans carry the exception's class, never its message.
5. **Prove it lands.** After setting tracing up, run one real request and find its trace in LangSmith by ID before calling it done ([how](#reading-traces-back)).

## Reading traces back

Use LangSmith's v2 run API (SmithDB) to find a trace, whether by hand or in a script. The older query methods and endpoints stop working on LangSmith Cloud on 31 January 2027. `scripts/check-langsmith-deprecated.sh` fails CI on any of them, and the [migration plan](../specs/langsmith-smithdb-migration.md) lists them all.

Use your own runtime's key (rule 1), read from your own approved source without printing it. Never borrow another agent's or a product's key. Hand the key to `curl` on stdin with `-H @-`, so it never shows up in the process list.

Every v2 read needs the project ID that backs the agent environment. Resolve it once:

```bash
E=https://api.smith.langchain.com
key() { printf 'x-api-key: %s\n' "$K"; }   # K: your own key, already loaded
PROJECT_ID=$(key | curl -s -H @- \
  "$E/api/v1/sessions/resolutions?kind=AGENT&id=<agent-id>&environment=PRODUCTION" | jq -r '.session_id')
```

Products in project addressing use `GET $E/api/v2/sessions?name=<project>&page_size=1` and `.items[0].id` instead. A key that reaches more than one workspace also needs an `X-Tenant-Id: <workspace-id>` header (add a second line to `key`); without it, v2 answers 403.

Get one run by ID. Only the fields you list in `selects` come back, and just `ID` when you list none:

```bash
key | curl -s -H @- \
  "$E/api/v2/runs/$RUN_ID?project_id=$PROJECT_ID&selects=ID&selects=NAME&selects=STATUS&selects=END_TIME"
```

List recent runs. Set `min_start_time` every time, because the default is the last 24 hours. Pass `next_cursor` back as `cursor` to get the next page:

```bash
key | curl -s -H @- -H 'content-type: application/json' -X POST "$E/api/v2/runs/query" \
  -d "$(jq -n --arg p "$PROJECT_ID" --arg t "$(date -u -v-7d +%FT%TZ)" \
    '{project_ids: [$p], min_start_time: $t, page_size: 20, selects: ["ID", "NAME", "RUN_TYPE", "STATUS", "START_TIME"]}')"
```

On Linux, `date -u -d '7 days ago' +%FT%TZ` gives the same time.

In code, use the SDK. `client.runs.retrieve(...)` and `client.runs.query(...)` need `langsmith` 0.10.15 or later for Python and 0.8.9 or later for TypeScript. Resolving an agent with `client.sessions.resolve(**agent_address(...))` needs Python 0.14.9 or TypeScript 0.11.0, and self-hosted LangSmith needs 0.18.7 or later; it is not available on BYOC data planes. In Python these are async; run them in one `async def` with `asyncio.run()` from a plain script. Never call `read_run`, `list_runs`, `readRun` or `listRuns`.

Reading is safe to do at any time. Do not create, update, share or delete runs while checking.
