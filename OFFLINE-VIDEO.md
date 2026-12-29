# Lokale video naar Straatmeter

## Voorbereid op 27 december 2026

De vereiste Windows-pakketten zijn lokaal geïnstalleerd in `data/lib` en beide
modellen staan in `data/model`. `Start-Offline.cmd` kan daardoor zonder downloads
een afzonderlijke lokale installatie starten. Een test met geblokkeerde
netwerkverbindingen controleerde beide modellen, 20 echte MP4-videoframes en
JPEG/database-opslag met succes.

Het NAS-pakket staat ook op `\\hano-nas\Public\straatmeter-offline-update`.
Alle 14 installatiebestanden zijn na het kopiëren op SHA-256 gecontroleerd.
Gebruik voor de bestaande Container Station-app de passende
`straatmeter-offline.yml` of `straatmeter-offline-host.yml`. Controleer vóór
toepassing de bestaande applicatienaam, netwerkvariant, volume en NAS-architectuur
(het pakket bevat Linux x86_64/Python 3.12-wheels). Bewaar eerst de bestaande
Compose-configuratie voor terugdraaien.

De offline installer gebruikt alleen deze lokale bestanden, installeert naar een
aparte runtime/modelmap in het bestaande datavolume, test beide modellen en maakt
een SQLite-back-up in `offline-backups` voordat de nieuwe website start. De oude
`lib`- en `model`-mappen en de foto's blijven behouden. De draaiende NAS-app moet
nog via een aangemelde beheersessie worden bijgewerkt; het klaarzetten van de
bestanden alleen verandert die applicatie niet.

De website heeft onderaan een beheeronderdeel **Lokale video verwerken · offline**.
Een upload gaat uitsluitend naar de eigen Straatmeter-server op het lokale netwerk.
Detectie, volgen, meten, classificeren en foto-opslag draaien op die server, zonder
internet of Home Hub. Op dezelfde computer kan de website via localhost draaien.

## Bestaande NAS-website bijwerken

De opnieuw gebouwde `straatmeter.yml` en `straatmeter-host.yml` bevatten de volledige
nieuwe website en importverwerking. Werk de bestaande Container Station-applicatie
bij met de variant die je al gebruikt. **Behoud het bestaande volume `opslag`**;
daarin staan de foto's, database, modellen en instellingen. Een nieuwe applicatie
met een ander volume heeft een apart, leeg archief.

De Python-containerimage moet al lokaal aanwezig zijn. Vanaf deze versie staat
`OFFLINE=1` standaard aan: er worden geen pakketten of modellen gedownload en er
wordt bij opstarten niet automatisch met de Home Hub verbonden. Een handmatig
gestarte liveverbinding blijft mogelijk op het lokale netwerk.

## Eenmalige lokale voorbereiding

Gebruik de al aanwezige installatie of lever de benodigde bestanden aan via
bijvoorbeeld USB. De offline tool zelf haalt niets van internet.

- Python 3.12 met de pakketten uit `requirements-offline.txt`, inclusief hun
  afhankelijkheden. Op de NAS worden bestaande pakketten uit `/data/lib` gebruikt.
- `/data/model/deploy.prototxt` en `/data/model/mobilenet_iter_73000.caffemodel`.
- Optioneel `/data/model/yolox_tiny.onnx` voor het bestaande nachtmodel.

Ontbreekt het standaardmodel, dan blijft video-import geblokkeerd met een melding.
Ontbreekt alleen het nachtmodel, dan wordt het standaardmodel gebruikt.
Wheels moeten passen bij het besturingssysteem, de processor en Python-versie van
de server. Met reeds aangeleverde wheels kan installatie zonder internet:

```text
python -m pip install --no-index --find-links wheels --target /data/lib -r requirements-offline.txt
```

Op Windows kun je `Start-Offline.cmd` gebruiken. Het start een lokale website op
`http://localhost:8765` met opslag in de submap `data`. Plaats de modellen dan in
`data/model` en installeer de wheels met `--target data/lib`.
Stel eventueel `PYTHON_EXE` in op jouw Python-programma.
Deze afzonderlijke Windows-opslag werkt de NAS niet bij; gebruik voor het bestaande
NAS-archief de import op de NAS-website zelf.

## Een opname verwerken

1. Open de website als beheerder en klap **Lokale video verwerken · offline** open.
2. Selecteer een lokaal videobestand. Kies in de videospeler een duidelijk beeld
   en druk op **Gebruik dit beeld voor de meetpunten**.
3. Klik op A en B op dezelfde rijbaan. Geef de werkelijke afstand langs de rijbaan
   op. Een volgende klik na B begint een nieuwe selectie. De kalibratie is specifiek
   voor dit camerakanaal en verandert de livekalibratie niet. Klik op **Meetpunten en afstand bewaren voor dit kanaal**. Volgende opnames laden deze instellingen automatisch, ook na een herstart. Alleen bij een andere camerahoek of beelduitsnede opnieuw kalibreren.
4. Vul datum/tijd van het **eerste videobeeld** in, niet de bestandswijzigingsdatum
   of de tijd van het gekozen kalibratiebeeld. De browser gebruikt de tijdzone van
   de computer en verstuurt UTC. Controleer die tijdzone, vooral rond zomer/wintertijd.
5. Kies het juiste camerakanaal. Schakel aanvullen alleen in als de opnametijd klopt.
6. Klik op **Video verwerken**. Voortgang toont verwerkte beelden, nieuwe metingen,
   aangevulde passages, foto's en overgeslagen herhalingen. De bestaande galerij,
   filters en statistieken gebruiken direct dezelfde database.

De browser moet de opname kunnen tonen voor kalibratie. Als een codec niet wordt
ondersteund, gebruik een lokaal geconverteerde MP4 met behoud van de oorspronkelijke
timing. Een originele opname van een vaste camera is vereist; timelapse,
versnelde/vertraagde export en bewegende camera's leveren geen geldige snelheden.

## Aanvullen, herhalen en stoppen

- De snelheid is afstand × 3,6 / passeertijd tussen A en B, gebaseerd op de
  presentatietijdstempels van de video. Ontbrekende of niet-oplopende tijdstempels
  stoppen de import met een foutmelding. Er worden geen frames overgeslagen om
  de verwerking bij de afspeelsnelheid te laten aansluiten.
- Iedere door de bestaande tracker bevestigde passage krijgt een meting. Geschikte
  beelden krijgen een JPEG met snelheid, richting, tijd en kanaal. Kleur/type worden
  door de bestaande classificatie ingevuld of blijven `Onbekend`.
- Met **Bestaande passages aanvullen** wordt alleen een unieke kandidaat gekoppeld:
  hetzelfde kanaal en dezelfde richting, binnen 0,5 seconde en maximaal 3 km/u of
  10% snelheidsverschil. De bestaande snelheid/foto wordt behouden; een ontbrekende
  foto wordt toegevoegd. Bij meerdere kandidaten blijft de nieuwe passage apart.
  Controleer mogelijke dubbelen bij niet exact gesynchroniseerde opnametijden.
- Dezelfde bestandsinhoud, starttijd en kanaal herkennen eerdere passages. Een
  herimport met afwijkende meetpunten/afstand wordt geweigerd. Gebruik bij hervatten
  exact dezelfde gegevens. Een hercodeerde of ingekorte video is een ander bestand.
- Stoppen behoudt al opgeslagen resultaten. Opnieuw aanbieden hervat door opnieuw
  te analyseren en eerder vastgelegde passages over te slaan. De tijdelijke upload
  wordt na afloop/fout/stop verwijderd. Na een harde serverstop wordt het tijdelijke
  bestand bij een volgende upload overschreven.
- Het bestaande personenfilter blijft actief: sommige metingen hebben daardoor
  bewust geen foto. Afdekking, tegenlicht, slecht zicht of voertuigen die niet beide
  meetpunten passeren kunnen tot gemiste voertuigen leiden. Volledige detectie van
  alle voertuigen is niet gegarandeerd; snelheden blijven indicatief.

## Controle

```text
python -m unittest test_offline_video test_tracking test_access test_connection
```

De nieuwe tests controleren onder andere videotijd, alle frames verwerken,
gelijktijdige passages, dubbele import, herstel na opslagfouten, bestaande foto's
aanvullen, persoonsfilterstatus, afgebroken uploads en het blokkeren van downloads.
Een praktijktest met de echte camera-opname en lokale detectiemodellen blijft nodig
om herkenning en kalibratie voor de betreffende straat te beoordelen.

## Vrij bekijken en beheer

Foto's, metingen en statistieken zijn zonder kijkaccount te bekijken binnen de
bestaande netwerktoegang. Kijkaccounts en gebruikersbeheer zijn verwijderd.
**Beheren · aanmelden** opent de bestaande lokale beheeraanmelding. Uploaden,
kalibratie opslaan, wijzigingen en verwijderen blijven op de server beschermd.
De kalibratie staat per kanaal in `video-calibration.json` in het datavolume.

## Automatische aanvoer uit de Home Hub Pro

Opgegeven apparaat: Home Hub Pro, firmware `v3.3.0.605_26090343`.
Automatisch ophalen en verwerken is nog niet geïmplementeerd of op dit apparaat
getest. De bestaande import werkt met aangeleverde videobestanden.
Reolink ondersteunt FTP-upload van Home Hub Pro naar een NAS voor nieuwe opnames.
Historische opnames vereisen export of een geteste opname-API-koppeling;
een rechtstreeks leesbare SMB-map op de Hub is niet vastgesteld.

De lokale installatiepakketten zijn bijgewerkt; de draaiende QNAP-installatie
is hiermee nog niet vervangen.

## Eenmalige QNAP-herverwerking: bestandsnaamtijd (29 december 2026)

De automatische scanner in de bestaande QNAP-app gebruikt nu de datum en tijd
uit de videobestandsnaam, bijvoorbeeld `20261227T234251.mp4`. Zonder expliciete
`Z` is dat de Nederlandse lokale tijd (inclusief zomer-/wintertijd); met `Z` is
het UTC. De passeertijd binnen de video wordt daarbij opgeteld. Bestands-mtime
wordt alleen gebruikt om te controleren of de FTP-upload klaar is, nooit als
opnametijd. Bestandsnamen zonder geldige datum worden gemeld en niet gemeten.

Herstart in Container Station de bestaande website én videoscanner zodat beide
de nieuwe GitHub-code laden. Gebruik **niet** `down -v` en verwijder het
datavolume niet. Bij de eerste scan op `/video-source` controleert de scanner
de bewaarde kalibratie (11,6 m), het voertuigmodel en een leesbaar videobeeld.
Daarna verwijdert hij eenmalig alle oude gegenereerde foto's, metingen,
fotokoppelingen, herkenningsgegevens en importregistraties. Dit is onomkeerbaar.
De originele video's, het bewaarde A/B-meetpuntbestand en de modellen blijven
onaangeroerd. Daarna worden de video's één voor één opnieuw gemeten. Bij een
herstart blijft een permanente database-markering staan en wordt niet opnieuw
gewist; een onafgemaakte opname kan worden hervat zonder dubbele passages.

De scanner slaat geen videoframes over, houdt de decoder en OpenCV beperkt tot
twee threads per onderdeel en herkent reeds verwerkte bestanden zonder de hele
video opnieuw te lezen. Via `VIDEO_DECODE_THREADS` en `VIDEO_CV_THREADS` kunnen
deze limieten desgewenst tussen 1 en 4 ingesteld worden. De QNAP-galerij vraagt
in SQLite alleen de gewenste pagina van 40 foto's op en verstuurt JPEG's in
kleine blokken. In het scannerlog staat welke video's gereed, mislukt of
overgeslagen zijn.
