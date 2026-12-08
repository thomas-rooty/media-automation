# Progression des téléchargements sur Discord

Un **seul** message Discord, modifié en continu, montre les téléchargements
qBittorrent en cours : une barre par torrent, regroupés par série ou film
(titre, épisode et affiche fournis par Sonarr et Radarr). Le message n'est
modifié que quand quelque chose change, donc rien n'est spammé. Quand un
nouveau téléchargement démarre, il est replacé en bas du salon.

Python, bibliothèque standard uniquement ([`bot.py`](bot.py)).

## Activer

1. Dans Discord : paramètres du salon > **Intégrations** > **Webhooks** >
   **Nouveau webhook** > **Copier l'URL du webhook**.
2. Dans `.env` :
   ```
   DISCORD_PROGRESS_WEBHOOK=https://discord.com/api/webhooks/…
   COMPOSE_PROFILES=discord   # (ajoute « discord » à la liste existante)
   ```
3. `docker compose up -d discord-progress`

## Réglages (`.env`)

| Variable | Défaut | Rôle |
|---|---|---|
| `DISCORD_PROGRESS_INTERVAL` | `10` | Secondes entre deux vérifications |
| `DISCORD_PROGRESS_EXCLUDE_CATEGORIES` | *(vide)* | Catégories qBittorrent ignorées (préfixes, séparés par des virgules) |
| `DISCORD_PROGRESS_REPOST_ON_NEW` | `true` | Replacer le message en bas du salon à chaque nouveau téléchargement |

## Changer de salon

Un webhook est lié à un salon : crée un webhook dans le nouveau salon, mets
son URL dans `DISCORD_PROGRESS_WEBHOOK`, supprime `config/discord-progress/state.json`
(l'identifiant de l'ancien message ; `sudo rm`, le fichier appartient au
conteneur), puis `docker compose up -d discord-progress`.

Les notifications de Sonarr, Radarr et Seerr (imports, demandes…) se
configurent à part, avec `scripts/setup-discord.py` (voir le README principal).
