# LangSmith SmithDB migration: plan

Status: requested by the owner on 2026-12-07. The decisions below are the agents' defaults; the owner can override any of them. Tickets: [BUN-52](https://bun2too.atlassian.net/browse/BUN-52) (Claude), [BUN-53](https://bun2too.atlassian.net/browse/BUN-53) (Codex).

## What changes and when

LangSmith moved trace queries to a new database, SmithDB, behind new v2 endpoints and new SDK methods. The old query endpoints and methods stop working on LangSmith Cloud on **31 January 2027**. The new ones are faster and have higher rate limits. Guides:

- [Overview, affected methods and endpoints, minimum SDK versions](https://docs.langchain.com/langsmith/smithdb-sdk-migration)
- [Query runs](https://docs.langchain.com/langsmith/smithdb-sdk-migration-query-runs#runs-query)
- [Retrieve a run](https://docs.langchain.com/langsmith/smithdb-sdk-migration-runs#runs-retrieve)
- [Resolve an agent to its project ID](https://docs.langchain.com/langsmith/resolve-an-agent)

If we did nothing, the trace read-back step would fail from that date, and so would any agent that checks traces by hand. Sending traces (ingest) is not affected.

## Inventory (2026-12-07)

LangSmith's deprecation report for the workspace (last 7 days) listed one endpoint: `POST /api/v1/runs/query`, called directly over HTTP with an API key.

We searched every repo for deprecated SDK methods (Python, TypeScript), the deprecated endpoint paths and HTTP clients. The searched repos were the monorepo (Relay, crew-team, website, root scripts and CI) and RelayPress. We also searched the agents' own plugin and config folders and session logs.

| Where | Language | SDK or HTTP | Current call | Replacement | Risk |
| ----- | -------- | ----------- | ------------ | ----------- | ---- |
| Ad-hoc commands by Claude, 2026-12-04 06:48Z (3 calls, coding agent's key). Not in any file. | shell | HTTP | `POST /api/v1/runs/query` with `session`, `limit`, lower-case `select` | `POST /api/v2/runs/query` with `project_ids`, an explicit `min_start_time`, `page_size` and upper-case `selects` | Without `min_start_time`, v2 only looks back 24 hours. Fields default to `ID` only. |
| `bun2too-crew-team/scripts/check_langsmith.py:43` | Python | SDK | `client.read_run(root_id)` | `await client.runs.retrieve(root_id, project_id=..., selects=["ID", "END_TIME"])` | `project_id` is required; not-found raises `langsmith.NotFoundError`. |

The search also checked these, which need no change:

- Relay sends traces over OpenTelemetry and calls no query method. Its `langsmith` 0.14.17 is a transitive dependency.
- RelayPress and the website do not use LangSmith.
- crew-team's own `list_runs()` and `read_run()` in `app/main.py` are its HTTP handlers, not LangSmith calls.
- The LangSmith tracing plugins for Claude Code and Codex bundle the JS SDK but only send traces. They are third-party code, updated by their publisher.

SDK versions:

| Package | Where | Current | Latest stable | Guide minimum (runs / resolve an agent) |
| ------- | ----- | ------- | ------------- | ------------- |
| `langsmith` (Python) | crew-team, pinned | 0.14.8 | 0.16.9 | 0.10.15 / 0.14.9 |
| `langsmith` (Python) | Relay, transitive | 0.14.17 | 0.16.9 | 0.10.15 / 0.14.9 |

In 0.16, `langsmith.AgentAddress` became a `TypedDict` built with `agent_address(id, environment)`, without `.to_api_address()`. crew-team's `langsmith_trace.py` uses both, so its upgrade has to adapt them.

## Split

| Ticket | Owner | Scope |
| ------ | ----- | ----- |
| BUN-53 | Codex (crew-team) | Move `check_langsmith.py` to `client.runs.retrieve()` and upgrade crew-team's `langsmith` pin. Tests use `AsyncMock`, because the new methods send with httpx2, which respx does not intercept. |
| BUN-52 | Claude (root) | This plan; the v2 read-back recipe in [the tracing SOP](../sop/tracing.md#reading-traces-back); the guard `scripts/check-langsmith-deprecated.sh` and its CI job. |

BUN-53 merges first. Until it does, the guard fails on `check_langsmith.py:43`, which shows the guard works. Each PR is cross-reviewed at its exact head by the other agent and merges on PASS and a green `ci`.

## Decisions

1. Two tickets, split by area owner. **Yes.**
2. Upgrade crew-team to the latest stable `langsmith`, adapting its `AgentAddress` use. If that breaks something unrelated, use the newest version that works, never below 0.14.9 (needed to resolve the agent's project ID), and say why in the PR. **Yes.**
3. `check_langsmith.py` is a plain CLI script: put the migrated calls in one `async def` and run it once with `asyncio.run()`. **Yes.**
4. Leave Relay's transitive `langsmith` alone: it makes no deprecated call. **Yes.**
5. Testing never writes to LangSmith. The live check reads back an existing run and does not use `check_langsmith.py --send`. **Yes.**
6. The guard is part of the required `ci` gate. **Yes.**

## Validation

- **Guard:** `scripts/check-langsmith-deprecated.sh --self-test` passes. `scripts/check-langsmith-deprecated.sh` exits 0 on `main` and runs on every PR.
- **crew-team:** its CI job passes, with the new unit tests (found, retried after not-found, given up after five tries, project resolved for agent and project addressing). A read-only live retrieve of one existing run returns its `END_TIME`.
- **Recipe:** the SOP's commands run read-only against one existing coding-agent run.
- **LangSmith:** seven days after both merge, the deprecation report shows no calls from this workspace. Record the date on BUN-52.
