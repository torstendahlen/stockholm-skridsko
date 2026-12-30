from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable

from .models import STICK_SHORT_BADGES, SkatingEvent


STOCKHOLM_VTIMEZONE = """BEGIN:VTIMEZONE
TZID:Europe/Stockholm
X-LIC-LOCATION:Europe/Stockholm
BEGIN:DAYLIGHT
TZOFFSETFROM:+0100
TZOFFSETTO:+0200
TZNAME:CEST
DTSTART:19700329T020000
RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU
END:DAYLIGHT
BEGIN:STANDARD
TZOFFSETFROM:+0200
TZOFFSETTO:+0100
TZNAME:CET
DTSTART:19701025T030000
RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU
END:STANDARD
END:VTIMEZONE"""


def escape_ics_text(value: str) -> str:
    """Escapa specialtecken enligt RFC 5545 sektion 3.3.11."""
    text = value.replace("\\", "\\\\")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace(";", "\\;").replace(",", "\\,")
    text = text.replace("\n", "\\n")
    return text


def fold_ics_line(line: str, max_octets: int = 75) -> str:
    """Vik rader till högst 75 UTF-8-bytes (octets) utan att klippa mitt i ett UTF-8-tecken."""
    encoded = line.encode("utf-8")
    if len(encoded) <= max_octets:
        return line

    chunks: list[str] = []
    current_chars: list[str] = []
    current_bytes = 0
    limit = max_octets  # Första raden får vara 75 octets; fortsättningsrader har 1 inledande mellanslag -> 74 octets text

    for ch in line:
        ch_len = len(ch.encode("utf-8"))
        if current_bytes + ch_len > limit and current_chars:
            chunks.append("".join(current_chars))
            current_chars = [ch]
            current_bytes = ch_len
            limit = max_octets - 1
        else:
            current_chars.append(ch)
            current_bytes += ch_len

    if current_chars:
        chunks.append("".join(current_chars))

    return "\r\n ".join(chunks)


def _format_local_dt(date_str: str, time_str: str) -> str:
    ymd = date_str.replace("-", "")
    hm = time_str.replace(":", "").replace(".", "")
    return f"{ymd}T{hm}00"


def build_event_summary(event: SkatingEvent, include_venue: bool = True) -> str:
    if event.title_override:
        prefix = f"{event.venue_name}: " if include_venue else ""
        return f"⛸️ {prefix}{event.title_override}"

    badge = STICK_SHORT_BADGES.get(event.stick_rule, "Allmän åkning")
    parts: list[str] = []
    if include_venue:
        parts.append(event.venue_name)
    if event.surface_name and event.surface_name.lower() not in event.venue_name.lower():
        parts.append(event.surface_name)
    label = " – ".join(parts) if parts else event.venue_name
    changed = " [Ändrad tid]" if event.is_modified else ""
    return f"⛸️ {label} ({badge}){changed}"


def build_event_description(event: SkatingEvent) -> str:
    lines = [
        f"Anläggning: {event.venue_name}",
        f"Isyta: {event.surface_name}",
        f"Tid: {event.start_time}–{event.end_time}",
        f"Klubbregel: {event.stick_label}",
    ]
    if event.is_modified:
        lines.append("OBS: Tiden är markerad som ändrad (fet text) på motionera.stockholm.")
    if event.note:
        lines.append(f"Info: {event.note}")
    if event.week_updated_note:
        lines.append(event.week_updated_note)
    lines.append("Tiderna kan ändras med kort varsel på grund av föreningsaktivitet eller väderlek.")
    lines.append(f"Källa: {event.source_url}")
    return "\n".join(lines)


def render_ics_calendar(
    events: Iterable[SkatingEvent],
    calendar_name: str,
    calendar_description: str,
    dtstamp: datetime | None = None,
    include_venue_in_summary: bool = True,
    refresh_hours: int = 4,
) -> str:
    """Generera komplett RFC 5545 + RFC 7986 iCalendar-fil med CRLF-radslut."""
    stamp_dt = (dtstamp or datetime.now(timezone.utc)).astimezone(timezone.utc)
    dtstamp_str = stamp_dt.strftime("%Y%m%dT%H%M%SZ")

    sorted_events = sorted(
        events,
        key=lambda e: (e.date, e.start_time, e.end_time, e.venue_slug, e.surface_slug, e.uid),
    )

    raw_lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Stockholm Skridsko//Allmanhetens Akning//SV",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"NAME:{escape_ics_text(calendar_name)}",
        f"X-WR-CALNAME:{escape_ics_text(calendar_name)}",
        f"DESCRIPTION:{escape_ics_text(calendar_description)}",
        f"X-WR-CALDESC:{escape_ics_text(calendar_description)}",
        "TIMEZONE-ID:Europe/Stockholm",
        "X-WR-TIMEZONE:Europe/Stockholm",
        f"REFRESH-INTERVAL;VALUE=DURATION:PT{refresh_hours}H",
        f"X-PUBLISHED-TTL:PT{refresh_hours}H",
    ]

    for tz_line in STOCKHOLM_VTIMEZONE.splitlines():
        raw_lines.append(tz_line.strip())

    for ev in sorted_events:
        dt_start = _format_local_dt(ev.date, ev.start_time)
        dt_end = _format_local_dt(ev.date, ev.end_time)
        summary = build_event_summary(ev, include_venue=include_venue_in_summary)
        description = build_event_description(ev)

        raw_lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{ev.uid}",
                f"DTSTAMP:{dtstamp_str}",
                f"DTSTART;TZID=Europe/Stockholm:{dt_start}",
                f"DTEND;TZID=Europe/Stockholm:{dt_end}",
                f"SUMMARY:{escape_ics_text(summary)}",
                f"DESCRIPTION:{escape_ics_text(description)}",
            ]
        )
        if ev.location:
            raw_lines.append(f"LOCATION:{escape_ics_text(ev.location)}")
        if ev.source_url:
            raw_lines.append(f"URL:{ev.source_url}")
        raw_lines.extend(
            [
                "STATUS:CONFIRMED",
                "TRANSP:TRANSPARENT",
                "END:VEVENT",
            ]
        )

    raw_lines.append("END:VCALENDAR")
    folded = [fold_ics_line(line) for line in raw_lines]
    return "\r\n".join(folded) + "\r\n"
