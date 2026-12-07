import unittest

from dotacni_majak_source_sdk.source_dates import czech_source_date


class SourceDatePrecisionTest(unittest.TestCase):
    def test_calendar_dates_explicit_clocks_and_offsets(self):
        cases = {
            "17. 12. 2026": "2026-12-17",
            "4.3.2026": "2026-03-04",
            "2026-03-04": "2026-03-04",
            "4. 3. 2026, 12:00 hod.": "2026-03-04T11:00:00+00:00",
            "4. 7. 2026 10:21:38.125": "2026-07-04T08:21:38.125+00:00",
            "4.7.2026 00:00": "2026-07-03T22:00:00+00:00",
            "4. 7. 2026 00:00:07 +03:00": "2026-07-04T00:00:07+03:00",
            "2026-10-25T02:37:05.123456789+01:00": "2026-10-25T02:37:05.123456789+01:00",
            "2026-12-17T22:59:59.999999Z": "2026-12-17T22:59:59.999999Z",
            # Prague spring gap, fall overlap and malformed values cannot establish an instant.
            "29. 3. 2026 02:21": None,
            "25. 10. 2026 02:21": None,
            "31. 2. 2026": None,
            "17. 12. 2026 25:00": None,
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(czech_source_date(source), expected)
