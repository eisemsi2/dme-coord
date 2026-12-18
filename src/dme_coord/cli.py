"""Command line entry point: `uv run dme-coord --scenario messy --policy first_deployment`."""

import argparse
import sys
from collections import Counter
from pathlib import Path

import anthropic

from dme_coord.adapters.llm.record_replay import CassetteMissError
from dme_coord.bootstrap import ROOT, DeskKind, LLMMode, RunConfig, build
from dme_coord.domain.model import ApprovalStatus, Case

_NO_CREDENTIALS = (
    "\nNo working Anthropic API credentials: run `ant auth login` or set ANTHROPIC_API_KEY, "
    "or use --llm replay."
)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Eleanor's case in a simulated week.")
    parser.add_argument("--scenario", default="messy", help="name in scenarios/ or a path")
    parser.add_argument("--policy", default="first_deployment", help="name in policies/ or a path")
    parser.add_argument(
        "--llm",
        choices=[m.value for m in LLMMode],
        default=LLMMode.REPLAY.value,
        help="replay (default, no API key needed), record, or live",
    )
    parser.add_argument("--cassette", type=Path, help="override the recording file")
    parser.add_argument("--approvals", choices=[d.value for d in DeskKind], default="morning")
    parser.add_argument("--days", type=int, default=10, help="simulated days to run at most")
    parser.add_argument("--transcripts", action="store_true", help="print call transcripts")
    parser.add_argument("--state-dir", type=Path, help="save case JSON and events here")
    return parser.parse_args()


def _resolve(value: str, folder: str) -> Path:
    path = Path(value)
    return path if path.suffix else ROOT / folder / f"{value}.toml"


def _summary(case: Case) -> str:
    decided = Counter(
        a.status.value for a in case.approvals if a.status is not ApprovalStatus.PENDING
    )
    lines = [
        "",
        "=" * 80,
        f"Final status: {case.status.value}",
        f"Order: {case.order.status.value}",
        "Suppliers: "
        + ", ".join(
            f"{lead.supplier.name} [{lead.status.value}]"
            for lead in case.leads
            if lead.status.value != "not_contacted"
        ),
        f"Approvals requested: {len(case.approvals)} ({dict(decided) or 'none decided'})",
    ]
    if case.escalation:
        lines += [
            f"ESCALATION: {case.escalation.reason}",
            *[f"  tried: {item}" for item in case.escalation.attempted],
            f"  needed: {case.escalation.needed}",
        ]
    return "\n".join(lines)


def main() -> None:
    args = _parse_args()
    config = RunConfig(
        scenario=_resolve(args.scenario, "scenarios"),
        policy=_resolve(args.policy, "policies"),
        llm_mode=LLMMode(args.llm),
        cassette=args.cassette,
        desk=DeskKind(args.approvals),
        state_dir=args.state_dir,
        show_transcripts=args.transcripts,
    )
    app = build(config)
    print(f"Scenario: {app.scenario.name}: {app.scenario.description}")
    print(f"Policy:   {app.policy.name}")
    print(f"LLM:      {config.llm_mode.value} ({config.cassette_path().name})\n")

    try:
        case = app.intake.open_case(app.new_case)
        case = app.driver.run(case.case_id, max_days=args.days)
    except CassetteMissError as error:
        sys.exit(f"\n{error}\nNo recording for this scenario/policy yet: run with --llm record.")
    except anthropic.AuthenticationError:
        sys.exit(_NO_CREDENTIALS)
    except TypeError as error:
        # The SDK raises TypeError when no credentials can be found at all.
        if "authentication" not in str(error):
            raise
        sys.exit(_NO_CREDENTIALS)
    print(_summary(case))


if __name__ == "__main__":
    main()
