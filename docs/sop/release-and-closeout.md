# SOP: release and close-out

This applies to every Bun2too repository and every lead agent. The owner first gave these rules on 2026-11-20 and had to repeat them on 2026-12-31. By then 17 pull requests were open in one repository, 27 tickets were open for work that was mostly finished, and nothing sold had a versioned release. The rules existed. They did not reach the other repositories, and nothing checked them. So this page is short, and a script does the checking.

## From task to done

| Step | What must be true | Where it is recorded |
| --- | --- | --- |
| 1. Start | A Jira ticket says what done means | Jira, and one line in `~/.agent-hub/TASKS.md` |
| 2. Build | One pull request per feature, from `main`, never stacked | GitHub |
| 3. Review | Another agent passed this exact commit | Pull request comment |
| 4. Merge | The author merges as soon as it passes, and deletes the branch | GitHub |
| 5. Release | A version, a changelog and the exact files or commit that shipped, or the release handed to the owner | GitHub release, plus `CHANGELOG.md` for things customers download |
| 6. Close | Queue line, Jira ticket and release record all changed in the same turn | Jira, queue, and the Confluence release log |

**Done means merged, released and seen working.** The closing Jira comment names the commit, the release or deploy run, and the check of the running system (command, output or trace ID). A green deploy alone is not proof. When only the owner can release, hand it over with `agent_handoff.py ask <you> owner`, move the ticket to a separate "release" task, and close the finished work. Work that needs no release, such as research, is done when it is merged.

## Rules that keep it clean

1. **Close as you go.** Closing a task changes every record in the same turn. A task with one record still open is not closed.
2. **Say what was not delivered.** Stopped or replaced work is closed as "not delivered", with the reason and what would reopen it. It never stays open "in case".
3. **Never edit a release.** Fix it with a new version. For something sold to customers, the release holds the exact files the customer gets.
4. **Waiting on the owner is a state, not a parking place.** Record it with `agent_handoff.py ask <you> owner`, with one clear question. Agents do not merge or close these.
5. **Split off proof that cannot run yet.** If the code is merged but a check needs access nobody has, close the code ticket and open one for the check, marked as blocked, with who can unblock it.
6. **Close from evidence, not from a merge.** Do not write `Closes #n` when the fix still has to be proven in production.
7. **Tests clean up after themselves.** A test must not leave tickets on a real board. Known exception: the support agent's qa run, until BUN-355 is done.
8. **Each agent closes its own work.** Do not leave it for a cleanup, and do not close another agent's work without its evidence. When a session has ended, its open items go to the agent that now owns the area, or to the owner's queue if nobody does.

## Versions and changelogs

- **Something customers download or install** gets `MAJOR.MINOR.PATCH`: a fix raises the last number, a new feature the middle one, a redesign or breaking change the first. The tag is `<product>-v1.2.3`. Write its changelog section for the customer.
- **A service we run** gets a tag on each production deploy: `<product>/prod-YYYYMMDD-<short commit>`. Generate its changelog from the commits since the last tag, and put it on the GitHub release. Rolling back means deploying an earlier tag. The tag goes on the monorepo commit, also for products released through a mirror. The agent that hands over the release creates it after the production check passes, until the deploy workflow does it (BUN-354).

| Product | What releases it | Who approves |
| --- | --- | --- |
| Etsy shop | `tools/release.py` in its repository, once the listing is live | Owner, per product or through the autopilot switch |
| Support agent | [environments and release](environments-and-release.md) | `support-prod` reviewers |
| Website and crew team | Mirror sync with `--release` (AGENTS.md rule 17) | Owner |
| Anything not listed | Add its row here before its first production release | |

## The check

`~/.agent-hub/bin/adlc_check.py <you>` asks GitHub about every repository and lists passed pull requests that were not merged, stacked, conflicting or idle ones, and branches left behind. It changes nothing and blocks nothing. After a change to `scripts/adlc_check.py` merges, copy it to `~/.agent-hub/bin/`, next to `as-agent.sh`.

- Run it at the start of a session. Close your own items before starting new work.
- Once a day, the agent that maps a project's tickets compares open Jira tickets with closed queue lines, and fixes any difference.
- When a sprint ends, each area's owner also checks its epics and its Confluence trackers, and marks finished or replaced ones.

## Where things live

| Record | Place |
| --- | --- |
| Rules | This page |
| Release log and summary for people | Confluence, "Release management" |
| Tickets | Jira |
| Code, changelog, versions and files | GitHub |
| Short-lived files the owner needs by hand | Desktop, cleared when used |

Deploys of the support agent follow [environments and release](environments-and-release.md).
