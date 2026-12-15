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
import sys
import subprocess
import platform

# ─── Fichiers ──────────────────────────────────────────────────────────────
SCRIPT_DIR  = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(SCRIPT_DIR, "config.json")
STATE_FILE  = os.path.join(SCRIPT_DIR, "state.json")
PCCP_URL    = "https://data.minorplanetcenter.net/iau/NEO/pccp.txt"
PCCP_PAGE   = "https://data.minorplanetcenter.net/iau/NEO/pccp_tabular.html"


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
            print(f"[WARN] Erreur lecture config.json : {e}", file=sys.stderr)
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
    l'objet complétée de : alt_now, max_alt, obs_now, observable, window, reasons.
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
            "reasons":    reasons}


# ═══════════════════════════════════════════════════════════════════════════
# Parsing PCCP
# ═══════════════════════════════════════════════════════════════════════════

def fetch_pccp() -> list:
    """Télécharge et parse pccp.txt du MPC."""
    try:
        req = urllib.request.Request(PCCP_URL,
                                     headers={"User-Agent": "CometWatch-R85/1.1"})
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read().decode("utf-8", errors="replace")
    except Exception as e:
        print(f"[ERROR] Impossible de récupérer pccp.txt : {e}", file=sys.stderr)
        return []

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
    return objects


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
    parts = [f'display notification "{body}"', f'with title "{title}"']
    if subtitle:
        parts.append(f'subtitle "{subtitle}"')
    if sound:
        parts.append(f'sound name "{sound}"')
    try:
        subprocess.run(["osascript", "-e", " ".join(parts)],
                       check=False, capture_output=True, timeout=5)
    except Exception as e:
        print(f"[WARN] Notification macOS : {e}", file=sys.stderr)


# ═══════════════════════════════════════════════════════════════════════════
# Notification Discord (webhook)
# ═══════════════════════════════════════════════════════════════════════════

def notify_discord(cfg: dict, objects_info: list, time_str: str) -> set:
    """
    Envoie un message embed Discord via webhook.
    objects_info : objets complétés par evaluate()
    Renvoie les désignations effectivement publiées.
    """
    webhook_url = cfg.get("discord_webhook_url", "").strip()
    if not webhook_url:
        print("[WARN] discord_webhook_url non défini dans config.json", file=sys.stderr)
        return set()

    mention = cfg.get("discord_mention", "")

    # ── Construction des embeds (un par objet) ─────────────────────────
    embeds = []
    for obj in objects_info:
        status_emoji = "🟢" if obj["obs_now"] else "🟡"
        color = 0x00FF00 if obj["obs_now"] else 0xFFAA00   # vert / orange

        fields = [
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
             "value": obj.get("window", "—"),
             "inline": False},
        ]

        embeds.append({
            "title":       f"{status_emoji} {obj['desig']} — Nouvelle comète possible PCCP",
            "description": (f"**Observable maintenant** depuis R85 !" if obj["obs_now"]
                            else f"Observable ce soir depuis R85"),
            "color":       color,
            "fields":      fields,
            "footer":      {"text": f"PCCP Watch R85 — Antibes | {time_str}"},
            "url":         PCCP_PAGE,
        })

    # Discord limite à 10 embeds par message
    sent = set()
    for i in range(0, len(embeds), 10):
        payload = {"embeds": embeds[i:i+10]}
        if mention and i == 0:
            payload["content"] = mention
        data = json.dumps(payload).encode("utf-8")
        try:
            req = urllib.request.Request(
                webhook_url,
                data=data,
                headers={"Content-Type": "application/json",
                         "User-Agent": "CometWatch-R85/1.1"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=10) as r:
                if r.status in (200, 204):
                    sent |= {o["desig"] for o in objects_info[i:i+10]}
                else:
                    print(f"[WARN] Discord webhook réponse inattendue : {r.status}",
                          file=sys.stderr)
        except Exception as e:
            print(f"[ERROR] Discord webhook : {e}", file=sys.stderr)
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

def object_lines(o: dict, is_new: bool) -> list:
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
    else:
        lines.append(f"  🔴 Non observable : {', '.join(o['reasons'])}"
                     " — sera annoncé s'il le devient")
    return lines


def main():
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
    if not objects:
        print(f"[{time_str}] Aucun objet récupéré (erreur réseau ?).")
        return

    # ── Objets à évaluer ────────────────────────────────────────────────
    state      = load_state()
    first_run  = state["last_check"] is None
    current    = {o["desig"] for o in objects}
    new_desigs = current - set(state["seen"])
    notified   = set(state["notified"]) & current   # oublie les objets sortis de la PCCP

    # Tout objet pas encore annoncé est réévalué : nouveau, resté non
    # observable jusqu'ici, ou dont l'envoi a échoué au passage précédent.
    pending  = [evaluate(o, jd_now, is_night, cfg)
                for o in objects if o["desig"] not in notified]
    to_alert = [o for o in pending if o["observable"]]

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
                lines += object_lines(o, o["desig"] in new_desigs)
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


if __name__ == "__main__":
    main()
