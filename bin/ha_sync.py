# -*- coding: utf-8 -*-
"""Keep the plugin in line with the Home Assistant integration
'homeassistant-stellantis-vehicles' (andreadegiovine, MIT licence).

Once a day (or on demand) the newest release on GitHub is checked. From a new release:
  * configs.json  (brand apps: OAuth URL, realm, scheme, client id/secret per country) -> used directly
  * otp/ module   (inwebo OTP for remote commands) -> re-installed, old copy kept on failure
  * const.py      (API base URL, endpoint paths, MQTT server/port/user/topics) -> compared with the
                  plugin's values; changed simple values are applied as overrides
Everything is validated first; on any error the previous state stays active.
"""

import json
import logging
import os
import re
import shutil
import time

import stellantis_core as core
from stellantis_core import requests   # imported on first use (faster CLI start)

LOG = logging.getLogger("stellantis")

REPO = "andreadegiovine/homeassistant-stellantis-vehicles"
API_RELEASES = "https://api.github.com/repos/%s/releases?per_page=15" % REPO
RAW = "https://raw.githubusercontent.com/%s/%%s/%%s" % REPO
BASE = "custom_components/stellantis_vehicles"
CONFIGS_PATHS = (BASE + "/configs.json", BASE + "/client/psa/configs.json")
CONST_PATHS = (BASE + "/const.py", BASE + "/client/psa/const.py")

SYNC_DIR = os.path.join(core.DATADIR, "ha_sync")
CONFIGS_FILE = os.path.join(SYNC_DIR, "configs.json")
STATUS_FILE = os.path.join(SYNC_DIR, "status.json")
OVERRIDES_FILE = os.path.join(SYNC_DIR, "overrides.json")

# HA constant -> how to read it ("str": quoted value, "int", "suffix": quoted part after API_BASE_URL + )
WATCHED = {
    "API_BASE_URL": "str",
    "MQTT_SERVER": "str",
    "MQTT_PORT": "int",
    "MQTT_USERNAME": "str",
    "MQTT_RESP_TOPIC": "str",
    "MQTT_EVENT_TOPIC": "str",
    "MQTT_REQ_TOPIC": "str",
    "GET_USER_INFO_URL": "suffix",
    "GET_OTP_URL": "suffix",
    "GET_MQTT_TOKEN_URL": "suffix",
    "CAR_API_BASE_URL": "suffix",
}

UA = {"User-Agent": "loxberry-stellantis-plugin", "Accept": "application/vnd.github+json"}


def _get(url, timeout=30):
    r = requests.get(url, headers=UA, timeout=timeout)
    return r


def latest_release(channel="stable"):
    """Newest release tag (stable = no pre-releases)."""
    r = _get(API_RELEASES)
    if r.status_code != 200:
        raise core.StellantisError("GitHub-API: HTTP %s" % r.status_code)
    for rel in r.json():
        if rel.get("draft"):
            continue
        if channel != "beta" and rel.get("prerelease"):
            continue
        return rel.get("tag_name"), rel.get("published_at"), bool(rel.get("prerelease"))
    raise core.StellantisError("Kein passendes Release gefunden")


def _fetch_first(tag, paths):
    for p in paths:
        r = _get(RAW % (tag, p))
        if r.status_code == 200:
            return p, r.text
    return None, None


def validate_configs(data):
    """Same structure as the HA configs.json: {app: {oauth_url, realm, scheme, configs: {CC: {...}}}}"""
    if not isinstance(data, dict) or not data:
        raise ValueError("leer")
    for app, b in data.items():
        for k in ("oauth_url", "realm", "scheme", "configs"):
            if k not in b:
                raise ValueError("%s: Feld %s fehlt" % (app, k))
        if not str(b["oauth_url"]).startswith("https://"):
            raise ValueError("%s: oauth_url ungültig" % app)
        if not isinstance(b["configs"], dict) or not b["configs"]:
            raise ValueError("%s: keine Länder" % app)
        for cc, c in b["configs"].items():
            if not re.match(r"^[A-Z]{2}$", cc) or not c.get("client_id") or not c.get("client_secret"):
                raise ValueError("%s/%s: client_id/secret fehlt" % (app, cc))
    return True


def parse_constants(text):
    out = {}
    for name, kind in WATCHED.items():
        m = re.search(r"^%s\s*=\s*(.+)$" % name, text, re.M)
        if not m:
            continue
        expr = m.group(1).split("#")[0].strip()
        if kind == "int":
            m2 = re.match(r"^\(?\s*(\d+)\s*\)?$", expr)
            if m2:
                out[name] = int(m2.group(1))
        else:
            q = re.findall(r"[\"']([^\"']*)[\"']", expr)
            if not q:
                continue
            if kind == "suffix":
                out[name] = q[-1]          # e.g. API_BASE_URL + "/applications/..." -> path
            elif "+" not in expr:
                out[name] = q[0]
    return out


def plugin_constants():
    """Current values of the plugin (built-in + already applied overrides)."""
    base = core.API_BASE_URL
    return {
        "API_BASE_URL": base,
        "MQTT_SERVER": core.MQTT_SERVER,
        "MQTT_PORT": core.MQTT_PORT,
        "MQTT_USERNAME": core.MQTT_USERNAME,
        "MQTT_RESP_TOPIC": core.MQTT_RESP_TOPIC,
        "MQTT_EVENT_TOPIC": core.MQTT_EVENT_TOPIC,
        "MQTT_REQ_TOPIC": core.MQTT_REQ_TOPIC,
        "GET_USER_INFO_URL": core.CAR_ASSOCIATIONS_URL[len(base):],
        "GET_OTP_URL": core.SMS_CODE_URL[len(base):],
        "GET_MQTT_TOKEN_URL": core.MQTT_TOKEN_URL[len(base):],
        "CAR_API_BASE_URL": core.VEHICLES_URL[len(base):-len("/vehicles")],
    }


def status():
    return core.read_json(STATUS_FILE, {}) or {}


def _save_status(st):
    os.makedirs(SYNC_DIR, exist_ok=True)
    core.write_json(STATUS_FILE, st)


def sync(channel="stable", force=False):
    """Check the newest HA release and take over what changed. Returns the status dict."""
    os.makedirs(SYNC_DIR, exist_ok=True)
    st = status()
    st["checked"] = core.now_ts()
    st["channel"] = channel
    st["errors"] = []
    tag, published, pre = latest_release(channel)
    st["latest"] = tag
    st["latest_published"] = published
    if not force and tag == st.get("applied_tag"):
        st["message"] = "Aktuell (HA %s)" % tag
        _save_status(st)
        return st
    LOG.info("HA-Sync: übernehme Release %s%s", tag, " (Beta)" if pre else "")
    changes = []

    # 1) configs.json
    path, text = _fetch_first(tag, CONFIGS_PATHS)
    if text is None:
        st["errors"].append("configs.json nicht gefunden")
    else:
        try:
            data = json.loads(text)
            validate_configs(data)
            old = core.read_json(CONFIGS_FILE, None)
            core.write_json(CONFIGS_FILE, data)
            if old != data:
                changes.append("Marken-/Länderkonfiguration (configs.json) aktualisiert")
        except (ValueError, TypeError) as e:
            st["errors"].append("configs.json ungültig: %s" % e)

    # 2) constants
    consts = {}
    for p in CONST_PATHS:
        r = _get(RAW % (tag, p))
        if r.status_code == 200:
            consts.update(parse_constants(r.text))
    if consts:
        mine = plugin_constants()
        diffs = {k: v for k, v in consts.items() if k in mine and mine[k] != v}
        overrides = core.read_json(OVERRIDES_FILE, {}) or {}
        overrides.update(diffs)
        # drop overrides that HA reverted to the plugin's built-in values
        overrides = {k: v for k, v in overrides.items() if consts.get(k, v) == v}
        core.write_json(OVERRIDES_FILE, overrides)
        for k, v in diffs.items():
            changes.append("%s: %s → %s" % (k, mine[k], v))
        st["constants"] = consts
    else:
        st["errors"].append("const.py nicht gefunden – Konstanten nicht geprüft")

    # 3) OTP module (keep the old copy if the new one does not work)
    bak = core.OTP_DIR + ".bak"
    try:
        if os.path.isdir(core.OTP_DIR):
            shutil.rmtree(bak, ignore_errors=True)
            shutil.copytree(core.OTP_DIR, bak)
        src = core.install_otp(refs=(tag,))
        changes.append("OTP-Modul aus %s installiert" % src)
        shutil.rmtree(bak, ignore_errors=True)
    except Exception as e:  # noqa: BLE001
        if os.path.isdir(bak):
            shutil.rmtree(core.OTP_DIR, ignore_errors=True)
            shutil.move(bak, core.OTP_DIR)
        st["errors"].append("OTP-Modul nicht übernommen (altes bleibt aktiv): %s" % e)

    st["applied_tag"] = tag
    st["applied"] = core.now_ts()
    st["changes"] = changes
    st["message"] = "HA %s übernommen" % tag + (" – %d Änderung(en)" % len(changes) if changes else "")
    _save_status(st)
    for c in changes:
        LOG.info("HA-Sync: %s", c)
    for e in st["errors"]:
        LOG.warning("HA-Sync: %s", e)
    return st


def due(cfg):
    if not cfg.get("ha_sync", True):
        return False
    return time.time() - (status().get("checked") or 0) > 24 * 3600
