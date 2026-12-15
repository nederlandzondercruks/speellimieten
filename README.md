# Speellimieten bij online casino's met een Nederlandse vergunning

Een overzicht van [onlinecasinozondercruks.io](https://onlinecasinozondercruks.io/speellimieten/), waar het ook als gewone pagina staat.

Elke speler moet bij online aanbieders limieten instellen. Wat de wet zelf voorschrijft is weinig; de rest bepaalt elk casino
op zijn eigen pagina's. Deze repository bewaart beide kanten apart:

1. **Wat de aanbieders zelf zeggen.** Per casino welke limieten het noemt op zijn pagina over verantwoord spelen (storting,
   verlies, inzet, tijd of sessie, saldo) en, als dezelfde regel een bedrag of aantal uren noemt, dat getal.
2. **Wat de wet en de toezichthouder vragen.** Een korte lijst van de grenzen en ingangsdata die de Kansspelautoriteit (KSA)
   publiceerde, met een link per regel.

Wat een casino alleen binnen een ingelogd account laat zien, staat hier niet.

## Bestanden

| Pad | Inhoud |
|---|---|
| `data/limieten.json`, `.csv` | Eén regel per casino en limietsoort. |
| `data/casinos.json` | Welke casino's en pagina's we probeerden, en de uitkomst, ook als er niets kwam. |
| `data/feiten.json` | Per casino en limietsoort het feit in eigen woorden, met de bedragen die erbij horen. |
| `data/wettelijk.json` | De grenzen van de KSA met datum, bron en controlezin. |
| `data/wijzigingen.json` | Het verschil met de vorige leesronde. |
| `scripts/bijwerken.py` | Leest de casinopagina's en bouwt de bestanden. |

Een regel in `limieten.json` heeft `casino`, `domein`, `limiet`, `bedragen` (alleen wat in dezelfde regel van de pagina staat),
`feit` (wat de pagina over die limiet zegt, in eigen woorden), `bron_url` en `gelezen_op`. Een kopje of een vraag zonder
uitleg ("Wat is een stortingslimiet?") is geen feit en komt niet in de lijst. Een bedrag in een voorbeeldzin van het casino
("stel je een limiet van €50 in") is een voorbeeld en geen grens; dat nemen we niet mee. De feiten staan in `data/feiten.json`.

## Welke casino's we lezen, en welke niet

We beginnen bij de casino's met een Nederlandse vergunning uit onze betaalmethodenlijst. Een pagina over verantwoord spelen
gebruiken we alleen als de openingspagina van het casino ernaar linkt. Vindt ons programma die link niet, dan raden we geen
adres en staat het casino als `niet gelezen`. Andere redenen: de pagina geeft zonder JavaScript geen tekst, de site weigert het
verzoek, of de site verbiedt geautomatiseerd lezen in haar `robots.txt`. Zo'n site lezen we niet.

## Bijwerken

```
python -I scripts/bijwerken.py --dry-run     # toon wat verandert
python -I scripts/bijwerken.py --schrijf     # lees de pagina's en schrijf de bestanden
python -I scripts/bijwerken.py --valideer    # controleer de wettelijke lijst, zonder netwerk
```

Eens per maand. Alleen de standaardbibliotheek van Python 3, hoogstens één verzoek per seconde, een eigen User-Agent. Staat
`ALL_PROXY` op een `socks5h://`-adres, dan loopt het verkeer via `curl`. Tests: `python -m unittest discover -s tests`.

## Licentie

Gegevens en tekst [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), code MIT. Vermeld "onlinecasinozondercruks.io".
Geen aanbevelingen, aanbiedingen of affiliatelinks, alleen feiten. Fouten of ontbrekende casino's: open een issue.
