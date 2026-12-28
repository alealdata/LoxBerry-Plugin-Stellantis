# -*- coding: utf-8 -*-
"""Diagnosis package for support: status, selected settings and the log as ZIP, without personal data.

Two safety nets: only listed settings / values are included at all, and every text is cleaned
(VIN, names, e-mail, addresses, coordinates, tokens, IP addresses). Lines about trips and places are left out."""
import json
import os
import platform
import re
import sys
import tempfile
import time
import zipfile

import clouds
import outages
import setupcheck
import stellantis_core as core

CONFIG_KEYS = ("poll_interval", "remote_commands", "mqtt_live_updates", "battery_values_correction", "loglevel", "geocode",
               "udp_enabled", "udp_port", "udp_cmd_enabled", "udp_cmd_port", "mqtt_udp_port", "mqtt_enabled",
               "mqtt_gw_udp_port", "text_http_enabled", "use_vehicle_names", "api_daily_budget", "logbook", "logbook_interval",
               "logbook_stop_minutes", "eco_poll", "defer_minutes", "ha_sync", "ha_sync_channel", "backup_target_kind",
               "notify_login", "notify_server_down", "notify_server_up", "notify_server_minutes")
VALUE_KEYS = ("battery", "autonomy", "charging", "plugged", "charging_status", "charging_mode", "charge_limit_setting", "engine",
              "moving", "doors_locked", "preconditioning", "online", "data_age_min", "updated", "privacy", "fuel")
DROP = re.compile(r"Fahrtenbuch|Ankunft|Abfahrt|Adress|Geocod|Standort|\bOrte?\b|Parkplatz|Payload|Letzte Ladung|Ladung beendet", re.I)
LOG_BYTES = 600000


def secrets(cfg, state):
    """[(personal text, replacement)], longest first."""
    out = {}

    def put(v, repl):
        v = str(v if v is not None else "").strip()
        if len(v) >= 3 and not v.isdigit() or len(v) >= 6:
            out.setdefault(v, repl)

    vins = [v.get("vin") for v in state.get("vehicles") or []] + list(cfg.get("vehicles") or {})
    for i, vin in enumerate(dict.fromkeys(x for x in vins if x), 1):
        put(vin, "FAHRZEUG%d" % i)
        put((cfg.get("vehicles") or {}).get(vin, {}).get("name"), "FAHRZEUG%d" % i)
        put((cfg.get("vehicles") or {}).get(vin, {}).get("abrp_token"), "***")
    for v in state.get("vehicles") or []:
        n = "FAHRZEUG%d" % (1 + list(dict.fromkeys(x for x in vins if x)).index(v["vin"]))
        for k in ("name", "id"):
            put(v.get(k), n)
    for i, acc in enumerate(core.accounts(cfg), 1):
        if not re.fullmatch(r"Konto \d+", acc.get("name") or ""):
            put(acc.get("name"), "KONTO%d" % i)
        if not clouds.is_cloud_account(acc):
            put(core.load_tokens(acc["id"]).get("customer_id"), "KUNDE%d" % i)
        else:
            for k in ("email", "username", "password", "pin"):
                put(clouds.load_credentials(acc["id"]).get(k), "***")
    for p in cfg.get("places") or []:
        put(p.get("name"), "ORT")
    for k in ("cmd_key", "map_key", "backup_target"):
        put(cfg.get(k), "***")
    for vals in (state.get("values") or {}).values():
        for k, v in vals.items():
            if k.startswith("address") and k != "address_country" or k == "place":
                put(v, "ORT")
    return sorted(out.items(), key=lambda x: -len(x[0]))


PATTERNS = (
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "E-MAIL"),
    (re.compile(r"\b(?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z])[A-HJ-NPR-Z0-9]{17}\b"), "VIN"),
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I), "***"),
    (re.compile(r"\b(?=[\w.\-]*\d)(?=[\w.\-]*[A-Za-z])[A-Za-z0-9_][\w.\-]{27,}"), "***"),
    (re.compile(r"((?:code|token|key|password|pin|sms|otp)[\"']?\s*[=:]\s*[\"']?)[^\s\"'&,)]{4,}", re.I), r"\1***"),
    (re.compile(r"-?\b\d{1,3}\.\d{4,}\b"), "KOORDINATE"),
    (re.compile(r"\b(?!127\.0\.0\.1\b)\d{1,3}(?:\.\d{1,3}){3}\b"), "IP"),
)


def clean(text, secret):
    for s, repl in secret:
        # whole words only: a car called "Opel" must not tear other words apart
        text = re.sub(r"(?<!\w)%s(?!\w)" % re.escape(s), lambda _m, r=repl: r, text, flags=re.I)
    for rx, repl in PATTERNS:
        text = rx.sub(repl, text)
    return text


def _log(secret):
    parts = []
    for name in (core.LOG_FILE + ".1", core.LOG_FILE):
        try:
            with open(name, "rb") as f:
                f.seek(0, 2)
                size = f.tell()
                f.seek(max(0, size - LOG_BYTES))
                lines = f.read().decode("utf-8", "replace").splitlines()
                parts += lines[1:] if size > LOG_BYTES else lines
        except OSError:
            continue
    return clean("\n".join(ln for ln in parts if not DROP.search(ln)), secret) + "\n"


def report(cfg):
    state = core.read_json(core.STATE_FILE, {}) or {}
    secret = secrets(cfg, state)
    accs = []
    for a in state.get("accounts") or []:
        lim = dict(a.get("limits") or {})
        lim["wakeups"] = list((lim.get("wakeups") or {}).values())
        accs.append({"brand": a.get("brand"), "country": a.get("country"), "vehicles": a.get("vehicles"), "error": a.get("error"),
                     "remote_connected": a.get("remote_connected"), "remote_status": a.get("remote_status"),
                     "servers": a.get("servers"), "limits": lim, "api": a.get("api")})
    data = {
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "versions": {"plugin": plugin_version(), "python": sys.version.split()[0], "system": platform.platform(),
                     "loxberry": ((core.read_json(core.GENERAL_JSON, {}) or {}).get("Base") or {}).get("Version")},
        "settings": {k: cfg[k] for k in CONFIG_KEYS if k in cfg},
        "daemon": {k: state.get(k) for k in ("ts", "error", "local_mqtt", "remote_enabled", "remote_connected", "remote_status",
                                             "poll_interval_effective", "udp")},
        "accounts": accs,
        "vehicles": [dict({k: vals.get(k) for k in VALUE_KEYS}, filled=sorted(k for k, v in vals.items() if v not in (None, "")
                                                                         and not core.is_place_output(k)))
                     for vals in (state.get("values") or {}).values()],
        "commands": [{k: h.get(k) for k in ("ts", "cmd", "result", "code")} for h in state.get("history") or []],
        "setup": [{k: i[k] for k in ("state", "title", "text")} for i in setupcheck.check(cfg)["items"]],
        "outages": outages.report((state.get("outage") or {})),
    }
    return clean(json.dumps(data, ensure_ascii=False, indent=1, default=str), secret), _log(secret), secret


def plugin_version():
    db = core.read_json(os.path.join(core.LBHOME, "data", "system", "plugindatabase.json"), {}) or {}
    for p in (db.get("plugins") or {}).values():
        if isinstance(p, dict) and p.get("folder") == core.PLUGIN_FOLDER:
            return p.get("version")
    return None


INFO = """Diagnosepaket des LoxBerry-Plugins "Stellantis Vehicles"

status.json  Versionen, Einstellungen, Serverstatus, Einrichtungs-Check
log.txt      Protokoll des Plugins

Ersetzt oder weggelassen: Fahrgestellnummer, Namen, E-Mail-Adressen, Adressen, Koordinaten, Orte,
Fahrten, IP-Adressen, Passwoerter, Schluessel und Zugangsdaten.
Bitte trotzdem kurz durchsehen, bevor du das Paket weitergibst.
"""


def create(cfg):
    status, log, secret = report(cfg)
    for s, _r in secret:                       # last check: nothing personal may be left
        if len(s) >= 6 and re.search(r"(?<!\w)%s(?!\w)" % re.escape(s), status + log, re.I):
            raise core.StellantisError("Das Diagnosepaket enthielt noch persönliche Daten und wurde verworfen")
    fd, path = tempfile.mkstemp(suffix=".zip", prefix="diagnose_", dir=core.DATADIR)
    with os.fdopen(fd, "wb") as f, zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("LIESMICH.txt", INFO)
        z.writestr("status.json", status)
        z.writestr("log.txt", log)
    return {"ok": True, "path": path, "name": "stellantis_diagnose_%s.zip" % time.strftime("%Y%m%d_%H%M")}
