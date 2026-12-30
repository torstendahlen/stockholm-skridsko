from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from html import unescape
from html.parser import HTMLParser
import json
import re
from typing import Any
import urllib.parse

from .models import SkatingEvent, SurfaceInfo, VenueInfo, slugify


SWEDISH_MONTHS: dict[str, int] = {
    "januari": 1,
    "jan": 1,
    "februari": 2,
    "feb": 2,
    "mars": 3,
    "mar": 3,
    "april": 4,
    "apr": 4,
    "maj": 5,
    "juni": 6,
    "jun": 6,
    "juli": 7,
    "jul": 7,
    "augusti": 8,
    "aug": 8,
    "september": 9,
    "sep": 9,
    "sept": 9,
    "oktober": 10,
    "okt": 10,
    "november": 11,
    "nov": 11,
    "december": 12,
    "dec": 12,
}

WEEKDAY_OFFSETS: dict[str, int] = {
    "måndag": 0,
    "tisdag": 1,
    "onsdag": 2,
    "torsdag": 3,
    "fredag": 4,
    "lördag": 5,
    "söndag": 6,
}

NO_SKATING_PHRASES = (
    "inga skridskotider",
    "ingen skridskoåkning",
    "ingen allmänhetens",
    "stängt",
    "stängd",
    "inställt",
    "inställd",
    "utgår",
)

TIME_RANGE_RE = re.compile(r"(?<!\d)(\d{1,2})[.:](\d{2})\s*[–—-]\s*(\d{1,2})[.:](\d{2})(?!\d)")

VENUE_NAME_ALIASES: dict[str, str] = {
    "husby": "Husby ishall",
}


def normalize_whitespace(text: str) -> str:
    return " ".join(unescape(text).replace("\xa0", " ").split())


def parse_week_range(title: str, reference_date: date) -> tuple[date, date] | None:
    """
    Tolka veckorubrik som '28 december–3 januari' eller '4–10 januari' relativt reference_date.
    Hanterar årsskifte december -> januari korrekt i båda riktningarna.
    """
    cleaned = normalize_whitespace(title).lower()
    m = re.search(
        r"(\d{1,2})\s*([a-zåäö]+)?\s*[–—-]\s*(\d{1,2})\s*([a-zåäö]+)(?:\s+(\d{4}))?",
        cleaned,
    )
    if not m:
        return None

    start_day = int(m.group(1))
    start_month_str = m.group(2)
    end_day = int(m.group(3))
    end_month_str = m.group(4)
    explicit_year = int(m.group(5)) if m.group(5) else None

    end_month = SWEDISH_MONTHS.get(end_month_str)
    if not end_month:
        return None

    if start_month_str:
        start_month = SWEDISH_MONTHS.get(start_month_str)
        if not start_month:
            return None
    else:
        start_month = end_month

    candidate_end_years = (
        [explicit_year]
        if explicit_year is not None
        else [reference_date.year - 1, reference_date.year, reference_date.year + 1]
    )

    best_pair: tuple[date, date] | None = None
    best_score: tuple[int, int] | None = None

    for end_year in candidate_end_years:
        start_year = end_year - 1 if start_month > end_month else end_year
        try:
            s_date = date(start_year, start_month, start_day)
            e_date = date(end_year, end_month, end_day)
        except ValueError:
            continue
        if e_date < s_date or (e_date - s_date).days > 14:
            continue

        mid = s_date + timedelta(days=(e_date - s_date).days // 2)
        dist = abs((mid - reference_date).days)
        if explicit_year is None and dist > 200:
            continue

        # Föredra kandidat närmast reference_date; vid lika, föredra måndagsstart
        monday_penalty = 0 if s_date.weekday() == 0 else 1
        score = (dist, monday_penalty)
        if best_score is None or score < best_score:
            best_score = score
            best_pair = (s_date, e_date)

    return best_pair


def _detect_stick_rule(segment: str) -> str | None:
    s = segment.lower()
    if "delad is" in s:
        return "delad_is"
    if "utan klubba" in s or "ej klubba" in s or "inte tillåtna" in s:
        return "utan_klubba"
    if "med klubba" in s:
        return "med_klubba"
    return None


def parse_time_slots_line(rest_text: str) -> list[tuple[str, str, str]]:
    """
    Tolka text efter 'Måndag:' till lista av (start_time 'HH:MM', end_time 'HH:MM', stick_rule).
    Stödjer t.ex.:
      - '08.00–15.00, delad is'
      - '09.00–09.50 samt 18.00–21.00, delad is'
      - '08.00–11.30, 18.15–20.00 samt 20.20–23.00, delad is'
      - '09.00–12.00 utan klubba samt 13.00–15.00 med klubba'
      - 'inga skridskotider för allmänheten'
    """
    norm = normalize_whitespace(rest_text)
    lower = norm.lower()

    matches = list(TIME_RANGE_RE.finditer(norm))
    if not matches:
        return []

    # Om hela raden uttryckligen säger att allt är inställt trots tidsangivelse
    if any(p in lower for p in ("inga skridskotider", "helt stängt", "helt inställt")):
        return []

    raw_slots: list[tuple[str, str, str | None]] = []
    for idx, m in enumerate(matches):
        h1, m1, h2, m2 = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
        if not (0 <= h1 <= 23 and 0 <= m1 <= 59 and 0 <= h2 <= 24 and 0 <= m2 <= 59):
            continue
        if h2 == 24 and m2 == 0:
            end_str = "23:59"
        else:
            end_str = f"{h2:02d}:{m2:02d}"
        start_str = f"{h1:02d}:{m1:02d}"

        next_start = matches[idx + 1].start() if idx + 1 < len(matches) else len(norm)
        between = norm[m.end() : next_start]
        rule = _detect_stick_rule(between)
        raw_slots.append((start_str, end_str, rule))

    # Bakåtarv för gemensam regel i slutet av raden (t.ex. "08.00–10.00 samt 13.00–20.00, delad is")
    inherited_rule: str | None = None
    resolved: list[tuple[str, str, str]] = []
    for start_str, end_str, rule in reversed(raw_slots):
        effective = rule or inherited_rule or "allman"
        if rule:
            inherited_rule = rule
        resolved.append((start_str, end_str, effective))
    resolved.reverse()
    return resolved


@dataclass
class _AccordionElement:
    tag: str
    text: str
    has_bold: bool
    href: str | None = None


class _AccordionBodyParser(HTMLParser):
    """Extraherar h3, h4, li och p (inkl. länk och fetstilsmarkering) ur en veckopanel."""

    TRACKED = ("h3", "h4", "li", "p")

    def __init__(self) -> None:
        super().__init__()
        self.elements: list[_AccordionElement] = []
        self._current_tag: str | None = None
        self._buf: list[str] = []
        self._has_bold = False
        self._href: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_dict = dict(attrs)
        if tag in self.TRACKED:
            self._flush()
            self._current_tag = tag
            self._buf = []
            self._has_bold = False
            self._href = None
        elif self._current_tag is not None:
            if tag in ("strong", "b"):
                self._has_bold = True
            elif tag == "a" and attr_dict.get("href"):
                self._href = attr_dict["href"]

    def handle_endtag(self, tag: str) -> None:
        if tag == self._current_tag:
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._current_tag is not None:
            self._buf.append(data)

    def _flush(self) -> None:
        if self._current_tag is not None:
            txt = normalize_whitespace("".join(self._buf))
            if txt:
                self.elements.append(
                    _AccordionElement(
                        tag=self._current_tag,
                        text=txt,
                        has_bold=self._has_bold,
                        href=self._href,
                    )
                )
        self._current_tag = None
        self._buf = []
        self._has_bold = False
        self._href = None


def _parse_special_date_heading(heading: str, week_start: date, week_end: date) -> tuple[str, date] | None:
    """
    Identifiera specialrubrik som 'Skridskons dag, onsdagen 6 januari' inom en vecka.
    """
    m = re.search(r"(\d{1,2})\s+([a-zåäö]+)", heading.lower())
    if not m:
        return None
    day_num = int(m.group(1))
    month_num = SWEDISH_MONTHS.get(m.group(2))
    if not month_num:
        return None

    cur = week_start
    while cur <= week_end:
        if cur.month == month_num and cur.day == day_num:
            title = heading.split(",")[0].strip() or heading.strip()
            return title, cur
        cur += timedelta(days=1)
    return None


def _extract_div_inner_html_by_id(html_text: str, element_id: str) -> str | None:
    """Extrahera innehållet i <div id="element_id" ...>...</div> med korrekt div-djup."""
    open_m = re.search(rf'<div\b[^>]*\bid=["\']{re.escape(element_id)}["\'][^>]*>', html_text, re.I)
    if not open_m:
        return None
    pos = open_m.end()
    depth = 1
    for tag_m in re.finditer(r"</?div\b[^>]*>", html_text[pos:], re.I):
        tok = tag_m.group(0).lower()
        if tok.startswith("</div"):
            depth -= 1
            if depth == 0:
                return html_text[pos : pos + tag_m.start()]
        elif not tok.endswith("/>"):
            depth += 1
    return html_text[pos:]


def make_event_uid(venue_slug: str, surface_slug: str, date_str: str, start_time: str, end_time: str) -> str:
    ymd = date_str.replace("-", "")
    s = start_time.replace(":", "")
    e = end_time.replace(":", "")
    return f"{venue_slug}-{surface_slug}-{ymd}-{s}-{e}@stockholm-skridsko"


def parse_skridskoakning_page(
    html_text: str,
    reference_date: date,
    page_url: str = "https://motionera.stockholm/skridskoakning/",
) -> tuple[dict[str, VenueInfo], list[SkatingEvent], list[dict[str, Any]]]:
    """
    Parsar huvudsidan https://motionera.stockholm/skridskoakning/ och returnerar:
      - venues_by_slug
      - events
      - weeks_meta (lista med sammanfattning av hittade veckor)
    """
    # Begränsa till innehållet före sidfoten så vi inte plockar sidfotens menyer
    footer_idx = html_text.find("<footer")
    main_html = html_text[:footer_idx] if footer_idx != -1 else html_text

    header_matches = list(
        re.finditer(
            r'data-toggle="(accordion_[^"]+)"[^>]*>.*?<span class="accordion-item__title">(.*?)</span>',
            main_html,
            re.S,
        )
    )

    venues: dict[str, VenueInfo] = {}
    events: list[SkatingEvent] = []
    weeks_meta: list[dict[str, Any]] = []

    for hm in header_matches:
        acc_id = hm.group(1)
        raw_title = normalize_whitespace(re.sub(r"<[^>]+>", "", hm.group(2)))
        week_range = parse_week_range(raw_title, reference_date)
        if not week_range:
            continue

        week_start, week_end = week_range
        body_inner = _extract_div_inner_html_by_id(main_html, acc_id)
        if body_inner is None:
            continue

        parser = _AccordionBodyParser()
        parser.feed(body_inner)

        week_updated_note: str | None = None
        current_venue_name: str | None = None
        current_venue_slug: str | None = None
        current_surface_name: str = "Ishallen"
        current_surface_slug: str = "ishallen"
        special_heading: tuple[str, date] | None = None

        # Första passet för att knyta pil-länkar (<p><a href="...">) till respektive <h3>-anläggning
        venue_links: dict[str, str] = {}
        temp_v: str | None = None
        for el in parser.elements:
            if el.tag == "h3":
                temp_v = VENUE_NAME_ALIASES.get(el.text.strip().lower(), el.text.strip())
            elif el.tag == "p" and el.href and temp_v:
                if "foreningsservice.stockholm" in el.href or "motionera.stockholm" in el.href or el.href.startswith("/"):
                    full_href = urllib.parse.urljoin(page_url, el.href)
                    # Ignorera eventlänkar som Skridskons dag när vi letar efter själva anläggningslänken
                    if "/kalendarium/" not in full_href:
                        venue_links[temp_v] = full_href

        for el in parser.elements:
            if el.tag == "p" and el.text.lower().startswith("informationen är uppdaterad"):
                week_updated_note = el.text
                continue

            if el.tag == "h3":
                raw_vname = el.text.strip()
                current_venue_name = VENUE_NAME_ALIASES.get(raw_vname.lower(), raw_vname)
                current_venue_slug = slugify(current_venue_name)
                current_surface_name = "Allmän åkning"
                current_surface_slug = "allman-akning"
                special_heading = None

                if current_venue_slug not in venues:
                    v_url = venue_links.get(current_venue_name, page_url)
                    venues[current_venue_slug] = VenueInfo(
                        slug=current_venue_slug,
                        name=current_venue_name,
                        category="bokningsbar_anlaggning",
                        url=v_url,
                    )
                continue

            if current_venue_slug is None or current_venue_name is None:
                continue

            if el.tag == "h4":
                sp = _parse_special_date_heading(el.text, week_start, week_end)
                if sp is not None:
                    special_heading = sp
                else:
                    special_heading = None
                    current_surface_name = el.text.strip()
                    current_surface_slug = slugify(current_surface_name)
                    venue_obj = venues[current_venue_slug]
                    if not any(s.slug == current_surface_slug for s in venue_obj.surfaces):
                        venue_obj.surfaces.append(SurfaceInfo(slug=current_surface_slug, name=current_surface_name))
                continue

            if special_heading is not None and el.tag in ("p", "li"):
                sp_title, sp_date = special_heading
                slots = parse_time_slots_line(el.text)
                if slots:
                    note_text = TIME_RANGE_RE.sub("", el.text, count=1).strip(" –—-,.")
                    for start_str, end_str, stick_rule in slots:
                        d_str = sp_date.isoformat()
                        sp_slug = slugify(sp_title)
                        uid = make_event_uid(current_venue_slug, sp_slug, d_str, start_str, end_str)
                        events.append(
                            SkatingEvent(
                                uid=uid,
                                venue_slug=current_venue_slug,
                                venue_name=current_venue_name,
                                surface_slug=sp_slug,
                                surface_name=sp_title,
                                date=d_str,
                                start_time=start_str,
                                end_time=end_str,
                                stick_rule=stick_rule,
                                is_modified=False,
                                is_special=True,
                                title_override=sp_title,
                                note=note_text or None,
                                week_label=raw_title,
                                week_updated_note=week_updated_note,
                                source_url=page_url,
                            )
                        )
                    special_heading = None
                continue

            if el.tag == "li":
                colon_idx = el.text.find(":")
                if colon_idx == -1:
                    continue
                day_name = el.text[:colon_idx].strip().lower()
                if day_name not in WEEKDAY_OFFSETS:
                    continue
                offset = WEEKDAY_OFFSETS[day_name]
                ev_date = week_start + timedelta(days=offset)
                if ev_date > week_end:
                    continue

                rest = el.text[colon_idx + 1 :].strip()
                slots = parse_time_slots_line(rest)
                if not slots:
                    continue

                # Säkerställ att ytan finns registrerad även om en anläggning skulle sakna <h4>
                venue_obj = venues[current_venue_slug]
                if not any(s.slug == current_surface_slug for s in venue_obj.surfaces):
                    venue_obj.surfaces.append(SurfaceInfo(slug=current_surface_slug, name=current_surface_name))

                d_str = ev_date.isoformat()
                for start_str, end_str, stick_rule in slots:
                    uid = make_event_uid(current_venue_slug, current_surface_slug, d_str, start_str, end_str)
                    events.append(
                        SkatingEvent(
                            uid=uid,
                            venue_slug=current_venue_slug,
                            venue_name=current_venue_name,
                            surface_slug=current_surface_slug,
                            surface_name=current_surface_name,
                            date=d_str,
                            start_time=start_str,
                            end_time=end_str,
                            stick_rule=stick_rule,
                            is_modified=el.has_bold,
                            week_label=raw_title,
                            week_updated_note=week_updated_note,
                            source_url=f"{page_url}#aktuellatider",
                        )
                    )

        weeks_meta.append(
            {
                "label": raw_title,
                "start_date": week_start.isoformat(),
                "end_date": week_end.isoformat(),
                "updated_note": week_updated_note,
            }
        )

    return venues, events, weeks_meta


def parse_facility_metadata(html_text: str) -> dict[str, Any]:
    """
    Extrahera gatuadress, postnummer, stadsdel ('Verksam i'), statusbanner ('unit-message')
    och brödtext ur en anläggnings- eller skridskoissida på motionera.stockholm / foreningsservice.stockholm.
    """
    meta: dict[str, Any] = {
        "name": None,
        "address": None,
        "postal_code": None,
        "city": "Stockholm",
        "district": None,
        "status_message": None,
        "is_closed": False,
        "has_skate_rental": False,
        "preamble": None,
    }

    # 1. JSON-LD LocalBusiness
    for m in re.finditer(r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>", html_text, re.S | re.I):
        try:
            payload = json.loads(m.group(1).strip())
        except json.JSONDecodeError:
            continue
        items = payload if isinstance(payload, list) else [payload]
        for obj in items:
            if isinstance(obj, dict) and obj.get("@type") == "LocalBusiness":
                if obj.get("name"):
                    meta["name"] = normalize_whitespace(str(obj["name"]))
                addr = obj.get("address")
                if isinstance(addr, dict):
                    if addr.get("streetAddress"):
                        meta["address"] = normalize_whitespace(str(addr["streetAddress"]))
                    if addr.get("postalCode"):
                        meta["postal_code"] = normalize_whitespace(str(addr["postalCode"]))
                    if addr.get("addressLocality"):
                        meta["city"] = normalize_whitespace(str(addr["addressLocality"]))

    # Fallback för namn och adress under <h1>
    if not meta["name"]:
        h1_m = re.search(r"<h1[^>]*>(.*?)</h1>", html_text, re.S | re.I)
        if h1_m:
            meta["name"] = normalize_whitespace(re.sub(r"<[^>]+>", "", h1_m.group(1)))
    if not meta["address"]:
        addr_m = re.search(r"<h1[^>]*>.*?</h1>\s*<p[^>]*>(.*?)</p>", html_text, re.S | re.I)
        if addr_m:
            meta["address"] = normalize_whitespace(re.sub(r"<[^>]+>", "", addr_m.group(1)))

    # 2. Stadsdel (<dt>Verksam i</dt><dd>...</dd>)
    dist_m = re.search(r"<dt[^>]*>\s*Verksam i\s*</dt>\s*<dd[^>]*>(.*?)</dd>", html_text, re.S | re.I)
    if dist_m:
        meta["district"] = normalize_whitespace(re.sub(r"<[^>]+>", "", dist_m.group(1)))

    # 3. Ingress (<p class="preamble">)
    pre_m = re.search(r'<p[^>]*class="[^"]*preamble[^"]*"[^>]*>(.*?)</p>', html_text, re.S | re.I)
    if pre_m:
        meta["preamble"] = normalize_whitespace(re.sub(r"<[^>]+>", "", pre_m.group(1)))

    # 4. Driftmeddelande (<div class="unit-message">)
    msg_m = re.search(r'<div[^>]*class="[^"]*unit-message[^"]*"[^>]*>(.*?)</div>\s*</div>', html_text, re.S | re.I)
    if msg_m:
        msg_txt = normalize_whitespace(re.sub(r"<[^>]+>", " ", msg_m.group(1)))
        if msg_txt:
            meta["status_message"] = msg_txt
            low_msg = msg_txt.lower()
            # "isbanan är stängd" / "stängd för säsongen" (men inte t.ex. "omklädningsbyggnaden är stängd")
            if ("isbanan är stängd" in low_msg or "skridskoisen är stängd" in low_msg or "stängd för säsongen" in low_msg) and "omklädning" not in low_msg:
                meta["is_closed"] = True

    # 5. Skridskouthyrning
    body_clean = normalize_whitespace(re.sub(r"<[^>]+>", " ", html_text)).lower()
    if "skridskouthyrning finns" in body_clean or "skridskohyra" in body_clean:
        meta["has_skate_rental"] = True

    return meta


def parse_konstfrusna_links(
    hitta_skridskois_html: str,
    base_url: str = "https://motionera.stockholm/hitta-skridskois/",
) -> list[tuple[str, str]]:
    """Extrahera alla länkar under 'Skridskoisar med konstfrusen is'."""
    idx = hitta_skridskois_html.find("Skridskoisar med konstfrusen is")
    if idx == -1:
        return []
    next_h2 = hitta_skridskois_html.find("<h2", idx + 10)
    section = hitta_skridskois_html[idx : next_h2 if next_h2 != -1 else idx + 6000]

    results: list[tuple[str, str]] = []
    for href, raw_label in re.findall(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', section, re.S | re.I):
        if "skridskoakning" in href:
            continue
        full_url = urllib.parse.urljoin(base_url, href)
        label = normalize_whitespace(re.sub(r"<[^>]+>", "", raw_label))
        if label:
            results.append((label, full_url))
    return results


def generate_open_rink_events(
    venue: VenueInfo,
    page_html: str,
    start_date: date,
    end_date: date,
) -> tuple[list[SurfaceInfo], list[SkatingEvent]]:
    """
    Generera dagliga pass för stadens öppna konstfrusna isbanor utifrån deras publicerade
    öppettider, belysningstider, spolningsavbrott och klubbregler.
    """
    if venue.is_closed:
        surface = SurfaceInfo(slug="isbanan", name="Isbanan")
        return [surface], []

    clean_main = re.sub(r"<(script|style|svg|nav|footer)[^>]*>.*?</\1>", " ", page_html, flags=re.S | re.I)
    plain = normalize_whitespace(re.sub(r"<[^>]+>", " ", clean_main))
    lower = plain.lower()

    surface_name = "Isbanan"
    if "skridskoplan" in venue.name.lower():
        surface_name = "Skridskoplanen"
    elif "skridskois" in venue.name.lower():
        surface_name = "Skridskoisen"
    surface_slug = slugify(surface_name)
    surface = SurfaceInfo(slug=surface_slug, name=surface_name)

    events: list[SkatingEvent] = []

    # Fall 1: Kungsträdgårdens isbana (specifika vardags-/helg-/helgdagstider)
    if "kungstradgarden" in venue.slug:
        cur = start_date
        while cur <= end_date:
            if (cur.month, cur.day) == (12, 24):
                s_time, e_time, note = "10:00", "19:00", "Julafton: Skridskouthyrning 10.00–18.00, isbanan stänger 19.00."
            elif (cur.month, cur.day) in ((12, 25), (1, 1)):
                s_time, e_time, note = "10:00", "21:00", "Helgdagsöppet: Skridskouthyrning 10.00–20.00, isbanan stänger 21.00."
            elif cur.weekday() < 5:
                s_time, e_time, note = "09:00", "21:00", "Skridskouthyrning 09.00–20.00, isbanan stänger 21.00. Klubbor ej tillåtna."
            else:
                s_time, e_time, note = "10:00", "21:00", "Skridskouthyrning 10.00–20.00, isbanan stänger 21.00. Klubbor ej tillåtna."

            d_str = cur.isoformat()
            events.append(
                SkatingEvent(
                    uid=make_event_uid(venue.slug, surface_slug, d_str, s_time, e_time),
                    venue_slug=venue.slug,
                    venue_name=venue.name,
                    surface_slug=surface_slug,
                    surface_name=surface_name,
                    date=d_str,
                    start_time=s_time,
                    end_time=e_time,
                    stick_rule="utan_klubba",
                    note=note,
                    location=venue.formatted_location,
                    source_url=venue.url,
                )
            )
            cur += timedelta(days=1)
        return [surface], events

    # Fall 2: Vasaparkens skridskoplan (serviceavstängningar + klubbtid 19–21)
    if "vasaparken" in venue.slug:
        daily_blocks = [
            ("08:00", "12:00", "utan_klubba", "Öppen åkning utan klubba (service/spolning 12.00–13.00)."),
            ("13:00", "17:00", "utan_klubba", "Öppen åkning utan klubba (service/spolning 17.00–18.00)."),
            ("18:00", "19:00", "utan_klubba", "Öppen åkning utan klubba."),
            ("19:00", "21:00", "med_klubba", "Spel med klubbor är tillåtet dagligen kl. 19.00–21.00."),
            ("21:00", "22:00", "utan_klubba", "Öppen åkning utan klubba. Belysningen släcks kl. 22.00."),
        ]
        cur = start_date
        while cur <= end_date:
            d_str = cur.isoformat()
            for s_time, e_time, rule, note in daily_blocks:
                events.append(
                    SkatingEvent(
                        uid=make_event_uid(venue.slug, surface_slug, d_str, s_time, e_time),
                        venue_slug=venue.slug,
                        venue_name=venue.name,
                        surface_slug=surface_slug,
                        surface_name=surface_name,
                        date=d_str,
                        start_time=s_time,
                        end_time=e_time,
                        stick_rule=rule,
                        note=note,
                        location=venue.formatted_location,
                        source_url=venue.url,
                    )
                )
            cur += timedelta(days=1)
        return [surface], events

    # Fall 3: Övriga konstfrusna öppna isar (Bäverdalen, Eriksdal, Sköndal, Aspudden, Skärholmen m.fl.)
    # Detektera belysningstid och klubbregel från sidtexten
    start_t = "08:00"
    end_t = "22:00"
    light_range = re.search(r"belysning(?:en)?[^.]{0,40}?(\d{1,2})[.:](\d{2})\s*[–—-]\s*(\d{1,2})[.:](\d{2})", lower)
    if light_range:
        start_t = f"{int(light_range.group(1)):02d}:{int(light_range.group(2)):02d}"
        end_t = f"{int(light_range.group(3)):02d}:{int(light_range.group(4)):02d}"
    else:
        until_m = re.search(r"(?:belysning|belyst)[^.]{0,45}?(?:till|fram till)\s*(?:klockan\s*)?(\d{1,2})[.:](\d{2})", lower)
        if until_m:
            end_t = f"{int(until_m.group(1)):02d}:{int(until_m.group(2)):02d}"
        elif "konstgjord" in lower:
            end_t = "21:00"

    if "isen är delad" in lower or "delad is" in lower:
        rule = "delad_is"
    elif "klubbor är inte tillåtna" in lower or "utan klubba" in lower:
        rule = "utan_klubba"
    else:
        rule = "allman"

    note_parts: list[str] = ["Konstfrusen/öppen is som normalt sett alltid är öppen för allmänheten (ej bokningsbar)."]
    if venue.status_message:
        note_parts.insert(0, venue.status_message)

    cur = start_date
    while cur <= end_date:
        d_str = cur.isoformat()
        events.append(
            SkatingEvent(
                uid=make_event_uid(venue.slug, surface_slug, d_str, start_t, end_t),
                venue_slug=venue.slug,
                venue_name=venue.name,
                surface_slug=surface_slug,
                surface_name=surface_name,
                date=d_str,
                start_time=start_t,
                end_time=end_t,
                stick_rule=rule,
                note=" ".join(note_parts),
                location=venue.formatted_location,
                source_url=venue.url,
            )
        )
        cur += timedelta(days=1)

    return [surface], events
