# -*- coding: utf-8 -*-
"""Clouds besides the Stellantis connected-car API (PSA): Uconnect and Leapmotor.

Both are ported from the Home Assistant integration "homeassistant-stellantis-vehicles"
(andreadegiovine, MIT), which uses them since release 2026.12.1:

* Uconnect (ex FCA: Fiat, Jeep, Alfa Romeo, Maserati, Chrysler, Dodge, Ram) follows the
  library py-uconnect 1.0.3 (hass-uconnect contributors, Apache License 2.0), rewritten
  synchronously on requests and for Python 3.9 (LoxBerry 3): login Gigya -> Cognito ->
  temporary AWS credentials, API requests signed with AWS SigV4.
* Leapmotor (international) follows the protocol documented by kerniger/leapmotor-ha and
  markoceri/leapmotor-api (MIT): mutual TLS with the app certificate (login) and the account
  certificate (all other requests), signed requests.

Unlike the PSA apps these clouds have no OAuth code login: the plugin logs in with the
e-mail address and password of the app, stored on the LoxBerry (credentials_<account>.json,
mode 0600). The vehicle PIN is only needed for remote commands.

Each client returns the vehicle status in the layout of the PSA API (like HA does), so
map_status(), MQTT/UDP outputs, places and the Fahrtenbuch work unchanged.
"""
from __future__ import print_function

import base64
import contextlib
import datetime
import hashlib
import hmac
import io
import json
import logging
import os
import random
import ssl
import tempfile
import threading
import time
import uuid
import zipfile

try:
    from urllib.parse import quote, urlsplit, parse_qsl, urlencode
except ImportError:  # pragma: no cover
    from urllib import quote, urlencode  # type: ignore
    from urlparse import urlsplit, parse_qsl  # type: ignore

import stellantis_core as core

LOG = logging.getLogger("stellantis.clouds")
UTC = datetime.timezone.utc
KM_PER_MILE = 1.609344


class CloudError(core.StellantisError):
    pass


class CloudAuthError(core.AuthError):
    """E-mail address / password refused: no further logins until the user saves new ones."""


class PinError(CloudError):
    pass


# ==========================================================================
# Brands and regions
# ==========================================================================
# brand key -> label, cloud, regions (region code -> py-uconnect brand name)
CLOUD_BRANDS = {
    "Fiat":      {"label": "Fiat", "cloud": "uconnect",
                  "regions": {"EU": "FIAT_EU", "US": "FIAT_US", "CANADA": "FIAT_CANADA", "ASIA": "FIAT_ASIA",
                              "LATAM": "FIAT_LATAM"}},
    "Jeep":      {"label": "Jeep", "cloud": "uconnect",
                  "regions": {"EU": "JEEP_EU", "US": "JEEP_US", "ASIA": "JEEP_ASIA", "LATAM": "JEEP_LATAM"}},
    "AlfaRomeo": {"label": "Alfa Romeo", "cloud": "uconnect",
                  "regions": {"EU": "ALFA_ROMEO_EU", "USCA": "ALFA_ROMEO_US_CANADA", "ASIA": "ALFA_ROMEO_ASIA"}},
    "Maserati":  {"label": "Maserati", "cloud": "uconnect",
                  "regions": {"EU": "MASERATI_EU", "USCA": "MASERATI_US_CANADA", "ASIA": "MASERATI_ASIA"}},
    "Chrysler":  {"label": "Chrysler", "cloud": "uconnect",
                  "regions": {"US": "CHRYSLER_US", "CANADA": "CHRYSLER_CANADA"}},
    "Dodge":     {"label": "Dodge", "cloud": "uconnect", "regions": {"US": "DODGE_US"}},
    "Ram":       {"label": "Ram", "cloud": "uconnect", "regions": {"US": "RAM_US", "LATAM": "RAM_LATAM"}},
    "Leapmotor": {"label": "Leapmotor", "cloud": "leapmotor", "regions": {"EU": "INTERNATIONAL"}},
}
REGION_LABELS = {"EU": "Europa", "US": "USA", "CANADA": "Kanada", "USCA": "USA/Kanada", "ASIA": "Asien/Pazifik",
                 "LATAM": "Lateinamerika"}


def is_cloud_brand(brand):
    return brand in CLOUD_BRANDS


def is_cloud_account(acc):
    return bool(acc) and acc.get("brand") in CLOUD_BRANDS


def cloud_of(acc):
    return CLOUD_BRANDS[acc["brand"]]["cloud"]


def catalog():
    """Brands for the web UI (same shape as brands.catalog(): label + countries = regions)."""
    return {k: {"label": v["label"], "countries": sorted(v["regions"]), "cloud": v["cloud"],
                "region_labels": {r: REGION_LABELS.get(r, r) for r in v["regions"]}}
            for k, v in CLOUD_BRANDS.items()}


# ==========================================================================
# Stored login (e-mail, password, PIN) per account
# ==========================================================================
def load_credentials(acc_id):
    return core.read_json(core.credentials_file(acc_id), {}) or {}


def save_credentials(acc_id, data):
    path = core.credentials_file(acc_id)
    core.write_json(path, data, durable=True)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def has_login(acc_id):
    c = load_credentials(acc_id)
    return bool(c.get("email") and c.get("password"))


def login_rejected(acc_id):
    return bool(load_credentials(acc_id).get("rejected"))


def has_pin(acc_id):
    return bool(load_credentials(acc_id).get("pin"))


def mark_rejected(acc_id, reason):
    c = load_credentials(acc_id)
    if c:
        c["rejected"] = int(time.time())
        c["rejected_reason"] = str(reason)[:200]
        save_credentials(acc_id, c)


def _session():
    import requests
    s = requests.Session()
    return s


def _json(text):
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return None


# ==========================================================================
# Uconnect (port of py-uconnect 1.0.3, Apache License 2.0)
# ==========================================================================
_U_REGION_EU, _U_REGION_US = "eu-west-1", "us-east-1"
_U_TOKEN_EU = "https://authz.sdpr-01.fcagcv.com/v2/cognito/identity/token"
_U_TOKEN_US = "https://authz.sdpr-02.fcagcv.com/v2/cognito/identity/token"
_U_TOKEN_US_PREP = "https://authz.sdpr-02.prep.fcagcv.com/v2/cognito/identity/token"
_U_API_EU = ("https://channels.sdpr-01.fcagcv.com", "qLYupk65UU1tw2Ih1cJhs4izijgRDbir2UFHA3Je")
_U_API_US = ("https://channels.sdpr-02.fcagcv.com", "OgNqp2eAv84oZvMrXPIzP8mR8a6d9bVm1aaH9LqU")
_U_MFA_EU = ("https://mfa.fcl-01.fcagcv.com", "JWRYW7IYhW9v0RqDghQSx4UcRYRILNmc8zAuh5ys")
_U_MFA_US = ("https://mfa.fcl-02.fcagcv.com", "fNQO6NjR1N6W0E5A6sTzR3YY4JGbuPv48Nj9aZci")
_U_MFA_US_PREP = ("https://mfa.fcl-02.prep.fcagcv.com", "lHBEtsqT1Y5oKvzhvA9KW6rkirU3ZtGf44jTIiQV")


def _ub(region, key, url, token, api, mfa, locale, code):
    return {"region": region, "login_api_key": key, "login_url": url, "token_url": token, "api": api,
            "mfa": mfa, "locale": locale, "brand_code": code}


_EU = (_U_REGION_EU, _U_TOKEN_EU, _U_API_EU, _U_MFA_EU, "de_de")
_US = (_U_REGION_US, _U_TOKEN_US, _U_API_US, _U_MFA_US, "en_us")
_LATAM_KEY = "3_wY5XajJbqLyuwU33MQI7R6hMa4TuUk5jSZBweZH38Z15u_e16bqSEbi2nRt1tOY1"


def _eu(key, url, code):
    return _ub(_EU[0], key, url, _EU[1], _EU[2], _EU[3], _EU[4], code)


def _us(key, url, code="ALL", token=_U_TOKEN_US, mfa=_U_MFA_US):
    return _ub(_US[0], key, url, token, _US[2], mfa, _US[4], code)


UCONNECT_BRANDS = {
    "FIAT_EU": _eu("3_mOx_J2dRgjXYCdyhchv3b5lhi54eBcdCTX4BI8MORqmZCoQWhA0mV2PTlptLGUQI", "https://loginmyuconnect.fiat.com", "FIAT"),
    "FIAT_US": _us("3_WfFvlZJwcSdOD0LFQCngUV3W390R4Yshpuq3RsZvnV4VG0c9Q6R0RtDwcXc8dTrI", "https://login-us.fiat.com"),
    "FIAT_ASIA": _eu("4_YAQNaPqdPEUbbzhvhunKAA", "https://login-iap.fiat.com", "FIAT"),
    "FIAT_CANADA": _us("3_Ii2kSgQm4ljy19LIZeLwa76OlmWbpSa8w3aSP5VJdx19tub3oWxsFR-HEusDnUEh",
                       "https://login-stage-us.fiat.com", token=_U_TOKEN_US_PREP, mfa=_U_MFA_US_PREP),
    "ALFA_ROMEO_US_CANADA": _us("3_FSxGyaktviayTDRcgp9r9o2KjuFSrHT13wWNN9zPrvAGUCoXPDqoIPOwlBUhck4A", "https://login-us.alfaromeo.com"),
    "ALFA_ROMEO_ASIA": _eu("4_PSQeADnQ4p5XOaDgT0B5pA", "https://login-iap.alfaromeo.com", "ALFAROMEO"),
    "ALFA_ROMEO_EU": _eu("3_h8sj2VQI-KYXiunPq9a1QuAA4yWkY0r5AD1u8A8B1RPn_Cvl54xcoc2-InH5onJ1", "https://login.alfaromeo.com", "ALFAROMEO"),
    "CHRYSLER_CANADA": _us("3_gdhu-ur4jc2hEryDMnF4YPELkjzSi-invZTjop4isZu4ReHodVcuL44u93cOUqMC", "https://login-stage-us.chrysler.com"),
    "CHRYSLER_US": _us("3_cv4AzHkJh48-cqwaf_Ahcg1HnsmQqz1lm0sOdVdHW5FjT3m6SyywywOBaskBQqwn", "https://login-us.chrysler.com"),
    "MASERATI_EU": _eu("3_rNbVuhn2gIt3BnLjlGsJcMo26Lft3avDne_FLRT34Dy_9OxHtCVOnplwY436lGZa", "https://login.maserati.com", "MASERATI"),
    "MASERATI_ASIA": _eu("4_uwF-in6KF-aMbEkPAb-fOg", "https://accounts.au1.gigya.com", "MASERATI"),
    "MASERATI_US_CANADA": _us("3_nShL4-O7IL0OGqroO8AzwiRU0-ZHcBZ4TLBrh5MORusMo5XYxhCLXPYfjI4OOLOy", "https://login-us.maserati.com"),
    "JEEP_EU": _eu("3_ZvJpoiZQ4jT5ACwouBG5D1seGEntHGhlL0JYlZNtj95yERzqpH4fFyIewVMmmK7j", "https://login.jeep.com", "REST"),
    "JEEP_US": _us("3_5qxvrevRPG7--nEXe6huWdVvF5kV7bmmJcyLdaTJ8A45XUYpaR398QNeHkd7EB1X", "https://login-us.jeep.com"),
    "JEEP_ASIA": _eu("4_zqGYHC7rM8RCHHl4YFDebA", "https://login-iap.jeep.com", "REST"),
    "DODGE_US": _us("4_dSRvo6ZIpp8_St7BF9VHGA", "https://login-us.dodge.com"),
    "RAM_US": _us("3_7YjzjoSb7dYtCP5-D6FhPsCciggJFvM14hNPvXN9OsIiV1ujDqa4fNltDJYnHawO", "https://login-us.ramtrucks.com"),
}
for _n in ("JEEP_LATAM", "FIAT_LATAM", "RAM_LATAM"):
    UCONNECT_BRANDS[_n] = dict(_us(_LATAM_KEY, "https://accounts.us1.gigya.com"), locale="pt_br")

_U_USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                 "Chrome/126.0.0.0 Safari/537.36")
_U_GIGYA_PARAMS = {"targetEnv": "jssdk", "loginMode": "standard", "sdk": "js_latest", "authMode": "cookie",
                   "sdkBuild": "12234", "format": "json"}
_U_JWT_FIELDS = "profile.firstName,profile.lastName,profile.email,country,locale,data.disclaimerCodeGSDP"


class _UApiError(CloudError):
    def __init__(self, msg, status=None, body=None):
        CloudError.__init__(self, msg)
        self.status = status
        self.body = body


def _u_api_headers(brand, api_key):
    return {"User-Agent": _U_USER_AGENT, "Content-Type": "application/json", "x-clientapp-name": "CWP",
            "x-clientapp-version": "1.0", "x-originator-type": "web",
            "clientrequestid": uuid.uuid4().hex.upper()[:16], "x-api-key": api_key, "locale": brand["locale"]}


def _hmac256(key, msg):
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _aws_quote(s):
    return quote(s, safe="-_.~")


def sigv4_sign(method, url, headers, body, creds, region, service="execute-api", now=None):
    """AWS Signature V4 (host + x-amz-* headers signed), as py_uconnect.sigv4.sign()."""
    now = (now or datetime.datetime.now(UTC)).astimezone(UTC)
    amz_date, date_stamp = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.port is not None and parts.port not in (80, 443):
        host = "%s:%s" % (host, parts.port)
    added = {"X-Amz-Date": amz_date}
    if creds.get("session_token"):
        added["X-Amz-Security-Token"] = creds["session_token"]
    to_sign = {"host": host}
    for k, v in list(headers.items()) + list(added.items()):
        if k.lower().startswith("x-amz-"):
            to_sign[k.lower()] = " ".join(str(v).split())
    signed_headers = ";".join(sorted(to_sign))
    canonical_headers = "".join("%s:%s\n" % (k, to_sign[k]) for k in sorted(to_sign))
    query = "&".join("%s=%s" % (_aws_quote(k), _aws_quote(v))
                     for k, v in sorted(parse_qsl(parts.query, keep_blank_values=True)))
    canonical_request = "\n".join([method.upper(), quote(parts.path or "/", safe="/~"), query, canonical_headers,
                                   signed_headers, hashlib.sha256(body).hexdigest()])
    scope = "%s/%s/%s/aws4_request" % (date_stamp, region, service)
    string_to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope,
                                hashlib.sha256(canonical_request.encode("utf-8")).hexdigest()])
    key = _hmac256(("AWS4" + creds["secret_access_key"]).encode("utf-8"), date_stamp)
    key = _hmac256(key, region)
    key = _hmac256(key, service)
    key = _hmac256(key, "aws4_request")
    signature = hmac.new(key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    added["Authorization"] = "AWS4-HMAC-SHA256 Credential=%s/%s, SignedHeaders=%s, Signature=%s" % (
        creds["access_key_id"], scope, signed_headers, signature)
    return added


# remote commands: name -> (api_version, url, fallback name)
_U_COMMANDS = {
    "RDL": ("v1", "remote/", None), "RDU": ("v1", "remote/", None),
    "HBLF": ("v1", "remote/", None), "ROLIGHTS": ("v1", "remote/", None),
    "ROPRECOND": ("v1", "remote/", None), "ROPRECOND_OFF": ("v1", "remote/", None),
    "ROHVACON": ("v2", "remote/", None), "ROHVACOFF": ("v2", "remote/", None),
    "DEEPREFRESH": ("v1", "ev/", "DEEPREFRESH_V2"),
    "DEEPREFRESH_V2": ("v2", "ev/", "DEEPREFRESH2"),
    "DEEPREFRESH2": ("v2", "ev/", None),
    "CNOW": ("v1", "ev/chargenow/", "START_CHARGE"),
    "START_CHARGE": ("v4", "ev/chargenow/", None),
}
_U_COMMAND_SERVICES = {"DEEPREFRESH": ("DEEPREFRESH", "DEEPREFRESH2"), "CNOW": ("CNOW", "CNOW2")}
# plugin command -> Uconnect command names (first supported one is sent)
UCONNECT_COMMAND_MAP = {
    "lock": ("RDL",), "unlock": ("RDU",), "horn": ("HBLF",), "lights": ("ROLIGHTS",),
    "precond_start": ("ROPRECOND", "ROHVACON"), "precond_stop": ("ROPRECOND_OFF", "ROHVACOFF"),
    "charge_start": ("CNOW",), "wakeup": ("DEEPREFRESH",),
}
_U_FAILED = ("failure", "failed", "error", "rejected")
_U_OP_OK = ("success", "succeeded", "completed", "complete")
_U_OP_FAIL = ("failure", "failed", "error", "rejected", "timeout")


def _u_get(d, *keys):
    for k in keys:
        if isinstance(d, dict):
            d = d.get(k)
        elif isinstance(d, list) and isinstance(k, int) and -len(d) <= k < len(d):
            d = d[k]
        else:
            return None
    return None if d == "null" else d


def _u_str(d, *keys):
    v = _u_get(d, *keys)
    return None if v is None or isinstance(v, (dict, list)) else str(v)


def _u_float(d, *keys):
    v = _u_get(d, *keys)
    if isinstance(v, bool):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _u_int(d, *keys):
    v = _u_float(d, *keys)
    return int(round(v)) if v is not None else None


def _u_bool(d, *keys):
    v = _u_get(d, *keys)
    if isinstance(v, bool):
        return v
    if isinstance(v, str) and v.lower() in ("true", "false"):
        return v.lower() == "true"
    return None


def _u_eq(d, expected, *keys):
    v = _u_str(d, *keys)
    if v is None or v.upper() in ("", "NA"):
        return None
    return v.upper() == expected.upper()


def _u_ts(d, *keys):
    v = _u_float(d, *keys)
    return datetime.datetime.fromtimestamp(v / 1000.0, UTC) if v is not None else None


def _u_nonneg(v):
    return v if v is not None and v >= 0 else None


def u_parse_vehicle(item, info=None, remote=None, location=None):
    """Flat vehicle record from the list item, status (vehicleInfo/evInfo), remote status and
    location, like py_uconnect.models (only the fields the plugin uses)."""
    v = {"vin": item.get("vin"), "nickname": _u_str(item, "nickname"), "make": _u_str(item, "make"),
         "model": _u_str(item, "modelDescription") or _u_str(item, "model"),
         "fuel_type": _u_str(item, "fuelType"), "privacy_mode": _u_str(item, "privacyMode"),
         "sdp": _u_str(item, "sdp"), "region": _u_str(item, "soldRegion")}
    services = item.get("services")
    v["services"] = [s["service"] for s in (services if isinstance(services, list) else [])
                     if isinstance(s, dict) and isinstance(s.get("service"), str)
                     and _u_bool(s, "vehicleCapable") and _u_bool(s, "serviceEnabled")]
    snap = None
    if isinstance(item.get("vehicleInfo"), dict) or isinstance(item.get("phevInfo"), dict):
        snap = {"vehicleInfo": item.get("vehicleInfo"), "evInfo": item.get("phevInfo"),
                "timestamp": item.get("vInfoTimestamp")}
    for p in (snap, info):
        if not isinstance(p, dict):
            continue
        vi, ev = _u_get(p, "vehicleInfo"), _u_get(p, "evInfo")
        batt = _u_get(ev, "battery")
        v["battery_voltage"] = _u_float(vi, "batteryInfo", "batteryVoltage", "value")
        v["charging"] = _u_eq(batt, "CHARGING", "chargingStatus")
        v["charging_level"] = {"DEFAULT": 0, "LEVEL_1": 1, "LEVEL_2": 2, "LEVEL_3": 3}.get(
            _u_str(batt, "chargingLevel") or "")
        v["plugged_in"] = _u_bool(batt, "plugInStatus")
        v["state_of_charge"] = _u_float(batt, "stateOfCharge")
        v["days_to_service"] = _u_int(vi, "daysToService")
        v["distance_to_service"] = _u_float(vi, "distanceToService", "distanceToService", "value")
        v["distance_to_service_unit"] = _u_str(vi, "distanceToService", "distanceToService", "unit")
        batt_dte, fuel_dte = _u_get(batt, "distanceToEmpty"), _u_get(vi, "fuel", "distanceToEmpty")
        v["distance_to_empty"] = _u_float(batt_dte, "value") or _u_float(fuel_dte, "value")
        v["distance_to_empty_unit"] = _u_str(batt_dte, "unit") or _u_str(fuel_dte, "unit")
        v["range_gas"] = _u_float(batt, "gasRange")
        v["range_total"] = _u_float(batt, "totalRange")
        v["fuel_amount"] = _u_float(vi, "fuel", "fuelAmountLevel")
        ign = _u_eq(ev, "ON", "ignitionStatus")
        if ign is not None:
            v["ignition_on"] = ign
        for lvl in (1, 2, 3):
            v["ttfc_l%d" % lvl] = _u_nonneg(_u_int(batt, "timeToFullyChargeL%d" % lvl))
        v["odometer"] = _u_float(vi, "odometer", "odometer", "value")
        v["odometer_unit"] = _u_str(vi, "odometer", "odometer", "unit")
        v["timestamp_info"] = _u_ts(p, "timestamp")
    if isinstance(remote, dict):
        if "doors" in remote:
            v["doors_locked"] = [_u_eq(remote, "LOCKED", "doors", k, "status")
                                 for k in ("driver", "passenger", "leftRear", "rightRear")]
        if "engine" in remote:
            v["ignition_on"] = _u_eq(remote, "ON", "engine", "status")
        v["ev_running"] = _u_eq(remote, "ON", "evRunning", "status")
        v["hvac_on"] = _u_eq(remote, "ON", "hvac", "status")
        v["timestamp_status"] = _u_ts(remote, "timestamp")
    loc = location if isinstance(location, dict) else (item.get("location") if isinstance(item.get("location"), dict) else None)
    if loc:
        v["lat"], v["lon"] = _u_float(loc, "latitude"), _u_float(loc, "longitude")
        v["alt"], v["loc_ts"] = _u_float(loc, "altitude"), _u_ts(loc, "timeStamp")
    return v


def u_vehicle_type(v):
    if v.get("fuel_type") == "E":
        return "Electric"
    if v.get("state_of_charge") is not None or v.get("plugged_in") is not None:
        return "Hybrid"
    return "Thermic"


def _km(value, unit):
    if value is None:
        return None
    if unit and str(unit).strip().lower().startswith("mi"):
        return round(value * KM_PER_MILE, 1)
    return value


def _iso(moment):
    return moment.isoformat() if moment else None


def u_normalize(v):
    """Uconnect vehicle record -> PSA status layout (HA client/uconnect/status.py)."""
    moments = [m for m in (v.get("timestamp_info"), v.get("timestamp_status")) if m]
    if not moments and v.get("odometer") is None and v.get("lat") is None:
        return {}
    info_at = _iso(v.get("timestamp_info"))
    status_at = _iso(v.get("timestamp_status")) or info_at
    res = {"updatedAt": _iso(max(moments)) if moments else None}
    mileage = _km(v.get("odometer"), v.get("odometer_unit"))
    if mileage is not None:
        res["odometer"] = {"mileage": mileage, "createdAt": info_at}
    if v.get("ignition_on") is not None or v.get("ev_running") is not None:
        running = bool(v.get("ignition_on") or v.get("ev_running"))
        res["ignition"] = {"type": "StartUp" if running else "Stop", "createdAt": status_at}
    kind = u_vehicle_type(v)
    energies, energy = [], []
    dte_unit = v.get("distance_to_empty_unit")
    if kind in ("Electric", "Hybrid"):
        if kind == "Electric":
            autonomy = v.get("distance_to_empty")
        elif v.get("range_total") is not None and v.get("range_gas") is not None:
            autonomy = max(v["range_total"] - v["range_gas"], 0)
        else:
            autonomy = None
        charging = {"plugged": v.get("plugged_in")}
        if v.get("charging"):
            charging["status"] = "InProgress"
            minutes = {1: v.get("ttfc_l1"), 2: v.get("ttfc_l2"), 3: v.get("ttfc_l3")}.get(v.get("charging_level") or 0)
            if minutes and minutes < 24 * 60:
                charging["remainingTime"] = "PT%dH%dM" % (minutes // 60, minutes % 60)
            if v.get("charging_level"):
                charging["chargingMode"] = "Quick" if v["charging_level"] == 3 else "Slow"
        elif v.get("plugged_in"):
            charging["status"] = "Stopped"
        elif v.get("plugged_in") is False:
            charging["status"] = "Disconnected"
        energies.append({"type": "Electric", "level": v.get("state_of_charge"), "autonomy": _km(autonomy, dte_unit),
                         "createdAt": info_at, "extension": {"electric": {"charging": charging}}})
        energy.append({"type": "Electric", "updatedAt": info_at})
    if kind in ("Thermic", "Hybrid"):
        fuel_range = v.get("range_gas") if kind == "Hybrid" else v.get("distance_to_empty")
        energies.append({"type": "Fuel", "level": v.get("fuel_amount"), "autonomy": _km(fuel_range, dte_unit),
                         "createdAt": info_at})
        energy.append({"type": "Fuel", "updatedAt": info_at})
    res["energies"], res["energy"] = energies, energy
    if v.get("distance_to_service") is not None or v.get("days_to_service") is not None:
        res["maintenance"] = {"mileageBeforeMaintenance": _km(v.get("distance_to_service"), v.get("distance_to_service_unit")),
                              "daysBeforeMaintenance": v.get("days_to_service"), "updatedAt": info_at}
    known = [x for x in (v.get("doors_locked") or []) if x is not None]
    if known:
        res["doorsState"] = {"lockedStates": ["Locked" if all(known) else "Unlocked"], "createdAt": status_at}
    if v.get("hvac_on") is not None:
        res["preconditioning"] = {"airConditioning": {"status": "Enabled" if v["hvac_on"] else "Disabled",
                                                      "createdAt": status_at}}
    if v.get("privacy_mode"):
        res["privacy"] = {"state": "Full" if v["privacy_mode"].upper() == "ACTIVE" else "None", "createdAt": info_at}
    if v.get("lat") is not None and v.get("lon") is not None:
        coords = [v["lon"], v["lat"]] + ([v["alt"]] if v.get("alt") is not None else [])
        res["lastPosition"] = {"type": "Feature", "geometry": {"type": "Point", "coordinates": coords},
                               "properties": {"createdAt": _iso(v.get("loc_ts"))}}
    if v.get("battery_voltage") is not None:
        res["battery"] = {"voltage": v["battery_voltage"]}
    return res


class UconnectClient(object):
    """Synchronous Uconnect client for one plugin account."""

    cloud = "uconnect"
    min_interval = 300          # the cloud only holds the last status the car sent (like HA / the apps)
    COMMAND_TIMEOUT = 90

    def __init__(self, cfg, acc_id):
        self.cfg = cfg
        self.account = core.account(cfg, acc_id)
        self.acc_id = self.account["id"]
        reg = CLOUD_BRANDS[self.account["brand"]]["regions"].get(self.account["country"])
        if not reg or reg not in UCONNECT_BRANDS:
            raise CloudError("Region %s wird für %s nicht unterstützt" % (self.account["country"], self.account["brand"]))
        self.brand = UCONNECT_BRANDS[reg]
        self.app = {"locale": self.brand["locale"].replace("_", "-"), "brand": self.account["brand"]}
        self.session = _session()
        self._creds = None          # {"uid", "aws": {...}, "expires_at"}
        self._lock = threading.RLock()
        self._status_version = {}
        self._sdp = {}
        self._pin_tokens = {}
        self._items = {}            # vin -> list item
        self.vehicle_records = {}   # vin -> parsed record

    # ---- login ------------------------------------------------------------
    def _secret(self):
        c = load_credentials(self.acc_id)
        if not c.get("email") or not c.get("password"):
            raise core.AuthError("Nicht angemeldet – bitte im Plugin unter 'Anmeldung' E-Mail und Passwort eingeben")
        if c.get("rejected"):
            raise CloudAuthError("Anmeldung abgelehnt (%s) – bitte E-Mail/Passwort neu eingeben"
                                 % (c.get("rejected_reason") or "falsche Zugangsdaten"))
        return c

    def _send(self, method, url, cookies=None, **kw):
        import requests
        try:
            r = self.session.request(method, url, timeout=30, cookies=cookies, **kw)
        except requests.RequestException as e:
            raise CloudError("%s %s: %s" % (method, urlsplit(url).path, e))
        if cookies is not None:
            cookies.update(r.cookies.get_dict())
        return r.status_code, _json(r.text)

    def _gigya(self, method, call, params, cookies):
        url = "%s/%s" % (self.brand["login_url"], call)
        status, r = self._send(method, url, cookies=cookies, params=params, headers={"User-Agent": _U_USER_AGENT})
        if status != 200 or not isinstance(r, dict):
            raise CloudError("%s: HTTP %s" % (call, status))
        if r.get("statusCode") != 200 or r.get("errorCode", 0) != 0:
            raise CloudAuthError("Anmeldung abgelehnt: %s (%s)" % (r.get("errorMessage"), r.get("errorCode")))
        return r

    def login(self):
        c = self._secret()
        cookies = {}
        self._gigya("GET", "accounts.webSdkBootstrap", {"apiKey": self.brand["login_api_key"]}, cookies)
        r = self._gigya("POST", "accounts.login", dict(_U_GIGYA_PARAMS, APIKey=self.brand["login_api_key"],
                        loginID=c["email"], password=c["password"], sessionExpiration=300,
                        include="profile,data,emails,subscriptions,preferences"), cookies)
        try:
            uid, login_token = r["UID"], r["sessionInfo"]["login_token"]
        except (KeyError, TypeError):
            raise CloudAuthError("Anmeldung: unerwartete Antwort")
        r = self._gigya("POST", "accounts.getJWT", dict(_U_GIGYA_PARAMS, APIKey=self.brand["login_api_key"],
                        login_token=login_token, fields=_U_JWT_FIELDS), cookies)
        id_token = r.get("id_token")
        if not isinstance(id_token, str):
            raise CloudAuthError("Anmeldung: kein id_token")
        status, r = self._send("POST", self.brand["token_url"], json={"gigya_token": id_token},
                               headers=_u_api_headers(self.brand, self.brand["api"][1]))
        if 400 <= status < 500:
            raise CloudAuthError("Token-Tausch abgelehnt: HTTP %s" % status)
        if status != 200 or not isinstance(r, dict) or not r.get("Token") or not r.get("IdentityId"):
            raise CloudError("Token-Tausch fehlgeschlagen: HTTP %s" % status)
        status, cr = self._send("POST", "https://cognito-identity.%s.amazonaws.com/" % self.brand["region"],
                                headers={"Content-Type": "application/x-amz-json-1.1",
                                         "X-Amz-Target": "AWSCognitoIdentityService.GetCredentialsForIdentity"},
                                data=json.dumps({"IdentityId": r["IdentityId"],
                                                 "Logins": {"cognito-identity.amazonaws.com": r["Token"]}}))
        if status != 200 or not isinstance(cr, dict):
            err = cr.get("__type", "") if isinstance(cr, dict) else ""
            if "NotAuthorized" in err or "ResourceNotFound" in err:
                raise CloudAuthError("Cognito hat die Anmeldung abgelehnt")
            raise CloudError("GetCredentialsForIdentity: HTTP %s" % status)
        try:
            x = cr["Credentials"]
            self._creds = {"uid": uid, "expires_at": float(x["Expiration"]),
                           "aws": {"access_key_id": x["AccessKeyId"], "secret_access_key": x["SecretKey"],
                                   "session_token": x["SessionToken"]}}
        except (KeyError, TypeError, ValueError):
            raise CloudError("GetCredentialsForIdentity: unerwartete Antwort")
        LOG.info("[%s] Uconnect-Anmeldung erfolgreich", self.account.get("name") or self.acc_id)

    def _ensure(self):
        with self._lock:
            if self._creds is None or time.time() >= self._creds["expires_at"] - 300:
                try:
                    self.login()
                except CloudAuthError as e:
                    mark_rejected(self.acc_id, e)
                    raise
            return self._creds

    # ---- signed API -------------------------------------------------------
    def request(self, method, path, endpoint=None, params=None, body=None, _retry=True):
        import requests
        creds = self._ensure()
        base, key = endpoint or self.brand["api"]
        url = base + path.replace("{uid}", creds["uid"])
        if params:
            url += "?" + urlencode([(k, str(v)) for k, v in params.items()])
        data = json.dumps(body).encode("utf-8") if body is not None else b""
        headers = _u_api_headers(self.brand, key)
        headers.update(sigv4_sign(method, url, headers, data, creds["aws"], self.brand["region"]))
        try:
            r = self.session.request(method, url, headers=headers, data=data or None, timeout=30)
        except requests.RequestException as e:
            raise CloudError("%s %s: %s" % (method, urlsplit(url).path, e))
        js = _json(r.text) if r.text else None
        msg = str(js.get("message", "") if isinstance(js, dict) else r.text).lower()
        if _retry and r.status_code in (401, 403) and "expired" in msg and ("token" in msg or "signature" in msg):
            self._creds = None
            return self.request(method, path, endpoint, params, body, _retry=False)
        if r.status_code >= 400:
            raise _UApiError("%s %s: HTTP %s" % (method, urlsplit(url).path, r.status_code), r.status_code,
                             js if js is not None else r.text[:300])
        if r.text and js is None:
            raise _UApiError("%s %s: ungültige Antwort" % (method, urlsplit(url).path), r.status_code)
        return js if isinstance(js, dict) else {}

    def _vpath(self, version, vin, suffix=""):
        return "/%s/accounts/{uid}/vehicles/%s/%s" % (version, vin, suffix)

    # ---- plugin interface -------------------------------------------------
    def vehicles(self):
        r = self.request("GET", "/v4/accounts/{uid}/vehicles/",
                         params={"stage": "ALL", "sdp": "ALL", "brand": self.brand["brand_code"]})
        items = r.get("vehicles")
        if not isinstance(items, list):
            raise CloudError("Fahrzeugliste: keine Fahrzeuge in der Antwort")
        out = []
        for it in items:
            if not isinstance(it, dict) or not it.get("vin"):
                continue
            vin = it["vin"]
            self._items[vin] = it
            if it.get("sdp"):
                self._sdp[vin] = it["sdp"]
            rec = u_parse_vehicle(it)
            mot = {"Electric": "Electric", "Hybrid": "Hybrid", "Thermic": "Thermic"}[u_vehicle_type(rec)]
            out.append({"vin": vin, "id": vin, "brand": (rec.get("make") or self.account["brand"]).title(),
                        "label": rec.get("nickname") or rec.get("model"), "motorization": mot,
                        "model": rec.get("model"), "cloud": "uconnect",
                        "commands": [c for c, names in UCONNECT_COMMAND_MAP.items()
                                     if any(self._supported(n, rec["services"]) for n in names)]})
        return out

    @staticmethod
    def _supported(name, services):
        return any(s in services for s in _U_COMMAND_SERVICES.get(name, (name,)))

    def _info(self, vin):
        services = u_parse_vehicle(self._items.get(vin) or {"vin": vin})["services"]
        versions = ["v4", "v3"] if "CPCOOP" in services else ["v3", "v4"]
        pref = self._status_version.get(vin)
        if pref:
            versions.remove(pref)
            versions.insert(0, pref)
        for i, ver in enumerate(versions):
            try:
                r = self.request("GET", self._vpath(ver, vin, "status/"))
            except _UApiError as e:
                if e.status not in (400, 404, 502) or i == len(versions) - 1:
                    raise
                continue
            self._status_version[vin] = ver
            return r
        return None

    def status(self, vin):
        """Status of one vehicle in the PSA layout ({} = nothing reported yet)."""
        if vin not in self._items:
            self.vehicles()
        parts = {}
        for name, fn in (("info", lambda: self._info(vin)),
                         ("location", lambda: self.request("GET", self._vpath("v1", vin, "location/lastknown/"))),
                         ("remote", lambda: self.request("GET", self._vpath("v1", vin, "remote/status/")))):
            try:
                parts[name] = fn()
            except _UApiError as e:          # not every vehicle supports every endpoint
                LOG.debug("%s: %s nicht verfügbar: %s", vin, name, e)
        rec = u_parse_vehicle(self._items.get(vin) or {"vin": vin}, parts.get("info"), parts.get("remote"),
                              parts.get("location"))
        self.vehicle_records[vin] = rec
        return u_normalize(rec)

    def refresh_rights(self, vins, rights=None, force=False):
        return rights or {}

    # ---- remote commands ----------------------------------------------------
    def _pin_auth(self, vin):
        pin = load_credentials(self.acc_id).get("pin")
        if not pin:
            raise PinError("Remote-Befehle brauchen die PIN der App (Tab Anmeldung)")
        sdp = self._sdp.get(vin) or "ignite"
        cached = self._pin_tokens.get(sdp)
        if cached and time.time() < cached[1]:
            return cached[0]
        try:
            r = self.request("POST", "/v1/accounts/{uid}/%s/pin/authenticate/" % sdp, endpoint=self.brand["mfa"],
                             body={"pin": base64.b64encode(str(pin).encode("utf-8")).decode("ascii")})
        except _UApiError as e:
            if e.status and 400 <= e.status < 500:
                raise PinError("PIN abgelehnt (HTTP %s)" % e.status)
            raise
        token = r.get("token")
        if not isinstance(token, str) or not token:
            raise PinError("PIN abgelehnt")
        expiry = r.get("expiry")
        if isinstance(expiry, (int, float)) and expiry / 1000.0 > 15:
            self._pin_tokens[sdp] = (token, time.time() + expiry / 1000.0 - 15)
        return token

    def _resolve(self, name, services):
        if name == "CNOW" and "CNOW2" in services:
            return "START_CHARGE"
        if name == "DEEPREFRESH" and "DEEPREFRESH2" in services:
            return "DEEPREFRESH_V2"
        return name

    def command(self, vin, cmd, param=None):
        """Send a plugin command; returns (ok, text). Blocks until the car answered (max. 90 s)."""
        names = UCONNECT_COMMAND_MAP.get(cmd)
        if not names:
            return False, "wird bei %s nicht unterstützt" % self.account["brand"]
        if vin not in self._items:
            self.vehicles()
        services = u_parse_vehicle(self._items.get(vin) or {"vin": vin})["services"]
        name = next((n for n in names if self._supported(n, services)), names[0])
        name = self._resolve(name, services)
        pin_auth = self._pin_auth(vin)
        corr = None
        while True:
            version, url, fallback = _U_COMMANDS[name]
            wire = "DEEPREFRESH" if name == "DEEPREFRESH_V2" else name
            try:
                r = self.request("POST", self._vpath(version, vin, url), body={"command": wire, "pinAuth": pin_auth})
            except _UApiError as e:
                if e.status in (400, 403, 404) and fallback:
                    LOG.info("%s: Befehl %s (%s) HTTP %s – versuche %s", vin, name, version, e.status, fallback)
                    name = fallback
                    continue
                raise
            corr = r.get("correlationId")
            st = r.get("responseStatus") or r.get("requestStatus")
            if not isinstance(corr, str) or not corr or (isinstance(st, str) and st.lower() in _U_FAILED):
                return False, "abgelehnt: %s" % (r.get("debugMsg") or r.get("message") or st or "keine Kennung")
            break
        return self._wait(vin, corr)

    def _wait(self, vin, corr):
        deadline = time.time() + self.COMMAND_TIMEOUT
        endpoints = ["remote/%s/last-status/" % corr, "remote/%s/status/" % corr]
        while time.time() < deadline:
            time.sleep(2)
            for ep in list(endpoints):
                try:
                    r = self.request("GET", self._vpath("v1", vin, ep))
                    res = self._op_result(_u_str(r, "status") or _u_str(r, "responseStatus"))
                    if res is not None:
                        return res, ("ausgeführt" if res else "vom Fahrzeug abgelehnt")
                except _UApiError as e:
                    if e.status == 404:
                        endpoints.remove(ep)
            try:
                r = self.request("GET", self._vpath("v1", vin, "notifications/"))
                items = _u_get(r, "notifications", "items")
                for it in items if isinstance(items, list) else []:
                    if isinstance(it, dict) and it.get("correlationId") == corr:
                        res = self._op_result(_u_str(it, "notification", "data", "status"))
                        if res is not None:
                            return res, ("ausgeführt" if res else "vom Fahrzeug abgelehnt")
            except _UApiError:
                pass
        return False, "keine Antwort (Timeout)"

    @staticmethod
    def _op_result(status):
        if status is None:
            return None
        s = status.lower()
        return True if s in _U_OP_OK else (False if s in _U_OP_FAIL else None)


# ==========================================================================
# Leapmotor (international cloud)
# ==========================================================================
_L_BASE = "https://appgateway.leapmotor-international.de"
_L_PREFIX = "/carownerservice/oversea"
_L_LOGIN = _L_PREFIX + "/acct/v1/login"
_L_REFRESH = _L_PREFIX + "/acct/v1/token/refresh"
_L_VEHICLES = _L_PREFIX + "/vehicle/v1/list"
_L_STATUS = _L_PREFIX + "/vehicle/v1/status/get/%s"
_L_CERT_SYNC = _L_PREFIX + "/vehicle/v1/cert/sync"
_L_PIN_VERIFY = _L_PREFIX + "/vehicle/v1/operPwd/verify"
_L_REMOTE = _L_PREFIX + "/vehicle/v1/app/remote/ctl"
_L_REMOTE_RESULT = _L_PREFIX + "/vehicle/v1/app/remote/ctl/result/query"
_L_PLAN = _L_PREFIX + "/vehicle/v1/app/remote/ctl/getAppointment"
_L_PLAN_CMD = "190"
_L_PLAN_CONFIRM = 300      # seconds a sent plan change is shown before the car reports it
_L_APP_VERSION, _L_SOURCE, _L_CHANNEL, _L_LANGUAGE, _L_DEVICE_TYPE = "1.12.3", "leapmotor", "1", "en-GB", "1"
_L_P12_ENC_ALG, _L_POLICY_ID = "1", "20260204"
# The login only answers a client presenting the mobile app's TLS certificate. Like HA it is not
# shipped: it is downloaded once (first login) and kept in DATADIR/leapmotor; a file put there by
# hand is used as is.
_L_APP_CERT_URL = "https://raw.githubusercontent.com/markoceri/leapmotor-certs/main/app.crt"
_L_APP_KEY_URL = "https://raw.githubusercontent.com/markoceri/leapmotor-certs/main/app.key"
_L_LOGIN_REFUSED = "302010108"
_L_PIN_AES_KEY, _L_PIN_AES_IV = "f1cf0c025baec0e2", "6b6a1fe94e133fd7"
_L_STATUS_ALIASES = {"b05": "c10", "b10": "c10", "b11": "c10"}
LEAP_COMMAND_MAP = {
    "lock": ("110", '{"value":"lock"}'),
    "unlock": ("110", '{"value":"unlock"}'),
    "horn": ("120", '{"value":"true"}'),
    "precond_start": ("170", '{"circle":"out","mode":"nohotcold","operate":"manual","position":"all",'
                             '"temperature":"24","windlevel":"4","wshld":"1"}'),
    "precond_stop": ("170", '{"operate":"off"}'),
    "battery_preheat_on": ("160", '{"value":"ptcon"}'),
    "battery_preheat_off": ("160", '{"value":"ptcoff"}'),
}
_L_PRECOND_STOP_T03 = ("170", '{"circle":"out","mode":"wind","operate":"off","position":"all","temperature":"26",'
                              '"windlevel":"3","wshld":"0"}')

_SM4_SBOX = bytes.fromhex(
    "d690e9fecce13db716b614c228fb2c052b679a762abe04c3aa44132649860699"
    "9c4250f491ef987a33540b43edcfac62e4b31ca9c908e89580df94fa758f3fa6"
    "4707a7fcf37317ba83593c19e6854fa8686b81b27164da8bf8eb0f4b70569d35"
    "1e240e5e6358d1a225227c3b01217887d40046579fd327524c3602e7a0c4c89e"
    "eabf8ad240c738b5a3f7f2cef96115a1e0ae5da49b341a55ad933230f58cb1e3"
    "1df6e22e8266ca60c02923ab0d534e6fd5db3745defd8e2f03ff6a726d6c5b51"
    "8d1baf92bbddbc7f11d95c411f105ad80ac13188a5cd7bbd2d74d012b8e5b4b0"
    "8969974a0c96777e65b9f109c56ec68418f07dec3adc4d2079ee5f3ed7cb3948")
_P12_SM4_ROUND_KEYS = (
    0x818FA553, 0xEBA3318D, 0x5FC3C93A, 0xBD1DADD9, 0xBB61CAB9, 0x000FD7EA, 0xDC6E0166, 0xDA937279,
    0x607EE786, 0xB548754C, 0x107330E4, 0xEA17C186, 0x0F56F74B, 0xB21E443C, 0xE1210FE2, 0x009995C8,
    0xE7529A48, 0x6EF474F6, 0x2AB06DF6, 0x43B11BE8, 0x359D4A14, 0xC29E2CDE, 0x30CF6A3E, 0x79D1C806,
    0x7C502387, 0xAAAB9BC6, 0xF0FE744B, 0x1CAFC872, 0x95A9D075, 0x88070D58, 0x22800475, 0x8391938B)


def _rotl(v, b):
    return ((v << b) & 0xFFFFFFFF) | (v >> (32 - b))


def _sm4_block(block):
    x = [int.from_bytes(block[i:i + 4], "big") for i in range(0, 16, 4)]
    for rk in _P12_SM4_ROUND_KEYS:
        t = x[1] ^ x[2] ^ x[3] ^ rk
        b = int.from_bytes(bytes(_SM4_SBOX[c] for c in t.to_bytes(4, "big")), "big")
        n = x[0] ^ b ^ _rotl(b, 2) ^ _rotl(b, 10) ^ _rotl(b, 18) ^ _rotl(b, 24)
        x = [x[1], x[2], x[3], n & 0xFFFFFFFF]
    return b"".join(v.to_bytes(4, "big") for v in reversed(x))


def leap_p12_password(account_id, uid):
    """Password of the account certificate bundle the login returns."""
    cn = hashlib.md5(str(account_id).encode("ascii")).hexdigest()
    digest = hashlib.sha256(("%s%s%s" % (cn, cn[::2], uid[1::2])).encode("ascii")).digest()
    pad = 16 - (len(digest) % 16)
    padded = digest + bytes([pad]) * pad
    enc = b"".join(_sm4_block(padded[o:o + 16]) for o in range(0, len(padded), 16))
    return base64.b64encode(enc[:12]).decode("ascii")[:15]


def leap_hkdf(ikm, salt, info, length=32):
    """HKDF-SHA256 (RFC 5869) - the key the session requests are signed with."""
    prk = hmac.new(salt.encode("utf-8"), ikm.encode("utf-8"), hashlib.sha256).digest()
    out, t, i = b"", b"", 1
    while len(out) < length:
        t = hmac.new(prk, t + info.encode("utf-8") + bytes([i]), hashlib.sha256).digest()
        out += t
        i += 1
    return out[:length]


def leap_encrypt_pin(pin, token):
    """Vehicle PIN encrypted the way remote commands expect it (operatePassword, AES-CBC)."""
    if not token:
        key, iv = _L_PIN_AES_KEY, _L_PIN_AES_IV
    elif len(token) < 64:
        raise CloudError("Sitzungs-Token zu kurz für die PIN-Verschlüsselung")
    else:
        key = hashlib.md5(token[:32].encode("utf-8")).hexdigest()[8:24]
        iv = hashlib.md5(token[32:64].encode("utf-8")).hexdigest()[8:24]
    data = str(pin).encode("utf-8")
    pad = 16 - len(data) % 16
    data += bytes([pad]) * pad
    try:
        from Crypto.Cipher import AES             # python3-pycryptodome (already a plugin dependency)
    except ImportError:
        from Cryptodome.Cipher import AES  # type: ignore
    enc = AES.new(key.encode("utf-8"), AES.MODE_CBC, iv.encode("utf-8")).encrypt(data)
    return base64.b64encode(enc).decode("ascii")


def leap_session_device_id(token, fallback):
    try:
        p = token.split(".")[1]
        p += "=" * (-len(p) % 4)
        parts = str(json.loads(base64.urlsafe_b64decode(p.encode("ascii"))).get("user_name") or "").split(",")
        if len(parts) >= 4 and parts[2]:
            return parts[2]
    except (AttributeError, IndexError, ValueError, TypeError):
        pass
    return fallback


def _crypto_lib():
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.serialization import pkcs12
        from cryptography import x509
        return serialization, pkcs12, x509
    except ImportError:
        raise CloudError("Für Leapmotor fehlt das Paket python3-cryptography – Plugin neu installieren "
                         "oder per SSH: sudo apt install python3-cryptography")


def leap_load_p12(b64, password):
    serialization, pkcs12, _x509 = _crypto_lib()
    key, cert, _extra = pkcs12.load_key_and_certificates(base64.b64decode(b64), password.encode("utf-8"))
    if key is None or cert is None:
        raise CloudError("Konto-Zertifikat ohne Schlüssel oder Zertifikat")
    return (cert.public_bytes(serialization.Encoding.PEM),
            key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                              serialization.NoEncryption()))


def leap_cert_dir():
    return os.path.join(core.DATADIR, "leapmotor")


def leap_app_certificate(session=None):
    """(cert_pem, key_pem) of the app certificate; downloaded once (like HA) and checked."""
    folder = leap_cert_dir()
    cp, kp = os.path.join(folder, "app_cert.pem"), os.path.join(folder, "app_key.pem")
    if not (os.path.exists(cp) and os.path.exists(kp)):
        import requests
        s = session or requests.Session()
        try:
            cert = s.get(_L_APP_CERT_URL, timeout=30)
            key = s.get(_L_APP_KEY_URL, timeout=30)
        except requests.RequestException as e:
            raise CloudError("App-Zertifikat für Leapmotor nicht ladbar: %s" % e)
        if cert.status_code != 200 or key.status_code != 200:
            raise CloudError("App-Zertifikat für Leapmotor nicht ladbar (HTTP %s/%s)" % (cert.status_code, key.status_code))
        _leap_validate(cert.content, key.content)
        os.makedirs(folder, exist_ok=True)
        for path, content in ((cp, cert.content), (kp, key.content)):
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
                f.write(content)
        LOG.info("Leapmotor: App-Zertifikat geladen")
    with open(cp, "rb") as f:
        cert_pem = f.read()
    with open(kp, "rb") as f:
        key_pem = f.read()
    return cert_pem, key_pem


def _leap_validate(cert_pem, key_pem):
    serialization, _p, x509 = _crypto_lib()
    try:
        cert = x509.load_pem_x509_certificate(cert_pem)
        key = serialization.load_pem_private_key(key_pem, password=None)
    except (ValueError, TypeError) as e:
        raise CloudError("App-Zertifikat für Leapmotor ungültig: %s" % e)
    fmt = (serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    if cert.public_key().public_bytes(*fmt) != key.public_key().public_bytes(*fmt):
        raise CloudError("App-Zertifikat und Schlüssel für Leapmotor passen nicht zusammen")


def _ssl_context(cert_pem, key_pem):
    """TLS context presenting a client certificate. The gateway's own certificate is self-signed,
    so it is not verified (the official app does not either)."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    folder = tempfile.mkdtemp(dir=core.LOGDIR if os.path.isdir(core.LOGDIR) else None)
    try:
        paths = []
        for name, content in (("c.pem", cert_pem), ("k.pem", key_pem)):
            p = os.path.join(folder, name)
            with os.fdopen(os.open(p, os.O_WRONLY | os.O_CREAT, 0o600), "wb") as f:
                f.write(content)
            paths.append(p)
        ctx.load_cert_chain(*paths)
    except (ssl.SSLError, OSError, ValueError) as e:
        raise CloudError("Client-Zertifikat unbrauchbar: %s" % e)
    finally:
        for name in ("c.pem", "k.pem"):
            with contextlib.suppress(OSError):
                os.remove(os.path.join(folder, name))
        with contextlib.suppress(OSError):
            os.rmdir(folder)
    return ctx


def _ctx_session(ctx):
    import requests
    from requests.adapters import HTTPAdapter

    class _Adapter(HTTPAdapter):
        def init_poolmanager(self, *a, **kw):
            kw["ssl_context"] = ctx
            return HTTPAdapter.init_poolmanager(self, *a, **kw)

    s = requests.Session()
    s.verify = False
    s.mount("https://", _Adapter())
    try:
        import urllib3
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    except Exception:  # noqa: BLE001
        pass
    return s


def _form(params):
    return "&".join("%s=%s" % (k, quote(str(v), safe="")) for k, v in params.items())


class _LApiError(CloudError):
    def __init__(self, msg, http_status=None, code=None):
        CloudError.__init__(self, msg)
        self.http_status = http_status
        self.code = code

    @property
    def is_token_error(self):
        m = str(self).lower()
        return self.http_status == 401 or ("token" in m and any(x in m for x in ("invalid", "expire", "unauthorized", "not valid")))


def _lf(raw):
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _li(raw):
    v = _lf(raw)
    return int(v) if v is not None else None


def _lon(raw):
    v = _lf(raw)
    return None if v is None else v != 0


_L_NAMED_FIELDS = {"soc": "1204", "chargeRemainTime": "1200", "batteryCurrent": "1178", "batteryVoltage": "1177",
                   "expectedMileage": "3260", "speed": "1319", "totalMileage": "1318", "gearStatus": "1010",
                   "latitude": "3725", "longitude": "3724", "acSwitch": "1938"}
_L_NAMED_FLAGS = {"driverDoorLockStatus": "1298", "lbcmDriverDoorStatus": "1277", "rbcmDriverDoorStatus": "1278",
                  "lbcmLeftRearDoorStatus": "1279", "rbcmRightRearDoorStatus": "1280", "bbcmBackDoorStatus": "1281",
                  "bcmKeyPositionOn3": "1258"}
_L_DOORS = (("Driver", "1277"), ("Passenger", "1278"), ("RearLeft", "1279"), ("RearRight", "1280"), ("Trunk", "1281"))


def leap_signals(status):
    raw = status.get("signal")
    sig = dict(raw) if isinstance(raw, dict) else {}
    for name, s in _L_NAMED_FIELDS.items():
        if status.get(name) is not None:
            sig.setdefault(s, status[name])
    for name, s in _L_NAMED_FLAGS.items():
        if status.get(name) is not None:
            sig.setdefault(s, 1 if status[name] else 0)
    if status.get("chargeState") is not None:
        cs = _li(status["chargeState"])
        sig.setdefault("1149", cs)
        sig.setdefault("47", 1 if cs in (1, 2) else 0)
    ts = status.get("collectTimeMs") if status.get("collectTimeMs") is not None else status.get("collectTime")
    if ts is not None:
        sig.setdefault("sts", ts)
    return sig


def leap_has_fuel(status):
    sig = leap_signals(status)
    return any(sig.get(s) is not None for s in ("3235", "3259"))


def _l_cannot_charge(sig):
    speed = _lf(sig.get("1319"))
    return _li(sig.get("1010")) in (1, 2, 3) or (speed is not None and speed > 0) or _lon(sig.get("1258")) is True


def _l_power_kw(sig):
    cur, volt = _lf(sig.get("1178")), _lf(sig.get("1177"))
    if cur is None or volt is None:
        return None
    if abs(cur) < 1.0:
        return 0.0
    p = abs(cur * volt) / 1000.0
    if abs(cur) < 3.0 and _li(sig.get("1200")) is None and p < 1.0:
        return None
    return round(p, 3)


def _l_plugged(sig):
    if _l_cannot_charge(sig):
        return False
    conn = _li(sig.get("1149"))
    if conn is not None:
        return conn in (1, 2, 3, 4)
    return _lon(sig.get("47"))


def _l_charging(sig):
    if _l_plugged(sig) is False:
        return False
    conn, rem, cur, p = _li(sig.get("1149")), _li(sig.get("1200")), _lf(sig.get("1178")), _l_power_kw(sig)
    if cur is not None:
        if abs(cur) < 1.0:
            return conn == 2 and rem is not None and rem > 0
        if abs(cur) < 3.0:
            return rem is not None and (rem > 0 or (p is not None and p >= 1.0))
        return rem is not None or (p is not None and p >= 1.0)
    if p is not None:
        return p >= 1.0 and rem is not None
    return conn == 2


def leap_normalize(status):
    """Leapmotor status (data) -> PSA status layout (HA client/leapmotor/status.py)."""
    sig = leap_signals(status)
    if not sig:
        return {}
    created = None
    ts = _lf(sig.get("sts"))
    if ts and ts > 0:
        if ts > 1e11:
            ts /= 1000.0
        try:
            created = datetime.datetime.fromtimestamp(ts, UTC).isoformat()
        except (OverflowError, OSError, ValueError):
            created = None
    res = {"createdAt": created}
    if created:
        res["updatedAt"] = created
    if sig.get("1318") is not None:
        res["odometer"] = {"mileage": _lf(sig["1318"]), "createdAt": created}
    speed, gear = _lf(sig.get("1319")), _li(sig.get("1010"))
    if speed is not None or gear is not None:
        res["kinetic"] = {"speed": speed, "moving": bool((speed or 0) > 0 or gear in (1, 3)), "createdAt": created}
    ready = _lon(sig.get("1258"))
    if ready is not None:
        res["ignition"] = {"type": "StartUp" if ready else "Stop", "createdAt": created}
    out_temp = _lf(status.get("outdoorTemp"))
    if out_temp is not None:
        res["environment"] = {"air": {"temp": out_temp, "createdAt": created}}
    plugged, charging = _l_plugged(sig), _l_charging(sig)
    ch = {"plugged": plugged}
    if charging:
        ch["status"] = "InProgress"
        rem = _li(sig.get("1200"))
        if rem and rem < 24 * 60:
            ch["remainingTime"] = "PT%dH%dM" % (rem // 60, rem % 60)
        dc = _lon(sig.get("1197"))
        if dc is not None:
            ch["chargingMode"] = "Quick" if dc else "Slow"
        p = _l_power_kw(sig)
        if p:
            ch["chargingRate"] = p
    elif plugged:
        ch["status"] = "Finished" if _lon(sig.get("3736")) else "Stopped"
    elif plugged is False:
        ch["status"] = "Disconnected"
    el = {"type": "Electric", "level": _lf(sig.get("1204")), "autonomy": _lf(sig.get("3260")), "createdAt": created,
          "extension": {"electric": {"charging": ch}}}
    dump = _lf(status.get("dumpEnergy"))
    if dump is not None and dump > 0:
        el["extension"]["electric"]["battery"] = {"load": {"residual": dump}}
    plan = (status.get("config") or {}).get("3") if isinstance(status.get("config"), dict) else None
    plan = leap_plan(plan)
    if plan.get("percent") is None and status.get("chargesocSetting") is not None:
        plan = dict(leap_plan({}), percent=status["chargesocSetting"])
    if _li(plan.get("percent")) is not None:
        res["chargingPlan"] = plan
    if plan:
        begin = plan.get("beginTime")
        try:
            hh, mm = (int(x) for x in str(begin).split(":")[:2])
            if 0 <= hh <= 23 and 0 <= mm <= 59:
                ch["nextDelayedTime"] = "PT%dH%dM" % (hh, mm)
        except (TypeError, ValueError):
            pass
    res["energies"] = [el]
    res["energy"] = [{"type": "Electric", "updatedAt": created}]
    if leap_has_fuel(status):
        res["energies"].append({"type": "Fuel", "level": _lf(sig.get("3235")), "autonomy": _lf(sig.get("3259")),
                                "createdAt": created})
        res["energy"].append({"type": "Fuel", "updatedAt": created})
    doors = {"createdAt": created}
    locked = _li(sig.get("1298"))
    if locked in (0, 1):
        doors["lockedStates"] = ["Locked" if locked == 1 else "Unlocked"]
    opening = [{"identifier": ident, "state": "Open" if _lon(sig[s]) else "Closed"}
               for ident, s in _L_DOORS if sig.get(s) is not None]
    if opening:
        doors["opening"] = opening
    if len(doors) > 1:
        res["doorsState"] = doors
    climate = _lon(sig.get("1938"))
    if climate is not None:
        res["preconditioning"] = {"airConditioning": {"status": "Enabled" if climate else "Disabled", "createdAt": created}}
    lon = next((_lf(sig.get(k)) for k in ("2", "3724", "2191") if _lf(sig.get(k)) is not None), None)
    lat = next((_lf(sig.get(k)) for k in ("3", "3725", "2190") if _lf(sig.get(k)) is not None), None)
    if lon is not None and lat is not None and not (lon == 0 and lat == 0):
        res["lastPosition"] = {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
                               "properties": {"createdAt": created}}
    heating = _li(sig.get("1186"))
    if heating is not None:
        res["batteryPreheating"] = {"status": "Enabled" if heating == 4 else "Disabled"}
    return res


def leap_plan(plan):
    """Charging plan with one set of names (status and plan endpoint differ), like HA charging_plan()."""
    if not isinstance(plan, dict):
        return {}
    return {"isEnable": plan.get("isEnable", plan.get("chargeEnable")),
            "percent": plan.get("percent", plan.get("chargesoc")), "circulation": plan.get("circulation"),
            "cycles": plan.get("cycles"), "endTime": plan.get("endTime", plan.get("endtime")),
            "recharge": plan.get("recharge"), "beginTime": plan.get("beginTime", plan.get("starttime"))}


def leap_plan_complete(plan):
    return bool(_li(plan.get("isEnable")) in (0, 1) and plan.get("beginTime") and plan.get("endTime")
                and plan.get("cycles") and _li(plan.get("percent")) is not None)


def leap_plan_content(plan):
    """The command content; the car only takes the whole plan."""
    return json.dumps({"chargeEnable": 1 if _li(plan["isEnable"]) else 0, "chargesoc": _li(plan["percent"]),
                       "circulation": _li(plan.get("circulation")) or 0, "cycles": str(plan["cycles"]),
                       "endtime": str(plan["endTime"]), "recharge": _li(plan.get("recharge")) or 0,
                       "starttime": str(plan["beginTime"])}, separators=(",", ":"))


def leap_plan_changes(cmd, param, plan):
    """Plugin command -> changed plan fields; None = not a plan command."""
    if cmd in ("charge_schedule_on", "charge_schedule_off"):
        return {"isEnable": 1 if cmd.endswith("_on") else 0}
    if cmd == "set_charge_limit":
        limit = _li(param)
        if limit is None or not 15 <= limit <= 100:
            raise CloudError("Ladelimit bei Leapmotor: 15 bis 100 %")
        return {"percent": limit}
    if cmd == "charge_time":
        try:
            hh, mm = (int(x) for x in str(param).split(":")[:2])
        except (TypeError, ValueError):
            hh = mm = -1
        if not (0 <= hh <= 23 and 0 <= mm <= 59):
            raise CloudError("Ladezeit als HH:MM angeben")
        sec = ":00" if str(plan.get("beginTime") or "").count(":") == 2 else ""
        return {"beginTime": "%02d:%02d%s" % (hh, mm, sec), "isEnable": 1}    # a start time needs the plan on
    return None


class LeapmotorClient(object):
    """Synchronous Leapmotor client for one plugin account."""

    cloud = "leapmotor"
    min_interval = 120

    def __init__(self, cfg, acc_id):
        self.cfg = cfg
        self.account = core.account(cfg, acc_id)
        self.acc_id = self.account["id"]
        self.app = {"locale": "de-DE", "brand": "Leapmotor"}
        self._lock = threading.RLock()
        self._app_session = None
        self._acc_session = None
        self._status_paths = {}
        self._vehicles = {}
        self._plans = {}          # vin -> last reported charging plan
        self._plan_sent = {}      # vin -> {"changes", "ts"} until the car reports them
        self._clear()

    def _clear(self):
        self.user_id = self._token = self._refresh_token = self._sign_key = None
        c = load_credentials(self.acc_id)
        self._login_device = c.get("device_id") or uuid.uuid4().hex
        if c and not c.get("device_id"):
            c["device_id"] = self._login_device
            save_credentials(self.acc_id, c)
        self._device_id = self._login_device
        self._acc_session = None
        self._cert_synced = False

    def _secret(self):
        c = load_credentials(self.acc_id)
        if not c.get("email") or not c.get("password"):
            raise core.AuthError("Nicht angemeldet – bitte im Plugin unter 'Anmeldung' E-Mail und Passwort eingeben")
        if c.get("rejected"):
            raise CloudAuthError("Anmeldung abgelehnt (%s) – bitte E-Mail/Passwort neu eingeben"
                                 % (c.get("rejected_reason") or "falsche Zugangsdaten"))
        return c

    def _common_headers(self):
        return {"acceptLanguage": _L_LANGUAGE, "channel": _L_CHANNEL, "deviceType": _L_DEVICE_TYPE,
                "X-P12_ENC_ALG": _L_P12_ENC_ALG, "source": _L_SOURCE, "version": _L_APP_VERSION,
                "nonce": str(random.randint(100000, 9999999)), "deviceId": self._device_id,
                "timestamp": str(int(time.time() * 1000))}

    def _signed_headers(self, sign_params):
        h = self._common_headers()
        fields = {k: h[k] for k in ("acceptLanguage", "channel", "deviceId", "deviceType", "nonce", "source",
                                    "timestamp", "version")}
        fields.update(sign_params)
        h["sign"] = hmac.new(self._sign_key, "".join(str(v) for _k, v in sorted(fields.items())).encode("utf-8"),
                             hashlib.sha256).hexdigest()
        h.update({"Content-Type": "application/x-www-form-urlencoded", "userId": self.user_id, "token": self._token})
        return h

    def _post(self, label, path, headers, body, session):
        import requests
        try:
            r = session.post(_L_BASE + path, headers=headers, data=body.encode("utf-8"), timeout=60)
        except requests.RequestException as e:
            raise _LApiError("Leapmotor %s fehlgeschlagen: %s" % (label, e))
        res = _json(r.content.decode("utf-8", "replace"))
        if not isinstance(res, dict):
            raise _LApiError("Leapmotor %s: unerwartete Antwort (HTTP %s)" % (label, r.status_code), r.status_code)
        code, msg = res.get("code", res.get("result")), res.get("message")
        if r.status_code != 200 or code != 0:
            raise _LApiError("Leapmotor %s fehlgeschlagen: %s" % (label, msg or "HTTP %s" % r.status_code),
                             r.status_code, code)
        return res

    def _request(self, label, path, body=None, sign=None, app_cert=False):
        body = body or {}
        h = self._signed_headers(body if sign is None else sign)
        return self._post(label, path, h, _form(body), self._app_session if app_cert else self._acc_session)

    def _session_request(self, label, path, body=None, sign=None):
        self.ensure_login()
        try:
            return self._request(label, path, body, sign)
        except _LApiError as e:
            if not e.is_token_error:
                raise
            self._recover()
            return self._request(label, path, body, sign)

    def ensure_login(self):
        with self._lock:
            if self._token is None:
                try:
                    self._login()
                except CloudAuthError as e:
                    mark_rejected(self.acc_id, e)
                    raise

    def _recover(self):
        with self._lock:
            if self._refresh_token:
                try:
                    cur = self._refresh_token
                    data = self._request("token refresh", _L_REFRESH, {"refreshToken": cur}).get("data") or {}
                    if data.get("token"):
                        self._token = str(data["token"])
                        self._refresh_token = str(data.get("refreshToken") or "") or cur
                        return
                except _LApiError as e:
                    LOG.debug("Leapmotor Token-Erneuerung fehlgeschlagen, neue Anmeldung: %s", e)
            self._clear()
            self._login()

    def _login(self):
        c = self._secret()
        if self._app_session is None:
            self._app_session = _ctx_session(_ssl_context(*leap_app_certificate()))
        self._clear()
        h = self._common_headers()
        h["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
        h["sign"] = hashlib.sha256("".join([
            _L_LANGUAGE, _L_DEVICE_TYPE, self._device_id, "1", c["email"], "0", "1", h["nonce"], c["password"],
            _L_POLICY_ID, _L_SOURCE, h["timestamp"], _L_APP_VERSION]).encode("utf-8")).hexdigest()
        body = _form({"isRecoverAcct": "0", "password": c["password"], "policyId": _L_POLICY_ID, "loginMethod": "1",
                      "email": c["email"]})
        try:
            res = self._post("Anmeldung", _L_LOGIN, h, body, self._app_session)
        except _LApiError as e:
            if str(e.code) == _L_LOGIN_REFUSED:
                raise CloudAuthError("E-Mail oder Passwort falsch")
            raise
        data = res.get("data") or {}
        try:
            token = str(data["token"])
            sign_key = leap_hkdf(str(data["signIkm"]), str(data["signSalt"]), str(data["signInfo"]))
            pem = leap_load_p12(str(data["base64Cert"]), leap_p12_password(data["id"], str(data["uid"])))
        except (KeyError, TypeError, ValueError) as e:
            raise CloudError("Konto-Zertifikat der Anmeldung nicht lesbar: %s" % e)
        self._acc_session = _ctx_session(_ssl_context(*pem))
        self.user_id = str(data["id"])
        self._refresh_token = str(data.get("refreshToken") or "") or None
        self._sign_key = sign_key
        self._device_id = leap_session_device_id(token, self._login_device)
        self._token = token
        LOG.info("[%s] Leapmotor-Anmeldung erfolgreich", self.account.get("name") or self.acc_id)

    def login(self):
        with self._lock:
            self._token = None
        self.ensure_login()

    # ---- plugin interface -------------------------------------------------
    def vehicles(self):
        data = self._session_request("Fahrzeugliste", _L_VEHICLES).get("data") or {}
        out = []
        for bucket, shared in (("bindcars", False), ("sharedcars", True)):
            for it in data.get(bucket) or []:
                if not it.get("vin"):
                    continue
                vin = str(it["vin"])
                self._vehicles[vin] = {"car_type": str(it.get("carType") or ""), "shared": shared,
                                       "car_id": str(it["carId"]) if it.get("carId") is not None else None}
                out.append({"vin": vin, "id": vin, "brand": "Leapmotor", "motorization": "Electric",
                            "model": str(it.get("carType") or "").upper(), "cloud": "leapmotor",
                            "label": it.get("nickName") or it.get("carName"),
                            "commands": ["lock", "unlock", "horn", "precond_start", "precond_stop",
                                         "battery_preheat_on", "battery_preheat_off"] +
                                        ([] if str(it.get("carType") or "").upper() == "T03" else   # no effect there
                                         ["charge_time", "charge_schedule_on", "charge_schedule_off", "set_charge_limit"])})
        return out

    def _raw_status(self, vin):
        v = self._vehicles.get(vin) or {}
        model = v.get("car_type", "").strip().lower()
        path = self._status_paths.get(vin) or _L_STATUS_ALIASES.get(model, model or "c10")
        try:
            res = self._session_request("Status", _L_STATUS % path, {"vin": vin})
        except _LApiError as e:
            if e.http_status != 404 or path == "c10":
                raise
            path = "c10"
            res = self._session_request("Status", _L_STATUS % path, {"vin": vin})
        self._status_paths[vin] = path
        data = res.get("data") or {}
        if v.get("shared") and v.get("car_id") and not data.get("signal"):
            try:
                data = (self._session_request("Status", _L_STATUS % path, {"vin": vin, "carId": v["car_id"]},
                                              {"vin": vin}).get("data") or data)
            except _LApiError:
                pass
        return data

    def status(self, vin):
        if vin not in self._vehicles:
            self.vehicles()
        st = leap_normalize(self._raw_status(vin))
        plan = st.get("chargingPlan") or {}
        self._plans[vin] = plan
        sent = self._plan_sent.get(vin)
        if sent:                        # show a change just sent until the car reports it
            if (time.time() - sent["ts"] > _L_PLAN_CONFIRM
                    or all(str(plan.get(k)) == str(x) for k, x in sent["changes"].items())):
                self._plan_sent.pop(vin, None)
            elif st:
                st["chargingPlan"] = dict(plan, **sent["changes"])
        return st

    def _plan_command(self, vin, cmd, param):
        """(command id, content), changed fields for a charging plan command; None for other commands."""
        if cmd not in ("charge_time", "set_charge_limit", "charge_schedule_on", "charge_schedule_off"):
            return None
        if (self._vehicles.get(vin) or {}).get("car_type", "").upper() == "T03":
            raise CloudError("Ladelimit und Ladeplan gehen beim T03 nicht")
        plan = dict(self._plans.get(vin) or {}, **(self._plan_sent.get(vin) or {}).get("changes", {}))
        changes = leap_plan_changes(cmd, param, plan)
        if not leap_plan_complete(plan):
            data = self._session_request("Ladeplan", _L_PLAN, {"vin": vin, "cmdId": _L_PLAN_CMD}).get("data")
            if isinstance(data, str):
                try:
                    data = json.loads(data)
                except ValueError:
                    data = None
            stored = leap_plan(data)
            plan = {k: plan.get(k) if plan.get(k) not in (None, "") else x for k, x in stored.items()}
            changes = leap_plan_changes(cmd, param, plan)
        if not leap_plan_complete(plan):
            raise CloudError("Das Fahrzeug meldet keinen vollständigen Ladeplan – Ladeplan einmal in der "
                             "Leapmotor-App einstellen, dann erneut versuchen")
        return (_L_PLAN_CMD, leap_plan_content(dict(plan, **changes))), changes

    def refresh_rights(self, vins, rights=None, force=False):
        return rights or {}

    def command(self, vin, cmd, param=None):
        spec = LEAP_COMMAND_MAP.get(cmd)
        if cmd == "precond_stop" and (self._vehicles.get(vin) or {}).get("car_type", "").upper() == "T03":
            spec = _L_PRECOND_STOP_T03
        pin = load_credentials(self.acc_id).get("pin")
        if not pin:
            raise PinError("Remote-Befehle brauchen die PIN der App (Tab Anmeldung)")
        if vin not in self._vehicles:
            self.vehicles()
        self.ensure_login()
        changes = None
        planned = self._plan_command(vin, cmd, param)
        if planned:
            spec, changes = planned
        if not spec:
            return False, "wird bei Leapmotor nicht unterstützt"
        op = None
        for attempt in (0, 1):
            try:
                op = leap_encrypt_pin(pin, self._token)
                if not self._cert_synced:
                    self._request("Zertifikat-Abgleich", _L_CERT_SYNC, app_cert=True)
                    self._cert_synced = True
                try:
                    self._request("PIN-Prüfung", _L_PIN_VERIFY, {"operatePassword": op, "vin": vin})
                except _LApiError as e:
                    if e.is_token_error:
                        raise
                    raise PinError("PIN abgelehnt: %s" % e)
                break
            except PinError:
                raise
            except _LApiError as e:
                if attempt or not e.is_token_error:
                    raise
                self._recover()
        res = self._request("Befehl", _L_REMOTE, {"cmdContent": spec[1], "vin": vin, "cmdId": spec[0],
                                                   "operatePassword": op})
        ctl = res.get("data") or {}
        rid = ctl.get("remoteCtlId")
        if changes:
            old = (self._plan_sent.get(vin) or {}).get("changes", {})
            self._plan_sent[vin] = {"changes": dict(old, **changes), "ts": time.time()}
        if not rid:
            return True, "angenommen"
        timeout = max(int(ctl.get("queryRemoteCtlResultTimeout") or 30000), 1000) / 1000.0
        interval = max(int(ctl.get("queryInterval") or 2000), 250) / 1000.0
        deadline = time.time() + timeout
        while True:
            r = self._request("Befehlsergebnis", _L_REMOTE_RESULT, {"remoteCtlId": str(rid)})
            if r.get("data") == 1:
                return True, "ausgeführt"
            if time.time() + interval >= deadline:
                if changes:
                    self._plan_sent.pop(vin, None)      # show the car's own plan again
                return False, "keine Bestätigung vom Fahrzeug (Timeout)"
            time.sleep(interval)


# ==========================================================================
# Factory and helpers for the daemon / CLI
# ==========================================================================
def client(cfg, acc_id):
    acc = core.account(cfg, acc_id)
    return (LeapmotorClient if cloud_of(acc) == "leapmotor" else UconnectClient)(cfg, acc["id"])


def login(cfg, acc_id, email, password, pin=None):
    """Store the app login of a cloud account, check it and return the vehicles. A refused login
    is not kept (the old one stays)."""
    acc_id = core.account(cfg, acc_id)["id"]
    old = load_credentials(acc_id)
    new = {"email": (email or "").strip(), "password": password or old.get("password") or "",
           "pin": (pin if pin is not None else old.get("pin")) or "", "device_id": old.get("device_id"),
           "saved": int(time.time())}
    if not new["email"] or not new["password"]:
        raise CloudError("E-Mail-Adresse und Passwort angeben")
    if new["pin"] and not str(new["pin"]).isdigit():
        raise CloudError("Die PIN besteht nur aus Ziffern")
    new = {k: v for k, v in new.items() if v not in (None, "")}
    save_credentials(acc_id, new)
    try:
        cl = client(cfg, acc_id)
        cl.login()
        vehicles = cl.vehicles()
    except Exception:
        if old:
            save_credentials(acc_id, old)
        else:
            with contextlib.suppress(OSError):
                os.remove(core.credentials_file(acc_id))
        raise
    return vehicles


def set_pin(cfg, acc_id, pin):
    acc_id = core.account(cfg, acc_id)["id"]
    c = load_credentials(acc_id)
    if not c:
        raise CloudError("Zuerst mit E-Mail und Passwort anmelden")
    if pin and not str(pin).isdigit():
        raise CloudError("Die PIN besteht nur aus Ziffern")
    if pin:
        c["pin"] = str(pin)
    else:
        c.pop("pin", None)
    save_credentials(acc_id, c)


def info(acc_id):
    c = load_credentials(acc_id)
    email = c.get("email") or ""
    masked = (email[:2] + "…" + email[email.find("@"):]) if "@" in email else ""
    return {"cloud": True, "logged_in": bool(c.get("email") and c.get("password")) and not c.get("rejected"),
            "login_expired": bool(c.get("rejected")), "rejected_reason": c.get("rejected_reason"),
            "email": masked, "otp_activated": bool(c.get("pin")), "pin": bool(c.get("pin"))}


# ==========================================================================
# ABRP (A Better Routeplanner) live data, like HA (abrp_sync switch + abrp_token)
# ==========================================================================
ABRP_URL = "https://api.iternio.com/1/tlm/send"
ABRP_API_KEY = "1e28ad14-df16-49f0-97da-364c9154b44a"   # API key of the HA integration (public)


def abrp_telemetry(vals):
    """Telemetry for ABRP from the plugin values of one vehicle (HA base.py send_abrp_data)."""
    def num(k):
        v = vals.get(k)
        try:
            return float(v) if v is not None and v != "" else None
        except (TypeError, ValueError):
            return None
    tlm = {"utc": int(time.time()), "soc": num("battery"), "power": None, "speed": num("speed"),
           "lat": num("latitude"), "lon": num("longitude"),
           "is_charging": vals.get("charging") in (1, True),
           "is_dcfc": vals.get("charging") in (1, True) and vals.get("charging_mode") == "Quick",
           "is_parked": vals.get("engine") in (0, False)}
    for key, src in (("soh", "battery_health_resistance"), ("soh", "battery_health_capacity"),
                     ("elevation", "altitude"), ("ext_temp", "temperature"), ("odometer", "mileage"),
                     ("est_battery_range", "autonomy")):
        v = num(src)
        if v is not None:
            tlm[key] = v
    return tlm


def abrp_send(token, vals, session=None):
    """Push the current values to ABRP; returns (ok, text). Never raises."""
    if not token or len(token) != 36:
        return False, "ungültiger ABRP-Token"
    tlm = abrp_telemetry(vals)
    if tlm["soc"] is None:
        return False, "kein Akkustand"
    try:
        import requests
        s = session or requests
        r = s.post(ABRP_URL, params={"api_key": ABRP_API_KEY, "token": token, "tlm": json.dumps(tlm)}, timeout=30)
        res = _json(r.text)
        if isinstance(res, dict) and res.get("status") == "ok":
            return True, "ok"
        return False, "unerwartete Antwort: %s" % (r.text[:120],)
    except Exception as e:  # noqa: BLE001
        return False, str(e)
