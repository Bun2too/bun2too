#!/usr/bin/env python3
"""List finished work that was never closed out, across every Bun2too repository. Read-only.

    ~/.agent-hub/bin/adlc_check.py <claude|codex|antigravity>

It asks GitHub, not the agents, so a rule nobody remembered still shows up here. It reports and never
blocks: exit 0 means nothing is left over, 1 means the listed items need someone, 2 means it could not check.
The process it checks: docs/sop/release-and-closeout.md.
"""

import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

QUERY = """query($after: String) { organization(login: "Bun2too") { repositories(first: 25, after: $after, isArchived: false) {
  pageInfo { hasNextPage endCursor }
  nodes { name defaultBranchRef { name }
    pullRequests(first: 50, states: OPEN) { nodes { number title baseRefName headRefOid mergeable updatedAt author { login } labels(first: 20) { nodes { name } }
      comments(last: 30) { nodes { body createdAt } } reviews(last: 10) { nodes { body createdAt } } } }
    refs(refPrefix: "refs/heads/", first: 100) { nodes { name target { oid }
      associatedPullRequests(first: 1, states: MERGED) { nodes { headRefOid } } } } } } } }"""


def passed(pr):
    """When the newest verdict on this exact version was a PASS, or None."""
    for comment in sorted(pr["comments"]["nodes"] + pr["reviews"]["nodes"], key=lambda c: c["createdAt"], reverse=True):
        body = comment["body"]
        if not re.search(rf"\b{pr['headRefOid'][:7]}[0-9a-f]*\b", body):
            continue
        verdicts = re.findall(r"^\W*(?:VERDICT: |CROSS-REVIEW(?: \(\w+\))?: )?(PASS|FAIL)\b", body, re.M)
        # A newer review of this version with findings but no verdict line also cancels an older PASS.
        if verdicts or re.search(r"^\W*Reviewed commit:", body, re.M):
            return comment["createdAt"] if verdicts and verdicts[-1] == "PASS" else None
    return None


def when(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def for_owner(pr):
    return any(label["name"] == "owner-decision" for label in pr["labels"]["nodes"])


def waiting(repo):
    """One line per pull request that only the owner can move."""
    return [f"{repo['name']} #{pr['number']}: {pr['title'][:70]}" for pr in repo["pullRequests"]["nodes"] if for_owner(pr)]


def leftovers(repo, now):
    """One line per leftover in this repository."""
    default = (repo["defaultBranchRef"] or {}).get("name")
    found = []
    for pr in repo["pullRequests"]["nodes"]:
        if for_owner(pr):
            continue
        why = []
        verdict = passed(pr)
        if verdict and now - when(verdict) > timedelta(hours=2):
            why.append("passed review but not merged")
        if any(pr["baseRefName"] == ref["name"] for ref in repo["refs"]["nodes"]) and pr["baseRefName"] not in (default, "dev", "qa"):
            why.append(f"stacked on {pr['baseRefName']}")
        if pr["mergeable"] == "CONFLICTING":
            why.append("conflicts")
        if now - when(pr["updatedAt"]) > timedelta(hours=48):
            why.append(f"no activity since {pr['updatedAt'][:10]}")
        if why:
            found.append(f"{repo['name']} #{pr['number']} ({(pr['author'] or {}).get('login', 'unknown')}): {', '.join(why)}. {pr['title'][:70]}")
    merged = [ref["name"] for ref in repo["refs"]["nodes"] if ref["name"] not in (default, "dev", "qa")
              and any(pr["headRefOid"] == ref["target"]["oid"] for pr in ref["associatedPullRequests"]["nodes"])]
    if merged:
        found.append(f"{repo['name']}: {len(merged)} branch(es) already merged and not deleted: {', '.join(merged[:4])}{' ...' if len(merged) > 4 else ''}")
    return found


def repositories(agent):
    helper = Path(__file__).resolve().with_name("as-agent.sh")
    after = None
    while True:
        command = [str(helper), agent, "gh", "api", "graphql", "-f", f"query={QUERY}"] + (["-f", f"after={after}"] if after else [])
        done = subprocess.run(command, capture_output=True, text=True, timeout=90)
        if done.returncode:
            raise OSError(done.stderr.strip()[:300])
        page = json.loads(done.stdout)["data"]["organization"]["repositories"]
        yield from page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            return
        after = page["pageInfo"]["endCursor"]


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in ("claude", "codex", "antigravity"):
        print(__doc__, file=sys.stderr)
        return 2
    try:
        now = datetime.now(timezone.utc)
        repos = list(repositories(sys.argv[1]))
        found = [line for repo in repos for line in leftovers(repo, now)]
        owner = [line for repo in repos for line in waiting(repo)]
    except (OSError, subprocess.TimeoutExpired, KeyError, TypeError, ValueError) as error:
        print(f"Close-out check could not run: {error}", file=sys.stderr)
        return 2
    print("Nothing left over." if not found else f"{len(found)} leftover item(s). Close out your own before new work (docs/sop/release-and-closeout.md):\n- " + "\n- ".join(found))
    if owner:
        print(f"Waiting on the owner ({len(owner)}):\n- " + "\n- ".join(owner))
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
