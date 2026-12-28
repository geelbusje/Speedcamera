"""Run inside the existing NAS container to reset only lennard's site password."""
import json
import secrets
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler

BASE = "http://192.168.68.121:8765"
ORIGIN = "http://hano-nas:8765"
opener = build_opener(ProxyHandler({}))


def post(path, body, session=None):
    headers = {"Host": "hano-nas:8765", "Origin": ORIGIN,
               "Content-Type": "application/json"}
    if session:
        headers["X-Key"] = session
    request = Request(BASE + path, json.dumps(body).encode(), headers, method="POST")
    with opener.open(request, timeout=15) as response:
        return json.load(response)


def main():
    accounts = json.loads(Path("/data/site-users.json").read_text())
    if "lennard" not in accounts:
        raise SystemExit("Account lennard ontbreekt; niets gewijzigd.")
    hub_user, hub_password = json.loads(Path("/data/hub-login.json").read_text())
    admin = post("/instellingen/login", {"user": hub_user, "password": hub_password})["session"]
    try:
        password = secrets.token_urlsafe(18)
        post("/gebruikers", {"action": "save", "user": "lennard", "password": password}, admin)
        print("Nieuw sitewachtwoord:", password, flush=True)
        viewer = post("/gebruikers/login", {"user": "lennard", "password": password})["session"]
        post("/uitloggen", {}, viewer)
        print("Inloggen gecontroleerd. Gebruiker: lennard. Site: " + BASE, flush=True)
    finally:
        post("/uitloggen", {}, admin)


if __name__ == "__main__":
    main()
