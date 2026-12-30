# Verborgen passages naar YouTube

De optionele uploadtaak stuurt nieuwe passages **vanaf 40 km/u** naar **@HanomagLennard**, in de afspeellijst **Koningstraat**. Video's worden expliciet `unlisted` (verborgen) geüpload. Iedereen met de link kan kijken. Abonnees krijgen geen uploadmelding.

De preview is **dezelfde JPEG-snelheidsfoto uit de galerij**, inclusief de bestaande snelheidsaanduiding. Er wordt geen alternatieve afbeelding gemaakt. De originele JPEG wordt ongewijzigd verstuurd, ook boven 2 MiB (maximaal 50 MiB voor deze videocategorie). YouTube moet aangepaste thumbnails toestaan op het kanaal. De taak wacht tot YouTube de video heeft verwerkt voordat hij de preview instelt.

## Eenmalig Google koppelen

Dit deel doe je op je eigen computer met een browser, niet in de terminal van de NAS. Je Google-wachtwoord voer je uitsluitend bij Google in.

1. Maak/selecteer een project in [Google Cloud](https://console.cloud.google.com/), schakel **YouTube Data API v3** in en stel het OAuth-toestemmingsscherm in voor je eigen account. Volg voor langdurige toegang de [Google OAuth-instructies](https://developers.google.com/identity/protocols/oauth2/production-readiness/production-readiness-checklist).
2. Maak bij **Credentials / Referenties → OAuth client ID** een client van het type **Desktop app**. Download het JSON-bestand en bewaar het privé, bijvoorbeeld als `client_secrets.json` buiten je Git-project.
3. Download [youtube-authorize.py](https://raw.githubusercontent.com/geelbusje/Speedcamera/main/youtube-authorize.py) op die computer. Open een terminal in dezelfde map en voer uit:

   ```powershell
   py -m pip install google-auth-oauthlib
   py youtube-authorize.py --client-secrets "C:\pad\naar\client_secrets.json"
   ```

   Op Linux/macOS gebruik je `python3` in plaats van `py`, eventueel in een virtual environment.

4. Kies bij Google het kanaal **@HanomagLennard** en geef toestemming. De rechten zijn nodig voor uploads, kanaalcontrole, afspeellijsten en thumbnails. Het hulpprogramma controleert het kanaal en maakt `youtube-token.json`. Er wordt hierbij nog geen video of afspeellijst aangemaakt.
5. Werk de website bij vanaf GitHub en log opnieuw in bij **Beheer**. Kies bij **YouTube → Koppelbestand kiezen** het bestand `youtube-token.json` en klik op **Koppelbestand opslaan**.

Het token blijft op het NAS-datavolume in `/data/youtube/token.json`, buiten de websitebestanden, met bestandsmodus `0600`. De website geeft het token nooit terug. Zet het koppelbestand of de Google-clientgegevens niet op GitHub. Ze staan ook in `.gitignore`.

## Uploadcontainer toevoegen zonder de scanner te herstarten

De uploader is een aparte service in [clean-site/compose.yml](clean-site/compose.yml), onder het optionele profiel `youtube`. Hij gebruikt hetzelfde bestaande datavolume (`opslag`) en dezelfde videomap als de scanner. **Gebruik de bestaande Compose-applicatie en zijn huidige volumenaam.** Een nieuwe applicatie met een nieuw volume kan je metingen niet zien.

Voeg alleen de service `youtube` uit dat bestand toe aan de bestaande Compose-configuratie. Laat de huidige website-, scanner- en volume-instellingen staan. Start daarna in de map met die bestaande configuratie alleen de nieuwe service:

```sh
docker compose --profile youtube up -d --no-deps youtube
```

Deze opdracht richt zich alleen op de uploader; er is geen `down`, volumeverwijdering of herstart van de videoscanner nodig. In Container Station kun je de serviceconfiguratie toevoegen, maar vermijd een actie die de hele applicatie opnieuw aanmaakt. De uploadcontainer heeft geen inkomende poorten nodig en heeft de videomap alleen-lezen gekoppeld.

De service is standaard begrensd op een halve CPU en 384 MiB geheugen. Per keer verwerkt hij één fragment met één codec-thread. Fragmenten op de oorspronkelijke resolutie zijn groter en kunnen langer duren. De eerste start installeert PyAV, Pillow en tijdzonegegevens; dit vereist internet. Latere broncode-updates voor de uploader laad je door uitsluitend deze uploadercontainer te herstarten. De websiteknop werkt alleen de website bij.

## Activeren en werking

Controleer in **Beheer → YouTube** of de uploadtaak bereikbaar is. Klik daarna op **Uploads aanzetten**. De taak controleert vóór elke video opnieuw of de OAuth-koppeling bij @HanomagLennard hoort.

- Bij de eerste activering wordt een UTC-starttijd opgeslagen. Alleen opnames met een passage vanaf dat moment komen in aanmerking. Bestaande historische opnames worden niet stilzwijgend geüpload.
- De taak gebruikt de al opgeslagen snelheid en videotijd. Automatisch uploaden gebeurt vanaf 40 km/u, inclusief precies 40. Oude automatische wachtrijtaken onder 40 worden overgeslagen en kunnen nog in het wachtrijaantal staan. Een expliciete handmatige upload blijft ook onder 40 mogelijk. De meetalgoritmen en kalibratie worden niet aangepast.
- Alleen afgeronde bronvideo's met een opgeslagen voertuigfoto komen in aanmerking. Passages zonder bruikbare foto, inclusief door de voertuigfilter geweigerde foto's, worden overgeslagen.
- Het fragment bevat de passage tussen A en B, circa drie seconden ervoor en drie seconden erna, begrensd door de bronvideo. Het behoudt de oorspronkelijke resolutie (even pixelafmetingen voor H.264), beeldverhouding en framesnelheid. H.264 met CRF 16 levert hoge beeldkwaliteit zonder audio; YouTube comprimeert de video daarna zelf. De bronvideo wordt niet gewijzigd.
- Datum en tijd in de titel komen uit de bestaande passagegegevens, gebaseerd op de opnamenaam. Weergave is Nederlandse tijd (`Europe/Amsterdam`), met snelheid en Afferden in/uit.
- De afspeellijst Koningstraat wordt hergebruikt, of verborgen aangemaakt als hij ontbreekt. Meerdere lijsten met exact dezelfde naam blokkeren de taak totdat je ze unieke namen geeft. Een bestaande openbare lijst wordt niet automatisch veranderd; zet hem zelf eerst op verborgen of privé.
- De taak bewaart uploadvoortgang, video-ID, afspeellijststatus en thumbnailstatus apart van de meetdatabase. Een afspeellijst- of thumbnailfout leidt niet tot opnieuw uploaden van de video. Bij netwerkfouten wordt de bestaande upload hervat. Uploadlimieten en fouten krijgen oplopende wachttijden.
- Bij een verlopen uploadsessie of een ontbrekend hervatbestand wordt geen vervangende upload gestart. Controleer dan eerst de video in YouTube en de fout in Beheer, zodat er geen dubbele upload ontstaat.
- **Uploads pauzeren** stopt nieuwe handelingen; een al lopend netwerkverzoek kan nog afronden. Bestaande YouTube-video's blijven staan. Opnieuw activeren hervat de wachtrij vanaf de oorspronkelijke starttijd.
- Intrekken kan ook via [Google-account → verbindingen](https://myaccount.google.com/connections). Daarna moet je opnieuw koppelen om verder te uploaden.

Voor het uitlezen van passages wordt de meetdatabase uitsluitend-lezen geopend. De uploader wijzigt geen metingen, kalibratie of foto's. Zijn wachtrij staat in `/data/youtube/queue.sqlite`; wis die niet zolang uploads worden hervat. Bewaar dit bestand bij een verhuizing om dubbele uploads te voorkomen.

## Controle

Beheer toont of de taak draait, het aantal afgeronde uploads, de wachtrij en recente videolinks. Bij onvoldoende thumbnailrechten blijft de video verborgen in de afspeellijst staan en wordt de preview opnieuw geprobeerd. Verleen dan eerst de vereiste kanaalrechten in YouTube.

Automatische tests gebruiken een tijdelijke database, gesimuleerde YouTube-antwoorden en een lokaal gegenereerde testvideo. Ze controleren de drempel, starttijd, read-only toegang, kanaalcontrole, hervatten, afspeellijsten, originele snelheidsfoto en fragmentduur. Er is geen echte upload tijdens deze tests.

```sh
python -m unittest -v test_youtube
cd clean-site
python -m unittest -v test_admin test_gallery
```

## Officiële API-documentatie

- [OAuth en uploaden](https://developers.google.com/youtube/data/guides/uploading_a_video)
- [Hervatbare uploads](https://developers.google.com/youtube/data/guides/using_resumable_upload_protocol)
- [Afspeellijst aanmaken](https://developers.google.com/youtube/data/reference/rest/v3/playlists/insert)
- [Video aan afspeellijst toevoegen](https://developers.google.com/youtube/data/reference/rest/v3/playlistItems/insert)
- [Eigen preview instellen](https://developers.google.com/youtube/data/reference/rest/v3/thumbnails/set)

