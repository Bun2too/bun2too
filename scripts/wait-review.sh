#!/usr/bin/env bash
# Wait for the other lead agent's cross-review of one exact commit, then print the verdict
# and the comment's link (docs/agents/collaboration.md, "Review handoff").
#   scripts/wait-review.sh <pr number> <full head sha> [poll seconds, default 60]
# Run it in the background right after you ask for a review, so the verdict reaches you
# even if the herdr prompt does not. Set GH_REPO for a repository other than bun2too.
# Only a comment written by the agent it names counts, and never one by the pull request's author.
# A relayed verdict does not count here: the guide says how to check one by hand.
# Exits: 0 PASS, 1 FAIL, 2 wrong use, 3 the head moved (a new commit needs a new review),
# 4 GitHub could not be reached five times in a row: the verdict is unknown, and nobody is watching any more.
set -euo pipefail

[ $# -ge 2 ] && [[ $2 =~ ^[0-9a-f]{40}$ ]] || { echo "usage: $0 <pr> <full sha> [poll seconds]" >&2; exit 2; }
pr=$1 sha=$2 poll=${3:-60}
repo=${GH_REPO:-Bun2too/bun2too}
failures=0

# The verdict needs a line of its own, and one comment may not hold two different verdicts.
# shellcheck disable=SC2016
filter='.[] | . as $c | select(.body | startswith("Reviewed commit: " + env.REVIEW_SHA))
  | [.body | split("\n")[] | sub("\\s+$"; "") | capture("^CROSS-REVIEW \\((?<who>[a-z]+)\\): (?<v>PASS|FAIL)$")] | unique
  | select(length == 1) | .[0]
  | select($c.user.login == "bun2too-" + .who + "[bot]" and $c.user.login != env.REVIEW_AUTHOR)
  | "\(.who) \(.v) \($c.html_url)"'

look() {
  local pull
  pull=$(gh api "repos/$repo/pulls/$pr" --jq '.head.sha + " " + .user.login') || return 1
  head=${pull%% *}
  [ "$head" = "$sha" ] || return 0
  verdict=$(REVIEW_SHA=$sha REVIEW_AUTHOR=${pull#* } gh api --paginate "repos/$repo/issues/$pr/comments" --jq "$filter") || return 1
  verdict=$(tail -n 1 <<<"$verdict")
}

while :; do
  verdict='' head=''
  if look; then
    failures=0
    if [ "$head" != "$sha" ]; then
      echo "PR #$pr moved to $head; the review of $sha no longer applies."
      exit 3
    fi
    if [ -n "$verdict" ]; then
      echo "PR #$pr at $sha: $verdict"
      case "$verdict" in *" PASS "*) exit 0 ;; *) exit 1 ;; esac
    fi
  else
    failures=$((failures + 1))
    if [ "$failures" -ge 5 ]; then
      echo "PR #$pr at $sha: GitHub failed five times in a row. Verdict unknown; start this again." >&2
      exit 4
    fi
  fi
  sleep "$poll"
done
