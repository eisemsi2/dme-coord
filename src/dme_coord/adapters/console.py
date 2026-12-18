"""Console timeline: an event subscriber that prints the case as it unfolds."""

import textwrap

from dme_coord.domain.calendar import CENTRAL
from dme_coord.domain.events import Event, Track

_STYLE = {
    Track.CASE: "\033[1m",
    Track.ORDER: "\033[36m",
    Track.SUPPLIER: "\033[33m",
    Track.PATIENT: "\033[32m",
    Track.APPROVAL: "\033[35m",
}
_RESET = "\033[0m"
_DIM = "\033[2m"


class ConsoleTimeline:
    def __init__(self, show_transcripts: bool = False, color: bool = True) -> None:
        self._show_transcripts = show_transcripts
        self._color = color

    def __call__(self, event: Event) -> None:
        if event.kind == "worked":
            # Patient texts are printed when sent; only print drafts for other tracks.
            drafted = self._show_transcripts and event.data.get("draft")
            if drafted and event.track is not Track.PATIENT:
                print(f"{'':27}┌ {event.message}")
                self._print_block(event.data["draft"], dim=True)
            return
        stamp = event.at.astimezone(CENTRAL).strftime("%a %b %d %H:%M")
        label = f"{event.track.value:<8}"
        if self._color:
            label = f"{_STYLE[event.track]}{label}{_RESET}"
        first, *rest = event.message.splitlines() or [""]
        if event.kind == "patient_messaged":
            print(f"{stamp}  {label} Text to patient:")
            self._print_block(event.message)
            return
        if event.kind == "digest":
            print(f"\n{stamp}  {label} ☀ Morning digest for the advocate")
            self._print_block(event.message)
            print()
            return
        print(f"{stamp}  {label} {first}")
        for line in rest:
            print(f"{'':27}{line}")

    def _print_block(self, text: str, dim: bool = False) -> None:
        for paragraph in text.splitlines():
            for line in textwrap.wrap(paragraph, 90) or [""]:
                styled = f"{_DIM}{line}{_RESET}" if dim and self._color else line
                print(f"{'':27}│ {styled}")
