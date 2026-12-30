from __future__ import annotations

from datetime import datetime, timezone
import unittest

from stockholm_skridsko.ics_writer import fold_ics_line, render_ics_calendar
from stockholm_skridsko.models import SkatingEvent


class IcsWriterTests(unittest.TestCase):
    def test_fold_ics_line_respects_75_utf8_octets_with_swedish_chars(self) -> None:
        long_swedish = "SUMMARY:⛸️ Östermalms idrottsplats – Halvcirkelformade isar på sidorna av innerplan (Åkning utan klubba & skridskoåkning)"
        folded = fold_ics_line(long_swedish)
        for raw_line in folded.split("\r\n"):
            # Verifiera giltig UTF-8 och <= 75 bytes per fysisk rad enligt RFC 5545
            encoded = raw_line.encode("utf-8")
            self.assertLessEqual(len(encoded), 75, f"Rad överstiger 75 bytes: {raw_line!r} ({len(encoded)} bytes)")

        # Vik ihop igen och kontrollera att strängen är 100% oförstörd
        unfolded = folded.replace("\r\n ", "")
        self.assertEqual(unfolded, long_swedish)

    def test_render_ics_calendar_structure_and_crlf(self) -> None:
        ev = SkatingEvent(
            uid="ostermalms-idrottsplats-ishallen-20261230-1200-1500@stockholm-skridsko",
            venue_slug="ostermalms-idrottsplats",
            venue_name="Östermalms idrottsplats",
            surface_slug="ishallen",
            surface_name="Ishallen",
            date="2026-12-30",
            start_time="12:00",
            end_time="15:00",
            stick_rule="delad_is",
            is_modified=True,
            location="Östermalms idrottsplats, Södra Fiskartorpsvägen 2, 11433 Stockholm",
        )
        ics = render_ics_calendar(
            [ev],
            calendar_name="Skridsko: Östermalms idrottsplats",
            calendar_description="Testkalender",
            dtstamp=datetime(2026, 12, 30, 8, 0, tzinfo=timezone.utc),
        )
        self.assertTrue(ics.startswith("BEGIN:VCALENDAR\r\n"))
        self.assertTrue(ics.endswith("END:VCALENDAR\r\n"))
        self.assertIn("TZID:Europe/Stockholm\r\n", ics)
        self.assertIn("DTSTART;TZID=Europe/Stockholm:20261230T120000\r\n", ics)
        self.assertIn("DTEND;TZID=Europe/Stockholm:20261230T150000\r\n", ics)
        self.assertIn("REFRESH-INTERVAL;VALUE=DURATION:PT4H\r\n", ics)
        for line in ics.rstrip("\r\n").split("\r\n"):
            self.assertLessEqual(len(line.encode("utf-8")), 75)


if __name__ == "__main__":
    unittest.main()
