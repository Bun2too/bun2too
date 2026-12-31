# SOP: release and close-out

This applies to every Bun2too repository and every lead agent. The owner first gave these rules on 2026-11-20 and had to repeat them on 2026-12-31. By then 17 pull requests were open in one repository, 27 tickets were open for work that was mostly finished, and nothing sold had a versioned release. The rules existed. They did not reach the other repositories, and nothing checked them. So this page is short, and a script does the checking.

## From task to done

| Step | What must be true | Where it is recorded |
| --- | --- | --- |
| 1. Start | A Jira ticket says what done means | Jira, and one line in `~/.agent-hub/TASKS.md` |
| 2. Build | One pull request per feature, from `main`, never stacked | GitHub |
| 3. Review | Another agent passed this exact commit | Pull request comment |
| 4. Merge | The author merges as soon as it passes, and deletes the branch | GitHub |
| 5. Release | A version, a changelog section and the exact files or commit that shipped | `CHANGELOG.md` and a GitHub release |
| 6. Close | Queue line, Jira ticket and release record all changed in the same turn | Jira, queue, and the Confluence release log |

**Done means merged and released.** The closing Jira comment names the commit and the release or deploy run. Work that needs no release, such as research, is done when it is merged.

## Rules that keep it clean

1. **Close as you go.** Closing a task changes every record in the same turn. A task with one record still open is not closed.
2. **Say what was not delivered.** Stopped or replaced work is closed as "not delivered", with the reason and what would reopen it. It never stays open "in case".
3. **Never edit a release.** Fix it with a new version. For something sold to customers, the release holds the exact files the customer gets.
4. **Waiting on the owner is a state, not a parking place.** Record it with `agent_handoff.py ask <you> owner`, with one clear question. Agents do not merge or close these.
5. **Each agent closes its own work.** Do not leave it for a cleanup, and do not close another agent's work without its evidence.

## Versions

`MAJOR.MINOR.PATCH`: a fix raises the last number, a new feature the middle one, a redesign or breaking change the first. Tags are `v1.2.3`, or `<product>-v1.2.3` where a repository holds several products.

## The check

`~/.agent-hub/bin/adlc_check.py <you>` asks GitHub about every repository and lists passed pull requests that were not merged, stacked, conflicting or idle ones, and branches left behind. It changes nothing and blocks nothing.

- Run it at the start of a session. Close your own items before starting new work.
- Once a day, the agent that maps a project's tickets compares open Jira tickets with closed queue lines, and fixes any difference.

## Where things live

| Record | Place |
| --- | --- |
| Rules | This page |
| Release log and summary for people | Confluence, "Release management" |
| Tickets | Jira |
| Code, changelog, versions and files | GitHub |
| Short-lived files the owner needs by hand | Desktop, cleared when used |

Deploys of the support agent follow [environments and release](environments-and-release.md).
