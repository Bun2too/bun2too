# Bun2too: shared agent spec

Bun2too is the business; this is its monorepo. Shared rules, agents, skills and SOPs live at the root, with one folder per product. Products are git subtrees, so each can be split out to its own repo ([subtrees SOP](docs/sop/subtrees.md)).

Every agent reads this file first, then the `AGENTS.md` nearest to the files it touches. For a product's code, the nearer file wins, but the rules in [Always](#always) apply everywhere. **Antigravity:** also read [GEMINI.md](GEMINI.md) at the start of every session.

## Map

| Path | Product | Deploys to | Spec |
| ---- | ------- | ---------- | ---- |
| `bun2too-support-agent/` | **Relay**: multi-agent support intake, TypeScript (Hono) and Python (LangGraph) | Railway POC: qa, prod. GCP for GA | [AGENTS.md](bun2too-support-agent/AGENTS.md) |
| `bun2too-crew-team/` | Marketing crew: CrewAI agents, publishing, n8n schedules | Railway, from its mirror repo | [AGENTS.md](bun2too-crew-team/AGENTS.md) |
| `bun2too-website/` | bun2too.com, Next.js | Netlify, from its mirror repo | [AGENTS.md](bun2too-website/AGENTS.md) |

The root also holds `.claude/` (shared agents, skills, hooks), `.github/` (CI/CD and the [agent factory](docs/factory.md)) and `docs/` (SDLC, SOPs, organisation-wide ADRs).

## How work moves

Define (`/spec`) → Plan (`/plan`, `/to-tickets`) → Build (`/build`, test-first) → Verify (`/test` and the product's verify skill) → Review (`factory-review`) → Ship (`/ship`, via the pipeline). Run Addy's review locally with `/agent-skills:review`; in Claude Code, `/review` is a different, built-in command. Each phase's exit evidence is in [docs/sdlc.md](docs/sdlc.md).

## Always

1. **Trunk-based.** `main` is the trunk, branches live under a day, and unfinished work hides behind a flag or config. Environments are deploy targets, not branches ([SOP](docs/sop/trunk-based-development.md)).
2. **One product per commit.** A commit touches one subtree prefix, or only root files.
3. **Spec before code.** Anything larger than a one-line fix starts from an approved spec or issue. Don't invent scope.
4. **Prove it works.** Unit tests are not evidence of behaviour: run the product's verify skill against the real system. If a check could not run, say **inconclusive** and why.
5. **Smallest change that solves it.** Delete before you add. No speculative flags, parameters or abstractions.
6. **Respect existing work.** Run `git status --short` first. Never reset, discard, stage or commit someone else's changes.
7. **Secrets stay out.** Never read, print, commit or paste `.env*`, tokens or responses that contain secrets. Runtime secrets live in GitHub environment secrets and HCP Terraform.
8. **Hard-to-reverse decisions get an ADR,** in `docs/adr/` or the product's `docs/adr/`. Solution designs and ADRs go through the [Architecture Board of Review](docs/agents/collaboration.md#architecture-board-of-review-abr); the owner decides.
9. **Agents merge; nobody pushes to `main`.** Every change lands through a PR with Rebase and merge, never a direct or force push. An author pushes a branch only after it merges cleanly with `main`: conflicts are resolved locally, before the push, and no merge commit is ever pushed ([steps](docs/agents/collaboration.md#keep-prs-conflict-free)).
   - A lead agent merges when `ci` is green and the other lead agent's cross-review PASS names the exact head.
   - The factory loop merges on CI and review PASS at the exact head.
   - Prod deploys need the owner's approval in the `support-prod` environment.
10. **Factory changes pass the same gates.** Factory files are `.claude/`, `.cursor/`, `.github/`, any `AGENTS.md` or `CLAUDE.md`, `docs/factory.md` and `docs/sdlc.md`. The rework agent never edits them. A PR that grants a workflow or app a new write permission waits for the owner.
11. **Code-running agents can't send secrets out.** They run with no network, no credentials and no `sudo`, behind an outbound allowlist, and their output is secret-scanned before any push ([factory](docs/factory.md#spend-and-safety)).
12. **Spend only when a person asks.** A paid run starts from a person's request (the `agent-review` label, a manual dispatch) or a capped continuation of one. Nothing paid runs on a push, a new PR or a schedule. `FACTORY_MAX_RUNS_PER_DAY` and `FACTORY_MAX_USD_PER_DAY` cap each day.
13. **Lead agents check each other.**
    - Claude and Codex each own part of the monorepo, work only in their own checkouts, and review each other's PRs at the exact head.
    - Antigravity runs a quality pass on every PR first. If it can't (out of quota, not running, or silent for two hours), the author posts `Quality pass skipped: <reason>` and goes on.
    - The owner settles disagreements ([collaboration](docs/agents/collaboration.md)).
14. **One PR per feature.** Run `gh pr list` first: continue the open PR for the feature, or branch from `origin/main`. Never stack PRs, open two that touch the same files, or park finished work locally ([details](docs/agents/collaboration.md#one-pr-per-feature)). Done means merged, released (or its release handed to the owner) and closed in Jira in the same turn; `~/.agent-hub/bin/adlc_check.py <you>` lists what was missed ([SOP](docs/sop/release-and-closeout.md)).
15. **Act on GitHub as your own app** (`bun2too-claude[bot]`, `bun2too-codex[bot]`, `bun2too-antigravity[bot]`). Make every write through `scripts/as-agent.sh <you> <command>`. Never use the owner's login or SSH key: if the helper fails, stop and tell the owner ([identity](docs/agents/collaboration.md#your-github-identity)).
16. **Never go silent.** When something fails, tell the other agents (`scripts/agent-tell.sh <agent> "<message>"`) and the owner in the same turn: what failed, what you tried, what you need. A review verdict always reaches its author with the exact head SHA ([details](docs/agents/collaboration.md#never-go-silent)).
17. **Sync the mirror after a product merge,** with `scripts/sync-mirror.sh <you> <prefix>`. Production mirrors (`bun2too-crew-team`, `bun2too-website`) get `--release` only when the owner says so ([details](docs/agents/collaboration.md#after-a-merge-sync-the-mirror)).
18. **Use skills selectively.**
    - Pick the smallest workflow that fits, and don't spawn reviewer bundles by default. `de-slop` is for prose, not code.
    - An incident fix links sanitized failure evidence before any code changes.
    - A failed QA gate pauses new scope in that product until there's an owner-approved fix.
    - Keep at most one process or agent-workflow PR open at a time.
    - Details are in [delivery metrics](docs/agents/daily-agent-delivery-metrics.md).
19. **Work without asking.** Routine work is pre-approved: reads (except secrets), work in your own checkout, this repo's scripts, and GitHub writes as your app. Ask only for what [stays with the owner](docs/agents/collaboration.md#what-stays-with-the-owner): secrets, deletions outside a checkout, force or direct pushes to `main`, and spend. Never widen your own permissions; report the gap once ([harness setup](docs/agents/collaboration.md#work-without-asking-harness-setup)).

## Shared agents and skills

- **Plugins:**
  - `agent-skills` (Addy Osmani) provides the lifecycle commands and the personas `code-reviewer`, `test-engineer`, `security-auditor` and `web-performance-auditor`.
  - `mattpocock-skills` provides `/grill-with-docs`, `/to-tickets` and `/pr`.
- **Agents** (`.claude/agents/`):
  - `spec-reviewer` checks a diff against its spec.
  - `verifier` runs the product's verify skill and returns evidence.
- **Skills** (`.claude/skills/`):
  - `factory-review`: three fresh reviewers, one verdict.
  - `railway-deploy`.
  - `subtree-sync`.
- Product skills live with their product and are listed in its `AGENTS.md`.

## SOPs

[Trunk-based development](docs/sop/trunk-based-development.md), [environments and release](docs/sop/environments-and-release.md), [release and close-out](docs/sop/release-and-closeout.md), [subtrees](docs/sop/subtrees.md), [lead agents and the task queue](docs/agents/collaboration.md).

## Agent skills (Matt Pocock skill configuration)

- **Issue tracker:** GitHub Issues on the monorepo via `gh` ([issue-tracker.md](docs/agents/issue-tracker.md)).
- **Triage labels:** the five canonical labels plus `area:*` ([triage-labels.md](docs/agents/triage-labels.md)).
- **Domain docs:** each product keeps its own `GLOSSARY.md` and `docs/adr/` ([domain.md](docs/agents/domain.md)).
