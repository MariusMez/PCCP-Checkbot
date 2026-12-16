# 🔭 PCCP Comet Watch — Observatoire R85 (Antibes)

Surveille la page [PCCP du MPC](https://data.minorplanetcenter.net/iau/NEO/pccp_tabular.html)
et vous alerte (macOS et Discord) dès qu'un objet y devient observable depuis **R85**.
Chaque objet n'est annoncé qu'une fois ; un objet pas encore observable, ou dont
l'envoi a échoué, est réévalué à chaque passage.

L'alerte Discord donne la désignation temporaire (copiable d'un clic), les éphémérides
MPC de la nuit pour l'observatoire (pointage NINA), la vitesse et la direction du
déplacement, l'incidence de la Lune, les poses conseillées pour Tycho, le meilleur créneau
et l'heure du retournement au méridien s'il tombe pendant la fenêtre. Elle indique
aussi la météo prévue sur le site pendant la fenêtre (nuages, pluie, humidité, vent), avec un
pourcentage d'observabilité et un verdict GO / INCERTAIN / NO GO.

Tant qu'un objet reste sur la PCCP, son message Discord est tenu à jour pour toujours
décrire la nuit à venir ; quand il en sort, le message l'indique. Voir le
[journal des modifications](CHANGELOG.md).

---

## Installation sur macOS

### 1. Copier les fichiers

Placez ce dossier où vous voulez, par exemple :
```
~/comet-watch/
```

### 2. Rendre le wrapper exécutable

```bash
chmod +x ~/comet-watch/cron_wrapper.sh
```

### 3. Autoriser les notifications Python/Terminal

> **Important** : pour que les notifications macOS fonctionnent depuis un script,
> il faut que `Terminal.app` (ou votre terminal) ait la permission d'envoyer des notifications.
>
> Allez dans : **Réglages Système → Notifications → Terminal** → activez « Autoriser les notifications »

### 4. Planification horaire (crontab)

```bash
crontab -e
```

Ajoutez la ligne suivante (remplacez le chemin par le vôtre) :

```
0 * * * * /bin/bash /Users/VOTRE_NOM/comet-watch/cron_wrapper.sh
```

Vérifiez avec `crontab -l`.

> ⚠️ macOS interdit à cron de lire `~/Documents`, `~/Desktop` et `~/Downloads` :
> le log de cron se remplit alors de `Operation not permitted`. Placez le dossier
> ailleurs (par exemple `~/comet-watch`) ou donnez l'accès complet au disque à `/usr/sbin/cron`.

> Voir la [documentation complète](DOCUMENTATION.md#6-planification-automatique)
> pour plus de détails et l'alternative LaunchAgent.

---

## Test manuel

```bash
python3 ~/comet-watch/check_pccp.py

# Aperçu du message Discord d'un objet de la PCCP, sans rien publier ni modifier
python3 ~/comet-watch/check_pccp.py --preview C471271

# Idem, et le publie sur Discord comme message marqué « TEST »
python3 ~/comet-watch/check_pccp.py --preview C471271 --send

# Aperçu de la version « suivi », telle qu'un message tenu à jour
python3 ~/comet-watch/check_pccp.py --preview C471271 --update

# Publie le message de suivi d'un objet de la PCCP, qui sera ensuite tenu à jour
python3 ~/comet-watch/check_pccp.py --track C471271
```

---

## Configuration (`config.json`)

Copiez `config.example.json` en `config.json` (ignoré par git : il contient l'URL du webhook).

| Clé | Défaut | Description |
|-----|--------|-------------|
| `max_mag` | `21.0` | Magnitude limite de votre instrument |
| `min_alt_obj` | `20.0` | Altitude minimale de l'objet (°) |
| `max_sun_alt` | `-12.0` | Seuil nuit (-12 nautique, -18 astronomique) |
| `obs_lat` / `obs_lon` | `43.60` / `7.07181` | Position de R85 (degrés N / E) |
| `discord_enabled` / `discord_webhook_url` | `false` / — | Alertes Discord |
| `discord_update` | `true` | Tenir à jour les messages Discord déjà publiés (demande `ephemerides`) |
| `weather` | `true` | Météo du site (Open-Meteo) et verdict GO / NO GO dans le message |
| `weather_go_pct` / `weather_nogo_pct` | `70` / `40` | Observabilité à partir de laquelle c'est GO / en dessous de laquelle c'est NO GO |
| `weather_wind_max_kmh` / `weather_gust_max_kmh` | `30` / `50` | Vent moyen et rafales (km/h) à partir desquels on n'observe plus |
| `weather_links` | meteoblue, netweather | Liens affichés sous la prévision : `[["nom", "adresse"], …]` |
| `macos_notify` | `true` | Notification macOS |
| `ephemerides` / `obs_code` | `true` / `R85` | Éphémérides MPC jointes à l'alerte, pour ce code d'observatoire |
| `fwhm_arcsec` / `max_trail_fwhm` | `3.0` / `0.5` | FWHM typique ("), et filé maximal toléré par pose en FWHM |
| `sub_exposure_steps` | `[1, 2, 3, 5, 10, 15, 30, 60, 90, 120]` | Paliers de pose unitaire (s) |
| `max_sub_exposure_s` | `60` | Pose unitaire la plus longue (s) |
| `ref_mag` / `ref_stack_min` | `21.0` / `180` | Magnitude mesurable avec ce temps de pose cumulé (min) |
| `n_measures` / `min_session_min` | `3` / `30` | Mesures visées par nuit, durée de session plancher (min) |

---

## Fichiers générés

| Fichier | Rôle |
|---------|------|
| `state.json` | Objets vus sur la PCCP, objets déjà annoncés, messages Discord suivis |
| `state.json.lock` | Verrou : empêche deux passages simultanés |
| `watch.log` | Journal des vérifications (via `cron_wrapper.sh`) |
