# 🔭 PCCP Comet Watch — Documentation complète
### Observatoire R85 · Telescope Léonard de Vinci, GAPRA, Antibes

---

## Table des matières

1. [Présentation](#1-présentation)
2. [Architecture](#2-architecture)
3. [Installation sur macOS](#3-installation-sur-macos)
4. [Configuration (`config.json`)](#4-configuration-configjson)
5. [Notifications Discord](#5-notifications-discord)
6. [Planification automatique (LaunchAgent)](#6-planification-automatique-launchagent)
7. [Calculs astronomiques](#7-calculs-astronomiques)
8. [Utilisation en ligne de commande](#8-utilisation-en-ligne-de-commande)
9. [Fichiers générés](#9-fichiers-générés)
10. [Dépannage](#10-dépannage)
11. [Feuille de route](#11-feuille-de-route)

---

## 1. Présentation

**PCCP Comet Watch** est un script Python autonome (zéro dépendance externe) qui :

- Télécharge à intervalle régulier le fichier `pccp.txt` depuis le
  [Minor Planet Center (MPC)](https://data.minorplanetcenter.net/iau/NEO/pccp_tabular.html)
- Détecte les **nouveaux objets**, et ceux qui deviennent observables après leur arrivée
- Calcule si ces objets sont **observables depuis votre observatoire** (R85 — Antibes)
  en tenant compte de l'heure, de la position du Soleil et de l'altitude de l'objet
- Envoie des **alertes** via :
  - Notification système **macOS** (Centre de notifications)
  - Message **Discord** (webhook, avec embed riche)

### Qu'est-ce que la PCCP ?

La *Possible Comet Confirmation Page* liste des objets à orbites cométaires dont la
nature n'a pas encore été confirmée. Les observateurs sont invités à les imager pour
confirmer (ou infirmer) une activité cométaire (chevelure, queue).

> ⚠️ Règle MPC : ne signalez une activité cométaire **que** si vous la détectez
> clairement. Un faux rapport peut nuire à la réputation de votre station.

---

## 2. Architecture

```
comet-watch/
├── check_pccp.py              ← Script principal
├── config.json                ← Configuration (à éditer)
├── cron_wrapper.sh            ← Lanceur shell (appelé par LaunchAgent/cron)
├── fr.gapra.r85.cometwatch.plist  ← LaunchAgent macOS
├── state.json                 ← État : objets vus / déjà annoncés [auto-généré]
├── watch.log                  ← Journal des vérifications [auto-généré]
├── DOCUMENTATION.md           ← Ce fichier
└── README.md                  ← Guide de démarrage rapide
```

**Flux d'exécution :**

```
LaunchAgent (toutes les heures)
  └─► cron_wrapper.sh
        └─► check_pccp.py
              ├── Télécharge pccp.txt
              ├── Compare avec state.json
              ├── Calcule l'observabilité
              ├── Notification macOS  ──► Centre de notifications
              └── Notification Discord ─► Webhook → groupe Discord
```

---

## 3. Installation sur macOS

### Prérequis

- macOS 12 (Monterey) ou supérieur recommandé
- Python 3.9+ (inclus sur macOS ou via `brew install python`)
- Connexion internet

### Étapes

**1. Copier le dossier**

```bash
cp -r comet-watch/ ~/comet-watch/
cd ~/comet-watch/
```

**2. Rendre le wrapper exécutable**

```bash
chmod +x ~/comet-watch/cron_wrapper.sh
```

**3. Autoriser les notifications (important !)**

Pour que les notifications fonctionnent depuis un script en arrière-plan :

> **Réglages Système → Notifications → Terminal**
> → Activez *"Autoriser les notifications"*
> → Style : Alertes (pour qu'elles restent à l'écran)

**4. Tester manuellement**

```bash
# Premier lancement : affiche les objets actuels et enregistre l'état initial
python3 ~/comet-watch/check_pccp.py
```

Si tout fonctionne, vous verrez le rapport dans le terminal et (si des objets
sont observables) une notification macOS.

**5. Installer la planification horaire**

Voir [section 6](#6-planification-automatique-launchagent).

---

## 4. Configuration (`config.json`)

Éditez `config.json` pour adapter le script à votre setup.

```json
{
  "obs_lon":    7.07181,    // Longitude observatoire (degrés Est)
  "obs_lat":    43.60,      // Latitude (degrés Nord)
  "obs_alt":    50,         // Altitude (mètres)

  "min_alt_obj": 20.0,      // Altitude minimale objet pour observation (°)
  "max_sun_alt": -12.0,     // Seuil nuit : -12 nautique, -18 astronomique
  "max_mag":     21.0,      // Magnitude limite de votre instrument

  "ephemerides": true,      // Joindre les éphémérides MPC aux alertes Discord
  "obs_code":    "R85",     // Code MPC de l'observatoire ("" = lon/lat/alt ci-dessus)

  "fwhm_arcsec":        3.0,   // FWHM typique des étoiles (")
  "max_trail_fwhm":     0.5,   // Filé maximal toléré pendant une pose, en FWHM
  "sub_exposure_steps": [1, 2, 3, 5, 10, 15, 30, 60, 90, 120],  // Paliers de pose (s)
  "max_sub_exposure_s": 60,    // Pose unitaire la plus longue utilisée (s)
  "ref_mag":            21.0,  // Magnitude de référence…
  "ref_stack_min":      180,   // …mesurable avec ce temps de pose cumulé (min)
  "n_measures":         3,     // Mesures astrométriques visées par nuit
  "min_session_min":    30,    // Durée de session plancher (min)

  "weather":          true,  // Météo du site dans le message (voir section 5)
  "weather_go_pct":   70,    // Observabilité (%) à partir de laquelle le verdict est GO
  "weather_nogo_pct": 40,    // En dessous : NO GO ; entre les deux : INCERTAIN
  "weather_wind_max_kmh": 30,  // Vent moyen (km/h) à partir duquel on n'observe plus
  "weather_gust_max_kmh": 50,  // Rafales (km/h) à partir desquelles on n'observe plus
  "weather_links":    [["meteoblue", "https://…"], ["netweather", "https://…"]],  // Liens sous la prévision

  "macos_notify": true,     // Activer les notifications macOS
  "macos_sound":  "Glass",  // Son : Glass, Ping, Sosumi, Basso, Hero, Frog…

  "discord_enabled":     false,   // true pour activer Discord
  "discord_webhook_url": "",      // URL du webhook Discord (voir section 5)
  "discord_mention":     "",      // "@here" ou "<@&ROLE_ID>" ou "" pour aucune mention
  "discord_update":      true     // Tenir à jour les messages déjà publiés (voir section 5)
}
```

### Recommandations selon l'instrument

| Instrument                   | `max_mag` conseillée |
|------------------------------|----------------------|
| Lunette 80 mm                | 13.0                 |
| Newton 200 mm (visuel)       | 15.0                 |
| Newton 200 mm + caméra CCD   | 18.0–19.0            |
| Schmidt-Cassegrain 300 mm+   | 20.0–21.0            |
| Télescope professionnel      | 22.0+                |

La PCCP liste généralement des objets entre magnitude **18 et 22**.

---

## 5. Notifications Discord

### Créer un webhook Discord

1. Ouvrez votre **serveur Discord**
2. Faites un clic droit sur le **canal** où vous voulez les alertes
3. **Modifier le canal → Intégrations → Webhooks → Nouveau webhook**
4. Donnez-lui un nom (ex : `🔭 PCCP Watch`) et une icône si souhaité
5. Cliquez **Copier l'URL du webhook**

L'URL ressemble à :
```
https://discord.com/api/webhooks/123456789012345678/xxxxxxxxxxxxxxxxxxxx
```

### Configurer le script

Dans `config.json` :

```json
{
  "discord_enabled":     true,
  "discord_webhook_url": "https://discord.com/api/webhooks/VOTRE_ID/VOTRE_TOKEN",
  "discord_mention":     "@here"
}
```

**Options pour `discord_mention` :**
- `""` — aucune mention, message silencieux
- `"@here"` — mentionne les membres actifs du canal
- `"@everyone"` — mentionne tout le monde (déconseillé)
- `"<@&123456789>"` — mentionne un rôle spécifique (remplacez par l'ID du rôle)

### Format du message Discord

Chaque objet génère un **embed** Discord, une seule fois, au premier passage où il
est observable (nuit + altitude ≥ `min_alt_obj` + magnitude ≤ `max_mag`). Un objet
pas encore observable reste en attente et sera annoncé s'il le devient. Si l'envoi
échoue (réseau, Discord indisponible), il est retenté au passage suivant.

Chaque objet fait l'objet d'un message à deux embeds.

**1. L'alerte**

- 🟢 Vert si observable **maintenant**, 🟡 orange si observable **ce soir**
- **Désignation temporaire** dans un bloc de code : un clic (ou un appui long sur
  mobile) la copie
- Score PCCP, magnitude, RA/Dec, altitude, fenêtre d'observation (UTC et heure locale
  de chaque lecteur)
- Dates au format JJ/MM/AAAA ; la découverte, donnée en jour décimal par le MPC, est
  affichée avec son heure approchée (« 15/12/2026 ≈ 12 h UTC »)
- **Observations** : nombre et arc, avec un lien vers la page du MPC qui liste
  l'astrométrie de l'objet (format 80 colonnes). Le lien est retiré quand l'objet quitte
  la PCCP, le MPC ne servant plus cette page
- **Déplacement vu de l'observatoire** : vitesse en "/min et angle de position (P.A.,
  compté du nord vers l'est)
- **Lune** : fraction éclairée, distance à l'objet, présence pendant la fenêtre, et
  incidence (nulle, faible, modérée, forte)
- **Poses conseillées (Tycho)** : pose unitaire, nombre de poses par mesure, durée
  minimale de session, avec un avertissement si la fenêtre est trop courte
- **Meilleur créneau** : la plage de cette durée où l'objet est le plus haut, en évitant
  la Lune si possible
- **Retournement au méridien** : heure du passage au méridien, affichée seulement s'il
  tombe pendant la fenêtre d'observation, et repérée aussi dans le tableau d'éphémérides

**2. Les éphémérides** : positions topocentriques J2000 au pas de 30 min, pour les
heures où il fait nuit et où l'objet dépasse `min_alt_obj`, avec altitude, vitesse et
P.A. Sous le tableau, un lien ouvre la page du MPC qui recalcule ces éphémérides pour
l'observatoire (`obs_code`) à l'instant du clic ; le titre y renvoie aussi.

Si le service d'éphémérides du MPC ne répond pas, l'alerte part quand même, sans ces
compléments.

### Messages tenus à jour

Avec `discord_update` (activé par défaut), chaque message publié est suivi tant que
l'objet reste sur la PCCP :

- À la publication, le script demande à Discord l'identifiant du message et le garde
  dans `state.json`.
- À chaque passage, il recalcule tout le message pour la **prochaine nuit** — score PCCP,
  magnitude, nombre d'observations et arc, position, éphémérides, conseils — et ne le
  modifie que si son contenu a changé : nouvelle nuit, orbite révisée par le MPC,
  nouvelles observations sur la PCCP. Sans changement, rien n'est envoyé.
- Le message devient alors un message de **suivi** (titre « (suivi) », bandeau bleu) :
  l'altitude instantanée disparaît, et le pied indique « Mis à jour le … ».
- Pendant la nuit, le message continue de décrire la nuit entière ; il passe à la nuit
  suivante quand le MPC la couvre en totalité, quelques heures après l'aube.
- La **position** d'un message suivi est celle de la PCCP, avec l'heure de son relevé
  (« RA / Dec (le 16/12/2026 à 22:03 UTC) »). La PCCP donne la position courante, qui
  suit l'objet ; pour ne pas modifier le message à chaque passage, elle n'est relevée
  qu'au **crépuscule** (coucher du Soleil), puis **à chaque heure ronde de la nuit**
  jusqu'au lever du Soleil, puis **à midi** (heure locale de la machine). La fenêtre
  d'observation, elle, est calculée avec la position des éphémérides au début de la
  nuit, et ne bouge donc pas d'un relevé à l'autre.
- Quand l'objet est absent de la PCCP depuis **une heure**, le message passe une
  dernière fois à **« Retiré de la PCCP »** (bandeau gris, sans éphémérides), puis le
  suivi s'arrête. Ce délai évite de se fier à une page incomplète ou vide servie par
  erreur : un objet qui disparaît brièvement puis revient garde son message et n'est
  pas annoncé une seconde fois. Une PCCP injoignable ne déclenche jamais ce retrait.
  Un objet qui revient après son retrait est annoncé de nouveau.

À savoir : une modification ne notifie personne et le message reste à sa place dans le
salon. Les messages publiés avant l'activation du suivi ne sont pas concernés : pour un
objet déjà annoncé, `check_pccp.py --track DESIGNATION` publie un nouveau message de
suivi, qui sera tenu à jour comme les autres. Si un
message suivi est supprimé dans Discord, le script arrête simplement de le suivre ; si
c'est l'adresse du webhook qui est erronée, le suivi est conservé et reprend une fois
l'adresse corrigée. Le suivi repose sur les éphémérides du MPC : avec
`ephemerides: false`, il est désactivé.

### Météo du site

Avec `weather` (activé par défaut), le message contient un champ **« Météo à R85
pendant la fenêtre »**, placé sous la fenêtre d'observation :

```
🟡 INCERTAIN · observabilité 60 %
☁️ Nuages 45 % (bas 28 · moyens 12 · hauts 17)
🌧️ Pluie : risque 30 %, 0.4 mm annoncés · 💧 Humidité jusqu'à 92 %
💨 Vent jusqu'à 18 km/h · rafales 33 km/h
00h🟢 01h🟢 02h🟢 03h🟡 04h🔴 05h🔴 (UTC)
Prévision du 15/12/2026 à 16:00 UTC · Open-Meteo · meteoblue · netweather
```

Les prévisions viennent d'[Open-Meteo](https://open-meteo.com/) (gratuit, sans clé),
heure par heure, pour les coordonnées `obs_lat` / `obs_lon` arrondies au centième de
degré. Seules les heures de la fenêtre d'observation de l'objet sont prises en compte.

Chaque heure reçoit une note de 0 à 100 :

| Facteur | Effet sur la note |
|---|---|
| Nuages | 100 moins la couverture la plus gênante : nuages bas, nuages moyens, ou nuages hauts comptés pour 70 % |
| Pluie | 0 s'il pleut (≥ 0,1 mm dans l'heure) ; sinon note réduite du risque de pluie (50 % de risque → moitié) |
| Humidité | Sans effet jusqu'à 85 % ; pénalité progressive jusqu'à 95 % (note divisée par deux) ; au-delà, note × 0,3 |
| Vent | Sans effet jusqu'à la moitié de la limite, puis la note baisse jusqu'à 0 à la limite : `weather_wind_max_kmh` pour le vent moyen (15 → 30 km/h), `weather_gust_max_kmh` pour les rafales (25 → 50 km/h). Le plus pénalisant des deux compte ; une limite à 0 désactive le critère |

L'**observabilité** est la moyenne de ces notes sur la fenêtre. Le verdict est **GO** à
partir de `weather_go_pct` (70 %), **NO GO** sous `weather_nogo_pct` (40 %), **INCERTAIN**
entre les deux ; les pastilles horaires suivent les mêmes seuils. Ces règles sont un
point de départ à ajuster : elles ne tiennent pas compte du seeing, que ces données ne
fournissent pas. Le vent est celui prévu à 10 m du sol. Les liens de `weather_links` mènent aux pages plus complètes.

Dans un message tenu à jour, la météo est relevée aux mêmes moments que la position
(crépuscule, chaque heure de la nuit, midi), et dès que la fenêtre change. Si le service
ne répond pas, l'alerte part sans météo et un message suivi garde son dernier relevé.

### Règles de calcul des conseils

Les éphémérides viennent du service de la PCCP (`confirmeph2.cgi`), calculées par le
MPC pour le code `obs_code`.

| Conseil | Règle |
|---------|-------|
| Pose unitaire | L'objet ne doit pas filer de plus de `max_trail_fwhm` × `fwhm_arcsec` pendant une pose : `60 × max_trail_fwhm × fwhm_arcsec / vitesse("/min)`, soit `30 × FWHM / v` par défaut, plafonné à `max_sub_exposure_s` et arrondi vers le bas à un palier de `sub_exposure_steps` (exemple : 1,92"/min → 47 s → 30 s) |
| Poses par mesure | Durée cumulée : `ref_stack_min` minutes pour `ref_mag`, multipliée par `10^(0,8 × Δmag)` (fond de ciel dominant : 1 magnitude de plus demande 6,3 fois plus de temps), arrondie à la minute supérieure. Elle ne dépend pas de la pose unitaire : 10 min font 20 × 30 s ou 10 × 60 s |
| Durée minimale | `n_measures` mesures, avec un plancher de `min_session_min` |
| Incidence de la Lune | Nulle si elle est couchée pendant toute la fenêtre ; sinon faible sous 25 % d'éclairement ; forte à moins de 30° de l'objet, ou à moins de 60° au-delà de 75 % ; modérée au-delà de 50 % ou à moins de 60° ; faible dans les autres cas |
| Meilleur créneau | Plage de la durée minimale maximisant l'altitude, pénalisée quand la Lune est levée, et placée d'un seul côté du méridien quand c'est possible |
| Retournement au méridien | Instant où l'angle horaire de l'objet s'annule (culmination supérieure), calculé avec la position des éphémérides et `obs_lon` |

Ces règles sont indicatives : ajustez `ref_stack_min` d'après vos résultats réels.

---

## 6. Planification automatique

### Méthode recommandée : crontab

La crontab est la méthode la plus simple et la plus fiable sur macOS.

**1. Ouvrir l'éditeur crontab**

```bash
crontab -e
```

**2. Ajouter la ligne suivante** (exécution toutes les heures, à la minute 0) :

```
0 * * * * /bin/bash /Users/VOTRE_NOM/comet-watch/cron_wrapper.sh
```

Remplacez `/Users/VOTRE_NOM/comet-watch/` par le chemin réel vers votre dossier.

**3. Vérifier**

```bash
crontab -l
# Doit afficher la ligne ajoutée
```

> **Note macOS** : au premier déclenchement, macOS peut afficher une popup demandant
> d'autoriser `cron` dans **Réglages Système → Confidentialité et sécurité → Accès
> complet au disque**. Acceptez pour que le script fonctionne correctement.

### Commandes utiles

```bash
# Voir la crontab actuelle
crontab -l

# Éditer la crontab
crontab -e

# Voir les logs du script
tail -f ~/comet-watch/watch.log
```

### Fréquence

Le script tourne toutes les heures. La PCCP du MPC est mise à jour plusieurs fois
par jour.

### Alternative : LaunchAgent

Le LaunchAgent macOS (`launchd`) est une alternative qui se relance au démarrage
du Mac et ne dépend pas d'une session ouverte.

> **Attention** : si votre dossier de projet est synchronisé via Google Drive ou
> iCloud Drive, le LaunchAgent risque de ne pas fonctionner. macOS marque ces fichiers
> avec l'attribut `com.apple.provenance` qui empêche `launchd` de les exécuter
> (erreur "Operation not permitted"). Utilisez la crontab dans ce cas.

**Installation du LaunchAgent** :

1. Éditez `fr.gapra.r85.cometwatch.plist` et remplacez le chemin vers
   `cron_wrapper.sh` par votre chemin réel
2. Copiez et chargez :

```bash
cp ~/comet-watch/fr.gapra.r85.cometwatch.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/fr.gapra.r85.cometwatch.plist
```

3. Vérifiez : `launchctl list | grep cometwatch`

---

## 7. Calculs astronomiques

Le script n'utilise **aucune bibliothèque externe**. Tous les calculs sont implémentés
en Python pur avec des formules standards.

### Temps Sidéral de Greenwich (GMST)

```
GMST = 280.46061837 + 360.98564736629 × (JD − 2451545.0) + corrections T²/T³
```

Le Temps Sidéral Local (LST) = GMST + longitude observatoire.

### Angle horaire et altitude

```
H = LST − α  (α = ascension droite en degrés)

sin(alt) = sin(φ)·sin(δ) + cos(φ)·cos(δ)·cos(H)
```

où φ = latitude de l'observatoire, δ = déclinaison de l'objet.

### Position du Soleil

Formule de faible précision (~1°) suffisante pour déterminer nuit/jour :

```
λ = L + 1.915·sin(g) + 0.020·sin(2g)
```

où L = longitude écliptique moyenne, g = anomalie moyenne.

### Fenêtre d'observation

L'algorithme scrute les 25 prochaines heures par pas de 10 minutes, puis affine les
bornes à la minute (première et dernière minute valides), et identifie les plages où
simultanément :
- Altitude du Soleil < `max_sun_alt` (nuit)
- Altitude de l'objet ≥ `min_alt_obj`

Un objet n'est considéré observable que s'il existe au moins une telle plage et que
sa magnitude est ≤ `max_mag`. Un objet haut seulement en plein jour n'est pas annoncé.

### Précision

| Calcul              | Précision      |
|---------------------|----------------|
| Position du Soleil  | ~1°            |
| Altitude objet      | ~0.1°          |
| Fenêtre d'obs.      | quelques min   |
| GMST                | < 0.01°        |

Cette précision est largement suffisante pour la planification d'observations.

---

## 8. Utilisation en ligne de commande

```bash
# Vérification manuelle
python3 ~/comet-watch/check_pccp.py

# Aperçu du message Discord d'un objet présent sur la PCCP (rien n'est publié ni modifié)
python3 ~/comet-watch/check_pccp.py --preview C471271

# Idem, et publication sur Discord comme message marqué « TEST »
python3 ~/comet-watch/check_pccp.py --preview C471271 --send

# Aperçu de la version « suivi », telle qu'un message tenu à jour
python3 ~/comet-watch/check_pccp.py --preview C471271 --update

# Publie le message de suivi d'un objet de la PCCP et l'inscrit au suivi
python3 ~/comet-watch/check_pccp.py --track C471271

# Réinitialiser l'état (simule un premier lancement : liste affichée, sans alerte)
rm ~/comet-watch/state.json && python3 ~/comet-watch/check_pccp.py

# Voir le journal
tail -50 ~/comet-watch/watch.log


# Tester le wrapper complet
bash ~/comet-watch/cron_wrapper.sh
```

---

## 9. Fichiers générés

| Fichier               | Description                                            | Sûr à supprimer ? |
|-----------------------|--------------------------------------------------------|-------------------|
| `state.json`          | Objets vus sur la PCCP (`seen`), déjà annoncés (`notified`), messages Discord suivis (`messages`) | Oui (repart à zéro ; les messages déjà publiés ne sont plus tenus à jour) |
| `state.json.lock`     | Verrou : un seul passage à la fois (pas d'alerte en double) | Oui            |
| `watch.log`           | Journal horodaté de chaque vérification                | Oui               |

---

## 10. Dépannage

### "Aucun objet récupéré (erreur réseau)"

- Vérifiez votre connexion internet
- Testez : `curl https://data.minorplanetcenter.net/iau/NEO/pccp.txt`
- Le MPC peut être temporairement indisponible — le script réessaiera au prochain passage

### "config.json illisible"

Le script s'arrête sans rien annoncer ni enregistrer tant que `config.json` contient
une erreur de syntaxe (virgule en trop, guillemet manquant). Vérifiez-le avec
`python3 -m json.tool config.json` ; les objets en attente seront annoncés au passage
suivant.

### "Un autre passage est déjà en cours"

Deux exécutions ont démarré en même temps (planification en double, ou lancement
manuel pendant un passage). La seconde s'arrête d'elle-même : c'est sans conséquence.

### Les notifications macOS n'apparaissent pas

1. **Réglages Système → Notifications → Terminal** → vérifiez que c'est activé
2. Le mode "Ne pas déranger" (Focus) peut bloquer les notifications
3. Testez manuellement :
   ```bash
   osascript -e 'display notification "Test" with title "PCCP Watch" sound name "Glass"'
   ```
4. Si vous utilisez un terminal autre que Terminal.app (iTerm2, etc.), autorisez-le aussi

### Le webhook Discord renvoie une erreur

- Vérifiez que l'URL webhook est complète et correcte dans `config.json`
- Assurez-vous que `discord_enabled` est `true`
- Vérifiez que le bot/webhook a les permissions pour poster dans le canal
- Consultez `/tmp/cometwatch.stderr.log` pour les détails de l'erreur

### "Operation not permitted" avec le LaunchAgent

Si `/tmp/cometwatch.stderr.log` contient `Operation not permitted`, c'est
probablement dû à l'attribut `com.apple.provenance` de macOS. Ce marqueur est
appliqué automatiquement aux fichiers synchronisés via **Google Drive** ou
**iCloud Drive** et empêche `launchd` de les exécuter.

**Solution** : utilisez la **crontab** à la place (voir [section 6](#6-planification-automatique)).

### Le LaunchAgent ne démarre pas

```bash
# Vérifier la syntaxe du plist
plutil -lint ~/Library/LaunchAgents/fr.gapra.r85.cometwatch.plist

# Vérifier les logs système
log show --predicate 'process == "launchd"' --last 1h | grep cometwatch
```

### Tous les objets sont marqués "non observables"

- Vérifiez `max_mag` dans `config.json` — la PCCP liste surtout des objets > mag 18
- Vérifiez que l'heure système est correcte (les calculs dépendent de l'heure UTC)
- Supprimez `state.json` et relancez pour voir tous les objets actuels

---

## 11. Feuille de route

Améliorations possibles :

- [x] Incidence de la Lune (phase, distance, altitude — via les éphémérides MPC)
- [ ] Génération d'une carte céleste (position sur fond d'étoiles)
- [ ] Notification par email (SMTP)
- [ ] Interface web légère (Flask/FastAPI) pour consulter le statut
- [x] Éphémérides MPC topocentriques jointes aux alertes
- [ ] Filtre par constellation ou région du ciel
- [ ] Support Windows (notification via `win10toast`)

---

*PCCP Comet Watch v1.3 — GAPRA / Observatoire R85, Antibes*
*Données : [Minor Planet Center](https://www.minorplanetcenter.net) — IAU*
