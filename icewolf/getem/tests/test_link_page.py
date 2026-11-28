import unittest

from getem import app
from getem.providers.common import meta_from_html, plain_text


class LinkPageTests(unittest.TestCase):
    def test_preview_tags_of_a_page(self):
        page = ('<head><meta name="description" content="Kurz.">'
                '<meta property="og:description" content="Elliot wird &quot;Hacker&quot;. Jetzt online Film anschauen &amp; streamen.">'
                '<meta property="og:image" content="https://img.example/poster.jpg"></head>')
        self.assertEqual(meta_from_html(page), {"image": "https://img.example/poster.jpg", "desc": 'Elliot wird "Hacker".'})
        self.assertEqual(meta_from_html('<meta property="og:image" content="javascript:x">'), {"image": None, "desc": ""})

    def test_descriptions_are_plain_text_without_the_sites_advertising(self):
        self.assertEqual(plain_text("Watch Free Movies & TV Shows Online, for free."), "")
        self.assertEqual(plain_text("Quasimodo online Film anschauen. Eine Darstellung des <i>Malers</i>."),
                         "Eine Darstellung des Malers.")
        long = "Ein Satz über eine Familie. " * 60
        self.assertTrue(plain_text(long).endswith(" …"))
        self.assertLessEqual(len(plain_text(long)), 702)

    def test_film_and_series_links_carry_description_and_year(self):
        self.assertEqual(app.details({"description": "<p>Ein Film.</p>", "release_year": 2026}),
                         {"desc": "Ein Film.", "year": 2026})
        self.assertEqual(app.details({"upload_date": "20150624"}), {"desc": "", "year": 2015})
        self.assertEqual(app.details({}), {"desc": "", "year": None})
        found = app.collection("https://serien.example/x", {"title": "Mr. Robot", "description": "Hacker.",
                                                            "entries": [{"url": "https://serien.example/x#1",
                                                                         "season_number": 1, "episode_number": 1}]})
        self.assertEqual((found["collection"]["desc"], found["collection"]["year"]), ("Hacker.", None))


if __name__ == "__main__":
    unittest.main()
