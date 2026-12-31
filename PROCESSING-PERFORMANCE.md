# Verwerking optimaliseren met dezelfde meetresultaten

De optimalisatie vermindert dubbel werk rond opgeslagen herkenningsvoorbeelden. Het AI-model, de detectiedrempels, framekeuze, PTS-berekening, tracking, kalibratie en JPEG-instellingen blijven gelijk. De scanner verwerkt alle videoframes.

## Wijzigingen

- Een gedeeltelijke SQLite-index bevat alleen bevestigde leervoorbeelden. De query blijft exact dezelfde nieuwste maximaal 1000 voorbeelden in dezelfde volgorde teruggeven. Een archief met veel ongelabelde passages hoeft niet volledig doorzocht te worden.
- JSON met beeldkenmerken wordt hergebruikt in een begrensde cache van maximaal 1024 vermeldingen. Kleuren en voertuiglabels worden nog steeds uit de database gelezen; correcties vanuit de website blijven meteen beschikbaar bij de volgende passage.
- Tussentijdse voortgang wordt maximaal tweemaal per seconde gepubliceerd. De definitieve frametelling wordt ook bij fouten en annuleren bijgewerkt. Dit verandert geen passage of foto.
- Na elke video verschijnt een `Videoanalyse-profiel` in de scannerlogs met totale verwerkingstijd, frames per seconde en tijd voor `decode`, `prepare`, `recognition`, `tracking` en `save`. Hetzelfde profiel staat in de bestaande scannerstatus. Er worden geen aparte profielbestanden per frame geschreven.

## Lokale vergelijking

Vergelijking met versie `04861e2`, uitgevoerd op 31 december 2026 met uitsluitend synthetische gegevens. Dit is geen meting van de totale verwerkingssnelheid op de QNAP. De mediaan van vijf meetgroepen na opwarmen:

| Onderdeel | Voor | Na | Versnelling |
| --- | ---: | ---: | ---: |
| Voorbeelden ophalen, 50.000 ongelabelde en 200 gelabelde rijen | 2,310 ms | 0,183 ms | 12,60× |
| Kleur/type vergelijken met 200 voorbeelden, warme cache | 14,897 ms | 2,893 ms | 5,15× |

De zware AI-detectie per frame wordt hiermee niet versneld. Als die op de QNAP de meeste tijd kost, blijft de winst op de volledige verwerking beperkt. De nieuwe profielen laten na ingebruikname zien welk onderdeel de volgende gerichte optimalisatie verdient.

## Controle van gelijkheid

- Op dezelfde synthetische H.264-video zijn alle 180 verwerkte beeldpixels en tijdstempels gelijk. Beide richtingen leveren dezelfde twee passages op: 17 km/u A–B en 22 km/u B–A bij 11,6 meter.
- Meetrijen, passagekoppelingen, geselecteerde native fotoframes en bronbestand zijn vóór en na exact gelijk. De detector is hierbij een deterministische testdetector; deze vergelijking beoordeelt geen echte AI-herkenningsnauwkeurigheid.
- De kleur/type-uitvoer is gelijk voor 30 benchmarkgevallen. Aanvullende tests vergelijken caching met de ongecachete berekening, de nieuwste 1000 rijen, wijzigingen en verwijderingen, ongeldige tijdstempels en annuleren.
- Alle 84 beschikbare tests slagen: 54 voor scanner, herkenning en YouTube en 30 voor website, galerij en toegang.

Reproduceer de vergelijking met een checkout van de vorige versie:

```bash
python benchmark_processing.py --baseline /pad/naar/04861e2
```

## Ingebruikname

Alleen `nas.py` en `offline_video.py` veranderen aan de productiecode. Er zijn geen originele video's, meetgegevens of foto's verwijderd of opnieuw gemeten. De eerste scannerstart maakt de extra index aan.

De updateknop van de losse website werkt de videoscanner niet bij. Om deze optimalisatie te activeren moet de scanner de nieuwe code laden. Herstart de scanner op een geschikt moment; deze wijziging herstart geen containers en raakt de huidige verwerking niet aan.
