from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
from typing import Any
import urllib.request
from zoneinfo import ZoneInfo

from .ics_writer import render_ics_calendar
from .models import SkatingEvent, SurfaceInfo, VenueInfo, slugify
from .parser import (
    generate_open_rink_events,
    parse_facility_metadata,
    parse_konstfrusna_links,
    parse_skridskoakning_page,
)

STOCKHOLM_TZ = ZoneInfo("Europe/Stockholm")
SKRIDSKOAKNING_URL = "https://motionera.stockholm/skridskoakning/"
HITTA_SKRIDSKOIS_URL = "https://motionera.stockholm/hitta-skridskois/"
USER_AGENT = "Mozilla/5.0 (compatible; StockholmSkridskoKalender/1.0; +https://github.com/torstendahlen/stockholm-skridsko)"

FEED_VARIANTS = (
    ("all", "", "Alla tider"),
    ("utan_klubba", "--utan-klubba", "Utan klubba & delad is"),
    ("endast_utan_klubba", "--endast-utan-klubba", "Endast helt utan klubba"),
    ("med_klubba", "--med-klubba", "Med klubba & delad is"),
)


def fetch_html(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "sv-SE,sv;q=0.9,en;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def filter_events_by_variant(events: list[SkatingEvent], variant_key: str) -> list[SkatingEvent]:
    if variant_key == "all":
        return events
    if variant_key == "utan_klubba":
        return [e for e in events if e.allows_without_stick]
    if variant_key == "endast_utan_klubba":
        return [e for e in events if e.strictly_without_stick]
    if variant_key == "med_klubba":
        return [e for e in events if e.allows_stick]
    raise ValueError(f"Okänd variant: {variant_key}")


def merge_with_history(
    fresh_events: list[SkatingEvent],
    history_path: Path,
    today: date,
    scraped_week_ranges: list[tuple[date, date]],
    open_rink_slugs: set[str],
    open_start: date,
    retention_days: int = 30,
) -> list[SkatingEvent]:
    """
    Behåll passerade händelser upp till `retention_days` bakåt så att förra veckans pass
    inte raderas tvärt ur kalendern, men låt ny-scannade veckor ersätta sina datumintervall
    fullt ut (så inställda tider verkligen försvinner!).
    """
    cutoff = (today - timedelta(days=retention_days)).isoformat()
    preserved: dict[str, SkatingEvent] = {}

    if history_path.exists():
        try:
            raw = json.loads(history_path.read_text(encoding="utf-8"))
            for item in raw:
                ev = SkatingEvent.from_dict(item)
                if ev.date < cutoff:
                    continue
                ev_d = date.fromisoformat(ev.date)
                # Om datumet ligger inom någon ny-scannad veckopanel eller är en öppen isbana fr.o.m. idag: ersätt!
                if ev.venue_slug in open_rink_slugs and ev_d >= open_start:
                    continue
                if any(ws <= ev_d <= we for ws, we in scraped_week_ranges):
                    continue
                preserved[ev.uid] = ev
        except (OSError, json.JSONDecodeError, KeyError, ValueError):
            preserved = {}

    for ev in fresh_events:
        preserved[ev.uid] = ev

    return sorted(
        preserved.values(),
        key=lambda e: (e.date, e.start_time, e.end_time, e.venue_slug, e.surface_slug, e.uid),
    )


def _swedish_sort_key(text: str) -> str:
    table = str.maketrans({"å": "\u0100", "ä": "\u0101", "ö": "\u0102"})
    return text.lower().translate(table)


def compute_content_signature(venues: list[VenueInfo], events: list[SkatingEvent], weeks_meta: list[dict[str, Any]]) -> str:
    payload = {
        "venues": [
            {
                "slug": v.slug,
                "name": v.name,
                "address": v.address,
                "district": v.district,
                "status_message": v.status_message,
                "is_closed": v.is_closed,
                "surfaces": [s.slug for s in v.surfaces],
            }
            for v in sorted(venues, key=lambda x: x.slug)
        ],
        "weeks": weeks_meta,
        "events": [e.to_dict() for e in events],
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:16]


def run_scrape_and_build(output_dir: Path, force_write: bool = False) -> bool:
    """
    Hämtar data från motionera.stockholm och bygger docs/data/rinks.json + docs/calendars/*.ics.
    Returnerar True om innehållet har ändrats sedan föregående körning.
    """
    now_sthlm = datetime.now(STOCKHOLM_TZ)
    today = now_sthlm.date()

    main_html = fetch_html(SKRIDSKOAKNING_URL)
    venues_by_slug, weekly_events, weeks_meta = parse_skridskoakning_page(
        main_html,
        reference_date=today,
        page_url=SKRIDSKOAKNING_URL,
    )

    # Berika alla bokningsbara anläggningar med adress, stadsdel & driftmeddelande
    url_meta_cache: dict[str, dict[str, Any]] = {}
    for venue in venues_by_slug.values():
        if venue.url and venue.url != SKRIDSKOAKNING_URL:
            try:
                if venue.url not in url_meta_cache:
                    url_meta_cache[venue.url] = parse_facility_metadata(fetch_html(venue.url))
                fmeta = url_meta_cache[venue.url]
                venue.address = fmeta.get("address")
                venue.postal_code = fmeta.get("postal_code")
                venue.city = fmeta.get("city") or "Stockholm"
                venue.district = fmeta.get("district")
                venue.status_message = fmeta.get("status_message")
                venue.has_skate_rental = bool(fmeta.get("has_skate_rental"))
                venue.description = fmeta.get("preamble")
            except Exception as exc:
                print(f"[varning] Kunde inte hämta metadata för {venue.name} ({venue.url}): {exc}")

    # Hämta även öppna konstfrusna isbanor från /hitta-skridskois/
    max_week_end = max(
        (date.fromisoformat(w["end_date"]) for w in weeks_meta),
        default=today + timedelta(days=13),
    )
    open_end_date = max(max_week_end, today + timedelta(days=13))
    open_rink_slugs: set[str] = set()
    open_events: list[SkatingEvent] = []

    try:
        hitta_html = fetch_html(HITTA_SKRIDSKOIS_URL)
        konstfrusna = parse_konstfrusna_links(hitta_html, base_url=HITTA_SKRIDSKOIS_URL)
        for link_label, link_url in konstfrusna:
            # Hoppa över om anläggningen redan finns i #aktuellatider (t.ex. Spånga IP / Husby ishall)
            norm_url = link_url.rstrip("/")
            already_covered = any(v.url.rstrip("/") == norm_url for v in venues_by_slug.values())
            if already_covered:
                # Lägg till en notis om Husbys öppna utomhusis på befintlig anläggning om relevant
                for v in venues_by_slug.values():
                    if v.url.rstrip("/") == norm_url and "öppna" in link_label.lower():
                        extra_note = "Har även en liten öppen konstfrusen utomhusis utanför ishallen."
                        if not v.description or extra_note not in v.description:
                            v.description = f"{v.description} {extra_note}".strip() if v.description else extra_note
                continue

            try:
                sub_html = fetch_html(link_url)
                fmeta = parse_facility_metadata(sub_html)
                v_name = fmeta.get("name") or link_label
                v_slug = slugify(v_name)
                open_venue = VenueInfo(
                    slug=v_slug,
                    name=v_name,
                    category="oppen_konstfrusen",
                    url=link_url,
                    address=fmeta.get("address"),
                    postal_code=fmeta.get("postal_code"),
                    city=fmeta.get("city") or "Stockholm",
                    district=fmeta.get("district"),
                    status_message=fmeta.get("status_message"),
                    is_closed=bool(fmeta.get("is_closed")),
                    has_skate_rental=bool(fmeta.get("has_skate_rental")),
                    description=fmeta.get("preamble"),
                )
                surfaces, gen_events = generate_open_rink_events(
                    open_venue,
                    page_html=sub_html,
                    start_date=today,
                    end_date=open_end_date,
                )
                open_venue.surfaces = surfaces
                venues_by_slug[v_slug] = open_venue
                open_rink_slugs.add(v_slug)
                open_events.extend(gen_events)
            except Exception as exc:
                print(f"[varning] Kunde inte hämta öppen isbana {link_label} ({link_url}): {exc}")
    except Exception as exc:
        print(f"[varning] Kunde inte hämta {HITTA_SKRIDSKOIS_URL}: {exc}")

    # Sätt fullständig LOCATION på alla veckopass nu när adresserna är hämtade
    enriched_weekly: list[SkatingEvent] = []
    for ev in weekly_events:
        v = venues_by_slug.get(ev.venue_slug)
        loc = v.formatted_location if v else ev.venue_name
        d = ev.to_dict()
        d["location"] = loc
        enriched_weekly.append(SkatingEvent.from_dict(d))

    all_fresh_events = enriched_weekly + open_events

    data_dir = output_dir / "data"
    cal_dir = output_dir / "calendars"
    data_dir.mkdir(parents=True, exist_ok=True)
    cal_dir.mkdir(parents=True, exist_ok=True)

    history_path = data_dir / "events_history.json"
    rinks_json_path = data_dir / "rinks.json"

    scraped_ranges = [
        (date.fromisoformat(w["start_date"]), date.fromisoformat(w["end_date"]))
        for w in weeks_meta
    ]
    merged_events = merge_with_history(
        fresh_events=all_fresh_events,
        history_path=history_path,
        today=today,
        scraped_week_ranges=scraped_ranges,
        open_rink_slugs=open_rink_slugs,
        open_start=today,
    )

    sorted_venues = sorted(venues_by_slug.values(), key=lambda v: _swedish_sort_key(v.name))
    signature = compute_content_signature(sorted_venues, merged_events, weeks_meta)

    previous_signature: str | None = None
    if rinks_json_path.exists():
        try:
            prev_data = json.loads(rinks_json_path.read_text(encoding="utf-8"))
            previous_signature = prev_data.get("content_signature")
        except (OSError, json.JSONDecodeError):
            previous_signature = None

    if not force_write and previous_signature == signature:
        print(f"Inga schemaändringar upptäckta (signatur {signature}). Hoppar över omskrivning.")
        return False

    stamp_utc = now_sthlm.astimezone(timezone.utc)

    # Skriv master-feeds för hela Stockholm
    master_feeds: dict[str, str] = {}
    for var_key, suffix, var_label in FEED_VARIANTS:
        fname = f"alla{suffix}.ics"
        rel_path = f"calendars/{fname}"
        master_feeds[var_key] = rel_path
        subset = filter_events_by_variant(merged_events, var_key)
        ics_text = render_ics_calendar(
            subset,
            calendar_name=f"Skridsko Stockholm – Alla isbanor ({var_label})",
            calendar_description=f"Allmänhetens skridskoåkning i Stockholms stad ({var_label}). Uppdateras automatiskt från motionera.stockholm.",
            dtstamp=stamp_utc,
            include_venue_in_summary=True,
        )
        (cal_dir / fname).write_text(ics_text, encoding="utf-8", newline="")

    # Skriv kalenderfeeds per anläggning + per isyta
    for venue in sorted_venues:
        v_events = [e for e in merged_events if e.venue_slug == venue.slug]
        multi_surface = len(venue.surfaces) > 1

        for var_key, suffix, var_label in FEED_VARIANTS:
            fname = f"{venue.slug}{suffix}.ics"
            rel_path = f"calendars/{fname}"
            venue.feeds[var_key] = rel_path
            subset = filter_events_by_variant(v_events, var_key)
            cal_title = (
                f"Skridsko: {venue.name}"
                if var_key == "all"
                else f"Skridsko: {venue.name} ({var_label})"
            )
            ics_text = render_ics_calendar(
                subset,
                calendar_name=cal_title,
                calendar_description=f"Allmänhetens skridskoåkning på {venue.name} ({var_label}). Källa: motionera.stockholm.",
                dtstamp=stamp_utc,
                include_venue_in_summary=True,
            )
            (cal_dir / fname).write_text(ics_text, encoding="utf-8", newline="")

        for surf in venue.surfaces:
            s_events = [e for e in v_events if e.surface_slug == surf.slug]
            surf.event_count = len([e for e in s_events if e.date >= today.isoformat()])
            for var_key, suffix, var_label in FEED_VARIANTS:
                fname = f"{venue.slug}--{surf.slug}{suffix}.ics"
                rel_path = f"calendars/{fname}"
                surf.feeds[var_key] = rel_path
                subset = filter_events_by_variant(s_events, var_key)
                cal_title = (
                    f"Skridsko: {venue.name} – {surf.name}"
                    if var_key == "all"
                    else f"Skridsko: {venue.name} – {surf.name} ({var_label})"
                )
                ics_text = render_ics_calendar(
                    subset,
                    calendar_name=cal_title,
                    calendar_description=f"Allmänhetens skridskoåkning på {venue.name} ({surf.name}, {var_label}). Källa: motionera.stockholm.",
                    dtstamp=stamp_utc,
                    include_venue_in_summary=True,
                )
                (cal_dir / fname).write_text(ics_text, encoding="utf-8", newline="")

    # Spara rullande historik
    history_path.write_text(
        json.dumps([e.to_dict() for e in merged_events], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # Spara webbens JSON-data (endast aktuella & kommande pass fr.o.m. denna veckas start / idag - 1 dag)
    ui_cutoff = (today - timedelta(days=1)).isoformat()
    ui_events = [e.to_dict() for e in merged_events if e.date >= ui_cutoff]

    rinks_payload = {
        "generated_at": now_sthlm.isoformat(timespec="seconds"),
        "content_signature": signature,
        "source_urls": [SKRIDSKOAKNING_URL, HITTA_SKRIDSKOIS_URL],
        "weeks": weeks_meta,
        "master_feeds": master_feeds,
        "venues": [v.to_dict() for v in sorted_venues],
        "events": ui_events,
    }
    rinks_json_path.write_text(
        json.dumps(rinks_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print(
        f"Klart! Skrev {len(sorted_venues)} anläggningar och {len(merged_events)} pass "
        f"(signatur {signature}) till {output_dir}."
    )
    return True


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Scanna allmänhetens skridskoåkning i Stockholm och generera .ics-kalendrar."
    )
    ap.add_argument(
        "--output-dir",
        type=Path,
        default=Path("docs"),
        help="Mapp där data/ och calendars/ skrivs (standard: docs).",
    )
    ap.add_argument(
        "--force",
        action="store_true",
        help="Skriv om alla filer även om schema-signaturen är oförändrad.",
    )
    args = ap.parse_args()
    run_scrape_and_build(output_dir=args.output_dir, force_write=args.force)


if __name__ == "__main__":
    main()
