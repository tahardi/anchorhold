#!/usr/bin/env bash
set -uo pipefail
cd "$(dirname "$0")/.."

folder=$(mktemp -d)
sessions="$HOME/.claude/projects/$(printf %s "$folder" | sed 's/[^A-Za-z0-9]/-/g')"
trap 'rm -rf "$folder"; rmdir "$sessions/memory" "$sessions" 2>/dev/null' EXIT
failed=0

pass() { echo "PASS $1"; }
fail() {
    echo "FAIL $1: $2"
    failed=1
}
run() { uv run --frozen anchorhold eval "$@" --folder "$folder"; }

if ! run freeze >"$folder/freeze.log" 2>&1; then
    fail freeze "$(tail -n 1 "$folder/freeze.log")"
    exit 1
fi
if ! run collect \
    --since "$(date -d '14 days ago' +%F)" \
    --until "$(date -d yesterday +%F)" \
    --prompts 6 >"$folder/collect.log" 2>&1; then
    fail collect "$(tail -n 1 "$folder/collect.log")"
    exit 1
fi
head -n 6 "$folder/prompts.jsonl" >"$folder/prompts.head" && mv "$folder/prompts.head" "$folder/prompts.jsonl"
if ! run pool >"$folder/pool.log" 2>&1; then
    fail pool "$(tail -n 1 "$folder/pool.log")"
    exit 1
fi
pairs=$(wc -l <"$folder/pool.jsonl")
if [ "$pairs" -lt 6 ]; then
    fail pool "only $pairs pairs; need at least 6"
    exit 1
fi

out=$(run suggest 2>&1 | tail -n 1)
if [[ "$out" =~ ^suggested\ .*\ pairs\ in\ .*\ calls,\ \$[0-9]+\.[0-9]{2}$ ]]; then
    pass "suggest-cost ($out)"
else
    fail suggest-cost "$out"
fi
out=$(run suggest 2>&1 | tail -n 1)
if [ "$out" = "nothing to suggest" ]; then
    pass suggest-cached
else
    fail suggest-cached "$out"
fi
found=$(find "$sessions" -name '*.jsonl' 2>/dev/null | head -n 1)
if [ -n "$found" ]; then
    fail no-session-file "$found exists"
else
    pass no-session-file
fi

out=$(printf '\ny\n3\nu\n4\n3\n3\n3\nq\n' | run grade 2>&1 | tail -n 1)
if [[ "$out" == *"graded 5 pairs; "* ]]; then
    pass grade-first-sitting
else
    fail grade-first-sitting "$out"
fi
check=$(
    FOLDER="$folder" uv run --frozen python -c '
import json, os
rows = [json.loads(line) for line in open(os.path.join(os.environ["FOLDER"], "grades.jsonl"), encoding="utf-8")]
keys = list(dict.fromkeys((r["prompt_id"], r["vault"], r["path"], r["heading"]) for r in rows))
last = {(r["prompt_id"], r["vault"], r["path"], r["heading"]): r["grade"] for r in rows}
print(len(keys), last[keys[1]])
'
)
if [ "$check" = "5 distracting" ]; then
    pass grade-undo
else
    fail grade-undo "unique pairs and second grade: $check"
fi
out=$(printf 'q\n' | run grade 2>&1)
if grep -q 'pair 6 of ' <<<"$out"; then
    pass grade-resume
else
    fail grade-resume "$(grep -o 'pair [0-9]* of [0-9]*' <<<"$out" | head -n 1)"
fi

exit "$failed"
