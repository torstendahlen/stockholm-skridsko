from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any
import re
import unicodedata


STICK_LABELS: dict[str, str] = {
    "delad_is": "Delad is (med & utan klubba)",
    "utan_klubba": "Utan klubba",
    "med_klubba": "Med klubba",
    "allman": "Allmän åkning",
}

STICK_SHORT_BADGES: dict[str, str] = {
    "delad_is": "Delad is",
    "utan_klubba": "Utan klubba",
    "med_klubba": "Med klubba",
    "allman": "Öppen is",
}


def slugify(text: str) -> str:
    """Skapa en stabil URL- och filnamnssäker slug för svenska namn."""
    replacements = {
        "å": "a",
        "ä": "a",
        "ö": "o",
        "Å": "a",
        "Ä": "a",
        "Ö": "o",
        "é": "e",
        "É": "e",
    }
    out = "".join(replacements.get(ch, ch) for ch in text)
    out = unicodedata.normalize("NFKD", out).encode("ascii", "ignore").decode("ascii")
    out = out.lower()
    out = re.sub(r"[^a-z0-9]+", "-", out).strip("-")
    return out or "plats"


@dataclass(frozen=True)
class SkatingEvent:
    uid: str
    venue_slug: str
    venue_name: str
    surface_slug: str
    surface_name: str
    date: str  # YYYY-MM-DD
    start_time: str  # HH:MM
    end_time: str  # HH:MM
    stick_rule: str  # "delad_is" | "utan_klubba" | "med_klubba" | "allman"
    is_modified: bool = False
    is_special: bool = False
    title_override: str | None = None
    note: str | None = None
    week_label: str | None = None
    week_updated_note: str | None = None
    location: str | None = None
    source_url: str = "https://motionera.stockholm/skridskoakning/"

    @property
    def stick_label(self) -> str:
        return STICK_LABELS.get(self.stick_rule, "Allmän åkning")

    @property
    def allows_stick(self) -> bool:
        return self.stick_rule in ("med_klubba", "delad_is")

    @property
    def allows_without_stick(self) -> bool:
        return self.stick_rule in ("utan_klubba", "delad_is", "allman")

    @property
    def strictly_without_stick(self) -> bool:
        return self.stick_rule == "utan_klubba"

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["stick_label"] = self.stick_label
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SkatingEvent:
        allowed = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in allowed}
        return cls(**filtered)


@dataclass
class SurfaceInfo:
    slug: str
    name: str
    feeds: dict[str, str] = field(default_factory=dict)
    event_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class VenueInfo:
    slug: str
    name: str
    category: str  # "bokningsbar_anlaggning" | "oppen_konstfrusen"
    url: str
    address: str | None = None
    postal_code: str | None = None
    city: str = "Stockholm"
    district: str | None = None
    status_message: str | None = None
    is_closed: bool = False
    has_skate_rental: bool = False
    description: str | None = None
    surfaces: list[SurfaceInfo] = field(default_factory=list)
    feeds: dict[str, str] = field(default_factory=dict)

    @property
    def formatted_location(self) -> str:
        parts = [self.name]
        if self.address and self.address.lower() not in self.name.lower():
            parts.append(self.address)
        city_part = f"{self.postal_code} {self.city}".strip() if self.postal_code else self.city
        if city_part:
            parts.append(city_part)
        return ", ".join(parts)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["formatted_location"] = self.formatted_location
        return d
