# Seerr (version CapyFlix)

L'image Seerr de la stack est compilée depuis une **version officielle figée**
de [Seerr](https://github.com/seerr-team/seerr), avec les patchs de
[`patches/`](patches/) appliqués au code source.

| Patch | Ce qu'il ajoute |
|---|---|
| [`0001-animes-and-trends.patch`](patches/0001-animes-and-trends.patch) | Entrée **Animes** dans le menu (page Séries filtrée sur le mot-clé TMDB « anime », avec tous les filtres). Sélecteur **Tous / 🔥 Tendances** sur les pages Films, Séries et Animes : titres sortis depuis 6 mois, triés par popularité (les tendances Séries excluent les animes). Traductions anglaises et françaises. |

Le patch modifie quatre composants (`Sidebar`, `MobileMenu`, `DiscoverTv`,
`DiscoverMovies`) et ajoute `src/utils/animeDiscover.ts` et
`src/components/Discover/TrendsSwitch`.

## Compiler

```bash
docker compose build jellyseerr
docker compose up -d jellyseerr
```

La compilation prend quelques minutes et environ 4 Go de RAM.

## Passer à une nouvelle version de Seerr

1. Lire les notes de version : https://github.com/seerr-team/seerr/releases
2. Changer `SEERR_VERSION` dans `.env` (par exemple `v3.6.0`).
3. Comparer le `Dockerfile` officiel de cette version avec [`Dockerfile`](Dockerfile)
   (les étapes après « same stages as upstream » doivent rester identiques).
4. `docker compose build jellyseerr`. Si un patch ne s'applique plus, la
   compilation s'arrête sur `git apply` : rien n'est remplacé, l'ancienne
   image continue de tourner.
5. `docker compose up -d jellyseerr`.

## Modifier ou mettre à jour un patch

```bash
git clone --branch v3.5.2 https://github.com/seerr-team/seerr.git
cd seerr
git apply ../media-automation/seerr/patches/0001-animes-and-trends.patch
# … modifications …
git add -N . && git diff > ../media-automation/seerr/patches/0001-animes-and-trends.patch
```
