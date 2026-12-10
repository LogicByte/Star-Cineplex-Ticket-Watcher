import asyncio
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import watcher


class DateParsingTests(unittest.TestCase):
    def test_parse_visible_tab_date(self):
        self.assertEqual(watcher.parse_date_tab("Tomorrow 11 Dec", date(2026, 12, 10)), date(2026, 12, 11))

    def test_parse_tab_across_new_year(self):
        self.assertEqual(watcher.parse_date_tab("Fri 1 Jan", date(2026, 12, 29)), date(2027, 1, 1))

    def test_prefers_local_release_date(self):
        text = "International release Dec 16, 2026 BD release Coming soon"
        self.assertEqual(watcher.parse_release_date(text), date(2026, 12, 16))

    def test_uses_bd_release_when_present(self):
        text = "International release Dec 16, 2026 BD release Dec 18, 2026"
        self.assertEqual(watcher.parse_release_date(text), date(2026, 12, 18))


class AvailabilityTests(unittest.TestCase):
    def test_coming_soon_without_showtimes_is_unavailable(self):
        self.assertFalse(watcher.availability_found([]))
        self.assertEqual(watcher.find_new_showings([], set()), [])

    def test_real_showtime_is_available(self):
        items = [{"branch": "Sony Square, Mirpur", "date": "2026-12-11", "time": "3:00 PM", "hall": "Hall 3", "format": "2D"}]
        self.assertTrue(watcher.availability_found(items))
        self.assertEqual(watcher.find_new_showings(items, set()), items)

    def test_repeated_showtime_is_not_alerted_twice(self):
        item = {"branch": "Sony Square, Mirpur", "date": "2026-12-11", "time": "3:00 PM", "hall": "Hall 3", "format": "2D"}
        keys = {watcher.showing_key(item)}
        self.assertEqual(watcher.find_new_showings([item], keys), [])

    def test_message_includes_purchase_route_and_details(self):
        item = {"branch": "Sony Square, Mirpur", "date": "2026-12-11", "time": "3:00 PM", "hall": "Hall 3", "format": "2D"}
        message = watcher.format_message(item)
        self.assertIn("Sony Square, Mirpur", message)
        self.assertIn("2026-12-11", message)
        self.assertIn("3:00 PM", message)
        self.assertIn("starcineplex.com/movies/avengers-doomsday#showtimes", message)

    def test_state_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            watcher.save_state({"first", "second"}, path)
            self.assertEqual(watcher.load_state(path), {"first", "second"})


class FailureTests(unittest.TestCase):
    def test_site_error_does_not_send_or_persist_an_alert(self):
        with patch.object(watcher, "collect_showings", side_effect=RuntimeError("site unavailable")):
            with patch.object(watcher, "send_telegram") as send:
                with self.assertRaisesRegex(RuntimeError, "site unavailable"):
                    asyncio.run(watcher.check_once())
        send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
