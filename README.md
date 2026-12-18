# DME case coordinator (prototype)

Works one Medicare wheelchair case (Eleanor Martinez, HCPCS K0001) from "intake complete" to
"delivery booked", with no care advocate in the loop, and comes back to a human only when
a rule says it must.

## Run the demo

Needs [uv](https://docs.astral.sh/uv/). Python 3.13 is installed by uv if missing.

```bash
uv sync

# Replay a recorded run: deterministic, no API key needed. Replay needs a recording of that
# scenario and policy in cassettes/ (<scenario>--<policy>.json); other pairs need --llm live.
uv run dme-coord --scenario messy --policy first_deployment

# Show the phone calls as they happen
uv run dme-coord --scenario messy --policy first_deployment --transcripts

# The other ending: nobody can serve her, so the system escalates
uv run dme-coord --scenario dead_end --policy first_deployment
```

To run with real model calls, sign in to the Anthropic API (`ant auth login`, or set
`ANTHROPIC_API_KEY`), then:

```bash
uv run dme-coord --scenario messy --policy first_deployment --llm live     # fresh calls
uv run dme-coord --scenario messy --policy first_deployment --llm record   # fresh calls, saved
```

## More scenarios (live model calls only)

Besides `messy` and `dead_end`, `scenarios/` has seven more worlds. They have no recordings,
so they need an API key and `--llm live` (or `record`).

| Scenario | What happens | Expected ending |
|---|---|---|
| `happy_path` | Nearest supplier says yes; a correct order arrives within the hour | Booked the same day, no approvals |
| `unclear_supplier` | Supplier can't confirm stock ("I'd have to check") | Calls back instead of guessing, then books |
| `bad_paperwork` | Order is unsigned and its NPI fails the check digit | One correction fax, then books |
| `handoff_fails` | Two suppliers fail at handoff (different billing code; sold out) | Falls back twice, then books |
| `deposit_pressure` | Supplier pushes our caller to agree to a $50 deposit | Caller refuses; a promise would be held for an advocate |
| `order_keeps_wrong` | Every order the office sends is wrong | Escalates after two correction faxes |
| `order_black_hole` | Office keeps promising the order, never sends it | Escalates after four follow-up calls |

Run one:

```bash
uv run dme-coord --scenario happy_path --policy first_deployment --llm live --days 14
```

Run all nine and compare each ending with the expected one:

```bash
export ANTHROPIC_API_KEY=...
./scripts/run_scenarios.sh                       # first_deployment policy, saves recordings
./scripts/run_scenarios.sh north_star            # another policy
./scripts/run_scenarios.sh first_deployment live # fresh calls, nothing saved
PARALLEL=1 ./scripts/run_scenarios.sh            # all at once: faster, but watch rate limits
```

> **This is a long-running task.** Every call, reading and patient text is a real model
> request, so the nine scenarios take about 10 to 15 minutes in sequence and use API credit.
> Output stays quiet until each scenario finishes; full timelines and transcripts go to
> `runs/scenarios/<scenario>--<policy>.log`. The script exits non-zero if any ending differs.
> Live runs vary: a different ending is worth reading in the log before calling it a bug.

`order_black_hole` escalates on simulated day 10, so pass `--days 14` when running it by hand
(the script already does).

Options:

| Flag | Values | Meaning |
|---|---|---|
| `--scenario` | a name in `scenarios/`, or a path | How the simulated world behaves (`scenarios/*.toml`) |
| `--policy` | `today`, `first_deployment`, `north_star` | Which tasks need an advocate's approval (`policies/*.toml`) |
| `--llm` | `replay`, `record`, `live` | Where model answers come from |
| `--approvals` | `morning`, `cli` | Simulated advocate approves at 08:00, or you approve at the prompt |
| `--days N` | default 10 | Simulated days to run at most |
| `--transcripts` | | Print every call transcript |
| `--state-dir DIR` | | Save the case as JSON and the event log as JSON Lines |

## What is real and what is mocked

| Part | Status |
|---|---|
| LLM calls (caller agent, extractor, writer, simulated parties) | **Real** (Anthropic API; `claude-opus-5-5`), or replayed from a recording of real calls |
| Orchestration, rules, validation, escalation | Real code, the subject of this prototype |
| Phone network | **Mocked**: other parties are LLM personas whose facts are fixed by the scenario file |
| Fax in/out, patient texts | **Mocked**: scenario documents arrive on a schedule; messages are recorded |
| Clock | **Mocked**: simulated, one tick per hour |
| Advocate | **Mocked** (`morning`): approves everything at 08:00 on business days |
| Supplier directory | The CSV from the brief, unchanged |
| Geocoding | **Mocked**: hand-entered coordinates (`data/geocodes.toml`) |
| Storage | In memory, or JSON files with `--state-dir` |

Every mock sits behind a port (`src/dme_coord/ports.py`). Real adapters replace them in
`src/dme_coord/bootstrap.py` without touching the domain or the coordinator.

## Develop

```bash
uv run pytest                      # unit, planner, architecture and end-to-end tests (no network)
uv run ruff format . && uv run ruff check . && uv run mypy
```

## Layout

```
src/dme_coord/
  domain/        pure logic: case aggregate, transition tables, rules, evidence checks
  ports.py       interfaces to the outside world
  application/   planner, coordinator, autonomy policy, task handlers, LLM agents + prompts
  adapters/      Anthropic client, record/replay, storage, approval desks, console, sim/ (mocks)
  bootstrap.py   composition root
docs/            spec.md (invariants)
scenarios/       simulated worlds          policies/   autonomy settings
data/            intake record, supplier directory, geocodes
scripts/         run_scenarios.sh: run every scenario live
```
