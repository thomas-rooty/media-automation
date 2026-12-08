# CapyFlix · stack média automatisée

Une stack Docker complète pour demander, télécharger (derrière un VPN), ranger
et regarder films, séries et animes, avec un dashboard tactile et des
intégrations Discord.

| Domaine | Services |
|---|---|
| VPN et téléchargements | [Gluetun](https://github.com/qdm12/gluetun) (tout fournisseur VPN), qBittorrent, [qbit_manage](https://github.com/StuffAnThings/qbit_manage) (nettoyage) |
| Indexeurs | Prowlarr, FlareSolverr |
| Bibliothèque | Sonarr, Radarr, Bazarr, Sonarr privé *(optionnel)* |
| Média | Jellyfin, Seerr *(patché : section Animes, Tendances)*, Navidrome *(optionnel)* |
| Exploitation | Dashboard CapyFlix, Portainer, Cloudflare Tunnel *(optionnel)* |
| Discord | Message de progression des téléchargements, notifications Sonarr / Radarr / Seerr *(optionnels)* |

## Sommaire

- [Installation](#installation)
- [VPN](#vpn)
- [Stockage et hardlinks](#stockage-et-hardlinks)
- [Premier démarrage](#premier-démarrage)
- [Nettoyage des torrents](#nettoyage-des-torrents)
- [Discord](#discord)
- [Changer de serveur](#changer-de-serveur)
- [Mises à jour](#mises-à-jour)
- [URLs](#urls)

## Installation

Prérequis : un serveur Linux avec Docker et le plugin `docker compose`, un
abonnement VPN compatible P2P, et un ou deux disques pour les médias.

```bash
git clone https://github.com/thomas-rooty/media-automation.git
cd media-automation
./scripts/install.sh
```

Le premier lancement crée `.env` et `vpn.env` depuis les exemples, puis
s'arrête. Remplis-les :

- **`.env`** ([modèle commenté](.env.example)) : disques (`DATA_DIR`,
  `DATA_DIR_2`), identifiants qBittorrent, clés API, services optionnels
  (`COMPOSE_PROFILES`), webhooks Discord.
- **`vpn.env`** ([modèle](vpn.env.example)) : ton fournisseur VPN.

Relance ensuite `./scripts/install.sh` : il crée l'arborescence des disques,
compile Seerr et le dashboard (quelques minutes la première fois), démarre la
stack et configure Discord.

Les clés API n'existent qu'après le premier démarrage des applications : une
fois la stack lancée, récupère-les dans *Paramètres > Général* de chaque
application, ajoute-les à `.env` et lance `docker compose up -d`.

### Services optionnels

Ils ne démarrent que s'ils sont listés dans `COMPOSE_PROFILES` (`.env`),
séparés par des virgules :

| Profil | Service |
|---|---|
| `discord` | Message Discord de progression des téléchargements |
| `music` | Navidrome (musique) |
| `sonarr-private` | Deuxième Sonarr pour une bibliothèque séparée |
| `tunnel` | Cloudflare Tunnel (`CLOUDFLARE_TUNNEL_TOKEN`) |

## VPN

qBittorrent partage le réseau de Gluetun : **sans VPN, qBittorrent n'a pas
d'accès à Internet** (kill switch). Gluetun supporte la plupart des
fournisseurs (AirVPN, ProtonVPN, Mullvad, PIA, NordVPN, Surfshark,
WireGuard personnalisé…). [`vpn.env.example`](vpn.env.example) contient des
blocs prêts à remplir ; la liste complète des variables par fournisseur est
dans le [wiki Gluetun](https://github.com/qdm12/gluetun-wiki/tree/main/setup/providers).

**Redirection de port.** Pour bien seeder, il faut un port entrant :

- AirVPN et autres ports fixes : crée le port chez le fournisseur, mets-le
  dans `TORRENT_PORT` (`.env`) et dans qBittorrent (*Options > Connexion >
  Port d'écoute*).
- ProtonVPN, PIA : Gluetun obtient le port et le pousse lui-même dans
  qBittorrent (bloc tout prêt dans `vpn.env.example`). Cela demande
  l'option qBittorrent *Options > Web UI > Ignorer l'authentification pour
  les clients en localhost*.
- Mullvad et autres fournisseurs sans redirection : le téléchargement marche,
  le seed est plus faible.

Vérifier : `docker exec gluetun wget -qO- http://127.0.0.1:8000/v1/publicip/ip`
doit afficher l'IP du VPN.

## Stockage et hardlinks

Chaque disque est monté **au même chemin dans tous les conteneurs** :
`DATA_DIR` → `/data`, `DATA_DIR_2` → `/data2`. Sur chaque disque :

```
<disque>/
├── torrents/          téléchargements de qBittorrent
└── Medias/
    ├── Movies/        films
    ├── Series/        séries (et animes)
    └── Music/         musique (Navidrome)
```

Quand le torrent et la bibliothèque sont **sur le même disque**, Sonarr et
Radarr importent par *hardlink* : le fichier apparaît dans `Medias/` sans être
copié. Le torrent continue de seeder **sans occuper de place en plus**, et
supprimer l'un ne supprime pas l'autre. Si la bibliothèque est sur un autre
disque que les téléchargements, l'import devient une copie, et la place est
occupée deux fois tant que le torrent existe.

Règles à respecter :

- qBittorrent télécharge dans `/data/torrents` (ou `/data2/torrents`) ;
- les dossiers racines de Sonarr et Radarr (et les dossiers par défaut de
  Seerr) sont sur **le même disque** que ce dossier de téléchargement ;
- *Sonarr/Radarr > Paramètres > Gestion des médias > Utiliser des liens
  physiques au lieu de copier* : activé (c'est le défaut).

qbit_manage étiquette `noHL` les torrents dont les fichiers ne sont pas
hardlinkés : un bon moyen de repérer la place perdue.

## Premier démarrage

À faire une fois, dans les interfaces web (voir [URLs](#urls)) :

1. **qBittorrent** (`admin` + mot de passe affiché par `docker logs qbittorrent`) :
   - *Options > Téléchargements* : dossier par défaut `/data/torrents`
     (ou `/data2/torrents`) ;
   - *Options > Web UI* : identifiants de `.env` (`QBIT_USER`, `QBIT_PASS`) ;
   - *Options > Connexion* : port d'écoute = `TORRENT_PORT`.
2. **Prowlarr** : ajouter les indexeurs, FlareSolverr (`http://flaresolverr:8191`)
   et les applications Sonarr (`http://sonarr:8989`) et Radarr
   (`http://radarr:7878`).
3. **Sonarr / Radarr** :
   - client de téléchargement qBittorrent : hôte `gluetun`, port `8080` ;
   - dossiers racines : `/data/Medias/Series` et `/data/Medias/Movies`
     (même disque que les téléchargements).
4. **Jellyfin** : bibliothèques `/movies`, `/series` (et `/movies2`,
   `/series2` pour le deuxième disque).
5. **Seerr** : connexion à Jellyfin (`http://jellyfin:8096`), Sonarr et
   Radarr, avec les dossiers racines ci-dessus.
6. Ajouter les clés API dans `.env`, puis `docker compose up -d`.

## Nettoyage des torrents

Politique : **un torrent qui seede n'est jamais supprimé**, et aucune limite
de ratio ou de durée n'est appliquée. Seul l'inutile est nettoyé, par
[qbit_manage](qbit_manage/config.yml) toutes les 6 heures :

| Action | Effet |
|---|---|
| Fichiers orphelins | Fichiers de `torrents/` qu'aucun torrent n'utilise → déplacés dans `torrents/orphaned_data`, supprimés après 14 jours |
| Torrents non enregistrés | Torrents que le tracker ne connaît plus → retirés, données dans `torrents/.RecycleBin` pendant 14 jours |
| Erreur de tracker | Étiquette `issue` (tracker injoignable…), rien n'est supprimé |
| Sans hardlink | Étiquette `noHL` |

Un garde-fou bloque le déplacement si plus de 50 fichiers orphelins sont
trouvés d'un coup.

**qbit_manage démarre en simulation** (`QBIT_MANAGE_DRY_RUN=true`) : il écrit
ce qu'il ferait dans `config/qbit_manage/logs/qbit_manage.log` sans rien
modifier. Après avoir relu ce rapport, passe la variable à `false` puis lance
`docker compose up -d qbit_manage`. Le dossier surveillé se règle avec
`QBIT_MANAGE_ROOT_DIR`.

## Discord

Toutes les intégrations sont optionnelles et se règlent dans `.env`. Pour
créer un webhook : paramètres du salon > *Intégrations* > *Webhooks* >
*Nouveau webhook* > *Copier l'URL*.

| Intégration | Variable(s) | Activation |
|---|---|---|
| Message de progression des téléchargements | `DISCORD_PROGRESS_WEBHOOK` | profil `discord`, voir [discord-progress](discord-progress/README.md) |
| Sonarr (récupéré, importé, à traiter) | `DISCORD_SONARR_WEBHOOK` | `python3 scripts/setup-discord.py` |
| Sonarr privé | `DISCORD_SONARR_PRIVATE_WEBHOOK` | idem |
| Radarr | `DISCORD_RADARR_WEBHOOK` | idem |
| Seerr (demandes, disponibilité) | `DISCORD_SEERR_WEBHOOK`, `DISCORD_SEERR_TYPES` | idem |

[`scripts/setup-discord.py`](scripts/setup-discord.py) crée ou met à jour les
notifications par API, sans doublon (`--dry-run` pour simuler). Avec
`--export`, il affiche les webhooks déjà configurés dans les applications,
pratique pour les reporter dans `.env`.

## Changer de serveur

Toute la configuration tient dans le dépôt et trois éléments non versionnés :

| À copier | Contenu |
|---|---|
| `.env`, `vpn.env` | Réglages et secrets |
| `config/` | Bases de données et réglages de toutes les applications |
| les disques | Médias et torrents |

```bash
# sur l'ancien serveur
docker compose down
tar czf capyflix-config.tgz .env vpn.env config/

# sur le nouveau serveur
git clone https://github.com/thomas-rooty/media-automation.git
cd media-automation
tar xzf capyflix-config.tgz
# adapter DATA_DIR / DATA_DIR_2 dans .env si les disques sont montés ailleurs
./scripts/install.sh
```

Les applications voient toujours `/data` et `/data2` : changer les points de
montage des disques sur le nouveau serveur ne demande aucune reconfiguration
dans Sonarr, Radarr, qBittorrent ou Jellyfin.

## Mises à jour

```bash
git pull
docker compose pull          # images officielles
docker compose build         # Seerr et dashboard
docker compose up -d
```

Seerr est figé sur `SEERR_VERSION` : pour changer de version, voir
[seerr/README.md](seerr/README.md).

## URLs

| Interface | URL |
|---|---|
| Dashboard CapyFlix | `http://<serveur>:3000` |
| Seerr | `http://<serveur>:5055` |
| Jellyfin | `http://<serveur>:8096` |
| qBittorrent | `http://<serveur>:8080` |
| Sonarr | `http://<serveur>:8989` |
| Sonarr privé | `http://<serveur>:8990` |
| Radarr | `http://<serveur>:7878` |
| Prowlarr | `http://<serveur>:9696` |
| Bazarr | `http://<serveur>:6767` |
| Navidrome | `http://<serveur>:4533` |
| Portainer | `http://<serveur>:9000` ou `https://<serveur>:9443` |

## Dashboard

Le dashboard CapyFlix (tablette en paysage, mobile en portrait) montre l'état
des services, les téléchargements, les prochains épisodes, les derniers ajouts
Jellyfin, les demandes Seerr, les disques et le trafic. Voir
[dashboard/README.md](dashboard/README.md).
