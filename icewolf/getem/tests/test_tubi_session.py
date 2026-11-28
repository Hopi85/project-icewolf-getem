import unittest
from urllib.error import HTTPError

from getem.providers import tubi as tubi_module
from getem.providers.tubi import Tubi

SEARCH = {"contents": {"1": {"id": "1", "type": "s", "title": "Hell's Kitchen"}}}


class Requests:
    """Fake Tubi: counts sign-ins, can refuse an old token once."""

    def __init__(self, refuse_token=None):
        self.signins, self.refuse_token = 0, refuse_token

    def __call__(self, url, payload=None, headers=None):
        if "signing_key" in url:
            self.signins += 1
            return {"id": "k", "key": "a2V5"}
        if "/device/anonymous/token" in url:
            return {"access_token": f"token-{self.signins}", "expires_in": 7200}
        if headers and headers.get("Authorization") == f"Bearer {self.refuse_token}":
            self.refuse_token = None
            raise HTTPError(url, 401, "expired", {}, None)
        return SEARCH


class TubiSessionTests(unittest.TestCase):
    def setUp(self):
        tubi_module.SESSION.update(device=None, token=None, until=0.0)
        self.addCleanup(tubi_module.SESSION.update, device=None, token=None, until=0.0)

    def test_guest_sign_in_is_kept_between_searches(self):
        requests = Requests()
        for _ in range(3):
            self.assertEqual(len(Tubi(requests).search("hells kitchen")["shows"]), 1)
        self.assertEqual(requests.signins, 1)

    def test_a_refused_token_signs_in_again_once(self):
        requests = Requests()
        Tubi(requests).search("hells kitchen")
        requests.refuse_token = "token-1"
        self.assertEqual(len(Tubi(requests).search("hells kitchen")["shows"]), 1)
        self.assertEqual(requests.signins, 2)


if __name__ == "__main__":
    unittest.main()
