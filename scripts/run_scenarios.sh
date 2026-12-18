#!/usr/bin/env bash
# Run every scenario in scenarios/ with real model calls and compare each ending with the
# expected one.
#
#   ./scripts/run_scenarios.sh                       # all scenarios, first_deployment, record
#   ./scripts/run_scenarios.sh north_star            # another policy
#   ./scripts/run_scenarios.sh first_deployment live # fresh calls, nothing saved
#   PARALLEL=1 ./scripts/run_scenarios.sh            # run scenarios at the same time
#
# record (default) saves each run to cassettes/<scenario>--<policy>.json, so it can be replayed
# later without an API key: uv run dme-coord --scenario <name> --policy <policy>
# Full timelines and transcripts go to runs/scenarios/<scenario>--<policy>.log.

set -uo pipefail
cd "$(dirname "$0")/.."

POLICY="${1:-first_deployment}"
MODE="${2:-record}"
DAYS=14
LOG_DIR="runs/scenarios"

if [[ "$MODE" != "replay" && -z "${ANTHROPIC_API_KEY:-}" ]]; then
  echo "ANTHROPIC_API_KEY is not set. export it first, or pass 'replay' as the mode." >&2
  exit 1
fi

expected_ending() {
  case "$1" in
    dead_end | order_black_hole | order_keeps_wrong) echo "escalated" ;;
    *) echo "delivery_scheduled" ;;
  esac
}

run_one() {
  local name="$1"
  local log="$LOG_DIR/$name--$POLICY.log"
  uv run dme-coord --scenario "$name" --policy "$POLICY" --llm "$MODE" --days "$DAYS" \
    --transcripts >"$log" 2>&1
}

mkdir -p "$LOG_DIR"
scenarios=()
for file in scenarios/*.toml; do
  scenarios+=("$(basename "$file" .toml)")
done

echo "Policy: $POLICY   LLM: $MODE   Scenarios: ${#scenarios[@]}"
echo

if [[ "${PARALLEL:-0}" == "1" ]]; then
  for name in "${scenarios[@]}"; do run_one "$name" & done
  wait
fi

failures=0
printf "%-20s %-20s %-20s %s\n" "SCENARIO" "EXPECTED" "GOT" "RESULT"
for name in "${scenarios[@]}"; do
  [[ "${PARALLEL:-0}" == "1" ]] || run_one "$name"
  log="$LOG_DIR/$name--$POLICY.log"
  expected="$(expected_ending "$name")"
  got="$(sed -n 's/^Final status: //p' "$log" | tail -1)"
  if [[ -z "$got" ]]; then
    got="(crashed)"
    result="FAIL  see $log"
  elif [[ "$got" == "$expected" ]]; then
    result="ok"
  else
    result="FAIL  see $log"
  fi
  [[ "$result" == "ok" ]] || failures=$((failures + 1))
  printf "%-20s %-20s %-20s %s\n" "$name" "$expected" "$got" "$result"
done

echo
echo "Logs: $LOG_DIR/"
if [[ "$MODE" == "record" ]]; then
  echo "Recordings: cassettes/<scenario>--$POLICY.json"
fi
exit "$failures"
