"""Run on your own PC; the browser handles Google login, never a password in code."""
import argparse
import json
import os
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

SCOPES = ['https://www.googleapis.com/auth/youtube.force-ssl',
          'https://www.googleapis.com/auth/youtube.readonly']


def main():
    from google_auth_oauthlib.flow import InstalledAppFlow
    parser = argparse.ArgumentParser(description='Koppel @HanomagLennard aan Speedcamera.')
    parser.add_argument('--client-secrets', required=True)
    parser.add_argument('--output', default='youtube-token.json')
    args = parser.parse_args()
    output = Path(args.output)
    if output.exists():
        raise SystemExit('Uitvoerbestand bestaat al. Kies een andere --output of verplaats het eerst.')
    flow = InstalledAppFlow.from_client_secrets_file(args.client_secrets, SCOPES)
    credentials = flow.run_local_server(host='localhost', port=0, access_type='offline', prompt='consent',
                                        authorization_prompt_message='Kies @HanomagLennard in de browser: {url}')
    def channels(query):
        url = 'https://www.googleapis.com/youtube/v3/channels?' + urlencode({'part': 'id', **query})
        with urlopen(Request(url, headers={'Authorization': 'Bearer ' + credentials.token}), timeout=30) as response:
            return json.load(response).get('items', [])
    target, own = channels({'forHandle': '@HanomagLennard'}), channels({'mine': 'true'})
    if len(target) != 1 or len(own) != 1 or target[0]['id'] != own[0]['id']:
        raise SystemExit('Verkeerd kanaal gekozen. Kies @HanomagLennard bij het opnieuw koppelen.')
    if not credentials.refresh_token:
        raise SystemExit('Geen blijvende toegang ontvangen. Koppel opnieuw met toestemming voor offline toegang.')
    # Exclusive creation prevents accidentally overwriting a previous credential file.
    with os.fdopen(os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as file:
        file.write(credentials.to_json())
    print('Kanaal gecontroleerd. Kies dit bestand in Speedcamera > Beheer > YouTube: ' + str(output.resolve()))
    print('Bewaar het privé; plaats het niet op GitHub. Er is nog geen video geüpload.')


if __name__ == '__main__':
    main()
