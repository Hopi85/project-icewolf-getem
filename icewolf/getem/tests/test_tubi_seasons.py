import threading
import time
import unittest

from getem.providers.tubi import Tubi


class TubiSeasonTests(unittest.TestCase):
    def test_seasons_load_at_the_same_time_and_keep_their_order(self):
        """Each season page takes time; all seasons together must not take as long as one after another."""
        seasons = 6
        active, peak, lock = [0], [0], threading.Lock()

        def request(url, payload=None, headers=None):
            if "/series/" in url:
                return {"episodes_by_season": [{"season": n, "episodes": [{"id": n * 10}]} for n in range(1, seasons + 1)]}
            with lock:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            time.sleep(0.2)
            with lock:
                active[0] -= 1
            season = int(url.split("pagination%5Bseason%5D=")[1].split("&")[0])
            return {"children": [{"children": [{"id": season * 10, "episode_number": 1, "title": f"S{season}"}]}]}

        tubi = Tubi(request)
        tubi.headers["Authorization"] = "Bearer test"
        begin = time.monotonic()
        result = tubi.episodes({"id": "3320", "title": "Hell's Kitchen"})
        self.assertLess(time.monotonic() - begin, 0.2 * seasons * 0.6)
        self.assertGreater(peak[0], 1)
        self.assertEqual([season["number"] for season in result["seasons"]], list(range(1, seasons + 1)))

    def test_a_failing_season_fails_the_list(self):
        def request(url, payload=None, headers=None):
            if "/series/" in url:
                return {"episodes_by_season": [{"season": 1, "episodes": [{"id": 1}, {"id": 2}]}]}
            return {"children": [{"children": [{"id": 1}]}]}

        tubi = Tubi(request)
        tubi.headers["Authorization"] = "Bearer test"
        with self.assertRaisesRegex(ValueError, "only partly loaded"):
            tubi.episodes({"id": "1", "title": "x"})


if __name__ == "__main__":
    unittest.main()
