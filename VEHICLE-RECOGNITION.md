# Voertuigtype en kleur

**Automatische kleur- en typeherkenning is uitgeschakeld.** De scanner berekent geen foto-eigenschappen, zoekt geen leervoorbeelden op en bewaart geen nieuwe herkenningskenmerken. De achtergrondtraining bij de start staat eveneens uit.

De voertuigdetectie voor de snelheidsmeting en de personencontrole voor foto's blijven actief. Alle frames, tijdstempels en de kalibratie van 11,6 meter blijven behouden. Nieuwe foto's krijgen voor kleur en type `Onbekend`. Eerdere labels blijven bewaard en zijn desgewenst handmatig te wijzigen.

De optie om een foto als leervoorbeeld te gebruiken is uit de website verwijderd. De onderstaande uitleg beschrijft de eerdere, nu uitgeschakelde automatische herkenning.

De galerij toont voertuigtype en kleur bij een geopende foto. De filters bevatten Personenauto, Bestelauto, Vrachtwagen, Bus, Motorfiets, Tractor, Fiets, Overig en Onbekend. Beheer kan labels corrigeren en expliciet als leervoorbeeld bewaren. De oorspronkelijke video, snelheid, tijd en kalibratie veranderen hierdoor niet.

## Grenzen van de huidige herkenning

- Het bestaande MobileNet-SSD-model levert brede detecties voor auto, bus en motorfiets. Een autodetectie kan ook een bestelauto of tractor zijn; zonder bevestigde voorbeelden blijft het type daarom Onbekend.
- Het bestaande YOLOX-nachtmodel onderscheidt vrachtwagen en bus. Deze twee worden nu afzonderlijk bewaard.
- Tractor, bestelauto en personenauto gebruiken de bestaande lokale vergelijking van beeldkenmerken. Minstens twee nabije, eensluidend gelabelde voorbeelden zijn nodig. Dit is geen nieuw getraind tractormodel en garandeert geen betrouwbare herkenning van andere tractors of kijkhoeken.
- Fiets is beschikbaar als handmatig label en filter. De huidige detectieketen zoekt geen fietsen en slaat geen foto's op waarop een persoon wordt gedetecteerd. Deze wijziging verandert die selectie niet.
- Kleur gebruikt de oorspronkelijke beeldpixels. Bij nachtmodus of onvoldoende licht blijft de kleur Onbekend; infraroodbeelden tonen geen betrouwbare lakkleur.

## Voorbeelden bevestigen

Open via Beheer een passagefoto, kies voertuigtype en kleur, vink `Gebruik als voorbeeld voor herkenning` aan en sla op. Doe dit voor minstens twee duidelijke beelden van het betreffende type. Alleen foto's waarvoor de videoscanner beeldkenmerken heeft opgeslagen kunnen als voorbeeld worden gebruikt. Zonder het vinkje worden alleen de zichtbare labels gewijzigd. Bestaande foto's worden niet automatisch opnieuw geclassificeerd.

## Controle en ingebruikname

Automatische tests controleren labelkeuzes, onbekende en donkere beelden, lokale voorbeelden, toegangscontrole, databasewijzigingen, de galerij en de bestaande verwerking. De echte herkenningsnauwkeurigheid moet nog op gelabelde beelden van de camera worden beoordeeld.

Deze wijziging bevat geen herstart of installatie op de NAS. De website en de videoscanner moeten beide hun gewijzigde broncode laden voordat alle onderdelen actief zijn. Plan een scannerupdate wanneer de huidige verwerking mag worden onderbroken.
