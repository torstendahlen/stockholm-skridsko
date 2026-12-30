from __future__ import annotations

from datetime import date
import unittest

from stockholm_skridsko.models import VenueInfo
from stockholm_skridsko.parser import (
    generate_open_rink_events,
    parse_facility_metadata,
    parse_skridskoakning_page,
    parse_time_slots_line,
    parse_week_range,
)


SAMPLE_MAIN_HTML = """
<main>
  <div class="accordion">
    <button type="button" data-toggle="accordion_w1">
      <span class="accordion-item__title">28 december&#x2013;3 januari</span>
    </button>
    <div id="accordion_w1" class="accordion-item__body">
      <p><span>Informationen är uppdaterad 29 december.</span></p>
      <h3>Östermalms idrottsplats</h3>
      <h4>Ishallen</h4>
      <ul>
        <li>Måndag: 12.00&ndash;15.30, delad is</li>
        <li><strong>Onsdag: inga skridskotider för allmänheten</strong></li>
      </ul>
      <h4>Rundbana och innerplan</h4>
      <ul>
        <li>Söndag: 11.00&ndash;16.00 samt 17.00&ndash;23.00, utan klubba</li>
      </ul>
      <p class="arrow-link"><a href="https://foreningsservice.stockholm/hitta-idrottsanlaggningar-som-bokas/idrottsanlaggning/ostermalms-idrottsplats">Östermalms idrottsplats</a></p>
    </div>

    <button type="button" data-toggle="accordion_w2">
      <span class="accordion-item__title">4&#x2013;10 januari</span>
    </button>
    <div id="accordion_w2" class="accordion-item__body">
      <div class="nested-box"><p>Extra ruta som testar kapslade div-taggar</p></div>
      <h3>Östermalms idrottsplats</h3>
      <h4>Skridskons dag, onsdagen 6 januari</h4>
      <p><strong>12.00–17.00 Välkommen till en fartfylld dag på is!</strong></p>
      <h4>B-hallen</h4>
      <ul>
        <li><strong>Fredag: 10.00–14.30, med klubba</strong></li>
      </ul>
    </div>
  </div>
</main>
<footer>
  <button data-toggle="accordion_footer"><span class="accordion-item__title">Förskola och skola</span></button>
  <div id="accordion_footer" class="accordion-item__body"><ul><li>Förskola</li></ul></div>
</footer>
"""


class ParserTests(unittest.TestCase):
    def test_week_range_across_new_year(self) -> None:
        ref_dec = date(2026, 12, 30)
        self.assertEqual(
            parse_week_range("28 december–3 januari", ref_dec),
            (date(2026, 12, 28), date(2027, 1, 3)),
        )
        self.assertEqual(
            parse_week_range("4–10 januari", ref_dec),
            (date(2027, 1, 4), date(2027, 1, 10)),
        )

        ref_jan = date(2027, 1, 2)
        self.assertEqual(
            parse_week_range("28 december–3 januari", ref_jan),
            (date(2026, 12, 28), date(2027, 1, 3)),
        )

    def test_parse_time_slots_multiple_and_per_slot_rules(self) -> None:
        self.assertEqual(
            parse_time_slots_line("08.00–11.30, 18.15–20.00 samt 20.20–23.00, delad is"),
            [
                ("08:00", "11:30", "delad_is"),
                ("18:15", "20:00", "delad_is"),
                ("20:20", "23:00", "delad_is"),
            ],
        )
        self.assertEqual(
            parse_time_slots_line("09.00–12.00 utan klubba samt 13.00–15.00 med klubba"),
            [
                ("09:00", "12:00", "utan_klubba"),
                ("13:00", "15:00", "med_klubba"),
            ],
        )
        self.assertEqual(parse_time_slots_line("inga skridskotider för allmänheten"), [])

    def test_parse_skridskoakning_page_with_nested_divs_and_special_day(self) -> None:
        venues, events, weeks = parse_skridskoakning_page(
            SAMPLE_MAIN_HTML,
            reference_date=date(2026, 12, 30),
        )
        self.assertEqual(len(weeks), 2)
        self.assertIn("ostermalms-idrottsplats", venues)
        # 1 måndag + 2 söndag + 1 Skridskons dag + 1 fredag = 5 pass
        self.assertEqual(len(events), 5)

        monday = next(e for e in events if e.date == "2026-12-28")
        self.assertEqual((monday.start_time, monday.end_time, monday.stick_rule), ("12:00", "15:30", "delad_is"))

        special = next(e for e in events if e.is_special)
        self.assertEqual(special.date, "2027-01-06")
        self.assertEqual(special.title_override, "Skridskons dag")

        friday = next(e for e in events if e.date == "2027-01-08")
        self.assertTrue(friday.is_modified)
        self.assertEqual(friday.stick_rule, "med_klubba")

    def test_closed_open_rink_generates_no_events(self) -> None:
        closed_html = """
        <script type="application/ld+json">
        {"@type":"LocalBusiness","name":"Medborgarplatsens isbana","address":{"streetAddress":"Medborgarplatsen","postalCode":"11826","addressLocality":"Stockholm"}}
        </script>
        <div class="unit-message"><div class="message"><p>Isbanan är stängd för säsongen.</p></div></div>
        <dl><dt>Verksam i</dt><dd>Södermalm</dd></dl>
        """
        meta = parse_facility_metadata(closed_html)
        self.assertTrue(meta["is_closed"])
        self.assertEqual(meta["district"], "Södermalm")
        self.assertEqual(meta["postal_code"], "11826")

        venue = VenueInfo(
            slug="medborgarplatsens-isbana",
            name="Medborgarplatsens isbana",
            category="oppen_konstfrusen",
            url="https://motionera.stockholm/hitta-skridskois/skridskois/medborgarplatsens-isbana",
            is_closed=meta["is_closed"],
        )
        _, evs = generate_open_rink_events(venue, closed_html, date(2026, 12, 30), date(2027, 1, 2))
        self.assertEqual(evs, [])

    def test_vasaparken_blocks_split_stick_hours(self) -> None:
        venue = VenueInfo(
            slug="vasaparkens-skridskoplan",
            name="Vasaparkens skridskoplan",
            category="oppen_konstfrusen",
            url="https://motionera.stockholm/hitta-skridskois/skridskois/vasaparkens-skridskoplan/",
            address="Dalagatan/Odengatan",
        )
        _, evs = generate_open_rink_events(venue, "<p>Vasaparken</p>", date(2026, 12, 30), date(2026, 12, 30))
        self.assertEqual(len(evs), 5)
        stick_slots = [e for e in evs if e.stick_rule == "med_klubba"]
        self.assertEqual(len(stick_slots), 1)
        self.assertEqual((stick_slots[0].start_time, stick_slots[0].end_time), ("19:00", "21:00"))


if __name__ == "__main__":
    unittest.main()
