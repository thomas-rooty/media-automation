import argparse
import hashlib
import http.cookiejar
import json
import os
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATE = Path(__file__).with_name("state.json")
CATEGORY = "zen-ebooks-once"
DESTINATION = "/data/Zen/ebooks"
INDEXER = 27
BOOK_CATEGORY = 107020
PROWLARR = "http://127.0.0.1:9696"
QBIT = "http://127.0.0.1:8080"
MIN_FREE = 10_000_000_000
REQUEST_INTERVAL = 60

parser = argparse.ArgumentParser()
parser.add_argument("--apply", action="store_true")
parser.add_argument("--limit", type=int, default=200)
args = parser.parse_args()

def env_file():
    values = dict(os.environ)
    for line in (ROOT / ".env").read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values.setdefault(key, value.strip().strip('"').strip("'"))
    return values

def save():
    tmp = STATE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False))
    os.replace(tmp, STATE)

def request(url, data=None, headers=None, opener=None):
    req = urllib.request.Request(
        url, data=data, headers=headers or {}
    )
    return opener.open(req, timeout=60) if opener else urllib.request.urlopen(req, timeout=60)

def wait_request():
    global last_request
    remaining = REQUEST_INTERVAL - (time.monotonic() - last_request)
    if remaining > 0:
        time.sleep(remaining)
    last_request = time.monotonic()

def qbit_api(path, data=None, headers=None):
    with request(QBIT + "/api/v2/" + path,
                 data=data, headers=headers, opener=qbit) as r:
        return r.read()

def add_torrent(content):
    boundary = "zenebooks" + str(int(time.time() * 1000))
    fields = {
        "category": CATEGORY,
        "savepath": DESTINATION,
        "paused": "false"
    }
    body = bytearray()
    for key, value in fields.items():
        body.extend(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{key}"\r\n\r\n'
            f"{value}\r\n".encode()
        )
    body.extend(
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="torrents"; '
        'filename="ebook.torrent"\r\n'
        'Content-Type: application/x-bittorrent\r\n\r\n'.encode()
    )
    body.extend(content)
    body.extend(f"\r\n--{boundary}--\r\n".encode())
    result = qbit_api(
        "torrents/add",
        data=bytes(body),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}
    )
    return result.strip() == b"Ok."

config = env_file()
key = config.get("PROWLARR_API_KEY")
username = config.get("QBIT_USER")
password = config.get("QBIT_PASS")

if not all((key, username, password)):
    raise SystemExit("Clés Prowlarr ou qBittorrent manquantes dans .env")

state = json.loads(STATE.read_text()) if STATE.exists() else {
    "added": {},
    "unavailable": {}
}
state.setdefault("added", {})
state.setdefault("unavailable", {})

qbit = urllib.request.build_opener(
    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
)

login_data = urllib.parse.urlencode({
    "username": username,
    "password": password
}).encode()

with request(
    QBIT + "/api/v2/auth/login",
    data=login_data,
    opener=qbit
) as response:
    login_response = response.read()

if login_response.strip() not in (b"Ok.", b""):
    raise SystemExit(
        "Authentification qBittorrent refusée : réponse inattendue"
    )

# Vérifier directement que la session permet de lire les torrents.
try:
    qbit_api("torrents/info")
except urllib.error.HTTPError as e:
    raise SystemExit(
        f"Authentification qBittorrent refusée : HTTP {e.code}"
    )

existing = json.loads(qbit_api("torrents/info"))
known_hashes = {t["hash"].lower() for t in existing}
known_titles = {t["name"].casefold() for t in existing}

if args.apply:
    try:
        qbit_api(
            "torrents/createCategory",
            urllib.parse.urlencode({
                "category": CATEGORY,
                "savePath": DESTINATION
            }).encode()
        )
        print("Catégorie créée :", CATEGORY)
    except urllib.error.HTTPError as e:
        if e.code == 409:
            print("Catégorie déjà existante :", CATEGORY)
        else:
            raise

print("Torrents déjà présents :", len(existing))
print("Ebooks ajoutés lors des précédentes exécutions :",
      len(state["added"]))
print("Objectif pour cette exécution :", args.limit)
print("Mode :", "AJOUT" if args.apply else "SIMULATION")

added = 0
offset = 0
seen_pages = set()
last_request = time.monotonic() - REQUEST_INTERVAL
failures = 0

while added < args.limit:
    params = urllib.parse.urlencode({
        "query": "",
        "type": "search",
        "indexerIds": INDEXER,
        "categories": BOOK_CATEGORY,
        "limit": 100,
        "offset": offset
    })

    wait_request()

    try:
        with request(
            PROWLARR + "/api/v1/search?" + params,
            headers={"X-Api-Key": key}
        ) as response:
            results = json.load(response)
    except urllib.error.HTTPError as e:
        print("Recherche interrompue : HTTP", e.code)
        if e.code == 429:
            print("Limitation C411/Prowlarr : arrêt sans réessai forcé.")
        break

    if not isinstance(results, list) or not results:
        print("Plus de résultats disponibles.")
        break

    page_signature = hashlib.sha256(
        json.dumps(
            [(r.get("title"), r.get("size")) for r in results]
        ).encode()
    ).hexdigest()

    if page_signature in seen_pages:
        print("Page répétée : pagination non prise en charge.")
        break
    seen_pages.add(page_signature)

    print(f"\nPage offset={offset} : {len(results)} résultats", flush=True)

    for item in results:
        if added >= args.limit:
            break

        title = str(item.get("title") or "")
        url = str(item.get("downloadUrl") or "")
        infohash = str(item.get("infoHash") or "").lower()
        size = int(item.get("size") or 0)
        seeds = int(item.get("seeders") or 0)

        if not title or not url or size <= 0 or seeds < 1:
            continue

        if (
            title in state["added"]
            or title in state["unavailable"]
            or title.casefold() in known_titles
            or (infohash and infohash in known_hashes)
        ):
            continue

        if not args.apply:
            print(f"[CANDIDAT] {size / 1e6:.2f} Mo | {title}")
            added += 1
            continue

        # Les données qBittorrent sont montées depuis /mnt/medias.
        if shutil.disk_usage("/mnt/medias").free < size + MIN_FREE:
            print("STOP : espace disque insuffisant.")
            raise SystemExit(1)

        # N'accepter que le proxy local Prowlarr.
        parsed = urllib.parse.urlsplit(url)
        if (
            parsed.hostname not in ("127.0.0.1", "localhost")
            or parsed.port != 9696
        ):
            print("Lien non local ignoré :", title)
            continue

        wait_request()

        try:
            with request(url) as response:
                torrent_data = response.read(20_000_000)

            if not torrent_data.startswith(b"d"):
                print("Fichier torrent invalide :", title)
                continue

            if not add_torrent(torrent_data):
                print("Ajout non confirmé :", title)
                continue

            state["added"][title] = {
                "size": size,
                "timestamp": int(time.time())
            }
            save()
            known_titles.add(title.casefold())
            added += 1
            failures = 0
            print(f"[{added}/{args.limit}] AJOUTÉ : {title}", flush=True)

        except urllib.error.HTTPError as e:
            print(f"HTTP {e.code} : {title}")

            if e.code == 410:
                state["unavailable"][title] = 410
                save()
                continue

            if e.code == 429:
                print("STOP : limitation du tracker.")
                raise SystemExit(1)

            failures += 1
            if failures >= 2:
                print("STOP : deux erreurs successives.")
                raise SystemExit(1)

        except Exception as e:
            print("Erreur :", type(e).__name__, title)
            failures += 1
            if failures >= 2:
                raise SystemExit(1)

    if len(results) < 100:
        print("Fin des résultats de recherche.")
        break

    offset += 100

print(f"\nTerminé : {added} ebook(s) "
      f"{'candidat(s)' if not args.apply else 'ajouté(s)'}")
