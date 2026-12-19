"""Tests voor scripts/bijwerken.py. De voorbeeldpagina's zijn zelf geschreven; er staat geen casinotekst in."""
import csv
import importlib.util
import json
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("bijwerken", ROOT / "scripts" / "bijwerken.py")
bw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bw)

PAGINA = """<html><head><script>var x = "verlieslimiet 999";</script></head><body>
<p>Je kunt een stortingslimiet instellen van maximaal €500 per maand voor je account.</p>
<p>Een sessielimiet stop je na 2 uur per dag automatisch.</p><p>Meer over de stortingslimiet vind je in je profiel.</p>
<p>%s</p></body></html>""" % ("woord " * 200)


class Lezen(unittest.TestCase):
    def test_soorten_en_bedragen(self):
        g, woorden = bw.zoek_limieten(PAGINA)
        self.assertEqual(g["storting"]["bedragen"], ["€500 per maand"])
        self.assertEqual(g["tijd"]["bedragen"], ["2 uur per dag"])
        self.assertGreater(woorden, 150)

    def test_script_telt_niet(self):
        g, _ = bw.zoek_limieten(PAGINA)
        self.assertNotIn("verlies", g)

    def test_korte_regel_zonder_zin_telt_niet(self):
        g, _ = bw.zoek_limieten("<p>stortingslimiet</p>")
        self.assertEqual(g, {})

    def test_fragment_hoogstens_twaalf_woorden(self):
        g, _ = bw.zoek_limieten(PAGINA)
        self.assertLessEqual(len(g["storting"]["fragment"].split()), 12)

    def test_label_met_uitleg_op_volgende_regel(self):
        # fairplaycasino.nl: "Tijdslimiet:" en "Maximale balans:" staan los van hun uitleg
        g, _ = bw.zoek_limieten("<p>Tijdslimiet:</p><p>Hiermee bepaal je hoeveel je maximaal per dag wilt spelen. Je kunt maximaal 8 uur per dag instellen.</p>"
                                "<p>Maximale balans:</p><p>Hiermee bepaal je hoeveel geld je maximaal op je account wilt hebben.</p>")
        self.assertEqual(g["tijd"]["bedragen"], ["8 uur per dag"])
        self.assertIn("saldo", g)

    def test_verlies_limiet_met_spatie(self):
        # ggpoker.nl schrijft "verlies limiet"
        g, _ = bw.zoek_limieten("<p>Naast de lagere maximum stortingslimieten bieden we een optioneel verlies limiet aan.</p>")
        self.assertIn("verlies", g)

    def test_tekst_onder_uitklapkopje_in_script_json(self):
        # winz.nl: kopje in de HTML, uitleg alleen als JSON in een script
        pagina = ('<span>Stel sessielimieten in</span><script>{"html":"\\u003Cp>Met een sessielimiet bepaal je de langste speeltijd per dag, '
                  'week of maand.\\u003C\\u002Fp>"}</script>')
        g, _ = bw.zoek_limieten(pagina)
        self.assertIn("Met een sessielimiet", g["tijd"]["fragment"])


class Bouwen(unittest.TestCase):
    CAS = [{"casino": "A", "domein": "a.nl", "paginas": ["https://a.nl/rg"]}, {"casino": "B", "domein": "b.nl", "paginas": []},
           {"casino": "C", "domein": "c.nl", "paginas": ["https://c.nl/rg"]}, {"casino": "D", "domein": "d.nl", "paginas": ["https://d.nl/rg"], "uitgesloten": "robots"}]

    def test_uitkomsten(self):
        pag = {"https://a.nl/rg": (200, PAGINA), "https://c.nl/rg": (200, "<p>%s</p>" % ("leeg " * 10))}
        rijen, uit = bw.bouw(self.CAS, lambda u: pag.get(u, (404, "")), "2026-12-15")
        st = {c["domein"]: c["status"] for c in uit}
        self.assertEqual(st, {"a.nl": "gelezen", "b.nl": "niet gelezen", "c.nl": "niet gelezen", "d.nl": "niet gelezen"})
        self.assertEqual({r["domein"] for r in rijen}, {"a.nl"})

    def test_uitgesloten_site_wordt_niet_opgehaald(self):
        gevraagd = []
        bw.bouw(self.CAS, lambda u: gevraagd.append(u) or (404, ""), "2026-12-15")
        self.assertNotIn("https://d.nl/rg", gevraagd)


class MislukteLezing(unittest.TestCase):
    """Een casino dat niet te lezen is, is niet uit de lijst: stand en regels blijven, het staat als niet nagelezen."""
    LEEG = "<p>%s</p>" % ("leeg " * 10)

    def test_bouw_houdt_stand_en_markeert(self):
        for pagina in ((404, ""), (200, self.LEEG)):
            cas = [{"casino": "A", "domein": "a.nl", "paginas": ["https://a.nl/rg"], "status": "gelezen", "gelezen_op": "2026-12-16",
                    "gelezen_paginas": ["https://a.nl/rg"]}]
            rijen, uit = bw.bouw(cas, lambda u: pagina, "2026-12-18")
            self.assertEqual(rijen, [])  # de regels komen in main() uit de vorige lijst
            self.assertEqual((uit[0]["status"], uit[0]["gelezen_op"], uit[0]["niet_nagelezen_op"]), ("gelezen", "2026-12-16", "2026-12-18"))
            self.assertNotIn("reden", uit[0])

    def test_gelukte_lezing_wist_de_markering(self):
        cas = [{"casino": "A", "domein": "a.nl", "paginas": ["https://a.nl/rg"], "status": "gelezen", "niet_nagelezen_op": "2026-12-18",
                "niet_nagelezen_reden": "HTTP 404"}]
        _, uit = bw.bouw(cas, lambda u: (200, PAGINA), "2026-12-19")
        self.assertNotIn("niet_nagelezen_op", uit[0])
        self.assertNotIn("niet_nagelezen_reden", uit[0])

    def test_eerste_mislukte_lezing_blijft_niet_gelezen(self):
        _, uit = bw.bouw([{"casino": "A", "domein": "a.nl", "paginas": ["https://a.nl/rg"]}], lambda u: (404, ""), "2026-12-18")
        self.assertEqual((uit[0]["status"], uit[0]["reden"]), ("niet gelezen", "HTTP 404"))

    def test_main_houdt_regels_en_logt_geen_verwijdering(self):
        import tempfile
        oude_rij = {"casino": "A", "domein": "a.nl", "limiet": "storting", "bedragen": [], "feit": "f", "bron_url": "https://a.nl/rg", "gelezen_op": "2026-12-16"}
        cas = [{"casino": "A", "domein": "a.nl", "paginas": ["https://a.nl/rg"], "status": "gelezen", "gelezen_op": "2026-12-16", "gelezen_paginas": []},
               {"casino": "B", "domein": "b.nl", "paginas": ["https://b.nl/rg"]}]
        feiten = [{"domein": "b.nl", "limiet": "storting", "bedragen": ["€500 per maand"], "feit": "g"}]

        class Lezer:
            def __init__(self, map_=None):
                pass

            def get(self, url):
                return (200, PAGINA) if "b.nl" in url else (503, "")

        with tempfile.TemporaryDirectory() as t:
            t = pathlib.Path(t)
            for naam, w in (("limieten.json", [oude_rij]), ("casinos.json", cas), ("feiten.json", feiten)):
                (t / naam).write_text(json.dumps(w), encoding="utf-8")
            data, lezer = bw.DATA, bw.Lezer
            bw.DATA, bw.Lezer = t, Lezer
            try:
                self.assertEqual(bw.main(["--schrijf"]), 0)
            finally:
                bw.DATA, bw.Lezer = data, lezer
            rijen = json.loads((t / "limieten.json").read_text(encoding="utf-8"))
            self.assertEqual([(r["domein"], r["gelezen_op"]) for r in rijen], [("a.nl", "2026-12-16"), ("b.nl", bw.dt.date.today().isoformat())])
            w = json.loads((t / "wijzigingen.json").read_text(encoding="utf-8"))
            self.assertEqual((w["weg"], w["erbij"]), ([], ["b.nl: storting"]))
            a = json.loads((t / "casinos.json").read_text(encoding="utf-8"))[0]
            self.assertEqual(a["status"], "gelezen")


class Feiten(unittest.TestCase):
    def test_regel_zonder_feit_valt_weg(self):
        rijen = [{"casino": "A", "domein": "a.nl", "limiet": "storting", "bedragen": [], "fragment": "Wat is een limiet?", "bron_url": "https://a.nl/rg", "gelezen_op": "2026-12-15"},
                 {"casino": "B", "domein": "b.nl", "limiet": "tijd", "bedragen": [], "fragment": "x", "bron_url": "https://b.nl/rg", "gelezen_op": "2026-12-15"}]
        feiten = [{"domein": "b.nl", "limiet": "tijd", "bedragen": ["2 uur per dag"], "feit": "Hoogstens 2 uur per dag."}]
        goed, open_ = bw.met_feiten(rijen, feiten)
        self.assertEqual([r["domein"] for r in goed], ["b.nl"])
        self.assertEqual(goed[0]["bedragen"], ["2 uur per dag"])
        self.assertEqual(open_, ["a.nl: storting"])


class Gegevens(unittest.TestCase):
    RIJEN = json.loads((ROOT / "data" / "limieten.json").read_text(encoding="utf-8"))

    def test_csv_hoort_bij_json(self):
        with open(ROOT / "data" / "limieten.csv", encoding="utf-8", newline="") as f:
            rijen = list(csv.DictReader(f))
        self.assertEqual(len(rijen), len(self.RIJEN))
        self.assertEqual(list(rijen[0]), bw.VELDEN)

    def test_elke_regel_hoort_bij_een_gelezen_casino(self):
        casinos = {c["domein"]: c for c in json.loads((ROOT / "data" / "casinos.json").read_text(encoding="utf-8"))}
        for r in self.RIJEN:
            self.assertEqual(casinos[r["domein"]]["status"], "gelezen", r["domein"])

    def test_wettelijke_grenzen_in_orde(self):
        self.assertEqual(bw.valideer_wettelijk(json.loads((ROOT / "data" / "wettelijk.json").read_text(encoding="utf-8"))), [])

    def test_slechte_wettelijke_rij(self):
        slecht = {"id": "x", "datum": "morgen", "bron_url": "https://example.org"}
        fouten = bw.valideer_wettelijk([slecht])
        self.assertTrue(any("datum" in f for f in fouten) and any("bron_url" in f for f in fouten))


if __name__ == "__main__":
    unittest.main()
