"""CapyFlix · Discord download progress.

Keeps ONE Discord message (posted through a webhook) up to date with the
progress of qBittorrent downloads. Torrents are grouped by series/movie using
the Sonarr/Radarr queues (title, episode, poster). The message is edited in
place, only when something changed, so the channel is never spammed.

Standard library only. Configuration comes from environment variables (see
docker-compose.yml).
"""

import http.cookiejar
import json
import os
import signal
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

# ---------------------------------------------------------------- config ---

def env(name, default=None):
    value = os.environ.get(name, "").strip()
    return value if value else default


WEBHOOK = env("DISCORD_WEBHOOK_URL")
QBIT_URL = env("QBIT_URL", "http://gluetun:8080").rstrip("/")
QBIT_USER = env("QBIT_USER", "")
QBIT_PASS = env("QBIT_PASS", "")
INTERVAL = max(5, int(env("PROGRESS_INTERVAL", "10")))
DONE_MINUTES = int(env("PROGRESS_DONE_MINUTES", "15"))
EXCLUDE_PREFIXES = [p for p in env("PROGRESS_EXCLUDE_CATEGORIES", "zen-").split(",") if p]
REPOST_ON_NEW = env("PROGRESS_REPOST_ON_NEW", "true").lower() in ("1", "true", "yes", "on")
IDLE_REFRESH = 600  # refresh the "updated at" time at least this often (s)
ACTIVE_REFRESH = 60
STATE_FILE = env("PROGRESS_STATE_FILE", "/data/state.json")
USERNAME = env("DISCORD_USERNAME")
AVATAR = env("DISCORD_AVATAR_URL")

ARRS = [
    # (kind, label, url, api key)
    ("sonarr", "Sonarr", env("SONARR_URL", "http://sonarr:8989"), env("SONARR_API_KEY")),
    ("sonarr", "Sonarr privé", env("SONARR_PRIVATE_URL", "http://sonarr_private:8989"), env("SONARR_PRIVATE_API_KEY")),
    ("radarr", "Radarr", env("RADARR_URL", "http://radarr:7878"), env("RADARR_API_KEY")),
]

UA = "DiscordBot (https://github.com/capyflix, 1.0) capyflix-progress"

# Colours
PURPLE, GREEN, AMBER, RED, GREY, BLUE = 0x8B5CF6, 0x22C55E, 0xF59E0B, 0xEF4444, 0x64748B, 0x3B82F6

# qBittorrent state -> (icon, label, colour, sort priority)
STATES = {
    "downloading": ("⬇️", None, PURPLE, 0),
    "forcedDL": ("⬇️", None, PURPLE, 0),
    "metaDL": ("🔎", "Récupération des métadonnées", BLUE, 1),
    "forcedMetaDL": ("🔎", "Récupération des métadonnées", BLUE, 1),
    "checkingDL": ("🔁", "Vérification", BLUE, 1),
    "checkingResumeData": ("🔁", "Vérification", BLUE, 1),
    "moving": ("📦", "Déplacement", BLUE, 1),
    "allocating": ("💾", "Allocation de l'espace", BLUE, 1),
    "stalledDL": ("🐢", "Aucune source pour le moment", AMBER, 2),
    "queuedDL": ("⏳", "En file d'attente", GREY, 3),
    "pausedDL": ("⏸️", "En pause", GREY, 4),
    "stoppedDL": ("⏸️", "En pause", GREY, 4),
    "error": ("❌", "Erreur", RED, 2),
    "missingFiles": ("❌", "Fichiers manquants", RED, 2),
}


def log(*args):
    print(datetime.now().strftime("%H:%M:%S"), *args, flush=True)


# ------------------------------------------------------------ formatting ---

def fr_num(value, digits=1):
    return f"{value:.{digits}f}".replace(".", ",")


def human_size(n):
    for unit in ("o", "Ko", "Mo", "Go", "To"):
        if abs(n) < 1000 or unit == "To":
            return f"{fr_num(n, 0 if unit == 'o' else 1)} {unit}"
        n /= 1024


def human_speed(n):
    return f"{human_size(n)}/s"


def human_eta(seconds):
    if seconds is None or seconds < 0 or seconds >= 8640000:
        return "∞"
    if seconds < 60:
        return f"{int(seconds)} s"
    minutes = int(seconds // 60)
    if minutes < 60:
        return f"{minutes} min"
    hours, minutes = divmod(minutes, 60)
    if hours < 24:
        return f"{hours} h {minutes:02d}"
    days, hours = divmod(hours, 24)
    return f"{days} j {hours} h"


def bar(progress, width=16):
    """Smooth progress bar using eighth blocks."""
    progress = min(max(progress, 0.0), 1.0)
    eighths = round(progress * width * 8)
    full, part = divmod(eighths, 8)
    partial = " ▏▎▍▌▋▊▉"[part] if full < width and part else ""
    empty = width - full - (1 if partial else 0)
    return "█" * full + partial + "░" * empty


def clip(text, n):
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1] + "…"


def poster(images):
    for img in images or []:
        if img.get("coverType") == "poster":
            return img.get("remoteUrl") or None
    return None


# ------------------------------------------------------------------ HTTP ---

class QBit:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def login(self):
        data = urllib.parse.urlencode({"username": QBIT_USER, "password": QBIT_PASS}).encode()
        req = urllib.request.Request(f"{QBIT_URL}/api/v2/auth/login", data=data, headers={"Referer": QBIT_URL})
        body = self.opener.open(req, timeout=15).read().decode()
        if body.strip().lower().startswith("fails"):
            raise RuntimeError("qBittorrent: identifiants refusés")

    def get(self, path):
        for attempt in (1, 2):
            try:
                with self.opener.open(f"{QBIT_URL}{path}", timeout=20) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                if e.code == 403 and attempt == 1:
                    self.login()
                    continue
                raise


def arr_queue(kind, url, key):
    extra = "includeSeries=true&includeEpisode=true" if kind == "sonarr" else "includeMovie=true"
    req = urllib.request.Request(
        f"{url.rstrip('/')}/api/v3/queue?pageSize=500&{extra}", headers={"X-Api-Key": key}
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r).get("records", [])


class Discord:
    def __init__(self, url):
        self.url = url.split("?")[0]

    def call(self, method, path="", payload=None, query=""):
        data = json.dumps(payload).encode() if payload is not None else None
        while True:
            req = urllib.request.Request(
                f"{self.url}{path}{query}",
                data=data,
                method=method,
                headers={"Content-Type": "application/json", "User-Agent": UA},
            )
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    body = r.read()
                    return json.loads(body) if body else None
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    retry = json.loads(e.read() or b"{}").get("retry_after", 2)
                    time.sleep(float(retry) + 0.5)
                    continue
                raise

    def post(self, payload):
        if USERNAME:
            payload = {**payload, "username": USERNAME}
        if AVATAR:
            payload = {**payload, "avatar_url": AVATAR}
        return self.call("POST", payload=payload, query="?wait=true")["id"]

    def edit(self, message_id, payload):
        self.call("PATCH", f"/messages/{message_id}", payload)

    def delete(self, message_id):
        try:
            self.call("DELETE", f"/messages/{message_id}")
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise


# ------------------------------------------------------------ collection ---

def collect(qbit):
    """Return the list of torrents to show, enriched with arr info."""
    torrents = qbit.get("/api/v2/torrents/info")
    transfer = qbit.get("/api/v2/transfer/info")

    # downloadId (hash) -> list of arr queue records
    arr_by_hash = {}
    for kind, label, url, key in ARRS:
        if not key:
            continue
        try:
            for rec in arr_queue(kind, url, key):
                if rec.get("downloadId"):
                    arr_by_hash.setdefault(rec["downloadId"].lower(), []).append((kind, label, rec))
        except Exception as e:  # one arr down must not break the message
            log(f"{label}: queue indisponible ({e})")

    now = time.time()
    items = []
    for t in torrents:
        cat = t.get("category") or ""
        if any(cat.startswith(p) for p in EXCLUDE_PREFIXES):
            continue
        h = t["hash"].lower()
        arr = arr_by_hash.get(h, [])
        done = t["progress"] >= 1
        importing = any(r.get("trackedDownloadState") in ("importPending", "importing", "importBlocked") for _, _, r in arr)
        recent = t.get("completion_on", 0) > 0 and now - t["completion_on"] < DONE_MINUTES * 60
        if done and not (recent or importing):
            continue
        items.append({"t": t, "arr": arr, "done": done})
    return items, transfer


def describe(item):
    """Group key, group info and the display label for one torrent."""
    t, arr = item["t"], item["arr"]
    if arr:
        kind, label, rec = arr[0]
        if kind == "sonarr":
            s = rec.get("series") or {}
            eps = sorted(
                ((r.get("episode") or {}) for _, _, r in arr),
                key=lambda e: (e.get("seasonNumber", 0), e.get("episodeNumber", 0)),
            )
            if len(eps) == 1 and eps[0]:
                e = eps[0]
                line = f"**S{e.get('seasonNumber', 0):02d}E{e.get('episodeNumber', 0):02d}** · {clip(e.get('title') or '', 48)}"
            else:
                seasons = sorted({e.get("seasonNumber", 0) for e in eps})
                season_txt = ", ".join(f"S{n:02d}" for n in seasons)
                line = f"**{season_txt}** · pack de {len(eps)} épisodes"
            group = {
                "key": f"sonarr:{label}:{s.get('id', rec.get('seriesId'))}",
                "title": f"{s.get('title', 'Série')}" + (f" ({s['year']})" if s.get("year") else ""),
                "kind": f"📺 Série · {label}",
                "poster": poster(s.get("images")),
                "url": f"https://www.thetvdb.com/?tab=series&id={s['tvdbId']}" if s.get("tvdbId") else None,
            }
        else:
            m = rec.get("movie") or {}
            quality = ((rec.get("quality") or {}).get("quality") or {}).get("name", "")
            line = f"**{quality or 'Film'}**"
            group = {
                "key": f"radarr:{m.get('id', rec.get('movieId'))}",
                "title": f"{m.get('title', 'Film')}" + (f" ({m['year']})" if m.get("year") else ""),
                "kind": f"🎬 Film · {label}",
                "poster": poster(m.get("images")),
                "url": f"https://www.themoviedb.org/movie/{m['tmdbId']}" if m.get("tmdbId") else None,
            }
        return group, line, arr
    group = {
        "key": f"torrent:{t['hash']}",
        "title": clip(t["name"].replace(".", " "), 200),
        "kind": "🧲 Torrent" + (f" · {t['category']}" if t.get("category") else ""),
        "poster": None,
        "url": None,
    }
    return group, f"**{human_size(t.get('size') or t.get('total_size') or 0)}**", arr


def status_of(item):
    """(icon, text, colour, priority) for one torrent."""
    t, arr = item["t"], item["arr"]
    if item["done"]:
        states = {r.get("trackedDownloadState") for _, _, r in arr}
        if "importBlocked" in states or any(r.get("trackedDownloadStatus") == "warning" for _, _, r in arr):
            return "⚠️", "Import bloqué, à vérifier dans " + arr[0][1], AMBER, 2
        if states & {"importPending", "importing"}:
            return "📦", "Import en cours", BLUE, 1
        return "✅", "Terminé", GREEN, 5
    icon, text, colour, prio = STATES.get(t["state"], ("⬇️", None, PURPLE, 0))
    return icon, text, colour, prio


def torrent_lines(item, label):
    t = item["t"]
    icon, text, _, _ = status_of(item)
    p = t["progress"]
    size = t.get("size") or t.get("total_size") or 0
    head = f"{icon} {label}"
    meter = f"`{bar(p)}` **{fr_num(p * 100)} %**"
    if item["done"]:
        detail = f"{text} · {human_size(size)}"
    elif text:
        detail = f"{text} · {human_size(t.get('completed', p * size))} / {human_size(size)}"
    else:
        detail = (
            f"⬇ {human_speed(t.get('dlspeed', 0))} · ⏱ {human_eta(t.get('eta'))}"
            f" · {human_size(t.get('completed', p * size))} / {human_size(size)}"
            f" · 👥 {t.get('num_seeds', 0)}"
        )
    return f"{head}\n{meter}  {detail}"


# --------------------------------------------------------------- render ---

MAX_PER_GROUP = 8


def render(items, transfer):
    groups = {}
    for item in items:
        group, label, _ = describe(item)
        g = groups.setdefault(group["key"], {**group, "entries": []})
        g["entries"].append((item, label))

    def entry_key(e):
        item, label = e
        _, _, _, prio = status_of(item)
        return (prio, -item["t"]["progress"], label)

    for g in groups.values():
        g["entries"].sort(key=entry_key)
        g["prio"] = min(status_of(i)[3] for i, _ in g["entries"])
    ordered = sorted(groups.values(), key=lambda g: (g["prio"], g["title"].lower()))

    active = [i for i in items if not i["done"]]
    downloading = sum(1 for i in active if i["t"]["state"] in ("downloading", "forcedDL"))
    queued = len(active) - downloading
    finished = len(items) - len(active)
    total = sum((i["t"].get("size") or 0) for i in active)
    got = sum((i["t"].get("completed") or 0) for i in active)

    if items:
        lines = [
            f"⬇ **{human_speed(transfer.get('dl_info_speed', 0))}**   ·   ⬆ {human_speed(transfer.get('up_info_speed', 0))}",
            f"**{downloading}** en cours · **{queued}** en attente · **{finished}** terminé{'s' if finished > 1 else ''}",
        ]
        if total:
            lines.append(f"`{bar(got / total, 22)}` **{fr_num(got / total * 100)} %** · {human_size(got)} / {human_size(total)}")
        header = {
            "title": "📥  Téléchargements CapyFlix",
            "description": "\n".join(lines),
            "color": PURPLE if downloading else (GREEN if not active else GREY),
        }
    else:
        header = {
            "title": "📥  Téléchargements CapyFlix",
            "description": "😴  Aucun téléchargement en cours.\nLes nouvelles demandes apparaîtront ici automatiquement.",
            "color": GREY,
        }

    embeds = [header]
    budget = 5600 - len(header["description"]) - 100
    shown = ordered[:9] if len(ordered) <= 9 else ordered[:8]
    for g in shown:
        entries = g["entries"]
        body = [torrent_lines(i, label) for i, label in entries[:MAX_PER_GROUP]]
        if len(entries) > MAX_PER_GROUP:
            body.append(f"*… et {len(entries) - MAX_PER_GROUP} autre(s)*")
        desc = "\n\n".join(body)
        if len(desc) > 3900:
            desc = desc[:3890] + "\n…"
        if len(desc) + len(g["title"]) + 60 > budget:
            break
        budget -= len(desc) + len(g["title"]) + 60
        colour = status_of(entries[0][0])[2]
        embed = {
            "author": {"name": g["kind"]},
            "title": clip(g["title"], 250),
            "description": desc,
            "color": colour,
        }
        if g["url"]:
            embed["url"] = g["url"]
        if g["poster"]:
            embed["thumbnail"] = {"url": g["poster"]}
        embeds.append(embed)
    hidden = len(ordered) - (len(embeds) - 1)
    if hidden > 0:
        embeds.append({"description": f"➕ **{hidden}** autre(s) téléchargement(s) non affiché(s)", "color": GREY})

    embeds[-1]["footer"] = {"text": "CapyFlix · mise à jour automatique"}
    embeds[-1]["timestamp"] = datetime.now(timezone.utc).isoformat()
    return {"content": "", "embeds": embeds}


def fingerprint(payload):
    """Payload without the timestamp, to detect real changes."""
    clean = json.loads(json.dumps(payload))
    for e in clean["embeds"]:
        e.pop("timestamp", None)
    return json.dumps(clean, sort_keys=True)


# ----------------------------------------------------------------- state ---

def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(state):
    try:
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        tmp = STATE_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(state, f)
        os.replace(tmp, STATE_FILE)
    except Exception as e:
        log("état non sauvegardé:", e)


# ------------------------------------------------------------------ main ---

def main():
    if not WEBHOOK:
        log("DISCORD_WEBHOOK_URL manquant")
        sys.exit(1)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

    qbit, discord = QBit(), Discord(WEBHOOK)
    state = load_state()
    message_id = state.get("message_id")
    seen = None  # hashes already shown in the message (None until first pass)
    last_fp, last_edit = None, 0.0
    log(f"démarrage · intervalle {INTERVAL}s · message {message_id or 'nouveau'}")

    while True:
        try:
            items, transfer = collect(qbit)
            payload = render(items, transfer)
            fp = fingerprint(payload)
            hashes = {i["t"]["hash"] for i in items if not i["done"]}
            new_download = seen is not None and bool(hashes - seen)
            seen = hashes if seen is None else seen | hashes

            now = time.time()
            refresh = ACTIVE_REFRESH if items else IDLE_REFRESH
            if message_id and new_download and REPOST_ON_NEW:
                # Move the message to the bottom of the channel so a new
                # download is visible. There is still only one message.
                discord.delete(message_id)
                message_id = None
                log("nouveau téléchargement : message reposté en bas du salon")
            if not message_id:
                message_id = discord.post(payload)
                state["message_id"] = message_id
                save_state(state)
                last_fp, last_edit = fp, now
                seen = hashes
                log(f"message publié ({message_id})")
            elif fp != last_fp or now - last_edit >= refresh:
                try:
                    discord.edit(message_id, payload)
                except urllib.error.HTTPError as e:
                    if e.code == 404:  # message deleted by someone
                        message_id = None
                        continue
                    raise
                last_fp, last_edit = fp, now
            # Forget hashes that are finished, to keep the set small.
            seen &= {i["t"]["hash"] for i in items} | hashes
        except urllib.error.HTTPError as e:
            log(f"HTTP {e.code} sur {e.url}: {e.read()[:200]!r}")
        except Exception as e:
            log("erreur:", repr(e))
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
