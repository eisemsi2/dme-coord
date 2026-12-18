"""Reference data adapters: the supplier directory CSV and a static geocoder."""

import csv
import re
import tomllib
from pathlib import Path

from dme_coord.domain.geo import GeoPoint
from dme_coord.domain.model import Supplier


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


class CsvSupplierDirectory:
    """The directory exactly as provided: name, phone, address. Nothing else."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def suppliers(self) -> list[Supplier]:
        with self._path.open(newline="") as file:
            return [
                Supplier(
                    supplier_id=_slug(row["supplier_name"]),
                    name=row["supplier_name"],
                    phone=row["phone"],
                    address=row["address"],
                )
                for row in csv.DictReader(file)
            ]


class StaticGeocoder:
    """MOCK: coordinates entered by hand for the addresses in this exercise."""

    def __init__(self, path: Path) -> None:
        raw = tomllib.loads(path.read_text())
        self._points = {address: GeoPoint(*coords) for address, coords in raw["points"].items()}

    def locate(self, address: str) -> GeoPoint | None:
        return self._points.get(address)
