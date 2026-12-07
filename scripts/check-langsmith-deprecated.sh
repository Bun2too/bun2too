#!/usr/bin/env bash
# Fail if a tracked file calls a LangSmith SDK method or API endpoint that stops
# working on LangSmith Cloud on 31 January 2027 (the SmithDB migration).
# List: https://docs.langchain.com/langsmith/smithdb-sdk-migration#affected-methods-and-endpoints
# Replacements: docs/sop/tracing.md#reading-traces-back
#
# Usage: scripts/check-langsmith-deprecated.sh [--self-test]
# Markdown is skipped: docs name the old calls to explain the move, and do not run.
# Ingest (POST /runs, /runs/batch, /runs/multipart) is not affected and is not flagged.
set -euo pipefail

methods='list_runs|read_run|get_run_url|list_threads|read_thread|share_run|unshare_run'
methods+='|read_run_shared_link|run_is_shared|list_shared_runs|read_shared_run|get_experiment_results'
methods+='|add_runs_to_annotation_queue|list_runs_from_annotation_queue|get_run_from_annotation_queue'
methods+='|delete_run_from_annotation_queue|a?evaluate_run'
methods+='|listRuns|readRun|getRunUrl|listThreads|listGroupRuns|readThread|shareRun|unshareRun'
methods+='|readRunSharedLink|listSharedRuns|addRunsToAnnotationQueue|listRunsFromAnnotationQueue'
methods+='|getRunFromAnnotationQueue|deleteRunFromAnnotationQueue|getSizeFromAnnotationQueue'
# v1 run reads: query, group, one run by a variable ID, sharing, dataset runs, public runs, queues.
endpoints='api/v1/runs/(query|group|[$<{])|api/v1/runs/[^/[:space:]]+/share'
endpoints+='|api/v1/datasets/[^/[:space:]]+/runs|api/v1/public/[^/[:space:]]+/runs?/|api/v1/annotation-queues/'
pattern="\\.($methods)\\(|$endpoints"
self=scripts/check-langsmith-deprecated.sh

scan() { # extra git grep flags; prints file:line:text, exits 1 when nothing matches
  git grep "$@" -n -I -E -e "$pattern" -- . ':(exclude)*.md' ":(exclude)$self"
}

if [[ "${1:-}" == --self-test ]]; then
  dir=$(mktemp -d)
  trap 'rm -rf "$dir"' EXIT
  mkdir -p "$dir/bad" "$dir/good"
  cat > "$dir/bad/calls.py" <<'PY'
remote = tracing.client().read_run(root_id)
runs = list(client.list_runs(project_name="p"))
client.share_run(run_id)
r = httpx.post(f"{base}/api/v1/runs/query", json={"session": [pid]})
r = httpx.get(f"{base}/api/v1/runs/{run_id}")
PY
  cat > "$dir/bad/calls.ts" <<'TS'
const run = await client.readRun(id);
for await (const r of client.listRuns({ projectName: "p" })) {}
await fetch(`${base}/api/v1/runs/group`, { method: "POST" });
TS
  cat > "$dir/bad/check.sh" <<'SH'
curl -s "$E/api/v1/runs/$RUN_ID" -H "x-api-key: $K"
curl -s "$E/api/v1/annotation-queues/$Q/runs" -H "x-api-key: $K"
SH
  # shellcheck disable=SC2016 # literal backticks: Markdown text, not a command
  printf 'Old: `client.read_run(id)` and `POST /api/v1/runs/query`.\n' > "$dir/bad/notes.md"
  cat > "$dir/good/calls.py" <<'PY'
run = await client.runs.retrieve(run_id, project_id=pid, selects=["ID", "END_TIME"])
async for r in client.runs.query(project_ids=[pid]): pass
project = await client.sessions.resolve(**agent_address("a", "production"))
def list_runs(request): return []
def read_run(run_id): return store[run_id]
r = httpx.post(f"{base}/api/v2/runs/query", json={"project_ids": [pid]})
r = httpx.get(f"{base}/api/v2/runs/{run_id}?project_id={pid}")
r = httpx.get(f"{base}/api/v1/sessions/resolutions?kind=AGENT")
PY
  cat > "$dir/good/ingest.sh" <<'SH'
curl -s -X POST "$E/api/v1/runs/multipart" -H "x-api-key: $K"
curl -s -X POST "$E/api/v1/runs/batch" -H "x-api-key: $K"
SH
  bad=$(cd "$dir/bad" && scan --no-index || true)
  good=$(cd "$dir/good" && scan --no-index || true)
  expected=$'calls.py:1\ncalls.py:2\ncalls.py:3\ncalls.py:4\ncalls.py:5\ncalls.ts:1\ncalls.ts:2\ncalls.ts:3\ncheck.sh:1\ncheck.sh:2'
  got=$(printf '%s\n' "$bad" | cut -d: -f1,2 | sort)
  if [[ "$got" != "$expected" ]]; then
    printf 'self-test FAILED: deprecated calls flagged were:\n%s\nexpected:\n%s\n' "$got" "$expected" >&2
    exit 1
  fi
  if [[ -n "$good" ]]; then
    printf 'self-test FAILED: supported calls were flagged:\n%s\n' "$good" >&2
    exit 1
  fi
  echo 'self-test passed: 10 deprecated calls flagged, supported calls and Markdown ignored'
  exit 0
fi

cd "$(git rev-parse --show-toplevel)"
if hits=$(scan); then
  echo 'Deprecated LangSmith calls (they stop working on 31 Jan 2027; see docs/sop/tracing.md#reading-traces-back):' >&2
  printf '%s\n' "$hits" >&2
  exit 1
fi
echo 'No deprecated LangSmith calls.'
