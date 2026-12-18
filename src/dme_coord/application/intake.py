"""Open a case from intake data: rank suppliers by distance and queue the first update."""

from dme_coord.application.recorder import Recorder
from dme_coord.application.settings import Settings
from dme_coord.domain.events import Track
from dme_coord.domain.geo import distance_km
from dme_coord.domain.model import Case, Milestone, SupplierLead
from dme_coord.ports import CaseRepository, Geocoder, SupplierDirectory


class PatientAddressUnknownError(Exception):
    pass


class CaseIntake:
    def __init__(
        self,
        directory: SupplierDirectory,
        geocoder: Geocoder,
        repository: CaseRepository,
        recorder: Recorder,
        settings: Settings,
    ) -> None:
        self._directory = directory
        self._geocoder = geocoder
        self._repository = repository
        self._recorder = recorder
        self._settings = settings

    def open_case(self, case: Case) -> Case:
        home = self._geocoder.locate(case.patient.address)
        if home is None:
            raise PatientAddressUnknownError(case.patient.address)

        leads: list[SupplierLead] = []
        for supplier in self._directory.suppliers():
            location = self._geocoder.locate(supplier.address)
            if location is None:
                continue
            distance = distance_km(home, location)
            if distance <= self._settings.search_radius_km:
                leads.append(SupplierLead(supplier=supplier, distance_km=round(distance, 1)))
        case.leads = sorted(leads, key=lambda lead: lead.distance_km)

        case.queue_patient_update(
            Milestone.CASE_STARTED,
            {
                "update": "We have started arranging your standard manual wheelchair "
                "through Medicare.",
                "what_we_are_doing": f"Getting the signed order from {case.practitioner.name}'s "
                "office and calling equipment suppliers near you.",
                "patient_action": "Nothing for now. We will text you with each update.",
            },
        )
        nearest = ", ".join(
            f"{lead.supplier.name} ({lead.distance_km} km)" for lead in case.leads[:3]
        )
        self._recorder.record(
            case,
            Track.CASE,
            "case_opened",
            f"Case opened. {len(case.leads)} enrolled suppliers within "
            f"{self._settings.search_radius_km:.0f} km; nearest: {nearest}",
        )
        self._repository.save(case)
        return case
