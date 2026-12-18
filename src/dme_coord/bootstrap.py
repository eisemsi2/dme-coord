"""Composition root: the only module that picks concrete adapters.

To move from the simulation to production, replace adapters here; nothing else changes.
"""

import tomllib
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from dme_coord.adapters.approvals import CliApprovalDesk, MorningApprover
from dme_coord.adapters.console import ConsoleTimeline
from dme_coord.adapters.llm.anthropic_client import AnthropicLLM
from dme_coord.adapters.llm.record_replay import CassetteMode, RecordReplayLLM
from dme_coord.adapters.reference_data import CsvSupplierDirectory, StaticGeocoder
from dme_coord.adapters.sim.driver import SimulationDriver
from dme_coord.adapters.sim.scenario import Scenario
from dme_coord.adapters.sim.world import SimulatedClock, SimulatedPatientPhone, SimulatedWorld
from dme_coord.adapters.storage.json_file import JsonCaseRepository, JsonlEventStore
from dme_coord.adapters.storage.memory import InMemoryCaseRepository, InMemoryEventStore
from dme_coord.application.agents.call_agent import CallAgent
from dme_coord.application.agents.extractor import Extractor
from dme_coord.application.agents.writer import Writer
from dme_coord.application.autonomy import AutonomyPolicy
from dme_coord.application.coordinator import Coordinator
from dme_coord.application.escalation import EscalationService
from dme_coord.application.handlers.base import TaskHandler
from dme_coord.application.handlers.order import (
    OrderCorrectionHandler,
    RequestOrderHandler,
    ReviewOrderHandler,
)
from dme_coord.application.handlers.patient import PatientUpdateHandler
from dme_coord.application.handlers.supplier import HandoffHandler, ScreeningHandler
from dme_coord.application.intake import CaseIntake
from dme_coord.application.planner import Planner
from dme_coord.application.recorder import EventBus, Recorder
from dme_coord.application.settings import Settings
from dme_coord.application.tasks import TaskKind
from dme_coord.domain.calendar import BusinessCalendar
from dme_coord.domain.model import Case
from dme_coord.ports import ApprovalDesk, CaseRepository, EventStore, LLMClient

ROOT = Path(__file__).resolve().parents[2]


class LLMMode(StrEnum):
    LIVE = "live"  # real calls, nothing saved
    RECORD = "record"  # real calls, answers saved to the cassette
    REPLAY = "replay"  # no calls; answers from the cassette


class DeskKind(StrEnum):
    MORNING = "morning"
    CLI = "cli"


@dataclass(frozen=True)
class RunConfig:
    scenario: Path
    policy: Path
    llm_mode: LLMMode = LLMMode.REPLAY
    cassette: Path | None = None
    desk: DeskKind = DeskKind.MORNING
    state_dir: Path | None = None
    show_transcripts: bool = False
    case_file: Path = ROOT / "data" / "case_eleanor.toml"
    directory_file: Path = ROOT / "data" / "suppliers.csv"
    geocodes_file: Path = ROOT / "data" / "geocodes.toml"

    def cassette_path(self) -> Path:
        return self.cassette or (
            ROOT / "cassettes" / f"{self.scenario.stem}--{self.policy.stem}.json"
        )


@dataclass(frozen=True)
class App:
    intake: CaseIntake
    driver: SimulationDriver
    world: SimulatedWorld
    repository: CaseRepository
    events: EventStore
    policy: AutonomyPolicy
    scenario: Scenario
    new_case: Case


def load_case(path: Path) -> Case:
    return Case.model_validate(tomllib.loads(path.read_text()))


def _llm(config: RunConfig) -> LLMClient:
    if config.llm_mode is LLMMode.LIVE:
        return AnthropicLLM()
    if config.llm_mode is LLMMode.RECORD:
        return RecordReplayLLM(config.cassette_path(), CassetteMode.RECORD, inner=AnthropicLLM())
    return RecordReplayLLM(config.cassette_path(), CassetteMode.REPLAY)


def build(config: RunConfig, llm: LLMClient | None = None) -> App:
    """Wire the app. Pass `llm` to substitute the model (tests use a scripted fake)."""
    settings = Settings()
    calendar = BusinessCalendar()
    scenario = Scenario.load(config.scenario)
    policy = AutonomyPolicy.from_toml(config.policy)
    clock = SimulatedClock(scenario.start)
    llm = llm or _llm(config)
    world = SimulatedWorld(scenario, llm, clock)

    repository: CaseRepository
    events: EventStore
    if config.state_dir:
        repository = JsonCaseRepository(config.state_dir)
        events = JsonlEventStore(config.state_dir)
    else:
        repository = InMemoryCaseRepository()
        events = InMemoryEventStore()

    bus = EventBus()
    bus.subscribe(events.append)
    bus.subscribe(ConsoleTimeline(show_transcripts=config.show_transcripts))
    recorder = Recorder(bus, clock)

    caller = CallAgent(llm, world, calendar, clock)
    extractor = Extractor(llm)
    writer = Writer(llm)
    handlers: dict[TaskKind, TaskHandler] = {
        TaskKind.SCREEN_SUPPLIER: ScreeningHandler(
            caller, extractor, recorder, settings, clock, calendar
        ),
        TaskKind.HANDOFF_TO_SUPPLIER: HandoffHandler(
            caller, extractor, world, recorder, settings, clock
        ),
        TaskKind.REQUEST_ORDER: RequestOrderHandler(
            caller, extractor, recorder, settings, clock, calendar
        ),
        TaskKind.REVIEW_ORDER_DOCUMENT: ReviewOrderHandler(extractor, recorder),
        TaskKind.SEND_ORDER_CORRECTION: OrderCorrectionHandler(
            writer, world, recorder, clock, calendar
        ),
        TaskKind.NOTIFY_PATIENT: PatientUpdateHandler(
            writer, SimulatedPatientPhone(world), recorder
        ),
    }
    desk: ApprovalDesk = (
        CliApprovalDesk(calendar) if config.desk is DeskKind.CLI else MorningApprover(calendar)
    )
    coordinator = Coordinator(
        repository=repository,
        event_store=events,
        recorder=recorder,
        planner=Planner(settings, calendar),
        handlers=handlers,
        policy=policy,
        approval_desk=desk,
        escalations=EscalationService(recorder, settings, clock),
        inbox=world,
        clock=clock,
        settings=settings,
        calendar=calendar,
    )
    intake = CaseIntake(
        CsvSupplierDirectory(config.directory_file),
        StaticGeocoder(config.geocodes_file),
        repository,
        recorder,
        settings,
    )
    return App(
        intake=intake,
        driver=SimulationDriver(coordinator, clock),
        world=world,
        repository=repository,
        events=events,
        policy=policy,
        scenario=scenario,
        new_case=load_case(config.case_file),
    )
