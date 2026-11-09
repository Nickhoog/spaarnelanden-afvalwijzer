"""Ondergrondse en bovengrondse containers van inzameling.spaarnelanden.nl.

De kaart "Check je container" heeft geen aparte API: alle containers staan als JSON in
de HTML-pagina (`var oContainerModel = [...]`). Deze module kent geen Home Assistant-logica.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import date, datetime
import json
import math
from typing import Any

import aiohttp

from .api import SpaarnelandenConnectionError, SpaarnelandenResponseError

CONTAINER_URL = "https://inzameling.spaarnelanden.nl/"
CONTAINER_TIMEOUT = 60
_MARKER = "var oContainerModel = "
_EARTH_RADIUS_M = 6_371_000

_KINDS = {
    "Rest": "rest",
    "GFT": "gft",
    "Papier": "papier",
    "Pbd": "pbd",
    "Glas": "glas",
    "Textiel": "textiel",
}
KIND_TITLES = {
    "rest": "Restafval",
    "gft": "GFT",
    "papier": "Papier",
    "pbd": "Plastic/blik/drinkpakken",
    "glas": "Glas",
    "textiel": "Textiel",
    "overig": "Overig",
}

PLANNING_OPTIONS = ["emptied", "scheduled", "unreachable", "not_planned"]


@dataclass(frozen=True)
class Container:
    """Eén container op de kaart van Spaarnelanden."""

    number: str
    kind: str
    fill_level: int | None
    last_emptied: date | None
    planning: str
    out_of_use: bool
    latitude: float
    longitude: float

    @property
    def title(self) -> str:
        """Bijv. 'Restafval 4107'."""
        return f"{KIND_TITLES[self.kind]} {self.number}"


def _planning(detail: Any) -> str:
    if not isinstance(detail, dict):
        return "not_planned"
    action = detail.get("iPlanningActionStatus")
    if action == 1:
        return "emptied"
    if action == 2:
        return "unreachable"
    if action == 0 and detail.get("iInitialStatus") == 3:
        return "scheduled"
    return "not_planned"


def _date(value: Any) -> date | None:
    try:
        return datetime.strptime(value, "%d-%m-%Y").date()
    except (TypeError, ValueError):
        return None


def parse_container_page(html: str) -> dict[str, Container]:
    """Lees alle containers uit de HTML van de containerkaart, per containernummer."""
    start = html.find(_MARKER)
    if start < 0:
        raise SpaarnelandenResponseError("Containerdata niet gevonden op de pagina")
    try:
        data, _ = json.JSONDecoder().raw_decode(html[start + len(_MARKER) :])
    except ValueError as err:
        raise SpaarnelandenResponseError("Containerdata is geen geldige JSON") from err
    if not isinstance(data, list):
        raise SpaarnelandenResponseError("Containerdata is geen lijst")

    containers: dict[str, Container] = {}
    for item in data:
        container = _parse_item(item)
        if container is not None:
            containers[container.number] = container
    return containers


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _parse_item(item: Any) -> Container | None:
    """Eén item; ongeldige of onvolledige items worden overgeslagen (None)."""
    if not isinstance(item, dict):
        return None
    number = str(item.get("sRegistrationNumber") or "").strip()
    latitude = _number(item.get("dLatitude"))
    longitude = _number(item.get("dLongitude"))
    if not number or latitude is None or longitude is None:
        return None
    kind = _KINDS.get(item.get("sProductName"), "overig")
    fill = _number(item.get("dFillingDegree"))
    return Container(
        number=number,
        kind=kind,
        fill_level=int(fill) if kind == "rest" and fill is not None else None,
        last_emptied=_date(item.get("sDateLastEmptied")),
        planning=_planning(item.get("oPlanningDetail")),
        out_of_use=bool(item.get("bIsOutOfUse")),
        latitude=latitude,
        longitude=longitude,
    )


async def fetch_container_page(session: aiohttp.ClientSession) -> str:
    """Haal de HTML van de containerkaart op (±4 MB)."""
    try:
        async with asyncio.timeout(CONTAINER_TIMEOUT), session.get(CONTAINER_URL) as response:
            if response.status >= 400:
                raise SpaarnelandenConnectionError(f"HTTP {response.status} voor {CONTAINER_URL}")
            return await response.text()
    except (TimeoutError, aiohttp.ClientError) as err:
        raise SpaarnelandenConnectionError(f"Fout bij ophalen containerkaart: {err}") from err


async def fetch_containers(session: aiohttp.ClientSession) -> dict[str, Container]:
    """Ophalen en parsen in één keer (voor scripts; HA parst in een executor)."""
    return parse_container_page(await fetch_container_page(session))


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Afstand in meters tussen twee coördinaten (haversine)."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlmb / 2) ** 2
    return 2 * _EARTH_RADIUS_M * math.asin(math.sqrt(a))


def containers_nearby(
    containers: dict[str, Container], lat: float, lon: float, max_m: float = 300
) -> list[tuple[Container, float]]:
    """Containers binnen max_m meter, dichtstbijzijnde eerst."""
    found = [
        (c, distance_m(lat, lon, c.latitude, c.longitude)) for c in containers.values()
    ]
    return sorted((x for x in found if x[1] <= max_m), key=lambda x: (x[1], x[0].number))
