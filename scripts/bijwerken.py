"""Leest de pagina's over verantwoord spelen van casino's met een Nederlandse vergunning en noteert welke limieten het casino zelf noemt.

Het programma schrijft data/limieten.json en .csv, data/casinos.json en data/wijzigingen.json. Een limiet komt alleen in de lijst
als de gelezen pagina haar noemt en iemand het feit in eigen woorden heeft vastgelegd in data/feiten.json; een kopje of een
vraag zonder feit telt niet. Per regel staat dat feit, de pagina en de dag van lezen. De wettelijke grenzen (data/wettelijk.json) komen niet van de casino's maar uit
berichten van de Kansspelautoriteit en worden met de hand bijgehouden, met bron en controle_zin.

Gebruik:
  python -I scripts/bijwerken.py --dry-run                 toon wat er verandert, schrijf niets
  python -I scripts/bijwerken.py --schrijf                 lees alle casinopagina's en schrijf de bestanden
  python -I scripts/bijwerken.py --map <map>               lees opgeslagen pagina's in plaats van het web (map met _log.tsv)
  python -I scripts/bijwerken.py --csv                     maak de CSV opnieuw uit de JSON
  python -I scripts/bijwerken.py --valideer                controleer data/wettelijk.json, zonder netwerk

Alleen de standaardbibliotheek. Hoogstens 1 verzoek per seconde, een eigen User-Agent, robots.txt gevolgd. Een site die
geautomatiseerd lezen verbiedt, lezen we niet.
"""
import argparse
import csv
import datetime as dt
import html
import json
import pathlib
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
USER_AGENT = "ocz-speellimieten/1.0 (open data on limits named by Dutch-licensed casinos; https://onlinecasinozondercruks.io/speellimieten/)"
MIN_INTERVAL = 3.0  # hoogstens een verzoek per 3 seconden
MIN_WOORDEN = 150  # minder leesbare woorden: een lege JavaScript-pagina, we lezen er niets uit
VERBODEN_AGENTEN = re.compile(r"claude|anthropic|gpt|ccbot|perplexity|google-extended|bytespider|amazonbot|cohere|meta-external|ai2bot|omgili|diffbot", re.I)
VELDEN = ["casino", "domein", "limiet", "bedragen", "feit", "bron_url", "gelezen_op"]
WETTELIJK_VELDEN = ["id", "datum", "datum_soort", "wat", "bedrag_eur", "geldt_voor", "bron_titel", "bron_url", "gepubliceerd_op", "controle_zin", "gelezen_op"]

LIMIETEN = {
    "storting": r"stortingslimiet|stortlimiet|stortingsgrens|nettostortingsgrens|stortingslimieten",
    "verlies": r"verlies ?limiet|verliesgrens|verlieslimieten",
    "inzet": r"inzetlimiet|inzetgrens|inzetlimieten",
    "tijd": r"tijdslimiet|sessielimiet|inlogtijdslimiet|login tijdslimiet|speeltijdlimiet|tijdslimieten|sessielimieten",
    "saldo": r"saldolimiet|balanslimiet|saldogrens|maximale balans",
}
BEDRAG = re.compile(r"€\s?\d[\d.]*(?:,\d+)?(?:\s?(?:per|/)\s?(?:dag|week|maand|kalendermaand))?|\b\d+\s?(?:uur|uren)(?:\s?per\s?(?:dag|week|maand))?", re.I)


def ingebedde_tekst(raw):
    """Pagina's als winz.nl zetten de tekst onder een uitklapkopje alleen als JSON ("html":"...") in een script, niet in de HTML."""
    delen = []
    for m in re.finditer(r'"html":"((?:[^"\\]|\\.)*)"', raw):
        try:
            delen.append(json.loads('"%s"' % m.group(1)))
        except ValueError:
            pass
    return "\n".join(delen)


def zichtbare_regels(raw):
    raw = raw + "\n" + ingebedde_tekst(raw)
    raw = re.sub(r"(?is)<(script|style|noscript|template|svg)\b.*?</\1>", " ", raw)
    raw = re.sub(r"(?i)</(p|li|h\d|div|tr|td|dd|dt|label|span)>|<br\s*/?>", "\n", raw)
    regels = [" ".join(l.split()) for l in html.unescape(re.sub(r"<[^>]+>", " ", raw)).splitlines()]
    return [l for l in regels if l]


def venster(tekst, m, breedte=6):
    """Hoogstens 12 woorden rond de treffer."""
    woorden = list(re.finditer(r"\S+", tekst))
    idx = next((i for i, w in enumerate(woorden) if w.end() > m.start()), 0)
    a, b = max(0, idx - breedte), min(len(woorden), idx + breedte)
    return " ".join(w.group(0) for w in woorden[a:b])


def zoek_limieten(raw):
    """Geeft (dict limiet -> {fragment, bedragen}, aantal leesbare woorden). Alleen regels van 25 tot 400 tekens tellen mee."""
    regels = zichtbare_regels(raw)
    woorden = sum(len(l.split()) for l in regels)
    # een kort label ("Tijdslimiet:") met de uitleg op de volgende regel telt als een regel
    regels = regels + [regels[i] + " " + regels[i + 1] for i in range(len(regels) - 1) if len(regels[i]) < 25 and regels[i].endswith(":")]
    uit = {}
    for naam, patroon in LIMIETEN.items():
        rx = re.compile(patroon, re.I)
        beste = None
        for l in regels:
            if not 25 <= len(l) <= 400:
                continue
            m = rx.search(l)
            if not m:
                continue
            bedragen = [b.group(0).strip() for b in BEDRAG.finditer(l)]
            kandidaat = (0 if bedragen else 1, len(l), venster(l, m), bedragen)
            if beste is None or kandidaat < beste:
                beste = kandidaat
        if beste:
            uit[naam] = {"fragment": beste[2], "bedragen": beste[3]}
    return uit, woorden


def lees_json(pad, standaard):
    p = pathlib.Path(pad)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else standaard


def schrijf_json(pad, waarde):
    pathlib.Path(pad).write_text(json.dumps(waarde, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def schrijf_csv(rijen, pad):
    with open(pad, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n", quoting=csv.QUOTE_ALL)
        w.writerow(VELDEN)
        for r in rijen:
            w.writerow([";".join(r[v]) if v == "bedragen" else r[v] for v in VELDEN])


def verschil(oud, nieuw):
    sleutel = lambda r: (r["domein"], r["limiet"])
    o, n = {sleutel(r): r for r in oud}, {sleutel(r): r for r in nieuw}
    return {"erbij": sorted("%s: %s" % k for k in n if k not in o), "weg": sorted("%s: %s" % k for k in o if k not in n),
            "bedrag_veranderd": sorted("%s: %s" % k for k in n if k in o and n[k]["bedragen"] != o[k]["bedragen"])}


def is_dicht(status):
    """Geweigerd of geen antwoord (ook een overgeslagen host): dan verandert er niets aan dit casino."""
    return status in (0, 401, 403, 429) or str(status).startswith(("host ", "robots.txt"))


def bouw(casinos, lees, vandaag):
    """casinos: lijst uit data/casinos.json. lees(url) -> (status, tekst of reden). Geeft (rijen, nieuwe casinolijst)."""
    rijen, uit = [], []
    for c in casinos:
        c = dict(c)
        gevonden, woorden_totaal, gelezen, reden = {}, 0, [], ""
        if c.get("uitgesloten"):
            c.update(status="niet gelezen", reden=c["uitgesloten"])
            uit.append(c)
            continue
        if not c["paginas"]:
            c.update(status="niet gelezen", reden="geen pagina over verantwoord spelen of limieten gevonden als link op de openingspagina")
            uit.append(c)
            continue
        dicht = False
        for url in c["paginas"]:
            status, tekst = lees(url)
            if status != 200:
                dicht = dicht or is_dicht(status)
                reden = reden or ("HTTP %s" % status if isinstance(status, int) else str(status))
                continue
            gelezen.append(url)
            g, woorden = zoek_limieten(tekst)
            woorden_totaal += woorden
            for naam, bew in g.items():
                if naam not in gevonden:
                    gevonden[naam] = (bew, url)
        fout = None if gelezen and woorden_totaal >= MIN_WOORDEN else (
            (reden or "niet bereikbaar") if not gelezen else "de pagina heeft geen leesbare tekst in de HTML (JavaScript)")
        if dicht and c.get("status"):
            fout = fout or reden
        if fout and c.get("status", "").startswith("gelezen"):
            # een mislukte lezing is geen verwijdering: stand, gelezen_op en regels blijven zoals ze waren
            c["niet_nagelezen_op"], c["niet_nagelezen_reden"] = vandaag, fout
            uit.append(c)
            continue
        if dicht and c.get("status"):
            uit.append(c)
            continue
        c.pop("niet_nagelezen_op", None)
        c.pop("niet_nagelezen_reden", None)
        if fout:
            c["status"], c["reden"] = "niet gelezen", fout
        else:
            c["status"] = "gelezen" if gevonden else "gelezen, geen limiet genoemd"
            c.pop("reden", None)
        c["gelezen_op"] = vandaag if gelezen else c.get("gelezen_op", "")
        c["gelezen_paginas"] = gelezen
        uit.append(c)
        if c["status"] == "gelezen":
            for naam in LIMIETEN:
                if naam in gevonden:
                    bew, url = gevonden[naam]
                    rijen.append({"casino": c["casino"], "domein": c["domein"], "limiet": naam, "bedragen": bew["bedragen"],
                                  "fragment": bew["fragment"], "bron_url": url, "gelezen_op": vandaag})
    return rijen, uit


def met_feiten(rijen, feiten):
    """Zet een gevonden regel om in een regel met een feit in eigen woorden (data/feiten.json, met de hand bijgehouden).
    Een regel zonder feit komt niet in de lijst maar in het tweede deel van het resultaat: nog te beoordelen."""
    f = {(x["domein"], x["limiet"]): x for x in feiten}
    goed, open_ = [], []
    for r in rijen:
        x = f.get((r["domein"], r["limiet"]))
        if not x:
            open_.append("%s: %s" % (r["domein"], r["limiet"]))
            continue
        goed.append({"casino": r["casino"], "domein": r["domein"], "limiet": r["limiet"], "bedragen": x["bedragen"], "feit": x["feit"],
                     "bron_url": r["bron_url"], "gelezen_op": r["gelezen_op"]})
    return goed, open_


def valideer_wettelijk(rijen):
    fouten, ids = [], set()
    for r in rijen:
        w = r.get("id", "?")
        for v in WETTELIJK_VELDEN:
            if v not in r:
                fouten.append("%s: veld %s ontbreekt" % (w, v))
        if w in ids:
            fouten.append("%s: dubbel id" % w)
        ids.add(w)
        for v in ("datum", "gepubliceerd_op", "gelezen_op"):
            try:
                dt.date.fromisoformat(r.get(v, ""))
            except ValueError:
                fouten.append("%s: %s is geen datum" % (w, v))
        if urllib.parse.urlparse(r.get("bron_url", "")).netloc != "kansspelautoriteit.nl":
            fouten.append("%s: bron_url niet op kansspelautoriteit.nl" % w)
        if not r.get("controle_zin"):
            fouten.append("%s: controle_zin ontbreekt" % w)
    return fouten


class Lezer:
    """1 verzoek per seconde, robots.txt gevolgd, desnoods via curl en een socks-proxy."""

    def __init__(self, map_=None):
        self.laatste = 0.0
        proxy = __import__("os").environ.get("ALL_PROXY", "")
        self.via_curl = proxy.lower().startswith("socks")
        self.robots = {}
        self.dicht, self.gezien = {}, {}  # host -> reden; adres -> antwoord
        self.map = None
        if map_:
            self.map = {}
            for regel in (pathlib.Path(map_) / "_log.tsv").read_text(encoding="utf-8").splitlines():
                url, status, _g, naam, _d = regel.split("\t")
                self.map[url] = (int(status), (pathlib.Path(map_) / naam).read_text(encoding="utf-8", errors="replace"))

    def _ophalen(self, url):
        rest = MIN_INTERVAL - (time.monotonic() - self.laatste)
        if rest > 0:
            time.sleep(rest)
        self.laatste = time.monotonic()
        if self.via_curl:
            r = subprocess.run(["curl", "-s", "-L", "--compressed", "-m", "40", "-A", USER_AGENT, "-w", "\n%{http_code}", url], capture_output=True)
            kop, _, status = r.stdout.decode("utf-8", "replace").rpartition("\n")
            return int(status or 0), kop
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=40) as resp:
                return resp.status, resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, ""
        except OSError as e:
            return 0, str(e)

    def get(self, url):
        if self.map is not None:
            return self.map.get(url, (0, "niet opgeslagen"))
        if url not in self.gezien:
            self.gezien[url] = self._lees(url)
        return self.gezien[url]

    def _sluit(self, url, status, reden=""):
        """401/403/429, een weigerende robots.txt of geen antwoord: deze host vragen we deze run niet meer."""
        host = urllib.parse.urlparse(url).netloc
        if status not in (0, 401, 403, 429, "robots") or host in self.dicht:
            return
        if status:
            print("refused: %s %s" % (host, status), flush=True)
        self.dicht[host] = reden or "host overgeslagen: " + ("HTTP %s" % status if status else "geen antwoord")

    def _lees(self, url):
        p = urllib.parse.urlparse(url)
        host = p.scheme + "://" + p.netloc
        if p.netloc in self.dicht:
            return self.dicht[p.netloc], ""
        if host not in self.robots:
            st, txt = self._ophalen(host + "/robots.txt")
            self._sluit(url, st)
            rp = urllib.robotparser.RobotFileParser()
            reden = ""
            if st >= 500 or st == 0:
                reden = "robots.txt geeft een serverfout"
            else:
                rp.parse(txt.splitlines() if st == 200 else [])
                for blok in re.split(r"\n\s*\n", txt if st == 200 else ""):
                    ag = re.findall(r"(?im)^user-agent:\s*(\S+)", blok)
                    if re.search(r"(?im)^disallow:\s*\S", blok) and any(VERBODEN_AGENTEN.search(x) for x in ag if x != "*"):
                        reden = "robots.txt verbiedt geautomatiseerd lezen"
            self.robots[host] = (rp, reden)
        rp, reden = self.robots[host]
        if p.netloc in self.dicht:
            return self.dicht[p.netloc], ""
        if reden or not rp.can_fetch(USER_AGENT, url):
            reden = reden or "robots.txt verbiedt deze pagina"
            self._sluit(url, "robots", reden)
            return reden, ""
        uit = self._ophalen(url)
        self._sluit(url, uit[0])
        return uit


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    for k in ("--dry-run", "--schrijf", "--csv", "--valideer"):
        ap.add_argument(k, action="store_true")
    ap.add_argument("--map")
    a = ap.parse_args(argv)
    if a.csv:
        schrijf_csv(lees_json(DATA / "limieten.json", []), DATA / "limieten.csv")
        return 0
    if a.valideer:
        f = valideer_wettelijk(lees_json(DATA / "wettelijk.json", []))
        print("\n".join(f) if f else "in orde")
        return 1 if f else 0
    if not (a.dry_run or a.schrijf):
        ap.error("kies --dry-run, --schrijf, --csv of --valideer")
    vandaag = dt.date.today().isoformat()
    rijen, nieuw = bouw(lees_json(DATA / "casinos.json", []), Lezer(a.map).get, vandaag)
    rijen, open_ = met_feiten(rijen, lees_json(DATA / "feiten.json", []))
    if open_:
        print("nog te beoordelen (geen feit in data/feiten.json): " + ", ".join(open_))
    oud = lees_json(DATA / "limieten.json", [])
    vast = {c["domein"] for c in nieuw if c.get("niet_nagelezen_op") == vandaag and c["status"] == "gelezen"}
    if vast:  # casino's die vandaag niet te lezen waren houden hun regels van de laatste goede lezing
        volgorde = {c["domein"]: i for i, c in enumerate(nieuw)}
        rijen = sorted(rijen + [r for r in oud if r["domein"] in vast], key=lambda r: volgorde[r["domein"]])
        for c in nieuw:
            if c["domein"] in vast:
                print("NIET NAGELEZEN\t%s\t%s" % (c["domein"], c["niet_nagelezen_reden"]))
    met_regel = {r["domein"] for r in rijen}
    for c in nieuw:
        if c["status"] == "gelezen" and c["domein"] not in met_regel:
            c["status"] = "gelezen, geen limiet genoemd"
    v = verschil(oud, rijen)
    print("casino's gelezen: %d van %d; regels: %d (was %d); erbij %d, weg %d, bedrag veranderd %d" % (
        sum(c["status"].startswith("gelezen") for c in nieuw), len(nieuw), len(rijen), len(oud), len(v["erbij"]), len(v["weg"]), len(v["bedrag_veranderd"])))
    if a.schrijf:
        schrijf_json(DATA / "limieten.json", rijen)
        schrijf_csv(rijen, DATA / "limieten.csv")
        schrijf_json(DATA / "casinos.json", nieuw)
        schrijf_json(DATA / "wijzigingen.json", {"gelezen_op": vandaag, **v})
    return 0


if __name__ == "__main__":
    sys.exit(main())
