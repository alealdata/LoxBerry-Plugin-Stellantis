# -*- coding: utf-8 -*-
"""Core library of the LoxBerry Stellantis Vehicles plugin.

Re-implements the behaviour of the Home Assistant integration
"homeassistant-stellantis-vehicles" (andreadegiovine, MIT licence):
  * OAuth2 authorisation-code login against the brand IDP
  * connectedcar v4 REST API (vehicles, status)
  * remote commands via the Stellantis MQTT broker (mwa.mpsa.com)
    using the inwebo OTP flow (SMS + PIN)
"""

import base64
import contextlib
import datetime as dt
import json
import logging
import os
import re
import sys
import time
import urllib.parse
import uuid

import brands


class _LazyRequests(object):
    """'requests' is imported on first use only: most CLI calls of the web UI (catalog, accounts,
    info, templates ...) need no network, and the import costs ~0.1 s on a PC / ~1 s on a Raspberry Pi."""
    _mod = None

    def __getattr__(self, name):
        if _LazyRequests._mod is None:
            import requests as _r
            try:   # Miniserver HTTPS uses a self-signed certificate
                _r.packages.urllib3.disable_warnings()
            except Exception:  # noqa: BLE001
                pass
            _LazyRequests._mod = _r
        return getattr(_LazyRequests._mod, name)


requests = _LazyRequests()

try:
    import fcntl  # Linux only (LoxBerry); allows local tests on Windows
except ImportError:  # pragma: no cover
    fcntl = None

LOG = logging.getLogger("stellantis")

# --------------------------------------------------------------------------
# Paths
# --------------------------------------------------------------------------
BINDIR = os.path.dirname(os.path.abspath(__file__))
PLUGIN_FOLDER = os.path.basename(BINDIR)
if os.environ.get("STELLANTIS_BASE"):           # local development
    _base = os.environ["STELLANTIS_BASE"]
    CONFIGDIR = os.path.join(_base, "config")
    DATADIR = os.path.join(_base, "data")
    LOGDIR = os.path.join(_base, "log")
    LBHOME = _base
else:
    LBHOME = os.environ.get("LBHOMEDIR") or os.path.abspath(os.path.join(BINDIR, "..", "..", ".."))
    CONFIGDIR = os.path.join(LBHOME, "config", "plugins", PLUGIN_FOLDER)
    DATADIR = os.path.join(LBHOME, "data", "plugins", PLUGIN_FOLDER)
    LOGDIR = os.path.join(LBHOME, "log", "plugins", PLUGIN_FOLDER)

CONFIG_FILE = os.path.join(CONFIGDIR, "stellantis.json")
TOKEN_FILE = os.path.join(DATADIR, "tokens.json")
LOCK_FILE = os.path.join(DATADIR, "tokens.lock")
STATE_FILE = os.path.join(LOGDIR, "state.json")   # runtime data -> LoxBerry RAM disk (spares the SD card)
SPOOL_DIR = os.path.join(DATADIR, "queue")
OTP_DIR = os.path.join(DATADIR, "otp")           # downloaded otp package lives here
OTP_PICKLE = os.path.join(DATADIR, "otp.pickle")
CREDENTIALS_FILE = os.path.join(DATADIR, "credentials.json")   # optional, chmod 600
LOG_FILE = os.path.join(LOGDIR, "stellantis.log")
GENERAL_JSON = os.path.join(LBHOME, "config", "system", "general.json")

# --------------------------------------------------------------------------
# API constants (from the HA integration)
# --------------------------------------------------------------------------
API_BASE_URL = "https://api.groupe-psa.com"
VEHICLES_URL = API_BASE_URL + "/connectedcar/v4/user/vehicles"
CAR_ASSOCIATIONS_URL = API_BASE_URL + "/applications/cvs/v4/mauv/car-associations"
SMS_CODE_URL = API_BASE_URL + "/applications/cvs/v4/mobile/smsCode"
MQTT_TOKEN_URL = API_BASE_URL + "/connectedcar/v4/virtualkey/remoteaccess/token"

MQTT_SERVER = "mwa.mpsa.com"
MQTT_PORT = 8885
MQTT_KEEPALIVE = 120
MQTT_USERNAME = "IMA_OAUTH_ACCESS_TOKEN"
MQTT_RESP_TOPIC = "psa/RemoteServices/to/cid/"
MQTT_EVENT_TOPIC = "psa/RemoteServices/events/MPHRTServices/"
MQTT_REQ_TOPIC = "psa/RemoteServices/from/cid/"
MQTT_REFRESH_TOKEN_TTL = 60 * 24 * 3      # minutes
INWEBO_ACCESS_ID = "bb8e981582b0f31353108fb020bead1c"



def _apply_ha_overrides():
    """Values taken over from the Home Assistant integration by ha_sync.py (DATADIR/ha_sync/overrides.json)."""
    global API_BASE_URL, VEHICLES_URL, CAR_ASSOCIATIONS_URL, SMS_CODE_URL, MQTT_TOKEN_URL, MQTT_SERVER, \
        MQTT_PORT, MQTT_USERNAME, MQTT_RESP_TOPIC, MQTT_EVENT_TOPIC, MQTT_REQ_TOPIC
    try:
        with open(os.path.join(DATADIR, "ha_sync", "overrides.json"), "r", encoding="utf-8") as f:
            o = json.load(f)
    except (OSError, ValueError):
        return
    if not isinstance(o, dict) or not o:
        return
    if str(o.get("API_BASE_URL", "")).startswith("https://"):
        API_BASE_URL = o["API_BASE_URL"].rstrip("/")
    car_base = o.get("CAR_API_BASE_URL", "/connectedcar/v4/user")
    VEHICLES_URL = API_BASE_URL + car_base + "/vehicles"
    CAR_ASSOCIATIONS_URL = API_BASE_URL + o.get("GET_USER_INFO_URL", "/applications/cvs/v4/mauv/car-associations")
    SMS_CODE_URL = API_BASE_URL + o.get("GET_OTP_URL", "/applications/cvs/v4/mobile/smsCode")
    MQTT_TOKEN_URL = API_BASE_URL + o.get("GET_MQTT_TOKEN_URL", "/connectedcar/v4/virtualkey/remoteaccess/token")
    MQTT_SERVER = o.get("MQTT_SERVER") or MQTT_SERVER
    try:
        MQTT_PORT = int(o.get("MQTT_PORT") or MQTT_PORT)
    except (TypeError, ValueError):
        pass
    MQTT_USERNAME = o.get("MQTT_USERNAME") or MQTT_USERNAME
    MQTT_RESP_TOPIC = o.get("MQTT_RESP_TOPIC") or MQTT_RESP_TOPIC
    MQTT_EVENT_TOPIC = o.get("MQTT_EVENT_TOPIC") or MQTT_EVENT_TOPIC
    MQTT_REQ_TOPIC = o.get("MQTT_REQ_TOPIC") or MQTT_REQ_TOPIC


_apply_ha_overrides()

# Countries for which the API delivers temperatures in Fahrenheit (as in HA)
FAHRENHEIT_COUNTRIES = {"US", "BS", "BZ", "KY", "PW", "FM", "MH", "GU", "MP", "AS", "VI", "LR", "MM", "GB"}

KWH_CORRECTION = 1.343

DEFAULT_CONFIG = {
    "brand": "MyPeugeot",
    "country": "AT",
    "poll_interval": 60,
    "topic": "stellantis",
    "remote_commands": False,
    "mqtt_live_updates": True,
    "battery_values_correction": False,
    "loglevel": "INFO",
    "cmd_key": "",
    "map_key": "",
    "notify_server_down": True,           # LoxBerry notification (e-mail) when a Stellantis server is offline ...
    "notify_server_up": True,             # ... and when it works again
    "notify_server_minutes": 15,          # only for outages lasting at least this long
    "notify_login": True,                 # LoxBerry notification when a login has expired
    "geocode": True,                      # reverse geocoding of the vehicle position
    "geocode_url": "https://nominatim.openstreetmap.org/reverse",
    "geocode_min_distance": 25,           # metres the car must move before a new lookup
    "udp_enabled": False,                 # send numeric values via UDP to the Miniserver
    "udp_ms": "1",                        # LoxBerry Miniserver number or an IP address
    "udp_port": 7050,
    "udp_cmd_enabled": False,             # receive commands via UDP
    "udp_cmd_port": 7051,
    "udp_cmd_allow": "",                  # allowed sender IPs (comma separated); empty = Miniserver IP
    "mqtt_udp_port": 11883,               # Miniserver UDP port used by the MQTT Gateway (templates only)
    "mqtt_enabled": True,                 # publish values / receive commands via the LoxBerry MQTT broker
    "mqtt_gw_udp_port": 11884,            # UDP In-Port of the MQTT Gateway on the LoxBerry (command template)
    "text_http_enabled": False,           # push text values to Miniserver virtual text inputs via HTTP
    "use_vehicle_names": False,           # use the friendly name instead of the VIN in topics / UDP / inputs
    "places": [],                         # [{"id","name","type","lat","lon","radius"}] - home, work, charging ...
    "places_learning": True,              # learn recurring parking spots and suggest them as places
    "api_daily_budget": 3000,             # max. Stellantis API requests per account and 24 h (interval adapts)
    "logbook": True,                      # Fahrtenbuch: detect and store trips
    "logbook_interval": 60,               # seconds between position checks while driving (30-600)
    "logbook_stop_minutes": 5,            # a trip ends after this standstill time
    "defer_minutes": 30,                  # send climate / charging commands later if Stellantis is down (0 = off)
    "eco_poll": False,                    # parked and not charging: poll only every 5 min
    "ha_sync": True,                      # daily check of the Home Assistant integration for new releases
    "ha_sync_channel": "stable",          # stable | beta
    "backup_target": "",                  # extra daily backup into this folder (PC/NAS share, USB); "" = off
    "backup_target_kind": "config",       # config | full (full contains logins -> keep the share private)
    "backup_target_keep": 30,             # number of backups kept in the target folder
    "vehicles": {},           # VIN -> {"charge_limit": 0, "charge_time": "22:00", "name": ""}
}


class StellantisError(Exception):
    pass


class AuthError(StellantisError):
    """Re-login required."""


AUTH_EXPIRED_TEXT = "Anmeldung abgelaufen – bitte im Tab Anmeldung neu anmelden"


def oauth_expired(tok):
    """True once Stellantis rejected the refresh token (invalid_grant). Set by
    StellantisClient._refresh_oauth(); a new login replaces tok['oauth'] and clears it."""
    return bool((tok.get("oauth") or {}).get("expired"))


def logged_in(tok):
    """Usable login: a refresh token that Stellantis has not rejected yet."""
    oauth = tok.get("oauth") or {}
    return bool(oauth.get("refresh_token")) and not oauth.get("expired")


class RateLimited(StellantisError):
    """Stellantis answered HTTP 429 or the plugin's own limits were reached; pause until `until`."""

    def __init__(self, msg, until=0):
        super().__init__(msg)
        self.until = until


class OtpLimitError(StellantisError):
    """Daily OTP budget used up (Stellantis allows about 6 OTP codes per 24 h)."""

    def __init__(self, msg, until=0):
        super().__init__(msg)
        self.until = until


OTP_DAILY_LIMIT = 6
WAKEUP_LIMIT, WAKEUP_WINDOW = 6, 1200     # like HA: max. 6 wake-ups per 20 min and vehicle

SERVER_NAMES = {"login": "Anmeldeserver", "api": "Fahrzeugserver", "remote": "Server für Remote-Befehle"}


class ServerDown(StellantisError):
    """A Stellantis server does not work right now (HTTP 5xx, no connection, or the gateway in front of
    it refuses valid tokens). Nothing is wrong with the login: just wait."""

    def __init__(self, server, code="", internet=True):
        self.server, self.code, self.internet = server, str(code), internet
        if not internet:
            text = "Keine Internetverbindung – Stellantis ist nicht erreichbar"
        elif self.code == "401":
            text = "%s von Stellantis lehnt gerade gültige Zugänge ab (HTTP 401)" % SERVER_NAMES[server]
        else:
            text = "%s von Stellantis nicht erreichbar (%s)" % (
                SERVER_NAMES[server], "HTTP " + self.code if self.code.isdigit() else self.code or "keine Antwort")
        super().__init__(text + " – neuer Versuch folgt automatisch")


def internet_ok():
    """Is the LoxBerry online at all? Plain TCP connection to two public DNS servers, no data is sent."""
    import socket
    for ip in ("1.1.1.1", "9.9.9.9"):
        try:
            socket.create_connection((ip, 443), 3).close()
            return True
        except OSError:
            continue
    return False


def answer_text(r, n=200):
    """Error answer for messages and log; error pages (HTML) are reduced to their title."""
    t = (r.text or "").strip()
    if t[:1] == "<":
        m = re.search(r"<title>\s*(.*?)\s*</title>", t, re.I | re.S)
        t = m.group(1) if m else ""
    return " ".join(t.split())[:n]


class ServerHealth:
    """Result of the latest requests per account and server. One failure = "unstable", several in a
    row = "offline"; the first success = "ok" again."""

    OFFLINE_FAILS, OFFLINE_SECONDS = 3, 120

    def __init__(self):
        import threading
        self.lock = threading.Lock()
        self.data = {}

    def ok(self, acc, server):
        with self.lock:
            self.data.setdefault(acc, {})[server] = {"ok": int(time.time()), "fails": 0}

    def fail(self, acc, err):
        with self.lock:
            e = self.data.setdefault(acc, {}).setdefault(err.server, {"ok": 0, "fails": 0})
            if not e["fails"]:
                e["since"] = int(time.time())
            e["fails"] += 1
            e["last"], e["code"], e["text"] = int(time.time()), err.code, str(err)
            e["internet"] = err.internet
        return err

    def restore(self, acc, servers):
        """Failures known before a daemon restart (stats() from state.json): otherwise an outage would
        look like "everything fine" until enough new requests have failed."""
        with self.lock:
            for k, v in (servers or {}).items():
                if k in SERVER_NAMES and v.get("state") in ("offline", "unstable") and k not in self.data.get(acc, {}):
                    since = int(v.get("since") or time.time())
                    self.data.setdefault(acc, {})[k] = {
                        "ok": v.get("ok", 0), "fails": self.OFFLINE_FAILS if v["state"] == "offline" else 1, "since": since,
                        "last": since, "code": str(v.get("code", "")), "text": v.get("text", ""), "internet": v.get("internet", True)}

    def failing(self, acc, server):
        with self.lock:
            return bool(((self.data.get(acc) or {}).get(server) or {}).get("fails"))

    def _state(self, e):
        if not e["fails"]:
            return "ok"
        lasting = e["fails"] >= 2 and e["last"] - e["since"] >= self.OFFLINE_SECONDS
        return "offline" if e["fails"] >= self.OFFLINE_FAILS or lasting else "unstable"

    def stats(self, acc):
        """{server: {"state", "since", "code", "text", "name"}} for the web pages."""
        with self.lock:
            return {k: {"state": self._state(e), "name": SERVER_NAMES[k], "ok": e.get("ok", 0),
                        "since": e.get("since", 0) if e["fails"] else 0, "code": e.get("code", "") if e["fails"] else "",
                        "text": e.get("text", "") if e["fails"] else "",
                        "internet": not e["fails"] or e.get("internet", True)}
                    for k, e in (self.data.get(acc) or {}).items()}

    def offline(self, acc):
        return any(v["state"] == "offline" for k, v in self.stats(acc).items() if k != "remote")


HEALTH = ServerHealth()


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def ensure_dirs():
    for d in (CONFIGDIR, DATADIR, LOGDIR, SPOOL_DIR):
        os.makedirs(d, exist_ok=True)


def setup_logging(level="INFO", to_file=True):
    ensure_dirs()
    handlers = []
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S")
    if to_file:
        from logging.handlers import RotatingFileHandler
        fh = RotatingFileHandler(LOG_FILE, maxBytes=1024 * 1024, backupCount=2, encoding="utf-8")
        fh.setFormatter(fmt)
        handlers.append(fh)
    else:
        sh = logging.StreamHandler(sys.stderr)
        sh.setFormatter(fmt)
        handlers.append(sh)
    root = logging.getLogger()
    for h in list(root.handlers):
        root.removeHandler(h)
    for h in handlers:
        root.addHandler(h)
    root.setLevel(getattr(logging, str(level).upper(), logging.INFO))
    # "Retrying ..." of urllib3 only with loglevel DEBUG; a request that finally fails is logged by us
    logging.getLogger("urllib3").setLevel(logging.WARNING if str(level).upper() == "DEBUG" else logging.ERROR)


def read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, data, durable=False):
    """Atomic write; the temp name is unique per process/thread so concurrent writers never collide.
    durable=True flushes the data to the SD card / disk before the rename, so a power cut cannot leave
    an empty file (used for settings and logins - a lost login costs one of the ~6 OTP codes per day)."""
    import threading
    tmp = "%s.%d.%d.tmp" % (path, os.getpid(), threading.get_ident())
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            if durable:
                f.flush()
                os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


class ConfigUnreadable(StellantisError):
    pass


def _read_config_file():
    """Config file content; retries while another process is writing it. Never returns defaults
    for an existing but unreadable file (otherwise all settings could be overwritten)."""
    if not os.path.exists(CONFIG_FILE):
        return {}
    for _ in range(10):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except (OSError, ValueError):
            pass
        time.sleep(0.2)
    raise ConfigUnreadable("Konfigurationsdatei %s ist nicht lesbar" % CONFIG_FILE)


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    cfg.update(_read_config_file())
    changed = False
    for k in ("cmd_key", "map_key"):          # map_key is separate so the map link can be shared safely
        if not cfg.get(k):
            cfg[k] = uuid.uuid4().hex
            changed = True
    if changed:
        save_config(cfg)
    return cfg


def save_config(cfg):
    ensure_dirs()
    write_json(CONFIG_FILE, cfg, durable=True)


# --------------------------------------------------------------------------
# Accounts: several brand apps / logins (e.g. MyOpel + MyPeugeot). The first account "main"
# keeps the original file names, so existing installations need no new login.
# --------------------------------------------------------------------------
MAIN_ACCOUNT = "main"


def _acc_file(base, acc, ext):
    if not acc or acc == MAIN_ACCOUNT:
        return os.path.join(DATADIR, base + ext)
    return os.path.join(DATADIR, "%s_%s%s" % (base, re.sub(r"[^a-z0-9]", "", str(acc).lower()), ext))


def token_file(acc=None):
    return _acc_file("tokens", acc, ".json")


def lock_file(acc=None):
    return _acc_file("tokens", acc, ".lock")


def otp_file(acc=None):
    return _acc_file("otp", acc, ".pickle")


def credentials_file(acc=None):
    return _acc_file("credentials", acc, ".json")


def accounts(cfg):
    """List of accounts; older configs (single brand/country) become account 'main'."""
    lst = cfg.get("accounts")
    if isinstance(lst, list) and lst:
        out = [a for a in lst if isinstance(a, dict) and a.get("id") and a.get("brand") and a.get("country")]
        if out:
            return out
    return [{"id": MAIN_ACCOUNT, "brand": cfg.get("brand") or "MyPeugeot", "country": cfg.get("country") or "AT",
             "name": "Konto 1"}]


def account(cfg, acc_id=None):
    accs = accounts(cfg)
    if not acc_id:
        return accs[0]
    for a in accs:
        if a["id"] == acc_id:
            return a
    raise StellantisError("Unbekanntes Konto: %s" % acc_id)


@contextlib.contextmanager
def token_lock(acc=None):
    """Inter-process lock: the refresh token rotates, so only one process may refresh."""
    ensure_dirs()
    fh = open(lock_file(acc), "a+")
    try:
        if fcntl:
            fcntl.flock(fh, fcntl.LOCK_EX)
        yield
    finally:
        if fcntl:
            fcntl.flock(fh, fcntl.LOCK_UN)
        fh.close()


def save_otp_state(otp_mod, otp, path):
    """Save the OTP device state atomically and durably. The upstream save_otp() writes the file in
    place - a power cut at that moment would destroy the OTP device (new SMS activation needed)."""
    tmp = "%s.%d.tmp" % (path, os.getpid())
    try:
        otp_mod.save_otp(otp, tmp)
        with open(tmp, "rb+") as f:
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def load_tokens(acc=None):
    return read_json(token_file(acc), {}) or {}


def save_tokens(tok, acc=None):
    ensure_dirs()
    write_json(token_file(acc), tok, durable=True)
    try:
        os.chmod(token_file(acc), 0o600)
    except OSError:
        pass


def now_ts():
    return int(time.time())


def iso_duration_to_seconds(value):
    """'PT1H30M', 'PT45M', 'P1DT2H' -> seconds"""
    if not value or not isinstance(value, str):
        return None
    m = re.match(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?$", value)
    if not m:
        return None
    d, h, mi, s = m.groups()
    return int(d or 0) * 86400 + int(h or 0) * 3600 + int(mi or 0) * 60 + int(float(s or 0))


def parse_iso(ts):
    if not ts:
        return None
    try:
        return int(dt.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp())
    except (ValueError, AttributeError):
        return None


def lox_time(unix_ts):
    """Unix timestamp -> Loxone time (seconds since 2009-01-01 00:00 local time)."""
    if unix_ts is None:
        return None
    offset = time.localtime(unix_ts).tm_gmtoff
    return int(unix_ts) - 1230768000 + offset


def extract_oauth_code(value):
    """Find the OAuth code in whatever the user pasted: the bare code, the redirect URL
    (mymap://oauth2redirect/at?code=...&scope=...), the whole red console line
    ("Failed to launch '...?code=...' because ..."), a Firefox message or a copied header line."""
    value = (value or "").strip().strip("'\"“”‘’ ")
    m = re.search(r"[?&#\s]code=([A-Za-z0-9._~%\-]+)", value) or re.search(r"^code=([A-Za-z0-9._~%\-]+)", value)
    if m:
        return urllib.parse.unquote(m.group(1))
    # bare code: no spaces / URL characters
    token = value.split("&")[0].strip()
    if re.fullmatch(r"[A-Za-z0-9._~\-]{6,}", token):
        return token
    return ""


def mask(value, keep=4):
    if not value:
        return value
    value = str(value)
    return value[:keep] + "…" if len(value) > keep else "…"


# --------------------------------------------------------------------------
# Request limits (Stellantis: daily quota + burst limit, HTTP 429 with reset headers)
# --------------------------------------------------------------------------
class RateGuard:
    """Per account: minimum spacing between API requests (burst limit), request counting over a
    sliding 24 h window, pause after HTTP 429 (Retry-After / X-RateLimit-Reset, else escalating
    15 min .. 2 h) and max. 6 OAuth token refreshes per 30 min (as in the HA integration).
    Counters live on the RAM disk (LOGDIR/ratelimit.json): they survive daemon restarts, not reboots."""

    MIN_SPACING = 1.0          # seconds between two API requests of one account
    REFRESH_MAX = 6            # token refreshes ...
    REFRESH_WINDOW = 1800      # ... per 30 minutes
    PAUSE_STEPS = (900, 1800, 3600, 7200)

    def __init__(self):
        import threading
        self.lock = threading.Lock()
        self.file = os.path.join(LOGDIR, "ratelimit.json")
        self.data = read_json(self.file, {}) or {}
        self.saved = 0.0
        self.last = {}

    def _acc(self, acc):
        a = self.data.setdefault(acc or MAIN_ACCOUNT, {})
        a.setdefault("hours", {})        # "YYYYmmddHH" -> request count (compact 24 h window)
        a.setdefault("refresh", [])
        a.setdefault("paused_until", 0)
        a.setdefault("strikes", 0)
        return a

    def _save(self, force=False):
        if force or time.time() - self.saved > 60:
            try:
                ensure_dirs()
                write_json(self.file, self.data)
                self.saved = time.time()
            except Exception:  # noqa: BLE001
                pass

    def before(self, acc):
        with self.lock:
            a = self._acc(acc)
            if a["paused_until"] > time.time():
                raise RateLimited("Stellantis begrenzt die Abfragen – Pause bis %s" %
                                  time.strftime("%H:%M", time.localtime(a["paused_until"])), a["paused_until"])
            wait = self.MIN_SPACING - (time.time() - self.last.get(acc, 0))
        if wait > 0:
            time.sleep(wait)
        with self.lock:
            self.last[acc] = time.time()

    def after(self, acc, resp):
        with self.lock:
            a = self._acc(acc)
            hour = time.strftime("%Y%m%d%H")
            a["hours"][hour] = a["hours"].get(hour, 0) + 1
            keep = {time.strftime("%Y%m%d%H", time.localtime(time.time() - h * 3600)) for h in range(25)}
            a["hours"] = {k: v for k, v in a["hours"].items() if k in keep}
            if resp is not None and resp.status_code == 429:
                a["strikes"] = min(a["strikes"] + 1, len(self.PAUSE_STEPS))
                pause = self._retry_after(resp) or self.PAUSE_STEPS[a["strikes"] - 1]
                a["paused_until"] = time.time() + max(60, min(pause, 6 * 3600))
                a["last_429"] = now_ts()
                a["count_429"] = a.get("count_429", 0) + 1
                self._save(force=True)
                LOG.warning("[%s] Stellantis meldet HTTP 429 (zu viele Anfragen) – Pause bis %s", acc,
                            time.strftime("%H:%M", time.localtime(a["paused_until"])))
                raise RateLimited("Stellantis begrenzt die Abfragen (HTTP 429) – Pause bis %s" %
                                  time.strftime("%H:%M", time.localtime(a["paused_until"])), a["paused_until"])
            if resp is not None and resp.status_code < 400 and a["strikes"]:
                a["strikes"] = 0
            self._save()

    @staticmethod
    def _retry_after(resp):
        h = {k.lower(): v for k, v in (resp.headers or {}).items()}
        for key in ("retry-after", "x-ratelimit-reset", "ratelimit-reset", "x-rate-limit-reset"):
            v = h.get(key)
            if not v:
                continue
            try:
                n = float(v)
                return n - time.time() if n > 1e9 else n        # epoch or seconds
            except ValueError:
                try:
                    from email.utils import parsedate_to_datetime
                    return parsedate_to_datetime(v).timestamp() - time.time()
                except (TypeError, ValueError):
                    continue
        return None

    def check_refresh(self, acc):
        with self.lock:
            a = self._acc(acc)
            a["refresh"] = [t for t in a["refresh"] if t > time.time() - self.REFRESH_WINDOW]
            if len(a["refresh"]) >= self.REFRESH_MAX:
                until = min(a["refresh"]) + self.REFRESH_WINDOW
                raise RateLimited("Zu viele Token-Erneuerungen (6 in 30 min) – nächster Versuch ab %s" %
                                  time.strftime("%H:%M", time.localtime(until)), until)
            a["refresh"].append(time.time())

    def refresh_unanswered(self, acc):
        """The login server is down (HTTP 5xx): the attempt does not count for the limit."""
        with self.lock:
            a = self._acc(acc)
            if a["refresh"]:
                a["refresh"].pop()

    def stats(self, acc):
        with self.lock:
            a = self._acc(acc)
            return {"requests_24h": sum(a["hours"].values()),
                    "paused_until": int(a["paused_until"]) if a["paused_until"] > time.time() else 0,
                    "last_429": a.get("last_429"), "count_429": a.get("count_429", 0)}

    def flush(self):
        with self.lock:
            self._save(force=True)


RATE = RateGuard()


class CommandCounter:
    """Remote commands sent in the last 24 h (per account) and wake-ups (per vehicle). Kept in DATADIR,
    so the numbers survive a restart; written only when a command is sent."""

    def __init__(self):
        import threading
        self.lock = threading.Lock()
        self.file = os.path.join(DATADIR, "command_count.json")
        d = read_json(self.file, {})
        d = d if isinstance(d, dict) else {}
        self.sent = d.get("sent") or {}          # account id -> [[time, command], ...]
        self.wakes = d.get("wakeups") or {}      # vin -> [time, ...]

    def _save(self):
        try:
            ensure_dirs()
            write_json(self.file, {"sent": self.sent, "wakeups": self.wakes})
        except Exception as e:  # noqa: BLE001
            LOG.warning("Befehlszähler: %s", e)

    def add(self, acc, cmd):
        with self.lock:
            old = time.time() - 86400
            self.sent[acc] = [x for x in self.sent.get(acc, []) if x[0] > old] + [[now_ts(), cmd]]
            self._save()

    def _wakes(self, vin):
        return [t for t in self.wakes.get(vin, []) if t > time.time() - WAKEUP_WINDOW]

    def wakeup(self, vin):
        """Count a wake-up; returns 0 or, if the limit is reached, the time of the next free one."""
        with self.lock:
            ts = self._wakes(vin)
            if len(ts) >= WAKEUP_LIMIT:
                return min(ts) + WAKEUP_WINDOW
            self.wakes[vin] = ts + [now_ts()]
            self._save()
            return 0

    def stats(self, acc, vins=()):
        with self.lock:
            sent = [x for x in self.sent.get(acc, []) if x[0] > time.time() - 86400]
            by = {}
            for _t, c in sent:
                by[c] = by.get(c, 0) + 1
            wakes = {}
            for v in vins:
                ts = self._wakes(v)
                wakes[v] = {"used": len(ts), "free_at": min(ts) + WAKEUP_WINDOW if len(ts) >= WAKEUP_LIMIT else 0}
            return {"commands_24h": len(sent), "commands": by, "wakeups": wakes, "wakeup_max": WAKEUP_LIMIT,
                    "wakeup_minutes": WAKEUP_WINDOW // 60}


CMD_COUNT = CommandCounter()


def otp_usage(tok):
    used = [t for t in tok.get("otp_used", []) if t > now_ts() - 86400]
    return {"used": len(used), "max": OTP_DAILY_LIMIT,
            "free_at": min(used) + 86400 if len(used) >= OTP_DAILY_LIMIT else 0}


# --------------------------------------------------------------------------
# OAuth / REST client
# --------------------------------------------------------------------------
class StellantisClient:
    """API client for one account (brand app + country + login)."""

    def __init__(self, cfg=None, acc_id=None):
        self.cfg = cfg or load_config()
        self.account = account(self.cfg, acc_id)
        self.acc_id = self.account["id"]
        self.app = brands.app_config(self.account["brand"], self.account["country"])
        self.otp_file = otp_file(self.acc_id)
        self._session = None
        self._denied = None              # [token, time of the first 401, number of 401 answers]

    @property
    def session(self):
        """HTTP session (created on first use). Idle keep-alive connections are closed by the
        Stellantis servers after a while; a GET on such a dead connection fails with 'Connection
        aborted'. Up to 2 quick retries on connection / read errors (never on HTTP status codes, so
        429 handling and request counting stay untouched; never for POST)."""
        if self._session is None:
            s = requests.Session()
            try:
                Retry = requests.packages.urllib3.util.retry.Retry
                kw = dict(total=2, connect=2, read=2, status=0, redirect=0, backoff_factor=1, raise_on_status=False)
                try:
                    retry = Retry(allowed_methods=frozenset(["GET"]), **kw)          # urllib3 >= 1.26
                except TypeError:
                    retry = Retry(method_whitelist=frozenset(["GET"]), **kw)         # older urllib3
                adapter = requests.adapters.HTTPAdapter(max_retries=retry)
                s.mount("https://", adapter)
                s.mount("http://", adapter)
            except Exception as e:  # noqa: BLE001
                LOG.debug("HTTP-Wiederholungen nicht verfügbar: %s", e)
            self._session = s
        return self._session

    @session.setter
    def session(self, value):
        self._session = value

    # ---- server status ----------------------------------------------------
    def _send(self, server, func, *args, **kw):
        """One HTTP request; no connection / no answer / HTTP 5xx page -> ServerDown, noted in HEALTH."""
        try:
            r = func(*args, **kw)
        except OSError as e:                         # requests' exceptions are OSErrors
            what = "keine Antwort" if "timed out" in str(e).lower() else "keine Verbindung"
            LOG.debug("%s: %s", SERVER_NAMES[server], e)
            raise HEALTH.fail(self.acc_id, ServerDown(server, what, internet_ok()))
        if r.status_code >= 500 and (server != "api" or not self._error_code(r)):
            RATE.after(self.acc_id, r)
            raise HEALTH.fail(self.acc_id, ServerDown(server, r.status_code))
        return r

    @staticmethod
    def _error_code(r):
        """Error code of the application itself (JSON); None for error pages of a broken server."""
        try:
            data = r.json()
        except ValueError:
            return None
        return (data.get("code") or data.get("error")) if isinstance(data, dict) else None

    def login_server_up(self):
        """Harmless check without any login data: a working server answers HTTP 405, a broken one 5xx."""
        try:
            r = self.session.request("GET", self.app["oauth_url"] + "/am/oauth2/access_token", timeout=15)
        except OSError:
            HEALTH.fail(self.acc_id, ServerDown("login", "keine Verbindung", internet_ok()))
            return False
        if r.status_code >= 500:
            HEALTH.fail(self.acc_id, ServerDown("login", r.status_code))
            return False
        HEALTH.ok(self.acc_id, "login")
        return True

    # ---- OAuth ------------------------------------------------------------
    @property
    def redirect_uri(self):
        return "%s://oauth2redirect/%s" % (self.app["scheme"], self.app["culture"])

    @property
    def basic_token(self):
        raw = "%s:%s" % (self.app["client_id"], self.app["client_secret"])
        return base64.b64encode(raw.encode()).decode()

    def authorize_url(self):
        return ("%s/am/oauth2/authorize?client_id=%s&response_type=code&redirect_uri=%s"
                "&scope=openid%%20profile%%20email&locale=%s") % (
                    self.app["oauth_url"], self.app["client_id"], self.redirect_uri, self.app["locale"])

    def _token_request(self, params):
        url = self.app["oauth_url"] + "/am/oauth2/access_token"
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": "Basic " + self.basic_token,
        }
        if params.get("grant_type") == "refresh_token":
            try:
                RATE.check_refresh(self.acc_id)      # like HA: max. 6 token refreshes per 30 min
            except RateLimited:
                if not self.login_server_up():       # say what is really wrong
                    raise ServerDown("login", HEALTH.stats(self.acc_id)["login"]["code"],
                                     HEALTH.stats(self.acc_id)["login"]["internet"])
                raise
        if params.get("grant_type") == "authorization_code":
            # code exchange as form body (RFC 6749 4.1.3): as query string Stellantis answers
            # invalid_grant even for a fresh code (MyOpel, HA PR #731 / release 2026.12.1)
            r = self._send("login", self.session.post, url, data=params, headers=headers, timeout=30)
        else:
            try:
                r = self._send("login", self.session.post, url, params=params, headers=headers, timeout=30)
            except ServerDown as e:
                if str(e.code).isdigit() and params.get("grant_type") == "refresh_token":
                    RATE.refresh_unanswered(self.acc_id)
                raise
        RATE.after(self.acc_id, r)
        HEALTH.ok(self.acc_id, "login")
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.status_code == 400 and data.get("error") == "invalid_grant":
            raise AuthError("Anmeldung abgelaufen (invalid_grant) – bitte neu anmelden")
        if r.status_code != 200 or "access_token" not in data:
            raise StellantisError("Token-Anfrage fehlgeschlagen: HTTP %s %s" % (r.status_code, answer_text(r)))
        return data

    @staticmethod
    def _store_oauth(tok, data):
        tok["oauth"] = {
            "access_token": data["access_token"],
            "refresh_token": data.get("refresh_token") or tok.get("oauth", {}).get("refresh_token"),
            "expires_at": now_ts() + int(data.get("expires_in", 3600)),
            "lifetime": int(data.get("expires_in", 3600)),
        }

    def exchange_code(self, code_or_url):
        code = extract_oauth_code(code_or_url)
        if not code:
            raise StellantisError("Kein Code angegeben")
        data = self._token_request({
            "redirect_uri": self.redirect_uri,
            "grant_type": "authorization_code",
            "code": code,
        })
        with token_lock(self.acc_id):
            tok = load_tokens(self.acc_id)
            # new account / new login -> reset remote-command state of another account
            tok["brand"], tok["country"] = self.account["brand"], self.account["country"]
            self._store_oauth(tok, data)
            save_tokens(tok, self.acc_id)
        LOG.info("OAuth-Login erfolgreich")
        return True

    def _refresh_oauth(self, tok):
        """Refresh the OAuth token (caller holds the token lock). A refresh token rejected with
        invalid_grant is dead for good: mark it, so no further requests go to Stellantis until
        the user logs in again (exchange_code() replaces tok['oauth'] and drops the mark)."""
        oauth = tok["oauth"]
        if oauth.get("expired"):
            raise AuthError(AUTH_EXPIRED_TEXT)
        if HEALTH.failing(self.acc_id, "login") and not self.login_server_up():
            # known outage: do not send the refresh token at all (a lost answer would use it up)
            e = HEALTH.stats(self.acc_id)["login"]
            raise ServerDown("login", e["code"], "Internetverbindung" not in e["text"])
        LOG.info("OAuth-Token wird erneuert")
        try:
            data = self._token_request({"grant_type": "refresh_token", "refresh_token": oauth["refresh_token"]})
        except AuthError:
            oauth["expired"] = now_ts()
            save_tokens(tok, self.acc_id)
            LOG.warning("Stellantis hat die Anmeldung abgelehnt (invalid_grant) – keine weiteren Versuche "
                        "bis zur neuen Anmeldung im Tab Anmeldung")
            raise AuthError(AUTH_EXPIRED_TEXT)
        self._store_oauth(tok, data)
        save_tokens(tok, self.acc_id)

    def access_token(self, force_refresh=False):
        with token_lock(self.acc_id):
            return self.access_token_unlocked(load_tokens(self.acc_id), force_refresh)

    # ---- REST -------------------------------------------------------------
    def _headers(self, token, extra=None):
        h = {"Authorization": "Bearer " + token, "x-introspect-realm": self.app["realm"]}
        if extra:
            h.update(extra)
        return h

    DENIED_COUNT, DENIED_SECONDS = 3, 600

    def _really_denied(self, token):
        """During server problems Stellantis answers 401 although the token is still valid. A refresh
        in that moment is unnecessary and dangerous: if its answer gets lost (HTTP 502), the refresh
        token is used up and the login is gone. So only refresh when the 401 persists."""
        now = time.time()
        if not self._denied or self._denied[0] != token:
            self._denied = [token, now, 0]
        self._denied[2] += 1
        return self._denied[2] >= self.DENIED_COUNT and now - self._denied[1] >= self.DENIED_SECONDS

    def api(self, method, url, params=None, json_body=None, extra_headers=None, _retry=True):
        token = self.access_token()
        q = {"client_id": self.app["client_id"], "locale": self.app["locale"]}
        if params:
            q.update(params)
        RATE.before(self.acc_id)                     # spacing + pause after HTTP 429
        r = self._send("api", self.session.request, method, url, params=q, json=json_body,
                       headers=self._headers(token, extra_headers), timeout=30)
        RATE.after(self.acc_id, r)                   # counts the request, raises RateLimited on 429
        if r.status_code == 401 and _retry:
            if not self._really_denied(token):
                raise HEALTH.fail(self.acc_id, ServerDown("api", 401))
            self.access_token(force_refresh=True)
            return self.api(method, url, params, json_body, extra_headers, _retry=False)
        if r.status_code < 400:
            self._denied = None
        if r.status_code != 401:
            HEALTH.ok(self.acc_id, "api")
        try:
            data = r.json() if r.content else {}
        except ValueError:
            data = {}
        code = data.get("code") if isinstance(data, dict) else None
        if r.status_code == 404 and code == 40400:
            return {}
        if r.status_code == 500 and code == 50038:
            return {}
        if r.status_code == 400 and isinstance(data, dict) and data.get("error") == "invalid_grant":
            raise AuthError("invalid_grant")
        if r.status_code >= 400:
            raise StellantisError("API %s %s -> HTTP %s %s" % (method, url.replace(API_BASE_URL, ""),
                                                               r.status_code, answer_text(r)))
        return data

    def vehicles(self):
        data = self.api("GET", VEHICLES_URL)
        out = []
        for v in (data.get("_embedded") or {}).get("vehicles", []):
            pics = v.get("pictures") or []
            out.append({
                "id": v.get("id"),
                "vin": v.get("vin"),
                "brand": v.get("brand"),
                "label": v.get("label") or v.get("brand"),
                "motorization": v.get("motorization"),
                "picture": pics[0] if pics else None,
                "maintenance_url": ((v.get("_links") or {}).get("maintenance") or {}).get("href"),
            })
        return out

    def status(self, vehicle_id):
        return self.api("GET", "%s/%s/status" % (VEHICLES_URL, vehicle_id))

    def maintenance(self, url):
        if not url:
            return {}
        return self.api("GET", url)

    def vehicle_rights(self, vin):
        """Remote services covered by the vehicle's subscription (connected services / remote pack)."""
        return parse_vehicle_rights(self.api("GET", rights_url(vin), extra_headers={"accept": "application/json"}))

    def refresh_rights(self, vins, rights=None, force=False):
        """Check (at most once a day per vehicle) and return the updated rights dict {vin: entry}."""
        rights = rights if rights is not None else load_rights()
        changed = False
        for vin in vins:
            e = rights.get(vin) or {}
            age = time.time() - (e.get("ts") or 0)
            if not force and ((e.get("features") is not None and age < RIGHTS_MAX_AGE) or
                              (e.get("error") and age < RIGHTS_RETRY)):
                continue
            try:
                feats = self.vehicle_rights(vin)
                rights[vin] = {"ts": now_ts(), "features": feats, "error": None, "account": self.acc_id}
                LOG.info("Abo %s: %s", vin, ", ".join(sorted(v.get("name") or k for k, v in feats.items())) or
                         "keine Remote-Dienste")
                LOG.info("Abo %s Details (Code Name: Dienstgruppen): %s", vin, "; ".join(
                    "%s %s: %s" % (k, v.get("name") or "", ",".join(str(x) for x in v.get("mqtt_services") or []) or "-")
                    for k, v in sorted(feats.items())) or "-")
                allowed = rights_summary({"features": feats})["groups"]
                LOG.info("Abo %s Befehle: %s", vin, ", ".join(
                    "%s %s" % ({True: "✓", False: "✗"}.get(g["ok"], "?"), g["label"]) for g in allowed))
            except RateLimited:
                raise
            except StellantisError as e2:
                rights[vin] = dict(e, ts=now_ts(), error=str(e2)[:200], account=self.acc_id)
                LOG.info("Abo-Abfrage %s fehlgeschlagen: %s", vin, e2)
            changed = True
        if changed:
            save_rights(rights)
        return rights

    # ---- remote commands: OTP / MQTT token -------------------------------
    def customer_id(self):
        data = self.api("GET", CAR_ASSOCIATIONS_URL,
                        extra_headers={"x-transaction-id": "1234", "User-Agent": "okhttp/4.8.0",
                                       "Accept": "application/hal+json"})
        if isinstance(data, list) and data:
            return data[0].get("customer")
        raise StellantisError("Keine customer-ID gefunden (car-associations leer)")

    def _otp_headers(self, token):
        return self._headers(token, {"User-Agent": "okhttp/4.8.0", "Accept": "application/hal+json"})

    def request_sms(self):
        cid = self.customer_id()
        with token_lock(self.acc_id):
            tok = load_tokens(self.acc_id)
            tok["customer_id"] = cid
            save_tokens(tok, self.acc_id)
        token = self.access_token()
        r = self.session.post(SMS_CODE_URL, params={"client_id": self.app["client_id"], "locale": self.app["locale"]},
                              headers=self._otp_headers(token), timeout=30)
        if r.status_code >= 400:
            raise StellantisError("SMS-Anforderung fehlgeschlagen: HTTP %s %s" % (r.status_code, answer_text(r)))
        LOG.info("SMS-Code angefordert (customer %s)", mask(cid))
        return cid

    def activate_otp(self, sms_code, pin):
        otp_mod = import_otp()
        token = self.access_token()
        otp = otp_mod.Otp(INWEBO_ACCESS_ID, device_id=str(token[:16]))
        otp.smsCode = str(sms_code).strip()
        otp.codepin = str(pin).strip()
        if not otp.activation_start():
            raise StellantisError("OTP-Aktivierung (Start) fehlgeschlagen")
        res = otp.activation_finalyze()
        if res != 0:
            raise StellantisError("OTP-Aktivierung fehlgeschlagen: %s" % res)
        save_otp_state(otp_mod, otp, self.otp_file)
        with token_lock(self.acc_id):
            tok = load_tokens(self.acc_id)
            for k in ("mqtt", "mqtt_denied", "otp_fails"):
                tok.pop(k, None)
            save_tokens(tok, self.acc_id)
        # first MQTT token with password grant
        self.mqtt_token(force_refresh=True)
        LOG.info("Remote-Befehle aktiviert")
        return True

    def _otp_code(self, tok=None):
        """Compute the next OTP code. Stellantis allows only ~6 per day, so usage is counted
        (stored in tokens.json) and refused once the budget is used up."""
        otp_mod = import_otp()
        if not os.path.exists(self.otp_file):
            raise AuthError("OTP nicht aktiviert – bitte SMS/PIN-Aktivierung durchführen")
        if tok is not None:
            used = [t for t in tok.get("otp_used", []) if t > now_ts() - 86400]
            if len(used) >= OTP_DAILY_LIMIT:
                until = min(used) + 86400
                raise OtpLimitError("Tageslimit für OTP-Codes erreicht (%d/24 h) – nächster Code ab %s"
                                    % (OTP_DAILY_LIMIT, time.strftime("%d.%m. %H:%M", time.localtime(until))), until)
            if used and tok.get("otp_fails", 0) >= 2 and max(used) + self.OTP_FAIL_PAUSE > now_ts():
                until = max(used) + self.OTP_FAIL_PAUSE      # do not burn the whole budget in a row
                raise OtpLimitError("Stellantis hat %d OTP-Codes abgelehnt – nächster Code ab %s"
                                    % (tok["otp_fails"], time.strftime("%d.%m. %H:%M", time.localtime(until))), until)
            used.append(now_ts())
            tok["otp_used"] = used
            save_tokens(tok, self.acc_id)
            LOG.info("OTP-Code wird erzeugt (%d/%d in 24 h)", len(used), OTP_DAILY_LIMIT)
        otp = otp_mod.load_otp(self.otp_file)
        if otp is None:
            raise AuthError("OTP-Datei unlesbar – bitte neu aktivieren")
        code = otp.get_otp_code()
        save_otp_state(otp_mod, otp, self.otp_file)   # state rotates -> save after every code
        if not code:
            raise AuthError("Kein OTP-Code erhalten – bitte neu aktivieren")
        return code

    OTP_FAIL_PAUSE = 3 * 3600                    # after 2 rejected codes in a row
    MQTT_DENIED_COUNT, MQTT_DENIED_SECONDS = 6, 3 * 3600

    def _check_bearer(self, token):
        """Before an OTP code is used: does Stellantis accept our access token right now? If not, the
        code would be wasted, because the token request carries the same access token."""
        r = self._send("api", self.session.request, "GET", VEHICLES_URL,
                       params={"client_id": self.app["client_id"], "locale": self.app["locale"]},
                       headers=self._headers(token), timeout=30)
        RATE.after(self.acc_id, r)
        if r.status_code in (401, 403):
            raise HEALTH.fail(self.acc_id, ServerDown("api", r.status_code))
        HEALTH.ok(self.acc_id, "api")

    def _mqtt_request(self, token, body):
        """(HTTP answer, data) of the MQTT token request. Raises ServerDown for everything that says
        nothing about the grant itself: HTTP 5xx, no answer, and the 401 of the gateway in front."""
        r = self._send("remote", self.session.post, MQTT_TOKEN_URL,
                       params={"client_id": self.app["client_id"], "locale": self.app["locale"]},
                       json=body, headers=self._otp_headers(token), timeout=30)
        RATE.after(self.acc_id, r)
        try:
            data = r.json()
        except ValueError:
            data = {}
        data = data if isinstance(data, dict) else {}
        if r.status_code in (401, 403) and not data.get("error"):
            raise HEALTH.fail(self.acc_id, ServerDown("remote", r.status_code))
        HEALTH.ok(self.acc_id, "remote")
        return r, data

    def mqtt_token(self, force_refresh=False):
        """Return a valid MQTT access token, refreshing it (3 min ahead) if needed.
        OTP codes are scarce (6 per 24 h), so one is used only if Stellantis really rejected the
        refresh token (invalid_grant) and accepts our access token - never because of an outage."""
        with token_lock(self.acc_id):
            tok = load_tokens(self.acc_id)
            m = tok.get("mqtt") or {}
            if not force_refresh and m.get("access_token") and m.get("expires_at", 0) - 180 > now_ts():
                return m["access_token"]
            token = self.access_token_unlocked(tok)
            overdue = m.get("refresh_expires_at", 0) < now_ts()
            # the 3 days are only an assumption: try the refresh token first, it costs nothing
            # (not after a refused connection / command: then a really new token is needed)
            use_password = not m.get("refresh_token") or (overdue and force_refresh)
            r, data = None, {}
            if not use_password:
                LOG.debug("MQTT-Token wird erneuert (refresh grant)")   # routine, every 12 min
                try:
                    r, data = self._mqtt_request(token, {"grant_type": "refresh_token",
                                                         "refresh_token": m["refresh_token"]})
                    tok.pop("mqtt_denied", None)
                except ServerDown as e:
                    if e.code not in ("401", "403"):
                        raise
                    d = tok.get("mqtt_denied") or [now_ts(), 0]
                    d[1] += 1
                    tok["mqtt_denied"] = d
                    if d[1] < self.MQTT_DENIED_COUNT or now_ts() - d[0] < self.MQTT_DENIED_SECONDS:
                        save_tokens(tok, self.acc_id)
                        raise
                    # refused for hours: one attempt with a new code (if the access token works)
                    tok.pop("mqtt_denied", None)
                    save_tokens(tok, self.acc_id)
                    use_password = True
                else:
                    if r.status_code == 400:
                        LOG.info("MQTT-Token: Refresh abgelehnt (%s) – neuer OTP-Code nötig", answer_text(r))
                        use_password = True
            if use_password:
                self._check_bearer(token)
                LOG.info("MQTT-Token: neuer OTP-Code (password grant)")
                body = {"grant_type": "password", "password": self._otp_code(tok)}
                tok["otp_fails"] = tok.get("otp_fails", 0) + 1       # until the answer says otherwise
                save_tokens(tok, self.acc_id)
                r, data = self._mqtt_request(token, body)
            if r.status_code >= 400 or "access_token" not in data:
                raise StellantisError("MQTT-Token fehlgeschlagen: HTTP %s %s" % (r.status_code, answer_text(r)))
            m["access_token"] = data["access_token"]
            if data.get("refresh_token"):
                m["refresh_token"] = data["refresh_token"]
                if use_password:
                    m["refresh_expires_at"] = now_ts() + MQTT_REFRESH_TOKEN_TTL * 60
            m["expires_at"] = now_ts() + int(data.get("expires_in", 3600))
            tok["mqtt"] = m
            tok.pop("otp_fails", None)
            save_tokens(tok, self.acc_id)
            return m["access_token"]

    def access_token_unlocked(self, tok, force_refresh=False):
        """Same as access_token() but for callers already holding the lock.
        The token is refreshed up to 30 min ahead. If that fails because of a server problem, the old
        token stays in use as long as it is valid (next try after 10 min)."""
        oauth = tok.get("oauth")
        if not oauth or not oauth.get("refresh_token"):
            raise AuthError("Nicht angemeldet")
        if oauth.get("expired"):
            raise AuthError(AUTH_EXPIRED_TEXT)
        left = oauth.get("expires_at", 0) - now_ts()
        if not force_refresh:
            if left >= max(300, min(1800, oauth.get("lifetime", 0) // 4)):
                return oauth["access_token"]
            if left > 60 and now_ts() < oauth.get("retry_at", 0):
                return oauth["access_token"]
        try:
            self._refresh_oauth(tok)
        except AuthError:
            raise
        except Exception as e:  # noqa: BLE001
            if force_refresh or left <= 60:
                raise
            LOG.warning("Token-Erneuerung verschoben, der alte Zugang gilt noch %d min (%s)", left // 60, str(e)[:120])
            oauth["retry_at"] = now_ts() + 600
            save_tokens(tok, self.acc_id)
        return tok["oauth"]["access_token"]


# --------------------------------------------------------------------------
# OTP module (downloaded at install time from the HA integration, MIT)
#
# The original files are stored unchanged in DATADIR/otp/raw and turned into
# the importable package DATADIR/otp/stellantis_otp by _build_otp_package():
#   * Home Assistant helper imports (from ..utils ...) -> local shim
#   * xml.etree.cElementTree (removed in Python 3.9) -> ElementTree
#   * Crypto -> Cryptodome (Debian ships pycryptodome as "Cryptodome")
#   * ceil_div fallback (removed in newer pycryptodome releases)
# The package is rebuilt automatically when OTP_PATCH_LEVEL changes.
# --------------------------------------------------------------------------
OTP_FILES = ("otp.py", "load.py", "oaep.py", "tokenizer.py")
OTP_REPO = "https://raw.githubusercontent.com/andreadegiovine/homeassistant-stellantis-vehicles"
OTP_REFS = ("2026.10.3", "master", "develop")
OTP_PATHS = ("custom_components/stellantis_vehicles/otp",
             "custom_components/stellantis_vehicles/client/psa/otp")
OTP_PATCH_LEVEL = 2
OTP_RAW_DIR = os.path.join(OTP_DIR, "raw")
OTP_PKG_DIR = os.path.join(OTP_DIR, "stellantis_otp")

SHIM = '''# Replacements for the Home Assistant helpers imported by the otp module
import logging


class SensitiveDataFilter(logging.Filter):
    """Masks registered secret values (OTP codes ...) in log records."""

    def __init__(self):
        super().__init__()
        self._values = set()

    def add_custom_value(self, value):
        if value:
            self._values.add(str(value))

    def _mask(self, text):
        for v in self._values:
            text = text.replace(v, "***")
        return text

    def filter(self, record):
        if self._values:
            try:
                record.msg = self._mask(str(record.msg))
                if record.args:
                    args = record.args if isinstance(record.args, tuple) else (record.args,)
                    record.args = tuple(self._mask(str(a)) for a in args)
            except Exception:  # never break logging
                pass
        return True

    def __call__(self, value=None, *args, **kwargs):
        return value


SENSITIVE_DATA_FILTER = SensitiveDataFilter()


def __getattr__(name):
    if name.isupper():
        return SENSITIVE_DATA_FILTER
    raise AttributeError(name)
'''


def _crypto_namespace():
    """Return the import name of pycryptodome on this system ('Cryptodome' or 'Crypto')."""
    try:
        import Cryptodome.Cipher.PKCS1_OAEP  # noqa: F401  # Debian: python3-pycryptodome
        return "Cryptodome"
    except ImportError:
        pass
    try:
        import Crypto  # noqa: F401
        from Crypto.Cipher import PKCS1_OAEP
        if getattr(Crypto, "version_info", (2,))[0] >= 3 and hasattr(PKCS1_OAEP, "PKCS1OAEP_Cipher"):
            return "Crypto"
        raise StellantisError("Veraltetes PyCrypto (%s) gefunden – bitte 'python3-pycryptodome' installieren"
                              % getattr(Crypto, "__version__", "?"))
    except ImportError:
        raise StellantisError("pycryptodome fehlt – bitte auf dem LoxBerry 'sudo apt-get install python3-pycryptodome' "
                              "ausführen bzw. das Plugin neu installieren")


def _patch_otp_source(src, crypto_ns):
    src = src.replace("\r\n", "\n")
    src = src.replace("from xml.etree import cElementTree as ElT", "from xml.etree import ElementTree as ElT")
    # parent-package imports (Home Assistant helpers) -> local shim
    src = re.sub(r"^(\s*)from \.\.[\w.]* import ", r"\1from ._shim import ", src, flags=re.M)

    # ceil_div was removed from Crypto.Util.number in newer pycryptodome versions
    def _ceil(m):
        names = [n.strip() for n in m.group(1).split(",") if n.strip()]
        if "ceil_div" not in names:
            return m.group(0)
        names.remove("ceil_div")
        out = ("from Crypto.Util.number import %s\n" % ", ".join(names)) if names else ""
        return out + "\n\ndef ceil_div(n, d):\n    return -(-n // d)\n"
    src = re.sub(r"^from Crypto\.Util\.number import ([^\n(]+)$", _ceil, src, flags=re.M)

    if crypto_ns != "Crypto":
        src = re.sub(r"\bCrypto\b", crypto_ns, src)
    return src


def _build_otp_package():
    """(Re)create the importable package from the raw upstream files."""
    crypto_ns = _crypto_namespace()
    os.makedirs(OTP_PKG_DIR, exist_ok=True)
    meta = read_json(os.path.join(OTP_RAW_DIR, "source.json"), {}) or {}
    for f in OTP_FILES:
        with open(os.path.join(OTP_RAW_DIR, f), "r", encoding="utf-8") as fh:
            src = fh.read()
        with open(os.path.join(OTP_PKG_DIR, f), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(_patch_otp_source(src, crypto_ns))
    with open(os.path.join(OTP_PKG_DIR, "_shim.py"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(SHIM)
    with open(os.path.join(OTP_PKG_DIR, "__init__.py"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("# OTP module from homeassistant-stellantis-vehicles (%s), MIT licence\n"
                 "# generated by the LoxBerry Stellantis plugin - do not edit\n"
                 "PATCH_LEVEL = %d\nCRYPTO = %r\n" % (meta.get("source", "?"), OTP_PATCH_LEVEL, crypto_ns))
    for name in [m for m in sys.modules if m == "stellantis_otp" or m.startswith("stellantis_otp.")]:
        sys.modules.pop(name, None)
    import importlib
    importlib.invalidate_caches()


def _check_otp_import():
    """Import the package in a fresh interpreter; return None or the error text."""
    import subprocess
    code = "import sys; sys.path.insert(0, %r); import stellantis_otp.otp as o; o.Otp" % OTP_DIR
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    if p.returncode == 0:
        return None
    lines = [ln for ln in (p.stderr or p.stdout).strip().splitlines() if ln.strip()]
    return lines[-1] if lines else "Import fehlgeschlagen (rc=%s)" % p.returncode


def install_otp(refs=OTP_REFS):
    """Download the inwebo OTP implementation and build the local package."""
    _crypto_namespace()          # fail early with a clear message if pycryptodome is missing
    errors = []
    for ref in refs:
        for path in OTP_PATHS:
            files = {}
            try:
                for f in OTP_FILES:
                    r = requests.get("%s/%s/%s/%s" % (OTP_REPO, ref, path, f), timeout=30)
                    if r.status_code != 200:
                        raise StellantisError("%s: HTTP %s" % (f, r.status_code))
                    files[f] = r.text
            except Exception as e:  # noqa: BLE001
                errors.append("%s/%s: %s" % (ref, path.rsplit("/", 2)[-2], e))
                continue
            os.makedirs(OTP_RAW_DIR, exist_ok=True)
            for f, src in files.items():
                with open(os.path.join(OTP_RAW_DIR, f), "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(src.replace("\r\n", "\n"))
            source = "%s/%s" % (ref, path)
            write_json(os.path.join(OTP_RAW_DIR, "source.json"), {"source": source, "ts": now_ts()})
            _build_otp_package()
            err = _check_otp_import()
            if err is None:
                LOG.info("OTP-Modul installiert (%s)", source)
                return source
            LOG.warning("OTP-Modul aus %s nicht importierbar: %s", source, err)
            errors.append("%s: %s" % (ref, err))
    raise StellantisError("OTP-Modul konnte nicht installiert werden: " + " | ".join(errors))


def _ensure_otp_package():
    """Rebuild the package from the raw files if it is missing or from an older plugin version."""
    init = os.path.join(OTP_PKG_DIR, "__init__.py")
    try:
        with open(init, "r", encoding="utf-8") as fh:
            current = "PATCH_LEVEL = %d" % OTP_PATCH_LEVEL in fh.read()
    except OSError:
        current = False
    if current:
        return
    if not all(os.path.exists(os.path.join(OTP_RAW_DIR, f)) for f in OTP_FILES):
        # older plugin versions kept only the patched copy -> use it as raw source (patching is idempotent)
        if all(os.path.exists(os.path.join(OTP_PKG_DIR, f)) for f in OTP_FILES):
            os.makedirs(OTP_RAW_DIR, exist_ok=True)
            for f in OTP_FILES:
                with open(os.path.join(OTP_PKG_DIR, f), "r", encoding="utf-8") as src, \
                        open(os.path.join(OTP_RAW_DIR, f), "w", encoding="utf-8", newline="\n") as dst:
                    dst.write(src.read())
        else:
            raise StellantisError("OTP-Modul nicht installiert – im Plugin unter 'Remote-Befehle' herunterladen")
    LOG.info("OTP-Paket wird neu erzeugt (Patch-Level %d)", OTP_PATCH_LEVEL)
    _build_otp_package()


def import_otp():
    _ensure_otp_package()
    if OTP_DIR not in sys.path:
        sys.path.insert(0, OTP_DIR)
    try:
        from stellantis_otp import otp as otp_mod  # type: ignore
    except Exception as e:  # noqa: BLE001  (ImportError, SyntaxError, AttributeError ...)
        raise StellantisError("OTP-Modul defekt (%s: %s) – unter 'Remote-Befehle' neu herunterladen"
                              % (type(e).__name__, e))
    return otp_mod


def otp_status():
    """(ok, message) for the web UI."""
    try:
        _ensure_otp_package()
        err = _check_otp_import()
        if err:
            return False, err
        meta = read_json(os.path.join(OTP_RAW_DIR, "source.json"), {}) or {}
        return True, meta.get("source", "installiert")
    except Exception as e:  # noqa: BLE001
        return False, str(e)


def otp_installed():
    return otp_status()[0]


# --------------------------------------------------------------------------
# Status mapping
# --------------------------------------------------------------------------
def _dig(obj, *keys):
    for k in keys:
        if obj is None:
            return None
        if isinstance(k, int):
            obj = obj[k] if isinstance(obj, list) and len(obj) > k else None
        else:
            obj = obj.get(k) if isinstance(obj, dict) else None
    return obj


def _pick(lst, key, value):
    if not isinstance(lst, list):
        return None
    for item in lst:
        if isinstance(item, dict) and item.get(key) == value:
            return item
    return None


def _b(value):
    """bool -> 0/1 (None stays None)"""
    if value is None:
        return None
    return 1 if value else 0


CHARGING_STATUS_CODES = {"Disconnected": 0, "InProgress": 1, "Stopped": 2, "Finished": 3, "Failure": 4}
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def map_status(st, country="", maintenance=None, battery_correction=False, previous=None):
    """Flatten the connectedcar status JSON into simple key/value pairs for Loxone."""
    previous = previous or {}
    v = {}
    energies = st.get("energies") or []
    el = _pick(energies, "type", "Electric")
    fu = _pick(energies, "type", "Fuel")
    elx = _dig(el, "extension", "electric") or {}
    charging = elx.get("charging") or {}
    fahrenheit = (country or "").upper() in FAHRENHEIT_COUNTRIES

    def temp(x):
        if x is None:
            return None
        return round((x - 32) * 5 / 9, 1) if fahrenheit else x

    # --- general
    v["mileage"] = _dig(st, "odometer", "mileage") or previous.get("mileage")
    v["speed"] = _dig(st, "kinetic", "speed")
    v["moving"] = _b(_dig(st, "kinetic", "moving"))
    v["temperature"] = temp(_dig(st, "environment", "air", "temp"))
    v["daylight"] = _b(_dig(st, "environment", "luminosity", "day"))
    v["service_battery_voltage"] = _dig(st, "battery", "voltage")
    v["driving_behavior"] = _dig(st, "drivingBehavior", "mode")
    ign = _dig(st, "ignition", "type")
    v["ignition"] = ign
    v["engine"] = _b(ign == "StartUp") if ign is not None else None
    v["privacy"] = _b(_dig(st, "privacy", "state") == "Full") if _dig(st, "privacy", "state") else None
    alarm = _dig(st, "alarm", "status", "activation")
    v["alarm"] = _b(alarm == "Active") if alarm is not None else None

    # --- electric
    autonomy = _dig(el, "autonomy")
    v["autonomy"] = autonomy
    level = _dig(el, "level")
    charging_state = charging.get("status")
    if level is not None:
        level = int(level)
        # wrong values of some cars - but right after a charge 100 % with 0 km range is a real level (HA PR 755)
        if level > 90 and autonomy == 0 and charging_state != "Finished":
            level = 0
    v["battery"] = level
    v["battery_health_capacity"] = _dig(elx, "battery", "health", "capacity")
    v["battery_health_resistance"] = _dig(elx, "battery", "health", "resistance")
    for key, src in (("battery_capacity", "capacity"), ("battery_residual", "residual")):
        val = _dig(elx, "battery", "load", src)
        if val is None or val < 1:
            v[key] = None
        else:
            val = val / 1000.0
            if battery_correction:
                val *= KWH_CORRECTION
            v[key] = round(val, 2)
    status = charging.get("status")
    v["charging_status"] = status
    v["charging_status_code"] = CHARGING_STATUS_CODES.get(status) if status else None
    v["charging"] = _b(status == "InProgress") if status else None
    v["plugged"] = _b(charging.get("plugged"))
    v["charging_rate"] = charging.get("chargingRate")
    v["charging_mode"] = charging.get("chargingMode")
    v["charging_limit"] = _b(charging.get("type") == "Partial") if charging.get("type") else None
    rem = iso_duration_to_seconds(charging.get("remainingTime"))
    v["charging_remaining_min"] = int(rem / 60) if rem is not None and status == "InProgress" else 0
    end = now_ts() + rem if rem and status == "InProgress" else None
    v["charging_end"] = end
    v["charging_end_lox"] = lox_time(end)
    ndt = iso_duration_to_seconds(charging.get("nextDelayedTime"))
    v["charging_next_delayed"] = "%02d:%02d" % (ndt // 3600 % 24, ndt // 60 % 60) if ndt is not None else None

    # --- fuel
    v["fuel"] = _dig(fu, "level")
    v["fuel_autonomy"] = _dig(fu, "autonomy")
    total = _dig(fu, "extension", "fuel", "consumptions", "total")
    v["fuel_consumption_total"] = total / 100.0 if total is not None else None
    v["fuel_consumption_instant"] = _dig(fu, "extension", "fuel", "consumptions", "instant")
    if v["autonomy"] is None and v["fuel_autonomy"] is not None:
        v["autonomy"] = v["fuel_autonomy"]
    eng = _dig(st, "engines", 0, "extension", "thermic") or {}
    v["coolant_temperature"] = temp(_dig(eng, "coolant", "temp"))
    v["oil_temperature"] = temp(_dig(eng, "oil", "temp"))

    # --- doors
    locked = _dig(st, "doorsState", "lockedStates")
    v["doors_locked"] = (0 if "Unlocked" in locked else 1) if isinstance(locked, list) and locked else None
    opening = _dig(st, "doorsState", "opening") or []
    for ident, key in (("Driver", "door_driver"), ("Passenger", "door_passenger"),
                       ("RearLeft", "door_rear_left"), ("RearRight", "door_rear_right"), ("Trunk", "door_trunk")):
        d = _pick(opening, "identifier", ident)
        v[key] = _b(d.get("state") == "Open") if d else None
    for ident, key in (("Driver", "belt_driver"), ("Passenger", "belt_passenger")):
        b = _pick(_dig(st, "safety", "beltStatus"), "id", ident)
        v[key] = _b(b.get("belt") == "Omission") if b else None

    # --- preconditioning
    pre = _dig(st, "preconditioning", "airConditioning") or _dig(st, "preconditionning", "airConditioning") or {}
    v["preconditioning"] = _b(pre.get("status") == "Enabled") if pre.get("status") else None

    # --- Leapmotor: charging plan held by the car, battery preheating (only if reported)
    plan = st.get("chargingPlan") or {}
    if plan.get("isEnable") is not None:
        v["charge_schedule"] = _b(str(plan["isEnable"]) in ("1", "1.0", "True"))
    if _dig(st, "batteryPreheating", "status"):
        v["battery_preheating"] = _b(_dig(st, "batteryPreheating", "status") == "Enabled")

    # --- position
    coords = _dig(st, "lastPosition", "geometry", "coordinates") or []
    v["longitude"] = coords[0] if len(coords) > 0 else None
    v["latitude"] = coords[1] if len(coords) > 1 else None
    v["altitude"] = coords[2] if len(coords) > 2 else None
    v["position_updated"] = parse_iso(_dig(st, "lastPosition", "properties", "createdAt"))

    # --- maintenance
    m = maintenance or st.get("maintenance") or {}     # Uconnect: part of the status (clouds.py)
    v["mileage_before_maintenance"] = m.get("mileageBeforeMaintenance")
    v["days_before_maintenance"] = m.get("daysBeforeMaintenance")

    upd = parse_iso(st.get("updatedAt")) or parse_iso(_dig(el, "updatedAt")) or parse_iso(_dig(st, "odometer", "createdAt"))
    v["updated"] = upd
    v["updated_lox"] = lox_time(upd)
    return v


# --------------------------------------------------------------------------
# Reverse geocoding (OpenStreetMap Nominatim or compatible server)
# --------------------------------------------------------------------------
GEOCODE_FILE = os.path.join(DATADIR, "geocode.json")
GEOCODE_USER_AGENT = "LoxBerry-Stellantis-Plugin/1.0 (+https://wiki.loxberry.de)"
ADDRESS_KEYS = ("address", "address_postcode", "address_city", "address_street", "address_housenumber",
                "address_district", "address_country")
GEOCODE_VERSION = 4        # bump to invalidate cached results after changes of the lookup/format
_CITY_KEYS = ("city", "town", "village", "municipality", "hamlet", "county")
# street-level keys of the Nominatim address (most specific first); "place" = addr:place addressing
_STREET_KEYS = ("road", "pedestrian", "living_street", "footway", "cycleway", "path", "square", "place",
                "farmyard", "allotments", "isolated_dwelling")
_DISTRICT_KEYS = ("suburb", "city_district", "borough", "quarter", "neighbourhood")


def distance_m(lat1, lon1, lat2, lon2):
    import math
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def format_address(postcode, city, street, number):
    """'1010 Wien, Stephansplatz 3' – order: postcode, city, street, house number."""
    part1 = " ".join(x for x in (postcode, city) if x)
    part2 = " ".join(x for x in (street, number) if x)
    return ", ".join(x for x in (part1, part2) if x)


def parse_nominatim(data):
    """Nominatim jsonv2 answer -> address fields (order: postcode, city, street, house number)."""
    a = (data or {}).get("address") or {}

    def first(keys):
        for k in keys:
            if a.get(k):
                return str(a[k])
        return ""
    postcode = str(a.get("postcode", "") or "")
    city = first(_CITY_KEYS)
    street = first(_STREET_KEYS)
    number = str(a.get("house_number", "") or a.get("house_name", "") or "")
    if not street:
        # addr:place addressing, common in rural Austria/Germany: "Hatting 12" – the hamlet takes the
        # place of the street. Hamlet-type names are used always, wider areas only together with a number.
        keys = ("hamlet", "locality", "isolated_dwelling", "farm")
        if number:
            keys += ("neighbourhood", "quarter", "suburb", "village")
        for k in keys:
            if a.get(k) and str(a[k]) != city:
                street = str(a[k])
                break
    return {
        "address": format_address(postcode, city, street, number) or (data or {}).get("display_name", ""),
        "address_postcode": postcode,
        "address_city": city,
        "address_street": street,
        "address_housenumber": number,
        "address_district": first(_DISTRICT_KEYS),
        "address_country": str(a.get("country", "") or ""),
    }


def _address_score(res):
    return sum(1 for k in ("address_street", "address_housenumber", "address_postcode", "address_city") if res.get(k))


class Geocoder:
    """Looks up addresses only when the car has moved, caches per VIN and throttles requests."""

    def __init__(self, cfg, language="de"):
        self.cfg = cfg
        self.language = language
        self.cache = read_json(GEOCODE_FILE, {}) or {}
        self.last_request = 0.0
        self.blocked_until = 0.0

    def _request(self, lat, lon, layer=None, zoom=18, raw=False):
        wait = 1.1 - (time.time() - self.last_request)      # Nominatim policy: max. 1 request/s
        if wait > 0:
            time.sleep(wait)
        self.last_request = time.time()
        params = {"lat": "%.6f" % lat, "lon": "%.6f" % lon, "format": "jsonv2", "addressdetails": 1, "zoom": zoom}
        if layer:
            params["layer"] = layer     # only address objects (houses/streets), no POIs like car parks or shops
        r = requests.get(self.cfg.get("geocode_url") or DEFAULT_CONFIG["geocode_url"], params=params,
                         headers={"User-Agent": GEOCODE_USER_AGENT, "Accept-Language": self.language}, timeout=10)
        if r.status_code in (403, 429):
            self.blocked_until = time.time() + 3600
            raise StellantisError("HTTP %s – pausiere 1 Stunde" % r.status_code)
        r.raise_for_status()
        data = r.json()
        if data.get("error"):
            raise StellantisError(data["error"])
        LOG.debug("Geocoding%s zoom=%s: %s", " (layer=%s)" % layer if layer else "", zoom, data.get("address"))
        return data if raw else parse_nominatim(data)

    def search(self, query, country_codes="", limit=5):
        """Forward geocoding (address -> coordinates) for the 'Orte' tab."""
        query = (query or "").strip()
        if len(query) < 3:
            raise StellantisError("Bitte eine Adresse eingeben (mind. 3 Zeichen)")
        url = self.cfg.get("geocode_url") or DEFAULT_CONFIG["geocode_url"]
        url = re.sub(r"/reverse(\.php)?/?$", "/search", url) if re.search(r"/reverse(\.php)?/?$", url) \
            else url.rstrip("/") + "/search"
        params = {"q": query, "format": "jsonv2", "addressdetails": 1, "limit": limit}
        if country_codes:
            params["countrycodes"] = country_codes
        wait = 1.1 - (time.time() - self.last_request)
        if wait > 0:
            time.sleep(wait)
        self.last_request = time.time()
        r = requests.get(url, params=params, timeout=15,
                         headers={"User-Agent": GEOCODE_USER_AGENT, "Accept-Language": self.language})
        if r.status_code in (403, 429):
            raise StellantisError("Geocoding-Server lehnt ab (HTTP %s) – später erneut versuchen" % r.status_code)
        r.raise_for_status()
        out = []
        for d in r.json() or []:
            parsed = parse_nominatim(d)
            out.append({"lat": round(float(d["lat"]), 6), "lon": round(float(d["lon"]), 6),
                        "display_name": d.get("display_name", ""), "address": parsed["address"],
                        "type": d.get("type", ""), "name": d.get("name", "")})
        return out

    def diagnose(self, lat, lon):
        """Raw answers of all lookup variants – for the 'Geocoding testen' button."""
        out = {"lat": lat, "lon": lon, "server": self.cfg.get("geocode_url") or DEFAULT_CONFIG["geocode_url"],
               "variants": []}
        for label, layer, zoom in (("layer=address, zoom=18", "address", 18), ("ohne layer, zoom=18", None, 18),
                                   ("ohne layer, zoom=17 (Straße)", None, 17)):
            try:
                data = self._request(lat, lon, layer=layer, zoom=zoom, raw=True)
                out["variants"].append({"variant": label, "type": data.get("type"), "name": data.get("name"),
                                        "display_name": data.get("display_name"), "address": data.get("address"),
                                        "parsed": parse_nominatim(data)})
            except Exception as e:  # noqa: BLE001
                out["variants"].append({"variant": label, "error": str(e)})
        return out

    def clear(self, vin=None):
        if vin:
            self.cache.pop(vin, None)
        else:
            self.cache = {}
        try:
            write_json(GEOCODE_FILE, self.cache)
        except OSError:
            pass

    def lookup(self, vin, lat, lon):
        if lat is None or lon is None:
            return None
        c = self.cache.get(vin)
        min_dist = float(self.cfg.get("geocode_min_distance", 25) or 25)
        if c and c.get("result") and c.get("v") == GEOCODE_VERSION \
                and distance_m(c["lat"], c["lon"], lat, lon) < min_dist:
            return c["result"]
        if time.time() < self.blocked_until:
            return c.get("result") if c else None
        try:
            result = self._request(lat, lon, layer="address")
            if not (result["address_street"] and result["address_housenumber"]):
                # e.g. server without layer support or no address object nearby -> compare with the normal lookup
                alt = self._request(lat, lon)
                if _address_score(alt) > _address_score(result):
                    result = alt
            if not result["address_street"]:
                # still no street: ask on street level and take at least the street name
                street = self._request(lat, lon, zoom=17)
                if street["address_street"]:
                    result = dict(result, address_street=street["address_street"])
                    result["address"] = format_address(result["address_postcode"], result["address_city"],
                                                       result["address_street"], result["address_housenumber"])
        except Exception as e:  # noqa: BLE001
            if time.time() >= self.blocked_until:
                self.blocked_until = time.time() + 300
            LOG.warning("Geocoding fehlgeschlagen: %s", e)
            return c.get("result") if c else None
        if not result["address_street"]:
            LOG.info("Geocoding %s: keine Straße an dieser Position gefunden", vin)
        elif not result["address_housenumber"]:
            LOG.debug("Geocoding %s: keine Hausnummer an dieser Position gefunden", vin)
        LOG.info("Adresse %s: %s", vin, result["address"])
        self.cache[vin] = {"lat": lat, "lon": lon, "ts": now_ts(), "v": GEOCODE_VERSION, "result": result}
        try:
            write_json(GEOCODE_FILE, self.cache)
        except OSError:
            pass
        return result

# --------------------------------------------------------------------------
# Places (geofences) and learning of recurring parking spots
# --------------------------------------------------------------------------
PLACES_LEARN_FILE = os.path.join(DATADIR, "places_learn.json")
PLACE_TYPES = {"home": "Zuhause", "work": "Arbeit", "charging": "Ladestandort", "shopping": "Einkauf",
               "family": "Familie/Freunde", "other": "Sonstiger Ort"}
LEARN_CLUSTER_M = 100        # parking spots closer than this belong to the same cluster
LEARN_MIN_STOP_MIN = 10      # a stop counts as visit after this many minutes
LEARN_MAX_CLUSTERS = 300


def match_place(cfg, lat, lon):
    """Nearest configured place whose radius contains the position -> (place, distance_m) or (None, None)."""
    if lat is None or lon is None:
        return None, None
    best, best_d = None, None
    for p in cfg.get("places") or []:
        try:
            d = distance_m(float(p["lat"]), float(p["lon"]), float(lat), float(lon))
            r = float(p.get("radius") or 100)
        except (KeyError, TypeError, ValueError):
            continue
        if d <= r and (best_d is None or d < best_d):
            best, best_d = p, d
    return best, best_d


PLACE_AT = "place_at_"          # place_at_<ort>   = 1 while the vehicle is inside the radius of that place
PLACE_DIST = "place_dist_"      # place_dist_<ort> = distance to that place in km


def place_outputs(cfg):
    """One output pair per saved place: [{"id", "name", "slug", "key_at", "key_dist"}].
    The slug comes from the place name (umlauts transliterated, '-' -> '_'), unique within the list."""
    out, used = [], set()
    for p in cfg.get("places") or []:
        base = slugify(p.get("name")).replace("-", "_") or re.sub(r"[^a-z0-9]", "", str(p.get("id", "")).lower()) or "ort"
        slug, n, dup = base, 2, 0
        while slug in used:
            slug, dup, n = "%s_%d" % (base, n), n, n + 1
        used.add(slug)
        name = p.get("name") or slug
        out.append({"id": p.get("id"), "name": name, "label": "%s (%d)" % (name, dup) if dup else name, "slug": slug,
                    "key_at": PLACE_AT + slug, "key_dist": PLACE_DIST + slug})
    return out


def place_values(cfg, lat, lon):
    """{place_at_<ort>: 0/1, place_dist_<ort>: km} for the current position (empty without position)."""
    vals = {}
    if lat is None or lon is None:
        return vals
    by_id = {p.get("id"): p for p in cfg.get("places") or []}
    for o in place_outputs(cfg):
        p = by_id.get(o["id"]) or {}
        try:
            d = distance_m(float(p["lat"]), float(p["lon"]), float(lat), float(lon))
            r = float(p.get("radius") or 100)
        except (KeyError, TypeError, ValueError):
            continue
        vals[o["key_at"]] = 1 if d <= r else 0
        vals[o["key_dist"]] = round(d / 1000.0, 2)
    return vals


def is_place_output(key):
    return str(key).startswith((PLACE_AT, PLACE_DIST))


def home_place(cfg):
    return next((p for p in cfg.get("places") or [] if p.get("type") == "home"), None)


class PlaceLearner:
    """Collects parking stops (>= 10 min) into clusters and derives place suggestions.
    Stored locally only (DATADIR/places_learn.json)."""

    def __init__(self):
        d = read_json(PLACES_LEARN_FILE, {}) or {}
        self.clusters = d.get("clusters") or []
        self.dirty = False
        self.saved = time.time()

    def save(self, force=False):
        if not self.dirty or (not force and time.time() - self.saved < 300):
            return
        try:
            write_json(PLACES_LEARN_FILE, {"clusters": self.clusters, "ts": now_ts()})
            self.dirty = False
            self.saved = time.time()
        except OSError as e:
            LOG.warning("Orte speichern: %s", e)

    def clear(self):
        self.clusters = []
        self.dirty = True
        self.save(force=True)

    def cluster_for(self, lat, lon):
        best, best_d = None, None
        for i, c in enumerate(self.clusters):
            d = distance_m(c["lat"], c["lon"], lat, lon)
            if d <= LEARN_CLUSTER_M and (best_d is None or d < best_d):
                best, best_d = i, d
        return best

    def add_visit(self, lat, lon, address=""):
        i = self.cluster_for(lat, lon)
        if i is None:
            self.clusters.append({"lat": lat, "lon": lon, "count": 0, "minutes": 0, "nights": 0,
                                  "workdays": 0, "charging": 0, "first": now_ts(), "last": now_ts(), "address": ""})
            i = len(self.clusters) - 1
        c = self.clusters[i]
        n = c["count"]
        c["lat"] = round((c["lat"] * n + lat) / (n + 1), 6)       # running centroid
        c["lon"] = round((c["lon"] * n + lon) / (n + 1), 6)
        c["count"] = n + 1
        c["last"] = now_ts()
        if address:
            c["address"] = address
        if len(self.clusters) > LEARN_MAX_CLUSTERS:                  # drop the least relevant clusters
            self.clusters.sort(key=lambda x: (x["count"], x["last"]), reverse=True)
            del self.clusters[LEARN_MAX_CLUSTERS:]
            i = self.cluster_for(lat, lon)
        self.dirty = True
        return i

    def mark(self, i, field, value=1):
        if i is not None and 0 <= i < len(self.clusters):
            self.clusters[i][field] = self.clusters[i].get(field, 0) + value
            self.dirty = True


def place_suggestions(cfg, clusters=None, limit=10):
    """Frequent parking spots not yet covered by a configured place, with a suggested type."""
    if clusters is None:
        clusters = (read_json(PLACES_LEARN_FILE, {}) or {}).get("clusters") or []
    have_types = {p.get("type") for p in cfg.get("places") or []}
    out = []
    for c in clusters:
        if c.get("count", 0) < 3:
            continue
        p, _d = match_place(dict(cfg, places=[dict(x, radius=float(x.get("radius") or 100) + 50)
                                              for x in cfg.get("places") or []]), c["lat"], c["lon"])
        if p:
            continue
        if c.get("nights", 0) >= 3 and "home" not in have_types:
            typ = "home"
        elif c.get("workdays", 0) >= 3 and "work" not in have_types:
            typ = "work"
        elif c.get("charging", 0) >= 2:
            typ = "charging"
        else:
            typ = "other"
        out.append(dict(c, suggested_type=typ, suggested_name=PLACE_TYPES[typ] if typ != "other" else
                        (c.get("address") or "Ort").split(",")[-1].strip() or "Ort"))
    out.sort(key=lambda x: (x.get("nights", 0) * 3 + x.get("workdays", 0) * 2 + x["count"]), reverse=True)
    return out[:limit]


def precond_programs(st):
    """Build the 'programs' block for /ThermalPrecond from the status JSON (keeps existing schedules)."""
    out = {}
    pre = _dig(st, "preconditioning", "airConditioning") or _dig(st, "preconditionning", "airConditioning") or {}
    for p in pre.get("programs") or []:
        slot = p.get("slot")
        if slot not in (1, 2, 3, 4):
            continue
        secs = iso_duration_to_seconds(p.get("start")) or 0
        days = _dig(p, "occurence", "day") or []
        out["program%d" % slot] = {
            "day": [1 if d in days else 0 for d in DAYS],
            "hour": secs // 3600,
            "minute": secs // 60 % 60,
            "on": 1 if p.get("enabled") else 0,
        }
    for i in range(1, 5):
        out.setdefault("program%d" % i, {"day": [0] * 7, "hour": 34, "minute": 7, "on": 0})
    return out


def apply_mqtt_event(values, ev):
    """Overlay live vehicle events from the Stellantis broker (like HA's mqtt_event.py)."""
    ch = ev.get("charging_state") or {}
    hmi = ch.get("hmi_state")
    if hmi in (0, 1, 3):
        status = {0: "Disconnected", 1: "InProgress", 3: "Stopped"}[hmi]
        values["charging_status"] = status
        values["charging_status_code"] = CHARGING_STATUS_CODES[status]
        values["charging"] = 1 if status == "InProgress" else 0
    if ch.get("rate") is not None:
        values["charging_rate"] = ch.get("rate")
    if ch.get("remaining_time") is not None and values.get("charging") == 1:
        values["charging_remaining_min"] = int(ch["remaining_time"])
        end = now_ts() + int(ch["remaining_time"]) * 60
        values["charging_end"] = end
        values["charging_end_lox"] = lox_time(end)
    pre = ev.get("precond_state") or {}
    if pre.get("status") in (0, 1, 2):
        values["preconditioning"] = 1 if pre["status"] == 1 else 0
    doors = ev.get("doors_state") or {}
    ls = doors.get("doors_locking_state")
    if ls in (1, 7):
        values["doors_locked"] = 1
    elif ls in (0, 3):
        values["doors_locked"] = 0
    op = doors.get("doors_opening_state")
    if isinstance(op, list):
        for idx, key in enumerate(("door_driver", "door_passenger", "door_rear_left", "door_rear_right", "door_trunk")):
            if idx < len(op) and op[idx] is not None:
                values[key] = 1 if op[idx] else 0
    sev = ev.get("sev_state")
    if sev is not None:
        values["engine"] = 1 if sev in (1, 2) else 0
    return values


# --------------------------------------------------------------------------
# Remote commands
# --------------------------------------------------------------------------
COMMANDS = {
    "wakeup":           ("/VehCharge/state", {"action": "state"}),
    "lock":             ("/Doors", {"action": "lock"}),
    "unlock":           ("/Doors", {"action": "unlock"}),
    "horn":             ("/Horn", {"nb_horn": "2", "action": "activate"}),
    "lights":           ("/Lights", {"duration": "10", "action": "activate"}),
    "charge_start":     ("/VehCharge", None),         # immediate, program filled at runtime
    "charge_stop":      ("/VehCharge", None),         # delayed
    "charge_time":      ("/VehCharge", None),         # set delayed start time (param HH:MM)
    "charge_limit_on":  ("/VehCharge/limit", {"action": "daily"}),
    "charge_limit_off": ("/VehCharge/limit", {"action": "trip"}),
    "precond_start":    ("/ThermalPrecond", None),
    "precond_stop":     ("/ThermalPrecond", None),
}

# --------------------------------------------------------------------------
# Subscription check: which remote services does the vehicle's subscription cover?
# Same endpoint and parsing as the HA integration (GET_VEHICLE_RIGHTS_URL / parse_vehicle_rights).
# --------------------------------------------------------------------------
RIGHTS_FILE = os.path.join(DATADIR, "rights.json")
RIGHTS_MAX_AGE = 86400            # re-check once a day
RIGHTS_RETRY = 3600               # after an error
REMOTE_GROUPS = [                 # (key, label, commands) - shown in the web UI
    ("doors", "Ver-/Entriegeln", ["lock", "unlock"]),
    ("charge", "Laden starten/stoppen, Ladezeit", ["charge_start", "charge_stop", "charge_time"]),
    ("limit", "Ladelimit im Fahrzeug", ["charge_limit_on", "charge_limit_off"]),
    ("precond", "Klimatisierung", ["precond_start", "precond_stop"]),
    ("horn", "Hupe", ["horn"]),
    ("lights", "Licht", ["lights"]),
    ("wakeup", "Aufwecken", ["wakeup"]),
]


def rights_url(vin):
    return API_BASE_URL + "/applications/cvs/v4/rights/vehicle/%s" % vin


def parse_vehicle_rights(response):
    """{fds code: {"name", "mqtt_services"}} - services come grouped per telematics unit."""
    features = {}
    units = response.get("services") if isinstance(response, dict) else None
    if not isinstance(units, dict):
        return features
    for services in units.values():
        for s in services or []:
            if isinstance(s, dict) and s.get("code") and s["code"] not in features:
                features[s["code"]] = {"name": s.get("name"), "mqtt_services": s.get("mqtt_services") or []}
    return features


def _svc_norm(s):
    if isinstance(s, dict):
        s = s.get("name") or s.get("service") or s.get("path") or ""
    return "/" + str(s).strip().strip("/").lower()


# Fallback when a service carries no (matching) MQTT service list: match the official service name
# (the API answers in French, e.g. "Remote Lock/Unlock", "Contrôle de la charge", "Horn & Light").
_CHARGE_RE = r"contr[oô]le de la charge|charg\w* control|control\w* (de la )?charg|ladesteuer|remote charg|e-?remote"
SERVICE_NAME_RULES = {
    "lock": r"lock|verrouill|verriegel|door|porte",
    "charge": _CHARGE_RE,
    "limit": _CHARGE_RE + r"|limit",
    "precond": r"pr[ée]-?cond|thermal|thermique|klimatis|climati|precond",
    "horn": r"horn|klaxon|hupe|avertisseur",
    "lights": r"light|feux|lumi[eè]re|licht",
    "wakeup": _CHARGE_RE + r"|[ée]tat de charge|state of charge|charge state|wake",
}
COMMAND_RULE = {"lock": "lock", "unlock": "lock", "charge_start": "charge", "charge_stop": "charge",
                "charge_time": "charge", "charge_limit_on": "limit", "charge_limit_off": "limit",
                "precond_start": "precond", "precond_stop": "precond", "horn": "horn", "lights": "lights",
                "wakeup": "wakeup"}


def _allowed_by_mqtt(features, cmd):
    # Only path-like entries ("/Doors", "/VehCharge") name command services. Real answers carry service
    # groups instead ("DataCollect", "DeviceManagement", "ServiceManagement") - those say nothing about
    # single commands and are ignored, so the service name decides.
    raw = [x.get("name") or x.get("service") or x.get("path") or "" if isinstance(x, dict) else str(x)
           for f in features.values() for x in (f.get("mqtt_services") or [])]
    services = {_svc_norm(x) for x in raw if str(x).strip().startswith("/")}
    services.discard("/")
    if not services:
        return None
    path = _svc_norm(COMMANDS[cmd][0])
    return any(path == s or path.startswith(s + "/") for s in services)


def _allowed_by_name(features, cmd):
    rule = SERVICE_NAME_RULES.get(COMMAND_RULE.get(cmd, ""))
    if not rule:
        return None
    return any(re.search(rule, "%s %s" % (f.get("name") or "", code), re.I) for code, f in features.items())


def command_allowed(features, cmd):
    """True / False according to the subscription; None = unknown (not checked yet) - callers must
    treat None as 'try it'. MQTT service list first, the service name as fallback; a match by either
    counts (a wrong ✗ would be worse than a wrong ✓, nothing is blocked anyway)."""
    if features is None or cmd not in COMMANDS:
        return None
    if not features:
        return False
    by_mqtt, by_name = _allowed_by_mqtt(features, cmd), _allowed_by_name(features, cmd)
    if by_mqtt or by_name:
        return True
    if by_mqtt is False or by_name is False:
        return False
    return None


def rights_summary(entry):
    """Web UI / state view of one vehicle's rights entry {"ts", "features", "error"}."""
    entry = entry or {}
    feats = entry.get("features")
    cmds = {c: command_allowed(feats, c) for c in COMMANDS}
    groups = []
    for key, label, members in REMOTE_GROUPS:
        vals = [cmds[c] for c in members]
        ok = None if all(v is None for v in vals) else any(v for v in vals)
        groups.append({"key": key, "label": label, "ok": ok})
    return {"ts": entry.get("ts"), "error": entry.get("error"), "known": feats is not None,
            "commands": cmds, "groups": groups,
            "services": [{"code": k, "name": v.get("name") or k} for k, v in sorted((feats or {}).items())]}


def load_rights():
    return read_json(RIGHTS_FILE, {}) or {}


def save_rights(data):
    try:
        write_json(RIGHTS_FILE, data)
    except OSError as e:
        LOG.warning("rights.json: %s", e)


CLOUD_COMMANDS = ("charge_schedule_on", "charge_schedule_off", "battery_preheat_on", "battery_preheat_off")   # Leapmotor only
ALL_COMMANDS = tuple(COMMANDS) + CLOUD_COMMANDS
# Commands that may be sent some minutes later (after an outage); the newest one per group counts.
# Never: lock, unlock, horn, lights, wake-up - nobody expects them any more by then.
DEFERRABLE = {"precond_start": "precond", "precond_stop": "precond", "charge_start": "charge", "charge_stop": "charge",
              "charge_time": "charge", "charge_limit_on": "limit", "charge_limit_off": "limit"}

COMMAND_LABELS = {
    "wakeup": "Fahrzeug aufwecken", "lock": "Verriegeln", "unlock": "Entriegeln", "horn": "Hupe",
    "lights": "Licht", "charge_start": "Laden starten", "charge_stop": "Laden stoppen",
    "charge_time": "Ladezeit setzen", "charge_limit_on": "Ladelimit an", "charge_limit_off": "Ladelimit aus",
    "precond_start": "Klimatisierung an", "precond_stop": "Klimatisierung aus",
    "charge_schedule_on": "Ladeplan ein", "charge_schedule_off": "Ladeplan aus",
    "battery_preheat_on": "Akku vorheizen an", "battery_preheat_off": "Akku vorheizen aus",
}

FAILURE_REASONS = {
    "/Doors": {"error": {0: "Fahrzeug nicht abgestellt"},
               "lock_resp_state": {0: "Türen entriegelt", 1: "Türen verriegelt", 2: "Tür offen",
                                   3: "Anfrage abgelehnt", 4: "Unbekannter Grund", 5: "Schlüssel im Fahrzeug"}},
    "/Horn": {"error": {0: "Fahrzeug nicht abgestellt", 1: "Bitte warten vor erneutem Senden"}},
    "/Lights": {"error": {0: "Fahrzeug nicht abgestellt", 2: "Bitte warten vor erneutem Senden"}},
    "/ThermalPrecond": {"error": {0: "Fahrzeug nicht abgestellt", 1: "Klimatisierung läuft bereits",
                                  2: "Kommunikationsproblem", 3: "Stopp: Fahrzeug nicht abgestellt",
                                  4: "Stopp: Klimatisierung läuft nicht"}},
    "/VehCharge": {"error": {0: "Standby", 1: "Laden läuft bereits", 2: "Kommunikationsproblem",
                             3: "Fahrzeug nicht abgestellt"}},
}


def build_command(cmd, vin, customer_id, mqtt_access_token, status_json=None, charge_time="22:00", param=None):
    if cmd not in COMMANDS:
        raise StellantisError("Unbekannter Befehl: %s" % cmd)
    service, params = COMMANDS[cmd]
    params = dict(params) if params else {}
    st = status_json or {}
    if service == "/VehCharge":
        hhmm = param if cmd == "charge_time" and param else None
        if not hhmm:
            el = _pick(st.get("energies") or [], "type", "Electric")
            ndt = iso_duration_to_seconds(_dig(el, "extension", "electric", "charging", "nextDelayedTime"))
            hhmm = "%02d:%02d" % (ndt // 3600 % 24, ndt // 60 % 60) if ndt is not None else charge_time
        try:
            h, m = [int(x) for x in str(hhmm).split(":")[:2]]
        except ValueError:
            raise StellantisError("Ungültige Uhrzeit: %s (Format HH:MM)" % hhmm)
        typ = "immediate" if cmd == "charge_start" else "delayed"
        params = {"program": {"hour": h, "minute": m}, "type": typ}
    elif service == "/ThermalPrecond":
        params = {"asap": "activate" if cmd == "precond_start" else "deactivate",
                  "programs": precond_programs(st)}
    corr = uuid.uuid4().hex + time.strftime("%Y%m%d%H%M%S") + "%03d" % int(time.time() * 1000 % 1000)
    payload = {
        "access_token": mqtt_access_token,
        "customer_id": customer_id,
        "correlation_id": corr,
        "req_date": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "vin": vin,
        "req_parameters": params,
    }
    topic = "%s%s%s" % (MQTT_REQ_TOPIC, customer_id, service)
    return topic, payload, service, corr


def failure_reason(service, resp):
    base = "/VehCharge" if service.startswith("/VehCharge") else service
    table = FAILURE_REASONS.get(base, {})
    data = resp.get("resp_data") or {}
    if isinstance(data, dict):
        for field, codes in table.items():
            if field in data:
                try:
                    return codes.get(int(data[field]), "%s=%s" % (field, data[field]))
                except (TypeError, ValueError):
                    return "%s=%s" % (field, data[field])
    return None


def queue_command(vin, cmd, param=None, source="cli"):
    if cmd not in ALL_COMMANDS:
        raise StellantisError("Unbekannter Befehl: %s" % cmd)
    ensure_dirs()
    name = "%d_%s.json" % (time.time() * 1000, uuid.uuid4().hex[:6])
    write_json(os.path.join(SPOOL_DIR, name), {"vin": vin, "cmd": cmd, "param": param, "source": source,
                                               "ts": now_ts()})
    return name


# --------------------------------------------------------------------------
# Stored credentials of older versions (automatic login was removed) -> cleanup only
# --------------------------------------------------------------------------
def delete_credentials(acc=None):
    try:
        os.remove(credentials_file(acc))
    except OSError:
        pass

# --------------------------------------------------------------------------
# Friendly vehicle names
# --------------------------------------------------------------------------
RESERVED_IDS = {"daemon", "cmd", "info"}


def slugify(name):
    """'Peugeot e-208 Anna' -> 'peugeot_e-208_anna' (safe for MQTT topics, UDP and Loxone input names)."""
    s = str(name or "").strip().lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        s = s.replace(a, b)
    s = re.sub(r"[^a-z0-9_-]+", "_", s).strip("_-")
    return s[:32]


def vehicle_name(cfg, vin):
    """Display name: friendly name or the VIN."""
    return (((cfg.get("vehicles") or {}).get(vin) or {}).get("name") or "").strip() or vin


def vehicle_ids(cfg, vins=None):
    """{VIN: id} – id is the slug of the friendly name (if enabled, unique and valid), otherwise the VIN."""
    vcfg = cfg.get("vehicles") or {}
    vins = list(vins) if vins is not None else list(vcfg.keys())
    out = {}
    if not cfg.get("use_vehicle_names"):
        return {v: v for v in vins}
    slugs = {v: slugify((vcfg.get(v) or {}).get("name")) for v in vins}
    counts = {}
    for s in slugs.values():
        counts[s] = counts.get(s, 0) + 1
    for v in vins:
        s = slugs[v]
        ok = s and counts[s] == 1 and s not in RESERVED_IDS and s.upper() not in vins
        out[v] = s if ok else v
    return out


def vehicle_id(cfg, vin, vins=None):
    return vehicle_ids(cfg, vins if vins is not None else [vin] + [x for x in (cfg.get("vehicles") or {}) if x != vin]) \
        .get(vin, vin)


def resolve_vehicle(cfg, token, vins):
    """VIN, friendly name or id (case-insensitive) -> VIN, or None."""
    if not token:
        return None
    t = str(token).strip()
    up = t.upper()
    if up in vins:
        return up
    ids = vehicle_ids(dict(cfg, use_vehicle_names=True), vins)
    low = t.lower()
    for vin in vins:
        if ids.get(vin, "").lower() == low or slugify(vehicle_name(cfg, vin)) == slugify(t):
            return vin
    return None


# --------------------------------------------------------------------------
# Miniservers configured in LoxBerry
# --------------------------------------------------------------------------
def miniservers():
    """{number: {"name":..., "ip":...}} from LoxBerry's general.json."""
    g = read_json(GENERAL_JSON, {}) or {}
    out = {}
    for num, ms in (g.get("Miniserver") or {}).items():
        if not isinstance(ms, dict):
            continue
        low = {k.lower(): v for k, v in ms.items()}
        ip = low.get("ipaddress") or low.get("ip") or ""
        out[str(num)] = {"name": low.get("name") or "Miniserver %s" % num, "ip": str(ip).strip()}
    return out


def miniserver_http(value):
    """Base URL and credentials of a LoxBerry Miniserver (number) for /dev/sps/io calls."""
    value = str(value or "1").strip()
    g = read_json(GENERAL_JSON, {}) or {}
    ms = (g.get("Miniserver") or {}).get(value)
    if not isinstance(ms, dict):
        return None
    low = {k.lower(): v for k, v in ms.items()}
    ip = str(low.get("ipaddress") or "").strip()
    if not ip:
        return None
    https = str(low.get("preferhttps", "")).lower() in ("1", "true", "on", "yes")
    port = str(low.get("porthttps") if https and low.get("porthttps") else low.get("port") or "").strip()
    user = low.get("admin_raw") or urllib.parse.unquote(str(low.get("admin") or ""))
    pwd = low.get("pass_raw") or urllib.parse.unquote(str(low.get("pass") or ""))
    base = "%s://%s%s" % ("https" if https else "http", ip, (":" + port) if port and port not in ("80", "443") else "")
    return {"base": base, "user": user, "password": pwd, "verify": False}


def resolve_miniserver_ip(value):
    """'1' -> IP of LoxBerry Miniserver 1, otherwise the value itself (IP/hostname)."""
    value = str(value or "").strip()
    if not value:
        return ""
    ms = miniservers()
    ip = ms[value]["ip"] if value in ms else value
    if ip.count(":") == 1:          # "192.168.1.2:80" -> host only (IPv6 untouched)
        ip = ip.split(":")[0]
    return ip


# --------------------------------------------------------------------------
# LoxBerry MQTT gateway connection details
# --------------------------------------------------------------------------
def local_mqtt_details():
    try:
        sys.path.insert(0, os.path.join(LBHOME, "libs", "pythonlib"))
        from loxberry import io as lbio  # type: ignore  # LoxBerry >= 4.0.1
        d = lbio.mqtt_connectiondetails()
        if d and d.get("brokerhost"):
            return {"host": d.get("brokerhost"), "port": int(d.get("brokerport") or 1883),
                    "user": d.get("brokeruser") or None, "password": d.get("brokerpass") or None}
    except Exception:  # noqa: BLE001
        pass
    g = read_json(GENERAL_JSON, {}) or {}
    m = g.get("Mqtt") or {}
    if not m:
        return None
    return {"host": m.get("Brokerhost") or "localhost", "port": int(m.get("Brokerport") or 1883),
            "user": m.get("Brokeruser") or None, "password": m.get("Brokerpass") or None}


# --------------------------------------------------------------------------
# MQTT Gateway subscription (forwarding of our topics to the Miniserver)
#   Gateway V1 (mqttgateway.pl): reads config/plugins/<folder>/mqtt_subscriptions.cfg automatically.
#   Gateway V2 (mqtt_gateway.py, default on fresh LoxBerry 4 installs, general.json Mqtt.Gatewayversion = 2):
#   ignores plugin files and only uses config/system/subscriptions.json -> the user must add the
#   subscription in LoxBerry (MQTT Gateway -> Abonnements). We only read that file, never write it.
# --------------------------------------------------------------------------
PLUGIN_SUBSCRIPTIONS_FILE = os.path.join(CONFIGDIR, "mqtt_subscriptions.cfg")
GATEWAY_SUBSCRIPTIONS_JSON = os.path.join(LBHOME, "config", "system", "subscriptions.json")
GATEWAY_UI_URL = "/admin/system/mqtt-gateway.cgi?form=subscriptions"


def mqtt_topic_matches(flt, topic):
    """MQTT wildcard match: does subscription filter `flt` cover `topic`?"""
    f, t = str(flt).strip().split("/"), str(topic).split("/")
    for i, part in enumerate(f):
        if part == "#":
            return True
        if i >= len(t) or (part != "+" and part != t[i]):
            return False
    return len(f) == len(t)


def ensure_plugin_subscription(topic):
    """Keep mqtt_subscriptions.cfg in line with the configured base topic (Gateway V1 picks it up
    within seconds). One line, no comments, no trailing spaces - V1 rejects '#' comment lines."""
    want = "%s/#\n" % (topic or "stellantis").strip("/")
    try:
        with open(PLUGIN_SUBSCRIPTIONS_FILE, "r", encoding="utf-8") as f:
            if f.read() == want:
                return False
    except OSError:
        pass
    try:
        ensure_dirs()
        with open(PLUGIN_SUBSCRIPTIONS_FILE, "w", encoding="utf-8", newline="\n") as f:
            f.write(want)
        return True
    except OSError as e:
        LOG.warning("mqtt_subscriptions.cfg: %s", e)
        return False


def mqtt_gateway_info(topic):
    """{"version": 1|2, "subscribed": True/False/None, "subscription": "<topic>/#", ...} for the web UI.
    subscribed: V1 -> plugin file present (automatic); V2 -> found in subscriptions.json; None = unknown."""
    topic = (topic or "stellantis").strip("/")
    sub = topic + "/#"
    g = read_json(GENERAL_JSON, {}) or {}
    try:
        version = int(((g.get("Mqtt") or {}).get("Gatewayversion")) or 1)
    except (TypeError, ValueError):
        version = 1
    info = {"version": version, "subscription": sub, "ui_url": GATEWAY_UI_URL, "subscribed": None, "partial": False, "entries": []}
    probe = topic + "/x/battery"
    if version == 2:
        data = read_json(GATEWAY_SUBSCRIPTIONS_JSON, None)
        if isinstance(data, dict):
            subs = data.get("Subscriptions") or []
            ids = [str(s.get("Id") if isinstance(s, dict) else s) for s in subs if s]
            # single topics ticked in the gateway ("stellantis/car/battery") count as well
            info["entries"] = [i for i in ids if mqtt_topic_matches(i, probe) or i.startswith(topic + "/")]
            info["partial"] = bool(info["entries"]) and not any(
                mqtt_topic_matches(i, probe) and mqtt_topic_matches(i, topic + "/daemon/error") for i in ids)
            info["subscribed"] = bool(info["entries"])
    else:
        try:
            with open(PLUGIN_SUBSCRIPTIONS_FILE, "r", encoding="utf-8") as f:
                lines = [ln for ln in f.read().splitlines() if ln]
            info["entries"] = [ln for ln in lines if mqtt_topic_matches(ln, probe)]
            info["subscribed"] = bool(info["entries"])
        except OSError:
            info["subscribed"] = False
    return info
