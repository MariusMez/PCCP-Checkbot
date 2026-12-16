# Journal des modifications

Les changements notables de PCCP Comet Watch, du plus récent au plus ancien.

## [1.3] — 2026-12-16

### Ajouté
- **Messages Discord tenus à jour** ([#1](https://github.com/MariusMez/PCCP-Checkbot/issues/1)) :
  tant qu'un objet reste sur la PCCP, son message est modifié pour décrire la nuit à
  venir (éphémérides, fenêtre, déplacement, Lune, poses, meilleur créneau, méridien).
  Il n'est modifié que si son contenu change. Quand l'objet quitte la PCCP, le message
  passe à « Retiré de la PCCP » après une heure d'absence : un objet qui disparaît
  brièvement puis revient garde son message et n'est pas annoncé deux fois. Réglage
  `discord_update` (demande `ephemerides`).
  La position affichée est relevée au crépuscule, à chaque heure de la nuit, puis à midi.
- **Météo du site** dans le message : nuages par étage, risque de pluie, humidité, vent
  et rafales prévus pendant la fenêtre (Open-Meteo), pourcentage d'observabilité,
  verdict GO / INCERTAIN / NO GO et pastille heure par heure. Réglages `weather`,
  `weather_go_pct`, `weather_nogo_pct`, `weather_wind_max_kmh`, `weather_gust_max_kmh`,
  `weather_links`.
- `--preview DESIGNATION --update` : aperçu de la version « suivi » d'un message.
- `--track DESIGNATION` : publie le message de suivi d'un objet déjà sur la PCCP et le
  tient ensuite à jour (pour les objets annoncés avant la mise en place du suivi).
- Lien direct, sous le tableau, vers la page du MPC qui calcule les éphémérides de
  l'objet pour l'observatoire.
- Lien, dans le champ « Observations », vers la page du MPC qui liste les observations
  de l'objet.

### Modifié
- Les bornes de la fenêtre d'observation sont calculées à la minute près, au lieu de
  déborder jusqu'à 10 min après la fin de la nuit ; l'heure UTC et l'heure locale
  affichées concordent toujours, et l'en-tête d'un message suivi donne le même début
  que le champ « Fenêtre d'observation ».
- Dates des messages Discord au format JJ/MM/AAAA ; la date de découverte est affichée
  avec son heure approchée (« 15/12/2026 ≈ 12 h UTC »).
- L'état est enregistré dès l'annonce : un passage interrompu ne fait pas republier
  l'alerte.

## [1.2] — 2026-12-16

### Ajouté
- Alerte Discord enrichie : champ « Désignation temporaire » copiable, éphémérides
  topocentriques du MPC pour la nuit (pas de 30 min), déplacement en "/min et P.A.,
  incidence de la Lune, poses conseillées pour Tycho, durée minimale, meilleur créneau.
- Heure du retournement au méridien quand il tombe pendant la fenêtre d'observation.
- `--preview DESIGNATION [--send]` : aperçu du message d'un objet, sans toucher à l'état.
- Verrou `state.json.lock` : un seul passage à la fois.
- Icône du bot Discord.

### Modifié
- Un objet est annoncé au premier passage où il est observable, même s'il ne l'était
  pas à son arrivée sur la PCCP ; un envoi Discord échoué est retenté au passage suivant.
- Pose unitaire conseillée : filé d'une demi-FWHM (`30 × FWHM / v`), arrondie vers le
  bas à un palier ; durée cumulée par mesure indépendante de la pose unitaire.
- Un message Discord par objet.
- Source PCCP : `data.minorplanetcenter.net`.
- `state.json` distingue les objets vus (`seen`) des objets annoncés (`notified`).
- Les fichiers d'état ne sont plus suivis par git.

### Corrigé
- Plus d'alerte « Observable ce soir » pour un objet haut seulement en plein jour.
- Éphémérides des désignations de moins de 7 caractères (ex. `PGC001`).
- Une PCCP vide au premier lancement ne fait plus manquer les objets suivants.
- Un `config.json` mal formé arrête le script au lieu de couper Discord en silence.
- Notification macOS : les textes ne sont plus insérés dans le code AppleScript.
- Sans `obs_code`, une longitude ouest est acceptée par le service d'éphémérides.

### Retiré
- Intégration OpenClaw (`alert_pending.json`, `heartbeat_alert.flag`).

## [1.1] — 2026-02-20

- Première version publiée : surveillance de la PCCP, calcul d'observabilité depuis
  R85, notifications macOS et Discord.
