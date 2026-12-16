#!/usr/bin/env python3
"""
PCCP Comet Watch — Observatoire R85, Antibes
=============================================
Surveille la Possible Comet Confirmation Page (PCCP) du Minor Planet Center
et alerte quand de nouveaux objets sont observables depuis l'observatoire R85.

Sources de notification disponibles :
  - Notification système macOS (osascript)
  - Message Discord (webhook)

Configuration : config.json dans le même dossier que ce script.

Auteur  : Marius Mézerette - GAPRA / Observatoire R85 — Antibes
Licence : MIT
"""

import json
import math
import urllib.request
import urllib.error
import urllib.parse
import datetime
import os
import re
import sys
import time
import argparse
import subprocess
import platform

try:
    import fcntl
except ImportError:   # hors Unix : pas de verrou
    fcntl = None

# ─── Fichiers ──────────────────────────────────────────────────────────────
SCRIPT_DIR  = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(SCRIPT_DIR, "config.json")
STATE_FILE  = os.path.join(SCRIPT_DIR, "state.json")
PCCP_URL    = "https://data.minorplanetcenter.net/iau/NEO/pccp.txt"
PCCP_PAGE   = "https://data.minorplanetcenter.net/iau/NEO/pccp_tabular.html"
MPC_EPH_URL = "https://minorplanetcenter.net/cgi-bin/confirmeph2.cgi"
USER_AGENT  = "CometWatch-R85/1.2"


# ═══════════════════════════════════════════════════════════════════════════
# Configuration
# ═══════════════════════════════════════════════════════════════════════════

DEFAULT_CONFIG = {
    # Coordonnées de l'observatoire
    "obs_lon": 7.07181,    # degrés Est  (R85 — Antibes)
    "obs_lat": 43.60,      # degrés Nord
    "obs_alt": 50,         # mètres

    # Seuils d'observabilité
    "min_alt_obj": 20.0,   # altitude min objet (degrés)
    "max_sun_alt": -12.0,  # crépuscule nautique (-18 = astronomique)
    "max_mag":     21.0,   # magnitude limite de l'instrument

    # Éphémérides MPC (topocentriques) jointes aux alertes Discord
    "ephemerides": True,
    "obs_code":    "R85",  # code MPC de l'observatoire ("" = lon/lat/alt ci-dessus)

    # Conseils de pose (Tycho) — à ajuster selon l'instrument
    "fwhm_arcsec":        3.0,    # FWHM typique des étoiles (")
    "max_trail_fwhm":     0.5,    # filé maximal toléré pendant une pose, en FWHM
    "sub_exposure_steps": [1, 2, 3, 5, 10, 15, 30, 60, 90, 120],   # paliers de pose (s)
    "max_sub_exposure_s": 60,     # pose unitaire la plus longue utilisée (s)
    "ref_mag":            21.0,   # magnitude de référence…
    "ref_stack_min":      180,    # …mesurable avec ce temps de pose cumulé (min)
    "n_measures":         3,      # mesures astrométriques visées par nuit
    "min_session_min":    30,     # durée de session plancher (min)

    # Notifications macOS
    "macos_notify": True,
    "macos_sound":  "Glass",   # Glass, Ping, Sosumi, Basso, Hero…

    # Discord webhook
    "discord_enabled":     False,
    "discord_webhook_url": "",  # ← collez ici votre URL webhook Discord
    "discord_mention":     "",  # ex: "@here" ou "<@&123456789>" pour mentionner un rôle
}


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE) as f:
                user = json.load(f)
            cfg.update(user)
        except Exception as e:
            # Continuer avec les réglages par défaut couperait Discord sans le
            # dire, et les objets seraient quand même marqués comme annoncés.
            sys.exit(f"[ERROR] config.json illisible ({e}) : corrigez-le, rien n'a été fait.")
    return cfg


# ═══════════════════════════════════════════════════════════════════════════
# Calculs astronomiques (pure Python — aucune dépendance externe)
# ═══════════════════════════════════════════════════════════════════════════

def _r(d): return d * math.pi / 180.0
def _d(r): return r * 180.0 / math.pi


def julian_day(dt: datetime.datetime) -> float:
    """Date Julienne d'un datetime UTC naïf."""
    a = (14 - dt.month) // 12
    y = dt.year + 4800 - a
    m = dt.month + 12 * a - 3
    jdn = (dt.day + (153 * m + 2) // 5 + 365 * y
           + y // 4 - y // 100 + y // 400 - 32045)
    frac = (dt.hour - 12) / 24.0 + dt.minute / 1440.0 + dt.second / 86400.0
    return jdn + frac


def gmst_deg(jd: float) -> float:
    """Temps Sidéral Moyen de Greenwich (degrés)."""
    T = (jd - 2451545.0) / 36525.0
    return (280.46061837
            + 360.98564736629 * (jd - 2451545.0)
            + 0.000387933 * T * T
            - T ** 3 / 38710000.0) % 360.0


def altitude(ra_h: float, dec_d: float, jd: float,
             lat: float, lon: float) -> float:
    """
    Altitude d'un objet au-dessus de l'horizon local (degrés).
    ra_h  : ascension droite (heures décimales)
    dec_d : déclinaison (degrés)
    lat   : latitude observateur (degrés)
    lon   : longitude observateur (degrés Est)
    """
    lst = (gmst_deg(jd) + lon) % 360.0
    ha  = _r((lst - ra_h * 15.0) % 360.0)
    lat_r = _r(lat); dec_r = _r(dec_d)
    sin_h = (math.sin(lat_r) * math.sin(dec_r)
             + math.cos(lat_r) * math.cos(dec_r) * math.cos(ha))
    return _d(math.asin(max(-1.0, min(1.0, sin_h))))


def sun_pos(jd: float):
    """Position approx du Soleil (RA heures, Dec degrés). Précision ~1°."""
    n = jd - 2451545.0
    L = (280.460 + 0.9856474 * n) % 360.0
    g = _r((357.528 + 0.9856003 * n) % 360.0)
    lam = _r(L + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g))
    eps = _r(23.439 - 4e-7 * n)
    ra  = _d(math.atan2(math.cos(eps) * math.sin(lam), math.cos(lam))) / 15.0
    dec = _d(math.asin(math.sin(eps) * math.sin(lam)))
    return (ra % 24.0), dec


def sun_alt(jd: float, lat: float, lon: float) -> float:
    ra, dec = sun_pos(jd)
    return altitude(ra, dec, jd, lat, lon)


def night_windows(ra_h: float, dec_d: float, jd0: float,
                  lat: float, lon: float,
                  min_alt: float, max_sun: float) -> list:
    """
    Créneaux (début, fin) en jours juliens, dans les 25 prochaines heures,
    où il fait nuit ET où l'objet est au-dessus de min_alt (2 au maximum).
    """
    windows, in_w, w_start = [], False, None
    for step in range(0, 25 * 60, 10):
        jd = jd0 + step / 1440.0
        ok = sun_alt(jd, lat, lon) < max_sun and altitude(ra_h, dec_d, jd, lat, lon) >= min_alt
        if ok and not in_w:
            in_w, w_start = True, jd
        elif not ok and in_w:
            in_w = False
            windows.append((w_start, jd))
        if len(windows) >= 2:
            break
    if in_w:
        windows.append((w_start, jd0 + 25 / 24.0))
    return windows[:2]


def format_windows(windows: list) -> str:
    """Texte des créneaux d'observation (heures UTC)."""
    if not windows:
        return "Pas de créneau dans les 25 prochaines heures"

    def fmt(j):
        frac = (j + 0.5) % 1.0
        hh, mm = int(frac * 24), int((frac * 24 % 1) * 60)
        return f"{hh:02d}:{mm:02d} UTC"

    return " | ".join(f"{fmt(s)} → {fmt(e)}" for s, e in windows)


def max_alt_24h(ra_h: float, dec_d: float, jd0: float,
                lat: float, lon: float) -> float:
    """Altitude max dans les 24h suivantes (degrés), de jour comme de nuit."""
    return max(altitude(ra_h, dec_d, jd0 + s / 1440.0, lat, lon)
               for s in range(0, 24 * 60, 5))


def format_ra(ra_h: float) -> str:
    h = int(ra_h)
    m = int((ra_h - h) * 60)
    s = int(((ra_h - h) * 3600) % 60)
    return f"{h:02d}h {m:02d}m {s:02d}s"


def evaluate(obj: dict, jd_now: float, is_night: bool, cfg: dict) -> dict:
    """
    Observabilité d'un objet depuis l'observatoire. Renvoie une copie de
    l'objet complétée de : alt_now, max_alt, obs_now, observable, window(s), reasons.
    """
    lat, lon = cfg["obs_lat"], cfg["obs_lon"]
    min_alt, max_sun, max_mag = cfg["min_alt_obj"], cfg["max_sun_alt"], cfg["max_mag"]
    ra_h, dec_d, mag = obj["ra_h"], obj["dec_d"], obj["mag"]

    alt_now = altitude(ra_h, dec_d, jd_now, lat, lon)
    mx_alt  = max_alt_24h(ra_h, dec_d, jd_now, lat, lon)
    windows = night_windows(ra_h, dec_d, jd_now, lat, lon, min_alt, max_sun)
    bright  = mag <= max_mag

    reasons = []
    if not bright:
        reasons.append(f"trop faible (mag {mag:.1f} > limite {max_mag})")
    if not windows:
        if mx_alt < min_alt:
            reasons.append(f"jamais > {min_alt}° (max {mx_alt:.1f}°)")
        else:
            reasons.append(f"au-dessus de {min_alt}° seulement en plein jour")

    return {**obj,
            "alt_now":    alt_now,
            "max_alt":    mx_alt,
            "obs_now":    bright and is_night and alt_now >= min_alt,
            "observable": bright and bool(windows),
            "window":     format_windows(windows),
            "windows":    windows,
            "reasons":    reasons}


# ═══════════════════════════════════════════════════════════════════════════
# Parsing PCCP
# ═══════════════════════════════════════════════════════════════════════════

def fetch_pccp():
    """
    Télécharge et parse pccp.txt du MPC. Renvoie la liste des objets (vide si
    la PCCP est vide), ou None si la page est injoignable ou illisible.
    """
    try:
        req = urllib.request.Request(PCCP_URL,
                                     headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read().decode("utf-8", errors="replace")
    except Exception as e:
        print(f"[ERROR] Impossible de récupérer pccp.txt : {e}", file=sys.stderr)
        return None

    objects = []
    for line in raw.splitlines():
        parts = line.split()
        if len(parts) < 8:
            continue
        try:
            ra_h  = float(parts[5])
            dec_d = float(parts[6])
            mag   = float(parts[7])
            disc  = f"{parts[2]}-{parts[3]}-{parts[4]}"
            i = line.find("Updated")
            updated = (line[i:].split("UT")[0].replace("Updated", "").strip() + " UT"
                       if i >= 0 else "")
            # NObs et Arc sont les 4e et 3e champs en partant de la fin
            try:
                nobs = int(parts[-4])
                arc  = float(parts[-3])
            except (ValueError, IndexError):
                nobs, arc = None, None
            objects.append(dict(desig=parts[0], score=parts[1],
                                disc=disc, ra_h=ra_h, dec_d=dec_d,
                                mag=mag, updated=updated,
                                nobs=nobs, arc=arc))
        except (ValueError, IndexError):
            continue
    if not objects and raw.strip():
        print("[ERROR] pccp.txt reçu mais illisible (format inattendu)", file=sys.stderr)
        return None
    return objects


# ═══════════════════════════════════════════════════════════════════════════
# Éphémérides MPC et plan d'observation
# ═══════════════════════════════════════════════════════════════════════════
#
# Le MPC calcule, pour l'observatoire, des éphémérides topocentriques au pas
# de 30 min : position, vitesse apparente ("/min), angle de position du
# déplacement, altitude de l'objet et du Soleil, phase / distance / altitude
# de la Lune. On en tire le tableau pour le pointage (NINA) et les conseils
# de pose (Tycho).

EPH_STEP_MIN = 30


def eph_query(cfg: dict, desigs: list) -> str:
    """Paramètres du formulaire d'éphémérides de la PCCP, pour ces objets."""
    q = [("mb", "-30"), ("mf", "30"), ("dl", "-90"), ("du", "+90"),
         ("nl", "0"), ("nu", "100"), ("sort", "d"), ("W", "j")]
    q += [("obj", d) for d in desigs]
    code = str(cfg.get("obs_code", "")).strip()
    if code:
        q += [("Parallax", "1"), ("obscode", code),
              ("long", ""), ("lat", ""), ("alt", "")]
    else:
        q += [("Parallax", "2"), ("obscode", "500"), ("long", cfg["obs_lon"] % 360),
              ("lat", cfg["obs_lat"]), ("alt", cfg["obs_alt"])]
    q += [("int", "1"),    # pas de 30 min
          ("start", "0"), ("raty", "a"),
          ("mot", "m"),    # vitesse en "/min
          ("dmot", "p"),   # vitesse totale + angle de position
          ("out", "f"), ("sun", "x"), ("oalt", "-90")]
    return urllib.parse.urlencode(q)


def parse_ephemerides(raw: str) -> dict:
    """Page de résultats du MPC → {désignation: [lignes d'éphéméride]}."""
    out, cur = {}, None
    for line in raw.splitlines():
        if "<p><b>" in line:
            # En-tête d'objet. Le MPC complète les noms courts par des espaces
            # (« <b>PGC001 </b> ») ; un en-tête non reconnu ferme l'objet courant
            # pour que ses lignes n'aillent jamais à l'objet précédent.
            m = re.match(r"\s*<p><b>\s*([^<\s]+)\s*</b>", line)
            cur = out.setdefault(m.group(1), []) if m else None
            continue
        if cur is None:
            continue
        p = line.split("<a ")[0].split()
        if len(p) < 20 or len(p[0]) != 4 or not p[0].isdigit():
            continue
        try:
            hhmm = p[3]
            hh, mi = (int(hhmm), 0) if len(hhmm) <= 2 else (int(hhmm[:2]), int(hhmm[2:4]))
            cur.append(dict(
                dt=datetime.datetime(int(p[0]), int(p[1]), int(p[2]), hh, mi),
                ra=" ".join(p[4:7]), dec=" ".join(p[7:10]),
                elong=float(p[10]), v=float(p[11]),
                rate=float(p[12]), pa=float(p[13]),        # "/min, degrés
                az=int(p[14]), alt=int(p[15]), sun_alt=int(p[16]),
                moon_phase=float(p[17]),                    # fraction éclairée 0–1
                moon_dist=int(p[18]), moon_alt=int(p[19])))
        except ValueError:
            continue
    return out


def fetch_ephemerides(cfg: dict, desigs: list) -> dict:
    """Éphémérides MPC des objets demandés ({} si le service ne répond pas)."""
    if not desigs:
        return {}
    try:
        req = urllib.request.Request(MPC_EPH_URL,
                                     data=eph_query(cfg, desigs).encode("ascii"),
                                     headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read().decode("latin-1", errors="replace")
    except Exception as e:
        print(f"[WARN] Éphémérides MPC indisponibles : {e}", file=sys.stderr)
        return {}
    return parse_ephemerides(raw)


def hm(dt: datetime.datetime) -> str:
    return dt.strftime("%H:%M")


def fmt_dur(minutes: float) -> str:
    if minutes < 1:
        return "moins d'1 min"
    if minutes < 90:
        return f"{round(minutes)} min"
    h, m = divmod(round(minutes), 60)
    return f"{h} h {m:02d}"


def span_min(run: list) -> float:
    return (run[-1]["dt"] - run[0]["dt"]).total_seconds() / 60.0


def split_runs(rows: list) -> list:
    """Regroupe des lignes d'éphéméride en plages continues."""
    runs = []
    for r in rows:
        if runs and r["dt"] - runs[-1][-1]["dt"] <= datetime.timedelta(minutes=EPH_STEP_MIN):
            runs[-1].append(r)
        else:
            runs.append([r])
    return runs


def tycho_advice(mag: float, run: list, cfg: dict) -> dict:
    """
    Conseils de pose pour un empilement synthétique (Tycho).

    Pose unitaire : l'objet ne doit pas filer de plus de max_trail_fwhm × FWHM
      pendant une pose, t ≤ 60 × max_trail_fwhm × fwhm_arcsec / vitesse("/min)
      (soit 30 × FWHM / v pour une demi-FWHM), plafonné à max_sub_exposure_s
      et arrondi vers le bas à un palier de sub_exposure_steps.
    Temps cumulé par mesure : ref_stack_min pour ref_mag, puis un facteur
      10^(0,8 × Δmag) (fond de ciel dominant : SNR ∝ √t), arrondi à la minute
      supérieure. Il ne dépend pas de la pose unitaire : le nombre de poses
      s'en déduit (10 min = 20 × 30 s ou 10 × 60 s).
    Durée de session : n_measures mesures, avec un plancher min_session_min.
    """
    rate      = max(r["rate"] for r in run)
    max_trail = cfg["max_trail_fwhm"] * cfg["fwhm_arcsec"]
    t_trail   = 60.0 * max_trail / rate if rate > 0 else float("inf")
    t_max     = min(t_trail, cfg["max_sub_exposure_s"])
    steps     = sorted(cfg["sub_exposure_steps"])
    sub       = max([t for t in steps if t <= t_max] or steps[:1])

    stack_min   = max(1, math.ceil(cfg["ref_stack_min"] * 10 ** (0.8 * (mag - cfg["ref_mag"]))))
    n_sub       = math.ceil(stack_min * 60.0 / sub)
    session_min = max(cfg["n_measures"] * stack_min, cfg["min_session_min"])
    window_min  = span_min(run)

    warning = None
    if stack_min > window_min:
        warning = (f"une seule mesure demande {fmt_dur(stack_min)} de pose : "
                   f"hors de portée sur cette fenêtre ({fmt_dur(window_min)})")
    elif session_min > window_min:
        n_fit = int(window_min // stack_min)
        warning = (f"fenêtre de {fmt_dur(window_min)} : de quoi faire {n_fit} mesure"
                   f"{'s' if n_fit > 1 else ''} sur {cfg['n_measures']}")

    return dict(sub=sub, t_trail=t_trail, max_trail=max_trail,
                trail_limited=t_trail < cfg["max_sub_exposure_s"],
                n_sub=n_sub, stack_min=stack_min, session_min=session_min,
                window_min=window_min, warning=warning)


def moon_impact(run: list, waxing: bool) -> dict:
    """Gêne de la Lune pendant la plage : nulle, faible, modérée ou forte."""
    illum = sum(r["moon_phase"] for r in run) / len(run)
    dist  = min(r["moon_dist"] for r in run)
    up    = [r for r in run if r["moon_alt"] > 0]

    if not up:
        level, presence = "nulle", "Couchée pendant toute la fenêtre"
    else:
        if len(up) == len(run):
            presence = f"Levée pendant toute la fenêtre (jusqu'à {max(r['moon_alt'] for r in up)}° de haut)"
        elif up[0] is run[0]:
            presence = f"Levée jusqu'à {hm(up[-1]['dt'])} UTC"
        elif up[-1] is run[-1]:
            presence = f"Levée à partir de {hm(up[0]['dt'])} UTC"
        else:
            presence = f"Levée de {hm(up[0]['dt'])} à {hm(up[-1]['dt'])} UTC"
        if illum < 0.25:
            level = "faible"
        elif dist < 30 or (illum >= 0.75 and dist < 60):
            level = "forte"
        elif illum >= 0.5 or dist < 60:
            level = "modérée"
        else:
            level = "faible"

    if illum < 0.03:
        emoji = "🌑"
    elif illum > 0.97:
        emoji = "🌕"
    else:
        emoji = ("🌒🌓🌔" if waxing else "🌘🌗🌖")[0 if illum < 0.35 else 1 if illum < 0.65 else 2]

    return dict(illum=illum, dist=dist, level=level, presence=presence, emoji=emoji)


def sexa(text: str) -> float:
    """« 11 23 03.0 » ou « -03 50 12 » → valeur décimale."""
    a, b, c = text.split()
    value = abs(float(a)) + float(b) / 60.0 + float(c) / 3600.0
    return -value if text.strip().startswith("-") else value


def meridian_flip(run: list, windows: list, cfg: dict):
    """
    Passage de l'objet au méridien (angle horaire nul, culmination supérieure)
    pendant la fenêtre d'observation : c'est le moment où une monture
    équatoriale allemande doit se retourner. Renvoie {dt, alt} ou None.
    """
    lat, lon = cfg["obs_lat"], cfg["obs_lon"]
    js, je = julian_day(run[0]["dt"]), julian_day(run[-1]["dt"])
    for s, e in windows or []:
        if s <= je and e >= js:   # fenêtre calculée au pas de 10 min, plus précise
            js, je = s, e
            break

    row = run[len(run) // 2]
    for _ in range(2):   # 2e tour avec la position de la ligne la plus proche du passage
        ha = (gmst_deg(js) + lon - sexa(row["ra"]) * 15.0 + 180.0) % 360.0 - 180.0
        jt = js + ((-ha) % 360.0) / 360.98564736629
        row = min(run, key=lambda r: abs(julian_day(r["dt"]) - jt))
    if jt > je:
        return None

    dt = jd_to_datetime(jt) + datetime.timedelta(seconds=30)
    return dict(dt=dt.replace(second=0, microsecond=0),
                alt=altitude(sexa(row["ra"]), sexa(row["dec"]), jt, lat, lon))


def best_slot(run: list, need_min: float, flip_dt=None) -> list:
    """
    Plage de durée ≥ need_min la mieux placée : objet le plus haut possible,
    en évitant les moments où la Lune est levée et, si c'est faisable, sans
    retournement au méridien au milieu de la série.
    """
    n = min(len(run), max(2, math.ceil(need_min / EPH_STEP_MIN) + 1))

    def score(i):
        return sum(r["alt"] - (25.0 * r["moon_phase"] if r["moon_alt"] > 0 else 0.0)
                   for r in run[i:i + n])

    starts = range(len(run) - n + 1)
    if flip_dt:
        one_side = [i for i in starts
                    if not run[i]["dt"] < flip_dt < run[i + n - 1]["dt"]]
        starts = one_side or starts
    i = max(starts, key=score)
    return run[i:i + n]


def observing_plan(obj: dict, rows: list, now: datetime.datetime, cfg: dict):
    """
    Plan d'observation tiré des éphémérides MPC, ou None s'il n'y a aucune
    ligne exploitable (service indisponible, objet jamais observable de nuit).
    """
    rows  = [r for r in rows if r["dt"] >= now - datetime.timedelta(minutes=EPH_STEP_MIN)]
    night = [r for r in rows
             if r["sun_alt"] < cfg["max_sun_alt"] and r["alt"] >= cfg["min_alt_obj"]]
    if not night:
        return None

    runs = split_runs(night)
    # Plage retenue pour les conseils : la première assez longue pour une session
    run  = next((x for x in runs if span_min(x) >= cfg["min_session_min"]), runs[0])
    ty   = tycho_advice(obj["mag"], run, cfg)
    flip = meridian_flip(run, obj.get("windows"), cfg)
    slot = best_slot(run, ty["session_min"], flip and flip["dt"])

    return dict(runs=runs, run=run, tycho=ty, flip=flip, slot=slot,
                moon=moon_impact(run, waxing=rows[-1]["moon_phase"] >= rows[0]["moon_phase"]),
                rate_start=run[0]["rate"], rate_end=run[-1]["rate"],
                rate_max=max(r["rate"] for r in run),
                pa=run[len(run) // 2]["pa"])


def compass(pa: float) -> str:
    """Direction du déplacement (P.A. compté du nord vers l'est)."""
    return ("le nord", "le nord-est", "l'est", "le sud-est", "le sud", "le sud-ouest",
            "l'ouest", "le nord-ouest")[int((pa % 360 + 22.5) // 45) % 8]


def fmt_rate(rate: float) -> str:
    return f"{rate:.2f}" if rate < 100 else f"{rate:.1f}"


def eph_table(runs: list, flip=None) -> str:
    """
    Tableau d'éphémérides à largeur fixe (41 colonnes) pour un bloc de code,
    avec un repère à l'heure du retournement au méridien s'il y en a un.
    """
    step   = datetime.timedelta(minutes=EPH_STEP_MIN)
    marker = flip and f"{hm(flip['dt'])} ↔ méridien (retournement)"
    lines = ["UTC   RA (J2000) Dec       Alt \"/min   PA"]
    last_date = None
    for k, run in enumerate(runs):
        for r in run:
            d = r["dt"].date()
            if d != last_date:
                lines.append(f"── {d.isoformat()} ──")
                last_date = d
            elif r is run[0] and k:
                lines.append("···")
            if marker and r["dt"] - step <= flip["dt"] < r["dt"]:
                lines.append(marker)
                marker = None
            lines.append(f"{hm(r['dt'])} {r['ra']:<10} {r['dec']:<9} {r['alt']:>2d}° "
                         f"{fmt_rate(r['rate']):>5} {r['pa']:>3.0f}°")
        if marker and run[-1]["dt"] <= flip["dt"] <= run[-1]["dt"] + step:
            lines.append(marker)
            marker = None
    return "\n".join(lines)


def sub_detail(plan: dict) -> str:
    """Justification de la pose unitaire : filé obtenu, et ce qui la limite."""
    ty    = plan["tycho"]
    trail = f"filé de {ty['sub'] / 60.0 * plan['rate_max']:.1f}\""
    if ty["trail_limited"]:
        return f"{trail} ; limite de {ty['max_trail']:g}\" atteinte en {ty['t_trail']:.0f} s"
    return f"{trail} ; pose plafonnée"


def plan_texts(plan: dict, cfg: dict) -> dict:
    """Phrases du plan d'observation, communes à la console et à Discord."""
    ty, moon, slot = plan["tycho"], plan["moon"], plan["slot"]

    if fmt_rate(plan["rate_start"]) == fmt_rate(plan["rate_end"]):
        rate = f"{fmt_rate(plan['rate_start'])} \"/min"
    else:
        rate = f"{fmt_rate(plan['rate_start'])} → {fmt_rate(plan['rate_end'])} \"/min"
    motion = (f"{rate}, P.A. {plan['pa']:.0f}° (vers {compass(plan['pa'])}), "
              f"soit {plan['rate_max']:.1f}′ par heure")

    moon_txt = (f"{moon['emoji']} Éclairée à {moon['illum'] * 100:.0f} %, "
                f"à {moon['dist']}° de l'objet. {moon['presence']} : incidence {moon['level']}")

    sub = f"pose unitaire {ty['sub']} s ({sub_detail(plan)})"
    poses = (f"{sub} ; {ty['n_sub']} × {ty['sub']} s par mesure "
             f"({fmt_dur(ty['stack_min'])} empilées) ; durée minimale {fmt_dur(ty['session_min'])} "
             f"pour {cfg['n_measures']} mesures")

    s, e = slot[0], slot[-1]
    slot_txt = (f"{hm(s['dt'])} → {hm(e['dt'])} UTC, altitude {s['alt']}° → {e['alt']}°, "
                f"Lune {'levée' if any(r['moon_alt'] > 0 for r in slot) else 'couchée'}")

    flip, flip_txt, flip_note = plan["flip"], None, None
    if flip:
        flip_txt = f"{hm(flip['dt'])} UTC, objet à {flip['alt']:.0f}° de haut"
        if s["dt"] < flip["dt"] < e["dt"]:
            flip_note = "⚠️ Tombe pendant le meilleur créneau"
        elif e["dt"] <= flip["dt"]:
            flip_note = "Le meilleur créneau se termine avant"
        else:
            flip_note = "Le meilleur créneau commence après"

    return dict(rate=rate, motion=motion, moon=moon_txt, poses=poses, slot=slot_txt,
                flip=flip_txt, flip_note=flip_note)


# ═══════════════════════════════════════════════════════════════════════════
# État persistant
# ═══════════════════════════════════════════════════════════════════════════
#
#   seen       : désignations présentes sur la PCCP au passage précédent
#   notified   : désignations déjà annoncées (et toujours sur la PCCP)
#   last_check : date du dernier passage (None = premier lancement)
#
# Un objet est annoncé une seule fois, au premier passage où il est
# observable. Tant qu'il ne l'est pas, ou si l'envoi Discord échoue,
# il reste hors de « notified » et il est réévalué au passage suivant.

def load_state() -> dict:
    state = {}
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE) as f:
                state = json.load(f)
        except Exception as e:
            print(f"[WARN] state.json illisible, repart de zéro : {e}", file=sys.stderr)
    if "known" in state and "notified" not in state:
        # Ancien format {"known": [...]} : tous les objets connus sont tenus
        # pour déjà annoncés, afin de ne pas les republier sur Discord.
        known = state.pop("known")
        state["seen"], state["notified"] = list(known), list(known)
    state.setdefault("seen", [])
    state.setdefault("notified", [])
    state.setdefault("last_check", None)
    return state


def acquire_lock():
    """
    Verrou exclusif pour la durée d'un passage : deux exécutions simultanées
    annonceraient le même objet deux fois. Renvoie le fichier verrou (à fermer
    en fin de passage), ou None si un autre passage est en cours.
    """
    lock = open(STATE_FILE + ".lock", "w")
    if fcntl:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            lock.close()
            return None
    return lock


def save_state(s: dict):
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(s, f, indent=2)
    os.replace(tmp, STATE_FILE)   # écriture atomique : jamais de state.json tronqué


# ═══════════════════════════════════════════════════════════════════════════
# Notifications macOS
# ═══════════════════════════════════════════════════════════════════════════

def notify_macos(title: str, body: str, subtitle: str = "", sound: str = "Glass"):
    """Envoie une notification Notification Center via osascript."""
    if platform.system() != "Darwin":
        return
    # Les textes sont passés en arguments (argv), jamais insérés dans le code
    # AppleScript : une désignation contenant un guillemet ne peut rien exécuter.
    script, args = "display notification (item 1 of argv) with title (item 2 of argv)", [body, title]
    for clause, value in (("subtitle", subtitle), ("sound name", sound)):
        if value:
            args.append(value)
            script += f" {clause} (item {len(args)} of argv)"
    try:
        subprocess.run(["osascript", "-e", "on run argv", "-e", script, "-e", "end run", *args],
                       check=False, capture_output=True, timeout=5)
    except Exception as e:
        print(f"[WARN] Notification macOS : {e}", file=sys.stderr)


# ═══════════════════════════════════════════════════════════════════════════
# Notification Discord (webhook)
# ═══════════════════════════════════════════════════════════════════════════

DISCORD_LIMITS = dict(title=256, description=4096, field_name=256,
                      field_value=1024, fields=25, total=6000)


def clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1] + "…"


def discord_time(dt: datetime.datetime) -> str:
    """Heure affichée par Discord dans le fuseau de chaque lecteur."""
    return f"<t:{int(dt.replace(tzinfo=datetime.timezone.utc).timestamp())}:t>"


def jd_to_datetime(jd: float) -> datetime.datetime:
    return datetime.datetime(1970, 1, 1) + datetime.timedelta(days=jd - 2440587.5)


def build_embeds(obj: dict, cfg: dict, time_str: str, test: bool = False) -> list:
    """
    Embeds Discord d'un objet (complété par evaluate(), et par observing_plan()
    dans obj["plan"] si les éphémérides sont disponibles) : l'alerte, puis le
    tableau d'éphémérides.
    """
    site  = str(cfg.get("obs_code", "")).strip() or "R85"
    color = 0x00FF00 if obj["obs_now"] else 0xFFAA00   # vert / orange
    emoji = "🟢" if obj["obs_now"] else "🟡"
    plan  = obj.get("plan")

    window = obj.get("window", "—")
    if obj.get("windows"):
        window += "\nHeure locale : " + " | ".join(
            f"{discord_time(jd_to_datetime(s))} → {discord_time(jd_to_datetime(e))}"
            for s, e in obj["windows"])

    fields = [
        # Bloc de code : un clic (ou un appui long sur mobile) copie la désignation
        {"name": "Désignation temporaire", "value": f"```\n{obj['desig']}\n```", "inline": False},
        {"name": "Score PCCP",    "value": f"{obj['score']}%",         "inline": True},
        {"name": "Magnitude",     "value": f"{obj['mag']:.1f}",         "inline": True},
        {"name": "Découverte",    "value": obj["disc"],                  "inline": True},
        {"name": "Observations",  "value": f"{obj.get('nobs', '?')} (arc {obj.get('arc', '?')} j)", "inline": True},
        {"name": "RA / Dec",
         "value": f"RA {format_ra(obj['ra_h'])}  |  Dec {obj['dec_d']:+.2f}°",
         "inline": False},
        {"name": "Altitude (maintenant)",
         "value": f"{obj['alt_now']:.1f}°  (max 24h : {obj['max_alt']:.1f}°)",
         "inline": False},
        {"name": "Fenêtre d'observation",
         "value": window,
         "inline": False},
    ]

    if plan:
        ty, moon, slot = plan["tycho"], plan["moon"], plan["slot"]
        txt = plan_texts(plan, cfg)

        fields.append({"name": f"Déplacement vu de {site}", "inline": False,
                       "value": (f"**{txt['rate']}** · P.A. **{plan['pa']:.0f}°** (vers {compass(plan['pa'])})\n"
                                 f"Soit {plan['rate_max']:.1f}′ par heure")})

        fields.append({"name": "Lune", "inline": False,
                       "value": (f"{moon['emoji']} Éclairée à {moon['illum'] * 100:.0f} %, "
                                 f"à {moon['dist']}° de l'objet\n"
                                 f"{moon['presence']} → incidence **{moon['level']}**")})

        poses = [f"Pose unitaire : **{ty['sub']} s** ({sub_detail(plan)})",
                 f"Par mesure : **{ty['n_sub']} × {ty['sub']} s**, "
                 f"soit {fmt_dur(ty['stack_min'])} empilées",
                 f"Durée minimale : **{fmt_dur(ty['session_min'])}** ({cfg['n_measures']} mesures)"]
        if ty["warning"]:
            poses.append(f"⚠️ {ty['warning'][0].upper()}{ty['warning'][1:]}")
        fields.append({"name": "Poses conseillées (Tycho)", "inline": False,
                       "value": "\n".join(poses)})

        s, e = slot[0], slot[-1]
        fields.append({"name": f"Meilleur créneau ({fmt_dur(span_min(slot))})", "inline": False,
                       "value": (f"**{hm(s['dt'])} → {hm(e['dt'])} UTC** "
                                 f"({discord_time(s['dt'])} → {discord_time(e['dt'])} heure locale)\n"
                                 f"Objet au plus haut : {s['alt']}° → {e['alt']}° · Lune "
                                 f"{'levée' if any(r['moon_alt'] > 0 for r in slot) else 'couchée'}")})

        flip = plan["flip"]
        if flip:
            fields.append({"name": "Retournement au méridien", "inline": False,
                           "value": (f"**{hm(flip['dt'])} UTC** ({discord_time(flip['dt'])} heure locale)"
                                     f" · objet à {flip['alt']:.0f}° de haut\n{txt['flip_note']}")})
    elif cfg.get("ephemerides", True):
        fields.append({"name": "Éphémérides", "inline": False,
                       "value": "Pas d'éphémérides exploitables pour cette nuit — "
                                f"voir la [page PCCP]({PCCP_PAGE})."})

    for f in fields:
        f["value"] = clip(f["value"], DISCORD_LIMITS["field_value"])

    embeds = [{
        "title":       clip(f"{'🧪 TEST — ' if test else ''}{emoji} {obj['desig']} — Nouvelle comète possible PCCP",
                            DISCORD_LIMITS["title"]),
        "description": (f"**Observable maintenant** depuis {site} !" if obj["obs_now"]
                        else f"Observable ce soir depuis {site}"),
        "color":       color,
        "fields":      fields,
        "footer":      {"text": f"PCCP Watch R85 — Antibes | {time_str}"},
        "url":         PCCP_PAGE,
    }]

    if plan:
        runs = plan["runs"]
        table = eph_table(runs, plan["flip"])
        if len(table) > 3800:   # nuit très longue : une ligne par heure suffit
            table = eph_table([[r for r in run if r["dt"].minute == 0] or run[:1] for run in runs])
        embeds.append({
            "title":       f"📋 Éphémérides {site} — {obj['desig']}",
            "description": clip(f"Nuit, objet à plus de {cfg['min_alt_obj']:g}° · positions "
                                f"topocentriques J2000, heures UTC\n```\n{table}\n```",
                                DISCORD_LIMITS["description"]),
            "color":       color,
            "footer":      {"text": "Source : Minor Planet Center"},
            "url":         f"{MPC_EPH_URL}?{eph_query(cfg, [obj['desig']])}",
        })
    return embeds


def post_webhook(url: str, payload: dict, retry: bool = True) -> bool:
    """Poste un message sur le webhook ; True si Discord l'a accepté."""
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            if r.status in (200, 204):
                return True
            print(f"[WARN] Discord webhook réponse inattendue : {r.status}", file=sys.stderr)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:300]
        if e.code == 429 and retry:   # limite de débit : on attend, puis un seul nouvel essai
            try:
                wait = float(json.loads(body).get("retry_after", 1))
            except Exception:
                wait = 1.0
            time.sleep(min(wait, 10.0) + 0.2)
            return post_webhook(url, payload, retry=False)
        print(f"[ERROR] Discord webhook : HTTP {e.code} {body}", file=sys.stderr)
    except Exception as e:
        print(f"[ERROR] Discord webhook : {e}", file=sys.stderr)
    return False


def notify_discord(cfg: dict, objects_info: list, time_str: str, test: bool = False) -> set:
    """
    Publie un message par objet (alerte + éphémérides) via le webhook.
    Renvoie les désignations effectivement publiées.
    """
    webhook_url = cfg.get("discord_webhook_url", "").strip()
    if not webhook_url:
        print("[WARN] discord_webhook_url non défini dans config.json", file=sys.stderr)
        return set()

    mention = cfg.get("discord_mention", "")
    sent = set()
    for i, obj in enumerate(objects_info):
        payload = {"embeds": build_embeds(obj, cfg, time_str, test)}
        if mention and i == 0 and not test:
            payload["content"] = mention
        if i:
            time.sleep(1)   # reste sous la limite de débit des webhooks
        if post_webhook(webhook_url, payload):
            sent.add(obj["desig"])
    return sent


def announce(cfg: dict, objs: list, time_str: str) -> set:
    """Envoie les alertes ; renvoie les désignations effectivement annoncées."""
    desigs   = [o["desig"] for o in objs]
    count    = len(desigs)
    plural_e = "s" if count > 1 else ""

    if cfg.get("macos_notify", True):
        notify_macos(
            title    = f"🔭 Nouvelle{plural_e} comète{plural_e} PCCP — R85",
            subtitle = f"{count} objet{plural_e} observable{plural_e} depuis Antibes",
            body     = ", ".join(desigs),
            sound    = cfg.get("macos_sound", "Glass"),
        )

    if cfg.get("discord_enabled", False):
        return notify_discord(cfg, objs, time_str)
    return set(desigs)


# ═══════════════════════════════════════════════════════════════════════════
# Main
# ═══════════════════════════════════════════════════════════════════════════

def object_lines(o: dict, is_new: bool, cfg: dict) -> list:
    """Bloc texte détaillé d'un objet pour le rapport console."""
    lines = [
        f"\n• Désignation : {o['desig']}"
        + ("" if is_new else "  (déjà sur la PCCP, pas encore annoncé)"),
        f"  Score PCCP   : {o['score']}%",
        f"  Découverte   : {o['disc']}",
        f"  Mise à jour  : {o['updated']}",
        f"  Position     : RA {format_ra(o['ra_h'])}  Dec {o['dec_d']:+.2f}°",
        f"  Magnitude    : {o['mag']:.1f}",
        f"  Observations : {o.get('nobs', '?')}  (arc : {o.get('arc', '?')} j)",
        f"  Altitude now : {o['alt_now']:.1f}°  (max 24h : {o['max_alt']:.1f}°)",
    ]
    if o["obs_now"]:
        lines.append(f"  🟢 OBSERVABLE MAINTENANT depuis R85 ! → {o['window']}")
    elif o["observable"]:
        lines.append(f"  🟡 Observable ce soir → {o['window']}")
    if o.get("plan"):
        txt, warning = plan_texts(o["plan"], cfg), o["plan"]["tycho"]["warning"]
        lines += [f"  Déplacement  : {txt['motion']}",
                  f"  Lune         : {txt['moon']}",
                  f"  Poses Tycho  : {txt['poses']}"]
        if warning:
            lines.append(f"  ⚠️  {warning}")
        lines.append(f"  Meilleur créneau : {txt['slot']}")
        if txt["flip"]:
            lines.append(f"  Méridien     : retournement à {txt['flip']}")
    if not o["observable"]:
        lines.append(f"  🔴 Non observable : {', '.join(o['reasons'])}"
                     " — sera annoncé s'il le devient")
    return lines


def main():
    lock = acquire_lock()
    if lock is None:
        print("Un autre passage est déjà en cours : celui-ci est abandonné.")
        return
    try:
        check()
    finally:
        lock.close()


def check():
    cfg = load_config()

    max_sun = cfg["max_sun_alt"]

    now      = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    jd_now   = julian_day(now)
    s_alt    = sun_alt(jd_now, cfg["obs_lat"], cfg["obs_lon"])
    is_night = s_alt < max_sun
    time_str = now.strftime("%Y-%m-%d %H:%M UTC")

    night_label = ("nuit astronomique" if s_alt < -18
                   else "nuit nautique" if is_night
                   else "crépuscule/jour")

    # ── Récupération PCCP ───────────────────────────────────────────────
    objects = fetch_pccp()
    if objects is None:
        print(f"[{time_str}] Aucun objet récupéré (erreur réseau ?).")
        return

    state = load_state()
    if not objects:
        # PCCP vide : on note seulement le passage. Ainsi un premier lancement
        # sur une PCCP vide compte, et les objets suivants seront bien annoncés.
        print(f"[{time_str}] La PCCP est vide.")
        state["last_check"] = time_str
        save_state(state)
        return

    # ── Objets à évaluer ────────────────────────────────────────────────
    first_run  = state["last_check"] is None
    current    = {o["desig"] for o in objects}
    new_desigs = current - set(state["seen"])
    notified   = set(state["notified"]) & current   # oublie les objets sortis de la PCCP

    # Tout objet pas encore annoncé est réévalué : nouveau, resté non
    # observable jusqu'ici, ou dont l'envoi a échoué au passage précédent.
    pending  = [evaluate(o, jd_now, is_night, cfg)
                for o in objects if o["desig"] not in notified]
    to_alert = [o for o in pending if o["observable"]]

    # Plan d'observation (éphémérides MPC) des objets à annoncer. Sans réponse
    # du MPC, l'alerte part quand même, sans ce complément.
    if to_alert and not first_run and cfg.get("ephemerides", True):
        eph = fetch_ephemerides(cfg, [o["desig"] for o in to_alert])
        for o in to_alert:
            o["plan"] = observing_plan(o, eph.get(o["desig"], []), now, cfg)

    # ── Rapport texte ────────────────────────────────────────────────────
    lines = [
        f"🔭 PCCP Comet Watch R85 | {time_str}",
        f"☀️  Soleil : {s_alt:.1f}° ({night_label})",
        f"📋 Total PCCP : {len(objects)} objet(s) | 🆕 Nouveaux : {len(new_desigs)}",
        "",
    ]

    if first_run:
        lines.append("📋 Liste initiale (premier lancement) :")
        for o in pending:
            ico = "🟢" if o["obs_now"] else "🟡" if o["observable"] else "🔴"
            nobs_str = f"  nobs={o['nobs']}" if o.get("nobs") is not None else ""
            lines.append(f"  {ico} {o['desig']}  mag={o['mag']:.1f}  alt={o['alt_now']:.1f}°{nobs_str}")
        lines.append("\n✅ État initial enregistré, sans alerte. "
                     "Les objets 🔴 seront annoncés s'ils deviennent observables.")
        # Pas d'alerte au premier lancement : les objets observables sont
        # tenus pour connus, les autres restent en attente.
        notified |= {o["desig"] for o in to_alert}
        to_alert = []
    else:
        shown   = [o for o in pending if o["observable"] or o["desig"] in new_desigs]
        waiting = [o["desig"] for o in pending
                   if not o["observable"] and o["desig"] not in new_desigs]
        if shown:
            lines += ["═" * 50, "🆕 NOUVEAUX OBJETS / DEVENUS OBSERVABLES", "═" * 50]
            for o in shown:
                lines += object_lines(o, o["desig"] in new_desigs, cfg)
            lines += ["", f"🔗 {PCCP_PAGE}"]
        else:
            lines.append("✓ Aucun nouvel objet depuis la dernière vérification.")
        if waiting:
            lines.append(f"⏳ En attente (pas encore observables) : {', '.join(waiting)}")

    print("\n".join(lines))

    # ── Notifications ────────────────────────────────────────────────────
    if to_alert:
        sent = announce(cfg, to_alert, time_str)
        notified |= sent
        failed = [o["desig"] for o in to_alert if o["desig"] not in sent]
        if failed:
            print(f"[WARN] Non annoncé(s) : {', '.join(failed)} — nouvel essai au prochain passage",
                  file=sys.stderr)

    # L'état n'est enregistré qu'après l'envoi : un objet n'entre dans
    # « notified » que s'il a réellement été annoncé.
    state["seen"]       = sorted(current)
    state["notified"]   = sorted(notified)
    state["last_check"] = time_str
    save_state(state)


def render_embeds(embeds: list) -> str:
    """Rendu texte d'un message Discord, pour l'aperçu en console."""
    out = []
    for e in embeds:
        out += ["┌" + "─" * 60, f"│ {e['title']}", "│"]
        out += [f"│ {l}" for l in e.get("description", "").splitlines()]
        for f in e.get("fields", []):
            out += ["│", f"│ ▸ {f['name']}"] + [f"│   {l}" for l in f["value"].splitlines()]
        out += ["│", f"│ {e['footer']['text']}", "└" + "─" * 60]
    size = sum(len(e["title"]) + len(e.get("description", "")) + len(e["footer"]["text"])
               + sum(len(f["name"]) + len(f["value"]) for f in e.get("fields", []))
               for e in embeds)
    out.append(f"{size} caractères sur {DISCORD_LIMITS['total']} autorisés par message")
    return "\n".join(out)


def preview(desig: str, send: bool):
    """
    Affiche le message Discord qui serait publié pour un objet de la PCCP,
    sans toucher à state.json. Avec send=True, le publie comme message de test.
    """
    cfg      = load_config()
    now      = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    jd_now   = julian_day(now)
    is_night = sun_alt(jd_now, cfg["obs_lat"], cfg["obs_lon"]) < cfg["max_sun_alt"]
    time_str = now.strftime("%Y-%m-%d %H:%M UTC")

    objects = {o["desig"]: o for o in fetch_pccp() or []}
    if desig not in objects:
        sys.exit(f"{desig} n'est pas sur la PCCP. Objets actuels : {', '.join(objects) or 'aucun'}")

    o = evaluate(objects[desig], jd_now, is_night, cfg)
    if cfg.get("ephemerides", True):
        o["plan"] = observing_plan(o, fetch_ephemerides(cfg, [desig]).get(desig, []), now, cfg)
    if not o["observable"]:
        print(f"ℹ️  {desig} ne serait pas annoncé : {', '.join(o['reasons'])}\n")

    print(render_embeds(build_embeds(o, cfg, time_str, test=True)))
    if send:
        ok = notify_discord(cfg, [o], time_str, test=True)
        print("✅ Message de test publié sur Discord." if ok else "❌ Échec de l'envoi sur Discord.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Surveillance de la PCCP du MPC.")
    parser.add_argument("--preview", metavar="DESIGNATION",
                        help="affiche le message Discord d'un objet de la PCCP, sans rien publier")
    parser.add_argument("--send", action="store_true",
                        help="avec --preview : publie aussi ce message sur Discord, marqué TEST")
    args = parser.parse_args()
    if args.send and not args.preview:
        parser.error("--send s'utilise avec --preview")
    if args.preview:
        preview(args.preview, args.send)
    else:
        main()
