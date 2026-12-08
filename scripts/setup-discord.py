#!/usr/bin/env python3
"""Configure the Discord notifications of Sonarr, Radarr and Seerr.

Reads the webhooks from .env and creates (or updates) one Discord
notification per application through their APIs. Running it again never
creates duplicates. Applications whose webhook is empty are left alone.

    python3 scripts/setup-discord.py            # apply
    python3 scripts/setup-discord.py --dry-run  # show what would change
    python3 scripts/setup-discord.py --export   # print the webhooks already
                                                # configured, as .env lines

.env variables:
    DISCORD_SONARR_WEBHOOK   Sonarr
    DISCORD_SONARR_PRIVATE_WEBHOOK  Sonarr privé (optional)
    DISCORD_RADARR_WEBHOOK   Radarr
    DISCORD_SEERR_WEBHOOK    Seerr
    DISCORD_USERNAME         name shown in Discord (default: the webhook name)
    DISCORD_AVATAR_URL       avatar shown in Discord (optional)
    DISCORD_SEERR_TYPES      Seerr events, sum of: 2 pending, 4 approved,
                             8 available, 16 failed, 64 declined,
                             128 auto-approved (default: 158)

Standard library only; the applications are reached on localhost through
their published ports (see docker-compose.yml).
"""

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "Discord"

# Events sent to Discord.
SONARR_EVENTS = ["onGrab", "onImportComplete", "onEpisodeFileDeleteForUpgrade", "onManualInteractionRequired"]
RADARR_EVENTS = ["onGrab", "onDownload", "onMovieFileDeleteForUpgrade", "onManualInteractionRequired"]


def load_env(path):
    env = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip().strip('"').strip("'")
    return env


def call(method, url, key, payload=None, header="X-Api-Key"):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={header: key, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        body = r.read()
        return json.loads(body) if body else None


def arr_apps(env):
    apps = [
        ("Sonarr", "http://localhost:8989", env.get("SONARR_API_KEY"), env.get("DISCORD_SONARR_WEBHOOK"), SONARR_EVENTS),
        ("Sonarr privé", "http://localhost:8990", env.get("SONARR_PRIVATE_API_KEY"), env.get("DISCORD_SONARR_PRIVATE_WEBHOOK"), SONARR_EVENTS),
        ("Radarr", "http://localhost:7878", env.get("RADARR_API_KEY"), env.get("DISCORD_RADARR_WEBHOOK"), RADARR_EVENTS),
    ]
    return [a for a in apps if a[2]]


def discord_notification(url, key):
    for n in call("GET", f"{url}/api/v3/notification", key):
        if n["implementation"] == "Discord":
            return n
    return None


def setup_arr(name, url, key, webhook, events, env, dry_run):
    current = discord_notification(url, key)
    if current:
        notif = current
    else:
        schema = next(s for s in call("GET", f"{url}/api/v3/notification/schema", key) if s["implementation"] == "Discord")
        notif = {**schema, "name": NAME}
    for event in [k for k in notif if k.startswith("on") and isinstance(notif[k], bool)]:
        notif[event] = event in events
    for field in notif["fields"]:
        if field["name"] == "webHookUrl":
            field["value"] = webhook
        elif field["name"] == "username" and env.get("DISCORD_USERNAME"):
            field["value"] = env["DISCORD_USERNAME"]
        elif field["name"] == "avatar" and env.get("DISCORD_AVATAR_URL"):
            field["value"] = env["DISCORD_AVATAR_URL"]
    action = "mise à jour" if current else "création"
    if dry_run:
        print(f"[simulation] {name} : {action} de la notification Discord")
        return
    if current:
        call("PUT", f"{url}/api/v3/notification/{current['id']}", key, notif)
    else:
        call("POST", f"{url}/api/v3/notification", key, notif)
    print(f"{name} : notification Discord ({action}) OK")


def seerr_key():
    settings = ROOT / "config" / "jellyseerr" / "settings.json"
    return json.loads(settings.read_text())["main"]["apiKey"]


def setup_seerr(env, dry_run):
    key = env.get("JELLYSEERR_API_KEY") or seerr_key()
    url = "http://localhost:5055/api/v1/settings/notifications/discord"
    current = call("GET", url, key)
    current["enabled"] = True
    current["types"] = int(env.get("DISCORD_SEERR_TYPES") or 158)
    current.setdefault("options", {})
    current["options"]["webhookUrl"] = env["DISCORD_SEERR_WEBHOOK"]
    if env.get("DISCORD_USERNAME"):
        current["options"]["botUsername"] = env["DISCORD_USERNAME"]
    if env.get("DISCORD_AVATAR_URL"):
        current["options"]["botAvatarUrl"] = env["DISCORD_AVATAR_URL"]
    if dry_run:
        print("[simulation] Seerr : activation de la notification Discord")
        return
    call("POST", url, key, current)
    print("Seerr : notification Discord OK")


def export(env):
    """Print the webhooks already configured in the applications."""
    found = {}
    for name, url, key, _, _ in arr_apps(env):
        n = discord_notification(url, key)
        hook = next((f.get("value") for f in (n or {}).get("fields", []) if f["name"] == "webHookUrl"), None)
        if hook:
            var = {"Sonarr": "DISCORD_SONARR_WEBHOOK", "Sonarr privé": "DISCORD_SONARR_PRIVATE_WEBHOOK", "Radarr": "DISCORD_RADARR_WEBHOOK"}[name]
            found[var] = hook
    try:
        options = call("GET", "http://localhost:5055/api/v1/settings/notifications/discord", env.get("JELLYSEERR_API_KEY") or seerr_key()).get("options", {})
        if options.get("webhookUrl"):
            found["DISCORD_SEERR_WEBHOOK"] = options["webhookUrl"]
    except Exception as e:
        print(f"# Seerr indisponible : {e}", file=sys.stderr)
    for var, hook in found.items():
        print(f"{var}={hook}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--dry-run", action="store_true", help="n'applique rien")
    parser.add_argument("--export", action="store_true", help="affiche les webhooks déjà configurés")
    parser.add_argument("--env", default=str(ROOT / ".env"), help="fichier .env (défaut : .env du dépôt)")
    args = parser.parse_args()
    env = load_env(Path(args.env))

    if args.export:
        export(env)
        return

    done = 0
    for name, url, key, webhook, events in arr_apps(env):
        if webhook:
            try:
                setup_arr(name, url, key, webhook, events, env, args.dry_run)
                done += 1
            except (urllib.error.URLError, OSError) as e:
                print(f"{name} : injoignable ({e})", file=sys.stderr)
    if env.get("DISCORD_SEERR_WEBHOOK"):
        try:
            setup_seerr(env, args.dry_run)
            done += 1
        except (urllib.error.URLError, OSError) as e:
            print(f"Seerr : injoignable ({e})", file=sys.stderr)
    if not done:
        print("Aucun webhook DISCORD_*_WEBHOOK renseigné dans .env : rien à faire.")


if __name__ == "__main__":
    main()
