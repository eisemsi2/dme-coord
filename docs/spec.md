# Spec: DME case coordinator (v0)

## Goal

Work one Medicare DME case (Eleanor Martinez, standard manual wheelchair, HCPCS K0001) from
"intake complete" to "delivery scheduled", with no care advocate in the loop, and come back to
a human only when a rule says it must.

## Scope of v0

In: supplier outreach, the PCP written-order chase, order validation, the supplier handoff
(re-verify, then schedule delivery), patient updates, escalations, per-task autonomy level,
and a morning digest for the advocate.

Out (see `docs/writeup.md`, cut list): claim submission, delivery confirmation, more than one
case at a time, real telephony, UI, persistence beyond a JSON file.

## Case tracks

The case is three tracks that move independently and meet at fulfillment.

The tables in `src/dme_coord/domain/state.py` are the source of truth; this is a picture of them.

```
order:     NEEDED → REQUESTED → RECEIVED → VALIDATED
             └───────────────────↗  │  ↖  (an office may fax unprompted, or fax a fix early)
                                    ↓    │
                           NEEDS_CORRECTION → CORRECTION_REQUESTED

supplier lead (one per supplier):
           NOT_CONTACTED / NO_ANSWER / NEEDS_CALLBACK ⇄ (retry)
               → QUALIFIED → SELECTED → DELIVERY_SCHEDULED
               ↘ DISQUALIFIED          ↘ GHOSTED | DISQUALIFIED (failed handoff)

patient:   messages at milestones (no state machine in v0)

case:      OPEN → DELIVERY_SCHEDULED (done) | ESCALATED (handed to a human; final in v0)
```

## Who does what

| Concern | Owner | Why |
|---|---|---|
| Talking on the phone (supplier, PCP office) | LLM (caller agent) | Open-ended language |
| Turning a transcript or a document into fields | LLM (extractor), with evidence quotes | Messy text |
| Wording patient messages and correction faxes | LLM (writer) | Tone, plain language |
| State transitions, timers, retries | Code | Must be auditable and repeatable |
| Supplier qualification, order validation, K0001 match | Code (Specification rules) | Compliance: no judgment calls |
| Cost and dates shown to the patient | Code | Never generated |
| Escalation decision and handoff content | Code | A list of rules, not a judgment |
| Which tasks need a human approval | Policy file (`policies/*.toml`) | Autonomy is configuration |

## Invariants

Each invariant has at least one test (`tests/`), named after it.

1. **I1: Only domain code changes state.** LLM output is a proposal until rules accept it.
   State machines reject transitions not in their table.
2. **I2: Every extracted fact has a verbatim quote, or it is unknown.** A quote that does not
   appear in the source text turns the fact into `unknown` and lowers confidence.
3. **I3: Delivery is scheduled only with a validated order and a committed supplier that was
   re-verified on the handoff call, and whose billing code matches the order.**
4. **I4: No outbound action runs twice.** Every task has an idempotency key.
5. **I5: No phone calls outside business hours** (Mon–Fri 09:00–17:00 America/Chicago).
6. **I6: Every number and date in a patient message comes from code.** A drafted message
   containing a number not supplied by code is rejected.
7. **I7: Every escalation states its reason, what was tried and what a human must do.**

## Failure modes handled (from the brief)

| Failure mode | Detection | Response |
|---|---|---|
| Supplier can't serve her | Qualification rules fail on call outcome | Disqualify, call next nearest |
| Supplier says yes, then goes silent | Handoff call unanswered N times | Mark GHOSTED, fall back to next |
| Order request falls in a hole | No document by the follow-up deadline | Call again, ask for named owner, resend |
| Order is wrong | Order rules fail (code, signature, NPI, ...) | Targeted correction request; 2nd failure escalates |
| Patient goes quiet | Not in v0 (cut, see writeup) | — |

## Escalation rules

- Every supplier within range was tried and none is committed.
- No valid order after `max_order_calls` follow-ups.
- The order failed validation `max_order_corrections` times.
- An LLM refused or produced unusable output (the SDK already retries transport errors).
- An advocate rejected a held proposal.
