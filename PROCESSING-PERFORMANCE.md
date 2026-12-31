# Verwerking optimaliseren met dezelfde meetresultaten

## Automatische kleur- en typeanalyse uitgeschakeld

Op verzoek staat `PHOTO_LABELS_ENABLED` op `False`. Per passagefoto vervallen het berekenen van kleur- en vormkenmerken, het ophalen van voorbeelden, de labelvergelijking en het bewaren van nieuwe herkenningskenmerken. Ook de achtergrondtraining start niet meer. De AI-detectie voor snelheidsmeting en de personencontrole zijn ongewijzigd.

Nieuwe foto's krijgen `Onbekend` als kleur en voertuigtype. Oude labels blijven bestaan; handmatig bewerken blijft mogelijk. De website biedt geen optie meer om foto's als leervoorbeeld op te slaan.

Een lokale test op een synthetische foto van 1280×960 pixels bespaarde ongeveer 4 ms per foto met 200 gelabelde voorbeelden en 20 ms met 1000 voorbeelden. Zonder voorbeelden was het verschil minder dan 1 ms. De personencontrole was in die test vervangen door een testfunctie. De JPEG-bytes waren vóór en na exact gelijk. Dit is geen meting van de totale verwerkingstijd op de QNAP en toont geen totale versnelling van 3× aan.

Alle 94 beschikbare tests slagen: 64 voor scanner, foto's en YouTube en 30 voor website, galerij en toegang. De tests controleren expliciet dat de uitgeschakelde analyse geen herkenningsqueries of kenmerkberekeningen uitvoert en dat snelheid, JPEG-inhoud, personencontrole en nachtfotostatus behouden blijven.

De historische benchmarks hieronder beschrijven de eerdere optimalisatie van een herkenningspad dat nu niet meer actief is.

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
- Voor de eerdere parallelle-decoderwijziging slaagden alle 90 toen beschikbare tests: 60 voor scanner, herkenning en YouTube en 30 voor website, galerij en toegang.

Reproduceer de vergelijking met een checkout van de vorige versie:

```bash
python benchmark_processing.py --baseline /pad/naar/04861e2
```

## Ingebruikname

Alleen `nas.py` en `offline_video.py` veranderen aan de productiecode. Er zijn geen originele video's, meetgegevens of foto's verwijderd of opnieuw gemeten. De eerste scannerstart maakt de extra index aan.

De updateknop van de losse website werkt de videoscanner niet bij. Om deze optimalisatie te activeren moet de scanner de nieuwe code laden. Herstart de scanner op een geschikt moment; deze wijziging herstart geen containers en raakt de huidige verwerking niet aan.

## Parallel decoderen op de TS-464

De scanner gebruikt nu standaard `AUTO` met twee decoderthreads. Hiermee kunnen ook verschillende frames parallel worden gedecodeerd. De meetketen blijft de uitvoer op volgorde verwerken, inclusief de laatste gebufferde frames en de oorspronkelijke tijdstempels. Het model, de detectiedrempels en de kalibratie veranderen niet.

Twee threads blijven de standaard om de CPU en het geheugen van de TS-464 niet volledig aan decodering toe te wijzen. `VIDEO_DECODE_THREADS` is begrensd tot 1–4. Met `VIDEO_DECODE_THREAD_TYPE=SLICE` kan de oude methode worden teruggezet; `FRAME` is eveneens mogelijk. Ongeldige instellingen stoppen de verwerking met een foutmelding.

De scannerlogs vermelden de ingestelde decodermethode en het aantal threads in `performance.decoder`.

Een lokale test met 180 synthetische 1080p H.264-frames gaf 1,31× sneller decoderen met AUTO/2 en 1,89× met AUTO/4 ten opzichte van SLICE/2. Alle pixels en tijdstempels waren identiek. Dit zijn uitsluitend decodertijden op de testmachine; ze voorspellen geen totale versnelling op de NAS.

Aanvullende tests vergelijken 40 H.264- en 40 H.265-frames met B-frames onder SLICE/2, AUTO/2 en AUTO/4. Frametaantal, pixels en tijdstempels zijn exact gelijk en de bronvideo blijft intact. De volledige vergelijking met dezelfde 180-frame meetvideo geeft dezelfde meetrijen en fotoselecties.

Voor een read-only vergelijking op een bestaande opname, zonder database of scannerinstellingen te wijzigen:

```bash
python benchmark_decoder_threads.py /pad/naar/originele-video.mp4
```

Zonder videopad maakt het script een tijdelijke synthetische opname. Drie keer snellere totale verwerking is hiermee niet aangetoond. Daarvoor is een profiel van de actieve videoscanner op de NAS nodig.
