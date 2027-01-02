#!/usr/bin/env bash
set -uo pipefail

cd "$(dirname "$0")/.."
TRY="$(mktemp -d)"
trap 'rm -rf "$TRY"' EXIT
FAILED=0

pass() { echo "PASS $1"; }
fail() {
    echo "FAIL $1: $2"
    FAILED=1
}

SINCE="$(uv run python -c 'import datetime; print(datetime.date.today() - datetime.timedelta(days=7))')"
UNTIL="$(uv run python -c 'import datetime; print(datetime.date.today() - datetime.timedelta(days=1))')"

if uv run anchorhold eval freeze --folder "$TRY" >/dev/null 2>"$TRY/setup.err" &&
    uv run anchorhold eval collect \
        --folder "$TRY" \
        --since "$SINCE" \
        --until "$UNTIL" \
        --prompts 20 \
        >/dev/null 2>>"$TRY/setup.err" &&
    uv run anchorhold eval pool --folder "$TRY" >/dev/null 2>>"$TRY/setup.err"; then
    pass "setup"
else
    fail "setup" "freeze, collect or pool failed: $(cat "$TRY/setup.err" 2>/dev/null)"
    exit 1
fi

uv run python - "$TRY" <<'EOF'
import json
import sys
from pathlib import Path

folder = Path(sys.argv[1])
pool = [json.loads(line) for line in (folder / "pool.jsonl").read_text(encoding="utf-8").splitlines() if line]
with (folder / "grades.jsonl").open("w", encoding="utf-8", newline="") as f:
    for n, row in enumerate(pool[:10]):
        grade = "useful" if n % 2 == 0 else "neutral"
        keys = ("prompt_id", "vault", "path", "heading")
        f.write(json.dumps({**{k: row[k] for k in keys}, "grade": grade}) + "\n")
prompts = [json.loads(line) for line in (folder / "prompts.jsonl").read_text(encoding="utf-8").splitlines() if line]
sessions = sorted({p["session_id"] for p in prompts})
(folder / "split.json").write_text(json.dumps({"seed": 0, "tune": [], "score": sessions}), encoding="utf-8")
EOF

OUT="$(uv run anchorhold eval run --name try --folder "$TRY" 2>&1)"
CODE=$?
if [ "$CODE" -eq 0 ]; then pass "run exits 0"; else fail "run exits 0" "exit $CODE: $OUT"; fi
for line in "helpful-hit rate" "noise rate" "magnets:" "ungraded:" "saved: $TRY/results/try.json"; do
    if grep -qF "$line" <<<"$OUT"; then pass "prints $line"; else fail "prints $line" "not in output"; fi
done

for limit in "speed" "tokens" "recall off" "xena-vm" "repeats"; do
    LINE="$(grep -E "^$limit (pass|FAIL):" <<<"$OUT")"
    if [ -n "$LINE" ]; then pass "prints limit $LINE"; else fail "prints limit $limit" "no pass or FAIL line"; fi
done
KEYS="$(uv run python -c 'import json, sys; print(sorted(json.load(open(sys.argv[1], encoding="utf-8"))["limits"]))' \
    "$TRY/results/try.json" 2>&1)"
if [ "$KEYS" = "['recall_off', 'repeats', 'speed', 'tokens', 'xena_vm']" ]; then
    pass "result saves five limits"
else
    fail "result saves five limits" "got $KEYS"
fi

WANT="$(git rev-parse HEAD)"
GOT="$(uv run python -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["commit"])' \
    "$TRY/results/try.json" 2>&1)"
if [ "$GOT" = "$WANT" ]; then pass "result carries commit"; else fail "result carries commit" "got $GOT, want $WANT"; fi

BEFORE="$(grep -c '"from": "run"' "$TRY/pool.jsonl")"
uv run anchorhold eval run --name try --folder "$TRY" >/dev/null 2>&1
AFTER="$(grep -c '"from": "run"' "$TRY/pool.jsonl")"
if [ "$BEFORE" = "$AFTER" ]; then
    pass "second run adds no pool duplicates ($AFTER run sections)"
else
    fail "second run adds no pool duplicates" "$BEFORE before, $AFTER after"
fi

exit "$FAILED"
