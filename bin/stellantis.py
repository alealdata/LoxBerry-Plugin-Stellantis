#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LoxBerry Stellantis Vehicles plugin – CLI and daemon.

CLI commands (JSON output, used by the web frontend):
  catalog | auth-url | exchange --code X (or the whole redirect / console line)
  vehicles | sms-request | otp-activate --sms S --pin P | otp-install | info
  command --vin VIN --cmd CMD [--param HH:MM] | logout | daemon
"""

import argparse
import glob
import json
import logging
import os
import queue
import re
import signal
import socket
import ssl
import sys
import threading
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import stellantis_core as core  # noqa: E402
import brands  # noqa: E402
import charges  # noqa: E402
import templates  # noqa: E402
import ha_sync  # noqa: E402
import clouds  # noqa: E402  Uconnect / Leapmotor accounts
from stellantis_core import requests  # noqa: E402  imported on first use (faster CLI start)

LOG = logging.getLogger("stellantis")

mqtt = None              # paho.mqtt.client - loaded by load_mqtt() (daemon only; spares the CLI calls)
MssMqttClient = None


def load_mqtt():
    """Import paho and build the Stellantis MSS client class on first use. Returns the module or None."""
    global mqtt, MssMqttClient
    if mqtt is not None:
        return mqtt
    try:
        import paho.mqtt.client as _mqtt
    except ImportError:  # pragma: no cover
        return None
    MssMqttClient = _mss_client_class(_mqtt)
    mqtt = _mqtt
    return mqtt


def _mss_client_class(mqtt):
    class MssMqttClient(mqtt.Client):
        """Stellantis broker workaround (same as the HA integration): some Stellantis MQTT
        servers drop TCP packets with a payload > 1456 bytes, which breaks the TLS handshake
        ("connection reset by peer"). Reduce the MSS before connecting and try all broker IPs
        in random order."""

        def _create_socket_connection(self):
            import random
            import socket
            try:
                if getattr(self, "_get_proxy", None) and self._get_proxy():
                    return super()._create_socket_connection()
                host, port = self._host, self._port
                timeout = getattr(self, "_connect_timeout", None) or getattr(self, "_keepalive", 60) or 60
                bind = (getattr(self, "_bind_address", "") or "", getattr(self, "_bind_port", 0) or 0)
            except Exception:  # noqa: BLE001  unknown paho internals -> default behaviour
                return super()._create_socket_connection()
            infos = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
            if not infos:
                raise socket.error("getaddrinfo returned an empty list")
            random.shuffle(infos)
            last = None
            for af, socktype, proto, _cn, sa in infos:
                sock = None
                try:
                    sock = socket.socket(af, socktype, proto)
                    try:
                        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_MAXSEG, 1460 - 4)
                    except (OSError, AttributeError):
                        pass
                    sock.settimeout(timeout)
                    if bind[0] or bind[1]:
                        sock.bind(bind)
                    LOG.debug("Stellantis-MQTT: verbinde mit %s", sa)
                    sock.connect(sa)
                    return sock
                except socket.error as e:
                    last = e
                    if sock is not None:
                        sock.close()
            raise last
    return MssMqttClient


def new_mqtt_client(client_id, mss_workaround=False):
    load_mqtt()
    cls = MssMqttClient if mss_workaround else mqtt.Client
    try:   # paho-mqtt >= 2.0
        c = cls(mqtt.CallbackAPIVersion.VERSION1, client_id=client_id, clean_session=True,
                protocol=mqtt.MQTTv311)
    except AttributeError:
        c = cls(client_id=client_id, clean_session=True, protocol=mqtt.MQTTv311)
    # paho 1.x (Raspberry Pi OS / Debian Bookworm) re-raises callback exceptions, which ends the
    # network thread for good -> no more values or commands until a restart
    c.suppress_exceptions = True
    return c


def guarded(name, fn):
    """Wrap an MQTT callback: log an exception instead of letting it reach the paho network thread."""
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as e:  # noqa: BLE001
            LOG.exception("MQTT-Callback %s: %s", name, e)
    return wrapper


def connack_text(rc):
    try:
        return "%s (%s)" % (mqtt.connack_string(rc), rc)
    except Exception:  # noqa: BLE001
        return str(rc)


def mqtt_error_text(rc):
    try:
        return "%s (%s)" % (mqtt.error_string(rc), rc)
    except Exception:  # noqa: BLE001
        return str(rc)


PENDING_TIMEOUT = 180             # s without any answer (like HA 2026.12.1: final answer up to ~2 min after the last step)
PENDING_TIMEOUT_ASLEEP = 300      # s after "901 vehicle asleep" (wake-up via the mobile network)


class RemoteLink:
    """MQTT connection to the Stellantis broker for one account (own customer id and token)."""

    def __init__(self, daemon, acc_id):
        self.d = daemon
        self.acc_id = acc_id
        self.client = None
        self.connected = False
        self.token = None
        self.retry_at = 0
        self.refresh_needed = False
        self.status = ""
        self.resubscribe_at = 0
        self.renew_at = 0                # next token renewal attempt during a server problem
        self.routine = False             # reconnect after the regular token renewal: log as DEBUG only

    def name(self):
        try:
            return core.account(self.d.cfg, self.acc_id).get("name") or self.acc_id
        except core.StellantisError:
            return self.acc_id

    def enabled(self):
        return bool(self.d.cfg.get("remote_commands")) and os.path.exists(core.otp_file(self.acc_id))

    def set_status(self, text):
        if text != self.status:
            self.status = text
            self.d.remote_changed()

    def report(self, text):
        """Status text plus log entry, but only once per problem."""
        if text != self.status:
            LOG.warning("[%s] Remote-Befehle: %s", self.name(), text)
        self.set_status(text)

    def vins(self):
        return [v["vin"] for v in self.d.vehicles if v.get("account", core.MAIN_ACCOUNT) == self.acc_id]

    def ensure(self):
        if mqtt is None:
            self.set_status("python3-paho-mqtt fehlt")
            return
        if self.client is not None or time.time() < self.retry_at:
            return
        try:
            core.account(self.d.cfg, self.acc_id)
        except core.StellantisError:
            return                                   # account was removed
        tok = core.load_tokens(self.acc_id)
        if not tok.get("oauth"):
            return
        if core.oauth_expired(tok):
            # login rejected by Stellantis: wait (only reads the token file) until the user logs in again
            self.set_status(core.AUTH_EXPIRED_TEXT)
            return
        if not os.path.exists(core.otp_file(self.acc_id)):
            if tok.get("customer_id"):
                self.set_status("Gerät nicht aktiviert – unter 'Remote-Befehle' SMS-Code und PIN eingeben")
            return
        if not tok.get("customer_id"):
            self.set_status("customer-ID fehlt – unter 'Remote-Befehle' SMS anfordern und aktivieren")
            return
        try:
            token = self.d.get_client(self.acc_id).mqtt_token()
        except core.OtpLimitError as e:
            # the refresh token is tried again in the meantime (costs no OTP code)
            self.retry_at = time.time() + 3600
            self.report(str(e))
            return
        except core.ServerDown as e:
            self.retry_at = time.time() + 300        # no OTP code was used
            self.report(str(e))
            return
        except core.AuthError as e:
            # no OTP was used; ensure() waits for the new login (see oauth_expired above)
            self.set_status(str(e))
            LOG.error("[%s] MQTT-Token: %s", self.name(), e)
            return
        except Exception as e:  # noqa: BLE001
            # a failed password grant already used an OTP code -> back off longer
            self.retry_at = time.time() + 1800
            self.set_status("MQTT-Token fehlgeschlagen: %s" % e)
            LOG.error("[%s] MQTT-Token: %s", self.name(), e)
            return
        cid = tok["customer_id"]
        c = new_mqtt_client("", mss_workaround=True)
        mqtt_log = logging.getLogger("stellantis.paho")
        mqtt_log.setLevel(logging.DEBUG if self.d.cfg.get("loglevel") == "DEBUG" else logging.WARNING)
        c.enable_logger(mqtt_log)
        c.username_pw_set(core.MQTT_USERNAME, token)
        c.tls_set_context(ssl.create_default_context())
        subs = {}

        def on_connect(cl, _u, _f, rc):
            if rc == 0:
                self.connected = True
                LOG.log(logging.DEBUG if self.routine else logging.INFO, "[%s] Mit Stellantis-MQTT verbunden (%s:%s)",
                        self.name(), core.MQTT_SERVER, core.MQTT_PORT)
                self.routine = False
                topics = ["%s%s/#" % (core.MQTT_RESP_TOPIC, cid)]
                if self.d.cfg.get("mqtt_live_updates", True):
                    topics += ["%s%s" % (core.MQTT_EVENT_TOPIC, vin) for vin in self.vins()]
                subs.clear()
                for t in topics:
                    res, mid = cl.subscribe(t, qos=0)
                    subs[mid] = t
                    LOG.debug("Abonniere %s (rc=%s)", t, res)
                self.set_status("verbunden")
            else:
                LOG.warning("[%s] Stellantis-MQTT verweigert: %s – Token wird erneuert", self.name(), connack_text(rc))
                self.set_status("Verbindung verweigert: %s" % connack_text(rc))
                self.refresh_needed = True

        def on_subscribe(_cl, _u, mid, granted):
            t = subs.pop(mid, "?")
            if any(q == 128 for q in (granted or [])):
                LOG.warning("[%s] Abo von %s abgelehnt – Neuverbindung in 5 Minuten", self.name(), t)
                self.set_status("Abo abgelehnt: %s" % t)
                self.resubscribe_at = time.time() + 300
            else:
                LOG.debug("Abo bestätigt: %s %s", t, granted)

        def on_disconnect(_cl, _u, rc):
            self.connected = False
            if rc != 0:
                self.routine = False
                LOG.warning("[%s] Stellantis-MQTT getrennt: %s", self.name(), mqtt_error_text(rc))
                self.set_status("getrennt: %s" % mqtt_error_text(rc))
                if rc in (5, 11):   # connection refused / auth error -> fresh token (like HA)
                    self.refresh_needed = True
            else:
                self.d.remote_changed()

        def on_connect_fail(_cl, _u):
            LOG.warning("[%s] Verbindungsaufbau zu %s:%s fehlgeschlagen (TLS/Netzwerk)", self.name(),
                        core.MQTT_SERVER, core.MQTT_PORT)
            self.set_status("Verbindungsaufbau fehlgeschlagen (TLS/Netzwerk)")

        c.on_connect = guarded("remote connect", on_connect)
        c.on_disconnect = guarded("remote disconnect", on_disconnect)
        c.on_subscribe = guarded("remote subscribe", on_subscribe)
        c.on_message = guarded("remote message", lambda cl, u, msg: self.d.on_remote_message(cl, u, msg, self.acc_id))
        try:
            c.on_connect_fail = guarded("remote connect_fail", on_connect_fail)
        except AttributeError:
            pass
        c.reconnect_delay_set(10, 300)
        self.refresh_needed = False
        self.set_status("verbinde …")
        try:
            c.connect_async(core.MQTT_SERVER, core.MQTT_PORT, core.MQTT_KEEPALIVE)
            c.loop_start()
            self.client = c
            self.token = token
        except Exception as e:  # noqa: BLE001
            self.retry_at = time.time() + 300
            self.set_status("Verbindungsfehler: %s" % e)

    def stop(self):
        if self.client:
            try:
                self.client.on_disconnect = None
                self.client.disconnect()
                self.client.loop_stop()
            except Exception:  # noqa: BLE001
                pass
        self.client = None
        self.connected = False

    def maintain(self):
        """Refresh the MQTT token before it expires and rebuild the connection with the new password."""
        if not self.client:
            return
        if self.resubscribe_at and time.time() >= self.resubscribe_at:
            LOG.info("[%s] Neuverbindung nach abgelehntem Abo", self.name())
            self.resubscribe_at = 0
            self.stop()
            return
        m = core.load_tokens(self.acc_id).get("mqtt") or {}
        if (self.refresh_needed or m.get("expires_at", 0) - 180 < time.time()) and time.time() >= self.renew_at:
            self.renew_at = 0
            try:
                token = self.d.get_client(self.acc_id).mqtt_token(force_refresh=self.refresh_needed)
            except core.ServerDown as e:
                if self.connected and not self.refresh_needed and m.get("expires_at", 0) > time.time():
                    self.renew_at = time.time() + 60      # the current token still works: stay connected
                    LOG.debug("[%s] Token-Erneuerung verschoben: %s", self.name(), e)
                    return
                self.stop()
                self.report(str(e))
                self.retry_at = time.time() + 300
                self.refresh_needed = False
                return
            except Exception as e:  # noqa: BLE001
                LOG.error("[%s] MQTT-Token erneuern: %s", self.name(), e)
                self.set_status("MQTT-Token erneuern fehlgeschlagen: %s" % e)
                self.stop()
                # expired login: ensure() waits for the new login and reconnects right after it
                self.retry_at = 0 if isinstance(e, core.AuthError) else time.time() + 1800
                self.refresh_needed = False
                return
            self.routine = self.connected and not self.refresh_needed
            self.refresh_needed = False
            if token != self.token:
                LOG.log(logging.DEBUG if self.routine else logging.INFO,
                        "[%s] neues Token – Verbindung wird neu aufgebaut", self.name())
                self.stop()
                self.retry_at = 0
                self.ensure()


# ==========================================================================
# Daemon
# ==========================================================================
LOGIN_NOTIFY_FILE = os.path.join(core.DATADIR, "login_notify.json")
SERVER_NOTIFY_FILE = os.path.join(core.DATADIR, "server_notify.json")
SERVER_STABLE = 300                   # s without errors until an outage counts as over
POLL_HANG = 600                       # s; a poll running longer counts as hanging (watchdog restarts)


class Daemon:
    def __init__(self):
        load_mqtt()
        self.cfg = core.load_config()
        core.setup_logging(self.cfg.get("loglevel", "INFO"))
        self.topic = (self.cfg.get("topic") or "stellantis").strip("/")
        self.stop = threading.Event()
        self.lock = threading.RLock()
        self.cmd_queue = queue.Queue()
        self.clients = {}             # account id -> StellantisClient
        self.links = {}               # account id -> RemoteLink
        self.vehicles = []            # all vehicles of all accounts (each with "account")
        self.acc_vehicles = {}        # account id -> {"list": [...], "ts": last refresh}
        self.acc_errors = {}          # account id -> error text
        self.status_raw = {}          # vin -> status json
        self.values = {}              # vin -> flat values
        self.maintenance = {}         # vin -> json
        self.next_poll = 0
        self.poll_thread = None       # polling runs in its own thread, so commands never wait for it
        self.poll_started = 0
        self.backoff = 0
        self.login_flag = None        # last sent daemon/login_expired
        self.login_send_at = 0
        self.login_test_until = 0
        self.login_notified = core.read_json(LOGIN_NOTIFY_FILE, {}) or {}   # account id -> time of the reported expiry
        self.notify_thread = None
        self.notify_retry_at = 0
        self.error = None
        self.history = []             # command history
        self.pending = {}             # correlation_id -> {...}
        self.late_pending = {}        # timed out commands whose final answer may still arrive
        self.autostop_sent = {}
        self.local = None
        self.remote_connected = False     # summary over all accounts
        self.remote_status = ""
        self.udp_sock = None
        self.udp_warned = False
        self.udp_state = {}         # last transmission for the settings page: ts, error
        self.udp_listener = None
        self.text_cache = {}
        self.text_warned = False
        self.text_q = queue.Queue()
        self.text_thread = None
        self.remote_check_at = 0
        self.lock_fh = None
        self.sync_running = False
        self.restart_requested = False
        self.backup_check_at = time.time() + 120     # first check shortly after start
        self.empty_status = {}       # vin -> consecutive empty status answers
        self.rights = core.load_rights()   # vin -> remote services covered by the subscription
        self.rights_mtime = 0
        self.contact = {}            # vin -> time of the last successful status request
        self.data_age_at = 0
        self.deferred = {}           # (vin, group) -> command to send after an outage
        self.outage = core.read_json(SERVER_NOTIFY_FILE, {}) or {}   # current outage: since, text, reported
        self.outage_ok_at = 0        # first good check after an outage
        self.outage_thread = None
        self.outage_retry_at = 0
        self.server_flag = None      # last sent daemon/server_online
        self.server_sig = None
        self.server_send_at = 0
        self.pub_cache = {}          # topic -> last published value (publish changes only)
        self.pub_full_at = 0         # next full republish (retained topics, every 15 min)
        self.udp_cache = {}          # (vin, key) -> last sent value
        self.udp_full_at = 0         # next full UDP resend (every 5 min)
        self.recorder = None         # Fahrtenbuch
        self.last_trip = {}          # vin -> last finished trip
        self.charges = None          # charge log
        self.place_state = {}       # vin -> {"id": place id, "since": ts}
        self.stops = {}             # vin -> current parking stop (learning)
        self.learner = None
        self.geocoder = None
        self.config_mtime = 0
        self.local_connected = False
        self.cloud_polled = {}       # account id -> last poll (Uconnect / Leapmotor)
        self.abrp_state = {}         # vin -> {"ts", "ok", "text"}
        self.cloud_busy = set()      # vins with a cloud command in progress

    # ---------------------------------------------------------------- config
    def reload_config_if_changed(self):
        try:
            mtime = os.path.getmtime(core.CONFIG_FILE)
        except OSError:
            return
        if mtime != self.config_mtime:
            first = self.config_mtime == 0
            old = self.cfg
            try:
                new = core.load_config()
            except core.ConfigUnreadable as e:
                LOG.warning("%s – bisherige Einstellungen bleiben aktiv", e)
                return                      # try again in the next loop (mtime not taken over)
            self.config_mtime = mtime
            self.cfg = new
            if not first:
                LOG.info("Konfiguration neu geladen")
                logging.getLogger().setLevel(getattr(logging, self.cfg.get("loglevel", "INFO"), logging.INFO))
                old_accs = {a["id"]: (a["brand"], a["country"]) for a in core.accounts(old)}
                new_accs = {a["id"]: (a["brand"], a["country"]) for a in core.accounts(self.cfg)}
                if old_accs != new_accs:
                    LOG.info("Konten geändert: %s", ", ".join("%s=%s/%s" % (k, v[0], v[1]) for k, v in new_accs.items()))
                    for acc_id in set(old_accs) | set(new_accs):
                        if old_accs.get(acc_id) != new_accs.get(acc_id):
                            self.clients.pop(acc_id, None)
                            self.acc_vehicles.pop(acc_id, None)
                            self.acc_errors.pop(acc_id, None)
                            if acc_id in self.links:
                                self.links.pop(acc_id).stop()
                    self.rebuild_vehicle_list()
                if not self.cfg.get("remote_commands"):
                    self.stop_remote()
                if (old.get("udp_cmd_enabled"), old.get("udp_cmd_port")) != \
                        (self.cfg.get("udp_cmd_enabled"), self.cfg.get("udp_cmd_port")):
                    self.stop_udp_listener()
                    time.sleep(1.2)
                    self.start_udp_listener()
                if (old.get("topic") or "stellantis") != (self.cfg.get("topic") or "stellantis"):
                    LOG.info("MQTT-Basistopic geändert – Daemon startet neu")
                    self.restart_requested = True
                if old.get("mqtt_enabled", True) != self.cfg.get("mqtt_enabled", True):
                    if self.cfg.get("mqtt_enabled", True):
                        self.start_local()
                    else:
                        LOG.info("MQTT-Ausgabe deaktiviert")
                        self.stop_local()
                if core.vehicle_ids(old, self.vins()) != core.vehicle_ids(self.cfg, self.vins()):
                    self.clear_old_topics(old)
                    for av in self.acc_vehicles.values():   # republish info topics under the new identifier
                        av["ts"] = 0
                self.udp_warned = False
                if any(old.get(k) != self.cfg.get(k) for k in ("udp_enabled", "udp_ms", "udp_port")):
                    self.udp_cache = {}     # new target: send everything with the next poll
                    self.udp_state = {}
                    self.login_send_at = 0
                self.text_cache = {}        # resend texts with the new settings
                self.next_poll = 0

    def get_client(self, acc_id=None):
        acc_id = acc_id or core.accounts(self.cfg)[0]["id"]
        if acc_id not in self.clients:
            if clouds.is_cloud_account(core.account(self.cfg, acc_id)):
                self.clients[acc_id] = clouds.client(self.cfg, acc_id)
            else:
                self.clients[acc_id] = core.StellantisClient(self.cfg, acc_id)
        return self.clients[acc_id]

    def rebuild_vehicle_list(self):
        """All vehicles of all accounts in account order; a VIN is only listed once."""
        seen, out = set(), []
        for acc in core.accounts(self.cfg):
            for v in (self.acc_vehicles.get(acc["id"]) or {}).get("list", []):
                if v["vin"] not in seen:
                    seen.add(v["vin"])
                    out.append(v)
        self.vehicles = out

    def restore_state(self):
        """After a restart: vehicles and values of the last run (state.json), so pages, commands and the
        age of the data also work while Stellantis is down. The next good poll replaces everything."""
        st = core.read_json(core.STATE_FILE, {}) or {}
        if (st.get("ts") or 0) > time.time() - 86400:
            brands = {a["id"]: a["brand"] for a in core.accounts(self.cfg)}
            for a in st.get("accounts") or []:
                if brands.get(a.get("id")) == a.get("brand"):
                    core.HEALTH.restore(a["id"], a.get("servers"))
        values, contact = st.get("values") or {}, st.get("contact") or {}
        if self.vehicles or not isinstance(contact, dict) or not contact:
            return
        ids = {a["id"] for a in core.accounts(self.cfg)}
        lists = {}
        for v in st.get("vehicles") or []:
            acc, vin = v.get("account", core.MAIN_ACCOUNT), v.get("vin")
            if acc in ids and vin and contact.get(vin, 0) > time.time() - 7 * 86400:
                lists.setdefault(acc, []).append({k: x for k, x in v.items() if k not in ("name", "id")})
                self.contact[vin] = contact[vin]
                if isinstance(values.get(vin), dict):
                    self.values[vin] = values[vin]
        for acc, lst in lists.items():
            self.acc_vehicles[acc] = {"list": lst, "ts": 0}        # ts 0: load the list again with the next poll
        self.rebuild_vehicle_list()

    def update_data_age(self):
        """Value data_age_min: minutes since the last successful request, 0 while polling is on
        schedule. Tells Loxone that it is working with old data; online = 0 from 15 min on."""
        now = time.time()
        if now < self.data_age_at:
            return
        self.data_age_at = now + 30
        for vin in self.vins():
            ts = self.contact.get(vin)
            if not ts or vin not in self.values:
                continue
            step = max(self.interval(), getattr(self.get_client(self.vehicle_account(vin)), "min_interval", 0) or 0)
            age = int(max(0, now - ts))
            minutes = age // 60 if age > 2 * step + 120 else 0
            new = {"data_age_min": minutes}
            if minutes >= 15:
                new["online"] = 0
            with self.lock:
                vals = self.values[vin]
                changed = {k: x for k, x in new.items() if vals.get(k) != x}
                vals.update(changed)
            if changed:
                self.publish_vehicle(vin, changed)
                self.write_state()

    # ---------------------------------------------------------------- commands during an outage
    def not_sent(self, item, vin, cmd, text):
        """The command did not leave the plugin: keep it for later (climate, charging) or report it."""
        group = core.DEFERRABLE.get(cmd)
        try:
            minutes = max(0, min(120, int(self.cfg.get("defer_minutes", 30))))
        except (TypeError, ValueError):
            minutes = 30
        until = item.get("until") or time.time() + minutes * 60
        if core.oauth_expired(core.load_tokens(self.vehicle_account(vin))):
            group = None                                       # needs the user, waiting does not help
        if not group or not minutes or until <= time.time():
            if item.get("source") == "autostop" or item.get("autostop"):
                self.autostop_sent.pop(vin, None)              # charge limit: try again with the next poll
            self.add_history(vin, cmd, text)
            return
        first = not item.get("until")
        self.deferred[(vin, group)] = {"vin": vin, "cmd": cmd, "param": item.get("param"), "until": until,
                                       "autostop": item.get("source") == "autostop" or bool(item.get("autostop"))}
        if first:
            LOG.info("Befehl %s: %s", cmd, text)
            self.add_history(vin, cmd, "wartet auf Stellantis – wird bis %s Uhr nachgeholt"
                             % time.strftime("%H:%M", time.localtime(until)), "wait")
        else:
            self.write_state()

    def send_deferred(self):
        for key, d in list(self.deferred.items()):
            if time.time() >= d["until"]:
                self.deferred.pop(key, None)
                if d["autostop"]:
                    self.autostop_sent.pop(d["vin"], None)
                self.add_history(d["vin"], d["cmd"], "nicht gesendet – Stellantis war nicht rechtzeitig erreichbar", "timeout")
            elif self.link(self.vehicle_account(d["vin"])).connected:
                self.deferred.pop(key, None)
                LOG.info("Befehl %s wird nachgeholt", d["cmd"])
                self.cmd_queue.put(dict(d, source="deferred"))

    def clear_deferred(self):
        for key, d in list(self.deferred.items()):
            self.deferred.pop(key, None)
            self.add_history(d["vin"], d["cmd"], "wartender Befehl abgebrochen")

    def vehicle_account(self, vin):
        v = next((x for x in self.vehicles if x["vin"] == vin), None)
        return v.get("account", core.MAIN_ACCOUNT) if v else core.accounts(self.cfg)[0]["id"]

    # ---------------------------------------------------------------- local MQTT (LoxBerry gateway)
    def stop_local(self):
        if self.local:
            try:
                self.local.publish("%s/daemon/online" % self.topic, "0", retain=True)
                self.local.disconnect()
                self.local.loop_stop()
            except Exception:  # noqa: BLE001
                pass
        self.local = None
        self.local_connected = False

    def start_local(self):
        if not self.cfg.get("mqtt_enabled", True):
            LOG.info("MQTT-Ausgabe deaktiviert")
            return
        if self.local is not None:
            return
        try:
            if core.ensure_plugin_subscription(self.topic):
                LOG.info("mqtt_subscriptions.cfg auf %s/# gesetzt", self.topic)
            gw = core.mqtt_gateway_info(self.topic)
            if gw["version"] == 2 and gw["subscribed"] is False:
                LOG.warning("MQTT Gateway V2: Abonnement %s fehlt – in LoxBerry unter MQTT Gateway → Abonnements "
                            "eintragen, sonst kommen keine Werte im Miniserver an", gw["subscription"])
        except Exception as e:  # noqa: BLE001
            LOG.debug("MQTT-Gateway-Prüfung: %s", e)
        if mqtt is None:
            LOG.error("python3-paho-mqtt fehlt – keine MQTT-Ausgabe möglich")
            return
        d = core.local_mqtt_details()
        if not d:
            LOG.warning("LoxBerry MQTT Gateway nicht gefunden – Werte nur in der Weboberfläche sichtbar")
            return
        c = new_mqtt_client("loxberry-stellantis-%d" % os.getpid())
        if d.get("user"):
            c.username_pw_set(d["user"], d.get("password"))
        c.will_set("%s/daemon/online" % self.topic, "0", retain=True)

        def on_connect(cl, _u, _f, rc):
            if rc == 0:
                self.local_connected = True
                LOG.info("Mit LoxBerry-MQTT verbunden (%s:%s)", d["host"], d["port"])
                cl.publish("%s/daemon/online" % self.topic, "1", retain=True)
                cl.subscribe("%s/+/cmd/+" % self.topic)
                cl.subscribe("%s/cmd/+" % self.topic)
                self.republish_all()
            else:
                LOG.error("LoxBerry-MQTT Verbindung abgelehnt (rc=%s)", rc)

        def on_disconnect(_cl, _u, rc):
            self.local_connected = False
            if rc != 0:
                LOG.warning("LoxBerry-MQTT getrennt (rc=%s)", rc)

        def on_message(_cl, _u, msg):
            if msg.retain:
                return
            payload = msg.payload.decode("utf-8", "ignore").strip()
            parts = msg.topic.split("/")
            cmd = parts[-1]
            vin = parts[-3] if len(parts) >= 4 else None
            if cmd in ("charge_limit", "set_charge_limit"):   # numeric: set auto-stop limit (0 = off)
                if payload != "":
                    self.cmd_queue.put({"vin": vin, "cmd": "set_charge_limit", "param": payload, "source": "mqtt"})
                return
            # Loxone sends 0/1 for pulse outputs – only react on a "true" value / parameter
            if payload in ("", "0", "false", "off"):
                return
            param = payload if cmd == "charge_time" else None
            self.cmd_queue.put({"vin": vin, "cmd": cmd, "param": param, "source": "mqtt"})

        c.on_connect = guarded("local connect", on_connect)
        c.on_disconnect = guarded("local disconnect", on_disconnect)
        c.on_message = guarded("local message", on_message)
        c.reconnect_delay_set(5, 60)
        try:
            c.connect_async(d["host"], d["port"], 60)
            c.loop_start()
            self.local = c
        except Exception as e:  # noqa: BLE001
            LOG.error("LoxBerry-MQTT nicht erreichbar: %s", e)

    def publish(self, sub, value, force=False):
        """Publish a retained value. Unchanged values are skipped (less load for MQTT Gateway, LoxBerry
        and Miniserver); every 15 minutes everything is sent again."""
        if not self.local:
            return
        if value is None:
            value = ""
        elif isinstance(value, bool):
            value = 1 if value else 0
        elif isinstance(value, float):
            value = round(value, 3)
        topic = "%s/%s" % (self.topic, sub)
        sval = str(value)
        if not force and time.time() < self.pub_full_at and self.pub_cache.get(topic) == sval:
            return
        self.pub_cache[topic] = sval
        self.local.publish(topic, sval, retain=True)

    # ---------------------------------------------------------------- vehicle names
    def vins(self):
        return [v["vin"] for v in self.vehicles]

    def vid(self, vin):
        """Identifier used in MQTT topics, UDP and Loxone input names (friendly name slug or VIN)."""
        return core.vehicle_ids(self.cfg, self.vins() or [vin]).get(vin, vin)

    def resolve_vin(self, token):
        if not token:
            return None
        return core.resolve_vehicle(self.cfg, token, self.vins())

    def clear_old_topics(self, old_cfg):
        """After renaming: delete the retained MQTT topics published under the previous identifier."""
        if not self.local or not self.vehicles:
            return
        old_ids = core.vehicle_ids(old_cfg, self.vins())
        new_ids = core.vehicle_ids(self.cfg, self.vins())
        for vin in self.vins():
            if old_ids.get(vin) == new_ids.get(vin):
                continue
            LOG.info("Fahrzeug %s: Topic-Kennung %s -> %s, alte Topics werden gelöscht", vin, old_ids[vin], new_ids[vin])
            keys = list((self.values.get(vin) or {}).keys()) + ["command_status", "command_code", "info/brand",
                                                                 "info/motorization", "name"]
            for k in keys:
                self.local.publish("%s/%s/%s" % (self.topic, old_ids[vin], k), b"", retain=True)

    def publish_vehicle(self, vin, values, mqtt_only=False):
        vid = self.vid(vin)
        for k, v in values.items():
            self.publish("%s/%s" % (vid, k), v)
        if not mqtt_only:
            self.udp_send(vin, values)
            self.text_push(vin, values)

    # ---------------------------------------------------------------- virtual text inputs (HTTP)
    def text_push(self, vin, values):
        """Queue text values for the Miniserver (sent by a worker thread, so slow or unreachable
        Miniservers never block the MQTT network threads or the main loop)."""
        if not self.cfg.get("text_http_enabled"):
            return
        texts = {k: v for k, v in values.items() if k in templates.TEXT_KEYS}
        if not texts:
            return
        if self.text_thread is None or not self.text_thread.is_alive():
            self.text_thread = threading.Thread(target=self._text_worker, name="text-push", daemon=True)
            self.text_thread.start()
        if self.text_q.qsize() < 200:
            self.text_q.put((vin, texts))

    def _text_worker(self):
        while not self.stop.is_set():
            try:
                vin, texts = self.text_q.get(timeout=1)
            except queue.Empty:
                continue
            try:
                self._text_send(vin, texts)
            except Exception as e:  # noqa: BLE001
                LOG.warning("Texteingänge: %s", e)

    def _text_send(self, vin, values):
        """Send text values to Miniserver virtual text inputs named '<topic>_<vehicle id>_<key>' (vehicle id = VIN or friendly-name id)
        (same names as the MQTT Gateway in HTTP mode). Only changed texts are sent."""
        ms_sel = str(self.cfg.get("udp_ms", "1"))
        ms = core.miniserver_http(ms_sel if ms_sel.isdigit() else "1")
        if not ms:
            if not self.text_warned:
                LOG.warning("Texteingänge: Miniserver %s in LoxBerry nicht gefunden", ms_sel)
                self.text_warned = True
            return
        for k, v in values.items():
            if k not in templates.TEXT_KEYS:
                continue
            text = "" if v is None else str(v)
            name = "%s_%s_%s" % (self.topic, self.vid(vin), k)
            if self.text_cache.get(name) == text:
                continue
            url = "%s/dev/sps/io/%s/%s" % (ms["base"], urllib.parse.quote(name, safe=""),
                                           urllib.parse.quote(text or " ", safe=""))
            try:
                r = requests.get(url, auth=(ms["user"], ms["password"]), timeout=5, verify=ms["verify"])
                if r.status_code == 200 and 'Code="200"' in r.text:
                    self.text_cache[name] = text
                else:
                    code = re.search(r'Code="(\d+)"', r.text or "")
                    LOG.warning("Texteingang %s: HTTP %s / Code %s – Eingang in Loxone angelegt?",
                                name, r.status_code, code.group(1) if code else "?")
                    self.text_cache[name] = text      # don't retry every poll; resent on change
            except Exception as e:  # noqa: BLE001
                LOG.warning("Texteingang %s: %s", name, e)
                break

    # ---------------------------------------------------------------- UDP (Miniserver)
    def udp_send(self, vin, values):
        """Send numeric values as '<topic>/<vehicle id>/<key>=<value>' datagrams to the Miniserver."""
        if not self.cfg.get("udp_enabled"):
            return
        ip = core.resolve_miniserver_ip(self.cfg.get("udp_ms", "1"))
        if not ip:
            if not self.udp_warned:
                LOG.warning("UDP: keine Miniserver-IP – in den Einstellungen festlegen")
                self.udp_warned = True
            return
        try:
            port = int(self.cfg.get("udp_port", 7050))
        except (TypeError, ValueError):
            return
        if self.udp_sock is None:
            self.udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sent = 0
        vid = self.vid(vin)
        full = time.time() >= self.udp_full_at
        for k, v in templates.udp_values(values).items():
            if not full and self.udp_cache.get((vin, k)) == v:     # unchanged -> resent with the next full cycle
                continue
            self.udp_cache[(vin, k)] = v
            try:
                self.udp_sock.sendto(templates.udp_line(self.topic, vid, k, v).encode("utf-8"), (ip, port))
                sent += 1
            except OSError as e:
                self.udp_cache.pop((vin, k), None)
                self.udp_state = dict(self.udp_state, error="%s:%s – %s" % (ip, port, e))
                LOG.warning("UDP an %s:%s fehlgeschlagen: %s", ip, port, e)
                break
            if sent % 10 == 0:
                time.sleep(0.02)        # a burst of datagrams would overrun the Miniserver
        else:
            if sent:
                self.udp_state = {"ts": int(time.time()), "error": ""}
        if sent:
            LOG.debug("UDP: %d Werte für %s an %s:%s", sent, vin, ip, port)

    def start_udp_listener(self):
        """Receive commands from a Loxone virtual UDP output: '<vehicle> <cmd> [param]' (VIN, id or name) or '<cmd> [param]'."""
        if not self.cfg.get("udp_cmd_enabled") or self.udp_listener:
            return
        try:
            port = int(self.cfg.get("udp_cmd_port", 7051))
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("0.0.0.0", port))
            sock.settimeout(1.0)
        except OSError as e:
            self.set_error("UDP-Befehlsport %s: %s" % (self.cfg.get("udp_cmd_port"), e))
            return
        LOG.info("UDP-Befehlsempfang auf Port %s", port)
        self.udp_listener = sock

        def loop():
            while not self.stop.is_set() and self.udp_listener is sock:
                try:
                    data, addr = sock.recvfrom(1024)
                except socket.timeout:
                    continue
                except OSError:
                    break
                try:                       # a bad packet must never end the receiver thread
                    self.handle_udp_command(data.decode("utf-8", "ignore").strip(), addr[0])
                except Exception as e:  # noqa: BLE001
                    LOG.exception("UDP-Befehl von %s: %s", addr[0], e)
            try:
                sock.close()
            except OSError:
                pass

        threading.Thread(target=loop, name="udp-cmd", daemon=True).start()

    def stop_udp_listener(self):
        self.udp_listener = None    # loop ends within 1 s

    def handle_udp_command(self, text, sender):
        allow = [x.strip() for x in str(self.cfg.get("udp_cmd_allow") or "").split(",") if x.strip()]
        if not allow:
            ms_ip = core.resolve_miniserver_ip(self.cfg.get("udp_ms", "1"))
            allow = [ms_ip] if ms_ip else []
        if "*" not in allow and sender not in allow:
            LOG.warning("UDP-Befehl von %s abgelehnt (nicht erlaubt): %s", sender, text[:80])
            return
        parts = text.split()
        if not parts:
            return
        vin = None
        if parts[0] not in core.ALL_COMMANDS and parts[0] != "set_charge_limit":   # VIN or vehicle name first
            vin = self.resolve_vin(parts.pop(0))
            if not vin:
                LOG.warning("UDP: unbekanntes Fahrzeug in '%s'", text[:80])
                return
        if not parts:
            return
        cmd = parts[0]
        param = parts[1] if len(parts) > 1 else None
        if cmd not in core.ALL_COMMANDS and cmd != "set_charge_limit":
            LOG.warning("UDP: unbekannter Befehl '%s'", cmd)
            return
        LOG.info("UDP-Befehl von %s: %s", sender, text[:80])
        self.cmd_queue.put({"vin": vin, "cmd": cmd, "param": param, "source": "udp"})

    def republish_all(self):
        """After (re)connecting to the LoxBerry broker: publish all values again (MQTT only)."""
        with self.lock:
            snapshot = [(vin, dict(vals)) for vin, vals in self.values.items()]
        self.pub_cache = {}                    # broker may have lost the retained values
        self.login_send_at = 0
        for vin, vals in snapshot:
            self.publish_vehicle(vin, vals, mqtt_only=True)

    # ---------------------------------------------------------------- remote MQTT (Stellantis), one link per account
    def link(self, acc_id):
        if acc_id not in self.links:
            self.links[acc_id] = RemoteLink(self, acc_id)
        return self.links[acc_id]

    def remote_summary(self):
        """(any connected, status text) over all accounts with remote commands."""
        links = [l for l in self.links.values() if l.enabled()]
        if not links:
            return False, ""
        if len(links) == 1:
            return links[0].connected, links[0].status
        return any(l.connected for l in links), " | ".join("%s: %s" % (l.name(), l.status) for l in links)

    def remote_changed(self):
        connected, status = self.remote_summary()
        self.remote_connected, self.remote_status = connected, status
        self.publish("daemon/remote_status", status)
        self.publish("daemon/remote_connected", 1 if connected else 0)
        self.write_state()

    def stop_remote(self):
        for l in list(self.links.values()):
            l.stop()
        self.remote_connected = False

    def remote_tick(self):
        if not self.cfg.get("remote_commands"):
            if any(l.client for l in self.links.values()):
                self.stop_remote()
            return
        for acc in core.accounts(self.cfg):
            l = self.link(acc["id"])
            l.ensure()
            l.maintain()

    def on_remote_message(self, _cl, _u, msg, acc_id=None):
        try:
            data = json.loads(msg.payload.decode("utf-8", "ignore"))
        except ValueError:
            return
        if not isinstance(data, dict):
            LOG.debug("Stellantis-MQTT: unerwartete Nachricht auf %s: %s", msg.topic, str(data)[:200])
            return
        is_event = msg.topic.startswith(core.MQTT_EVENT_TOPIC) or "/events/" in msg.topic
        if is_event:
            LOG.debug("Stellantis-Event %s: %s", msg.topic.rsplit("/", 1)[-1], str(data)[:500])
        else:
            LOG.info("Antwort Stellantis: code=%s reason=%s resp_data=%s",
                     data.get("return_code", data.get("process_code")), data.get("reason"), data.get("resp_data"))
        if is_event:
            vin = data.get("vin") or msg.topic.rsplit("/", 1)[-1]
            with self.lock:
                vals = self.values.setdefault(vin, {})
                before = dict(vals)
                core.apply_mqtt_event(vals, data)
                changed = {k: v for k, v in vals.items() if before.get(k) != v}
            if changed:
                self.publish_vehicle(vin, changed)
                self.write_state()
                if changed.get("engine") == 1 and self.cfg.get("logbook", True):
                    self.next_poll = min(self.next_poll, time.time() + 5)   # trip starts -> poll soon
            return
        corr = data.get("correlation_id")
        code = str(data.get("return_code", data.get("process_code", "")))
        late = False
        with self.lock:
            p = self.pending.get(corr)
            if not p and corr in self.late_pending:        # final answer after our timeout
                p, late = self.late_pending.pop(corr), True
        if not p:
            return
        vin, cmd, service = p["vin"], p["cmd"], p["service"]
        if code in ("900", "901", "903"):
            first_sleep = False
            with self.lock:
                if corr in self.pending:
                    self.pending[corr]["ts"] = time.time()     # still in progress -> restart the timeout
                    if code == "901" and not self.pending[corr].get("asleep"):
                        self.pending[corr]["asleep"] = first_sleep = True
            if code != "901":
                self.add_history(vin, cmd, "läuft (%s)" % code, code)
            elif first_sleep:
                # 901 = vehicle asleep: Stellantis wakes it via the mobile network (can take minutes);
                # HA just waits for the final answer as well
                self.add_history(vin, cmd, "Fahrzeug schläft – wird über Mobilfunk geweckt, Befehl wartet (bis %d min)"
                                 % (PENDING_TIMEOUT_ASLEEP // 60), code)
            return
        with self.lock:
            self.pending.pop(corr, None)
        if code in ("0", "1"):
            self.add_history(vin, cmd, "OK (verspätet)" if late else "OK", code)
            self.next_poll = min(self.next_poll, time.time() + 10)
        elif code == "400":
            reason = str(data.get("reason", ""))
            if "no.matching.service.key" in reason:
                self.add_history(vin, cmd, "nicht unterstützt", code)
            elif not p.get("retried"):
                LOG.info("Befehl %s: 400 – Token erneuern und erneut senden", cmd)
                self.link(p.get("account") or acc_id or core.MAIN_ACCOUNT).refresh_needed = True
                self.cmd_queue.put({"vin": vin, "cmd": cmd, "param": p.get("param"), "source": "retry",
                                    "retried": True})
            else:
                self.add_history(vin, cmd, "abgelehnt (400)", code)
        else:
            reason = core.failure_reason(service, data) or ("fehlgeschlagen" if code == "113" else "Fehler")
            self.add_history(vin, cmd, "%s (%s)" % (reason, code), code)

    def add_history(self, vin, cmd, text, code=""):
        LOG.info("Befehl %s [%s]: %s", cmd, vin, text)
        entry = {"ts": int(time.time()), "vin": vin, "cmd": cmd, "result": text, "code": code}
        with self.lock:
            self.history.insert(0, entry)
            del self.history[50:]
        if vin and vin in self.vins():
            status = "%s: %s" % ("Ladelimit setzen" if cmd == "set_charge_limit" else core.COMMAND_LABELS.get(cmd, cmd), text)
            self.publish("%s/command_status" % self.vid(vin), status, force=True)   # repeated results count too
            self.publish("%s/command_code" % self.vid(vin), code, force=True)
            self.text_push(vin, {"command_status": status})
            if str(code).isdigit():
                self.udp_send(vin, {"command_code": int(code)})
        self.write_state()

    def send_command(self, item):
        token, cmd, param = item.get("vin"), item.get("cmd"), item.get("param")
        if not token and len(self.vehicles) == 1:
            vin = self.vehicles[0]["vin"]
        else:
            vin = self.resolve_vin(token)     # VIN, friendly name or topic id
        if not vin:
            self.add_history(token, cmd, "unbekanntes Fahrzeug (%s)" % (token or "keine Angabe"))
            return
        if cmd == "set_charge_limit":
            try:
                limit = max(0, min(100, int(float(param))))
            except (TypeError, ValueError):
                return
            acc_id = self.vehicle_account(vin)
            if clouds.is_cloud_account(core.account(self.cfg, acc_id)):
                if not self.cfg.get("remote_commands"):
                    self.add_history(vin, cmd, "Remote-Befehle nicht aktiviert")
                else:
                    self.send_cloud_command(acc_id, vin, cmd, limit)     # Leapmotor: stored in the car
                return
            cfg = core.load_config()
            cfg.setdefault("vehicles", {}).setdefault(vin, {})["charge_limit"] = limit
            core.save_config(cfg)
            with self.lock:                 # show the new limit right away (web page, value page)
                # also in the active config: a poll running right now must not bring back the old limit
                self.cfg.setdefault("vehicles", {}).setdefault(vin, {})["charge_limit"] = limit
                if vin in self.values:
                    self.values[vin]["charge_limit_setting"] = limit
            self.publish("%s/charge_limit_setting" % self.vid(vin), limit)
            LOG.info("Ladelimit %s auf %s%% gesetzt", vin, limit)
            return
        if not self.cfg.get("remote_commands"):
            self.add_history(vin, cmd, "Remote-Befehle nicht aktiviert")
            return
        if cmd == "wakeup":
            # like HA: max. 6 wake-ups per 20 minutes and vehicle (wakes the car's modem, drains the 12 V battery)
            free_at = core.CMD_COUNT.wakeup(vin)
            if free_at:
                self.add_history(vin, cmd, "abgelehnt: max. 6× Aufwecken pro 20 min (nächster Versuch ab %s)"
                                 % time.strftime("%H:%M", time.localtime(free_at)))
                return
        if core.command_allowed((self.current_rights().get(vin) or {}).get("features"), cmd) is False:
            # not blocked (the service list format may vary): just a hint why the car may refuse
            LOG.warning("%s: Befehl %s ist laut Abo nicht freigeschaltet – wird trotzdem gesendet", vin, cmd)
        if item.get("source") != "deferred":
            self.deferred.pop((vin, core.DEFERRABLE.get(cmd)), None)       # a newer command replaces a waiting one
        acc_id = self.vehicle_account(vin)
        if clouds.is_cloud_account(core.account(self.cfg, acc_id)):
            self.send_cloud_command(acc_id, vin, cmd, param)
            return
        link = self.link(acc_id)
        if not link.enabled():
            self.add_history(vin, cmd, "Remote-Befehle für Konto „%s“ nicht aktiviert" % link.name())
            return
        if item.get("retried"):
            link.maintain()                       # may rebuild the connection with a fresh token
        link.ensure()
        if not link.client:
            self.not_sent(item, vin, cmd, "keine Verbindung zum Stellantis-MQTT (%s)" % (link.status or "unbekannt"))
            return
        if not link.connected:
            for _ in range(30):
                if link.connected or self.stop.is_set():
                    break
                time.sleep(1)
        if not link.connected or not link.client:
            self.not_sent(item, vin, cmd, "Stellantis-MQTT nicht verbunden (%s)" % (link.status or "unbekannt"))
            return
        tok = core.load_tokens(acc_id)
        vcfg = (self.cfg.get("vehicles") or {}).get(vin, {})
        try:
            topic, payload, service, corr = core.build_command(
                cmd, vin, tok.get("customer_id"), link.token, self.status_raw.get(vin),
                vcfg.get("charge_time", "22:00"), param)
        except core.StellantisError as e:
            self.add_history(vin, cmd, str(e))
            return
        with self.lock:
            self.pending[corr] = {"vin": vin, "cmd": cmd, "service": service, "param": param, "account": acc_id,
                                  "ts": time.time(), "retried": item.get("retried", False)}
        safe = dict(payload, access_token="***")
        LOG.info("Sende Befehl %s an %s: %s %s", cmd, vin, topic.replace(str(tok.get("customer_id")), "<cid>"),
                 json.dumps(safe.get("req_parameters")))
        LOG.debug("Payload: %s", json.dumps(safe))
        info = link.client.publish(topic, json.dumps(payload), qos=0, retain=False)
        if info.rc != 0:
            with self.lock:
                self.pending.pop(corr, None)
            self.not_sent(item, vin, cmd, "Senden fehlgeschlagen: %s" % mqtt_error_text(info.rc))
            return
        self.count_command(acc_id, cmd)
        self.add_history(vin, cmd, "gesendet – warte auf Antwort")

    def count_command(self, acc_id, cmd):
        core.CMD_COUNT.add(acc_id, cmd)
        self.publish("daemon/commands_24h", sum(core.CMD_COUNT.stats(a["id"])["commands_24h"]
                                                for a in core.accounts(self.cfg)))

    def send_cloud_command(self, acc_id, vin, cmd, param):
        """Uconnect / Leapmotor: HTTP command with the app PIN; waits in its own thread for the answer."""
        if not clouds.has_pin(acc_id):
            self.add_history(vin, cmd, "Remote-Befehle brauchen die PIN der App (Tab Anmeldung)")
            return
        if vin in self.cloud_busy:
            self.add_history(vin, cmd, "abgelehnt: ein anderer Befehl läuft noch")
            return
        cl = self.get_client(acc_id)
        if cmd == "charge_time" and not param:
            param = ((self.cfg.get("vehicles") or {}).get(vin) or {}).get("charge_time", "22:00")
        self.cloud_busy.add(vin)
        self.count_command(acc_id, cmd)
        self.add_history(vin, cmd, "gesendet – warte auf Antwort")

        def run():
            try:
                ok, text = cl.command(vin, cmd, param)
                self.add_history(vin, cmd, text, "ok" if ok else "error")
                if ok:
                    self.next_poll = min(self.next_poll, time.time() + 20)   # show the new state soon
                    self.cloud_polled.pop(acc_id, None)
            except core.AuthError as e:
                self.add_history(vin, cmd, "Anmeldung abgelehnt: %s" % e, "error")
            except Exception as e:  # noqa: BLE001
                self.add_history(vin, cmd, "fehlgeschlagen: %s" % e, "error")
            finally:
                self.cloud_busy.discard(vin)

        threading.Thread(target=run, name="cloudcmd", daemon=True).start()

    def expire_pending(self):
        now = time.time()
        with self.lock:
            expired = [(k, p) for k, p in self.pending.items()
                       if now - p["ts"] > (PENDING_TIMEOUT_ASLEEP if p.get("asleep") else PENDING_TIMEOUT)]
            for k, p in expired:
                self.pending.pop(k, None)
                self.late_pending[k] = p              # a late final answer is still recorded
            while len(self.late_pending) > 50:
                self.late_pending.pop(next(iter(self.late_pending)))
        for _k, p in expired:
            if p.get("asleep"):
                self.add_history(p["vin"], p["cmd"], "keine Rückmeldung – Fahrzeug war nicht erreichbar (Tiefschlaf oder "
                                 "kein Mobilfunk); der Befehl kann trotzdem noch ausgeführt werden", "timeout")
            else:
                self.add_history(p["vin"], p["cmd"], "keine Antwort (Timeout)", "timeout")

    # ---------------------------------------------------------------- polling
    def set_error(self, text):
        if text and text != self.error:          # log only changes (no repetition every poll)
            LOG.error(text)
        elif not text and self.error:
            LOG.info("Fehler behoben – Abfrage läuft wieder")
        self.error = text
        self.publish("daemon/error", text or "")

    def poll(self):
        """Poll all accounts. One failing account does not stop the others; AuthError only
        if no account could be polled at all because of missing/expired logins."""
        accs = core.accounts(self.cfg)
        polled, auth_failed = 0, []
        for acc in accs:
            acc_id = acc["id"]
            name = acc.get("name") or acc_id
            try:
                if clouds.is_cloud_account(acc):
                    if not clouds.has_login(acc_id):
                        self.acc_errors[acc_id] = "Nicht angemeldet – bitte im Plugin unter 'Anmeldung' E-Mail und Passwort eingeben"
                        auth_failed.append(acc_id)
                        continue
                    if clouds.login_rejected(acc_id):
                        # wrong password: no further login attempts (account lock) until new ones are saved
                        self.acc_errors[acc_id] = "Anmeldung abgelehnt – bitte im Plugin unter 'Anmeldung' neu anmelden"
                        auth_failed.append(acc_id)
                        continue
                    self.poll_account(acc_id)
                    self.acc_errors.pop(acc_id, None)
                    polled += 1
                    continue
                tok = core.load_tokens(acc_id)
                if not tok.get("oauth"):
                    self.acc_errors[acc_id] = "Nicht angemeldet – bitte im Plugin unter 'Anmeldung' einloggen"
                    auth_failed.append(acc_id)
                    continue
                if core.oauth_expired(tok):
                    # no request to Stellantis until the user logs in again
                    self.acc_errors[acc_id] = core.AUTH_EXPIRED_TEXT
                    auth_failed.append(acc_id)
                    continue
                self.poll_account(acc_id)
                self.acc_errors.pop(acc_id, None)
                polled += 1
            except core.RateLimited as e:
                # Stellantis answered 429 (or our own limit): skip this account until the pause ends
                self.acc_errors[acc_id] = str(e)
            except core.ServerDown as e:
                self.acc_errors[acc_id] = str(e)
            except core.AuthError as e:
                self.acc_errors[acc_id] = (core.AUTH_EXPIRED_TEXT if str(e) == core.AUTH_EXPIRED_TEXT
                                           else "%s (%s)" % (core.AUTH_EXPIRED_TEXT, e))
                auth_failed.append(acc_id)
            except Exception as e:  # noqa: BLE001
                self.acc_errors[acc_id] = "Abfrage fehlgeschlagen: %s" % e
                LOG.debug("[%s] Abfrage fehlgeschlagen: %s", name, e)      # set_error() logs it once
        self.rebuild_vehicle_list()
        total = sum(core.RATE.stats(a["id"])["requests_24h"] for a in accs)
        self.publish("daemon/api_requests_24h", total)
        self.publish("daemon/commands_24h", sum(core.CMD_COUNT.stats(a["id"])["commands_24h"] for a in accs))
        if self.acc_errors:
            if len(accs) == 1:
                self.set_error(next(iter(self.acc_errors.values())))
            else:
                self.set_error(" | ".join("%s: %s" % (core.account(self.cfg, k).get("name") or k, v)
                                          for k, v in self.acc_errors.items() if k in {a["id"] for a in accs}))
        else:
            self.set_error(None)
        if not polled:
            if auth_failed and len(auth_failed) == len(accs):
                raise core.AuthError(self.error or "Nicht angemeldet")
            if self.acc_errors:
                raise core.StellantisError(self.error)

    def poll_account(self, acc_id):
        cl = self.get_client(acc_id)
        av = self.acc_vehicles.setdefault(acc_id, {"list": [], "ts": 0})
        cloud = getattr(cl, "cloud", None)
        if cloud:
            # Uconnect/Leapmotor only hold the last status the car sent: poll less often (like HA)
            last = self.cloud_polled.get(acc_id, 0)
            if av["list"] and time.time() - last < cl.min_interval - 5:
                return
            self.cloud_polled[acc_id] = time.time()
        if not av["list"] or time.time() - av["ts"] > 3600:
            lst = cl.vehicles()
            for v in lst:
                v["account"] = acc_id
            av["list"], av["ts"] = lst, time.time()
            self.rebuild_vehicle_list()
            LOG.info("[%s] %d Fahrzeug(e) gefunden: %s", cl.account.get("name") or acc_id, len(lst),
                     ", ".join(v["vin"] for v in lst))
            for v in lst:
                self.publish("%s/info/brand" % self.vid(v["vin"]), v.get("brand"))
                self.publish("%s/info/motorization" % self.vid(v["vin"]), v.get("motorization"))
                self.publish("%s/info/vin" % self.vid(v["vin"]), v["vin"])
        try:                                   # subscription check, once a day per vehicle (1 request)
            self.rights = cl.refresh_rights([v["vin"] for v in av["list"]], self.current_rights())
        except (core.RateLimited, core.AuthError):
            raise
        except Exception as e:  # noqa: BLE001
            LOG.debug("Abo-Abfrage: %s", e)
        country = "" if cloud else (cl.account.get("country") or self.cfg.get("country"))
        for v in av["list"]:
            vin = v["vin"]
            st = cl.status(v["id"])
            if not st:
                # like HA: tolerate a few empty answers (car asleep / server hiccup), keep the last data
                n = self.empty_status[vin] = self.empty_status.get(vin, 0) + 1
                if n == 3:
                    LOG.warning("%s: 3× leerer Status – Daten werden als veraltet markiert", vin)
                    with self.lock:
                        if vin in self.values:
                            self.values[vin]["online"] = 0
                    self.publish("%s/online" % self.vid(vin), 0)
                else:
                    LOG.debug("Leerer Status für %s (%d×)", vin, n)
                continue
            self.empty_status.pop(vin, None)
            if v.get("maintenance_url") and (vin not in self.maintenance or time.time() % 3600 < self.interval()):
                try:
                    self.maintenance[vin] = cl.maintenance(v["maintenance_url"]) or {}
                except core.StellantisError as e:
                    LOG.debug("Wartung: %s", e)
                    v["maintenance_url"] = None
            with self.lock:
                vals = core.map_status(st, country, self.maintenance.get(vin),
                                       self.cfg.get("battery_values_correction"), self.values.get(vin))
                vcfg = (self.cfg.get("vehicles") or {}).get(vin, {})
                vals["charge_limit_setting"] = int(vcfg.get("charge_limit", 0) or 0)
                limit = (st.get("chargingPlan") or {}).get("percent")
                if limit is not None:              # Leapmotor: the limit is held by the car
                    vals["charge_limit_setting"] = int(float(limit))
                vals["name"] = core.vehicle_name(self.cfg, vin)
                vals["account"] = cl.account.get("name") or acc_id
                vals["online"] = 1
                vals["data_age_min"] = 0
                self.contact[vin] = int(time.time())
                self.status_raw[vin] = st
                self.values[vin] = vals
            self.add_address(vin, vals)
            self.add_place(vin, vals)
            self.trip_update(vin, vals)
            self.charge_update(vin, vals)
            self.publish_vehicle(vin, vals)
            self.check_autostop(vin, vals)
            self.abrp_push(vin, vals)

    def abrp_push(self, vin, vals):
        """Live data to A Better Routeplanner (per vehicle: ABRP on + token), like HA abrp_sync."""
        vcfg = (self.cfg.get("vehicles") or {}).get(vin, {})
        token = (vcfg.get("abrp_token") or "").strip()
        if not vcfg.get("abrp_enabled") or not token:
            return
        ok, text = clouds.abrp_send(token, vals)
        prev = self.abrp_state.get(vin) or {}
        if not ok and prev.get("ok", True):
            LOG.warning("ABRP %s: %s", vin, text)
        elif ok and not prev.get("ok", True):
            LOG.info("ABRP %s: wieder ok", vin)
        with self.lock:
            self.abrp_state[vin] = {"ts": int(time.time()), "ok": ok, "text": text}

    def add_address(self, vin, vals):
        """Reverse geocode latitude/longitude into street, house number, postcode and city."""
        if not self.cfg.get("geocode", True):
            return
        if self.geocoder is None or self.geocoder.cfg is not self.cfg:
            lang = self.get_client().app.get("locale", "de").split("-")[0]
            cache = self.geocoder.cache if self.geocoder else None
            self.geocoder = core.Geocoder(self.cfg, lang)
            if cache is not None:
                self.geocoder.cache = cache
        reset = os.path.join(core.DATADIR, "geocode_reset.json")
        if os.path.exists(reset):
            LOG.info("Adress-Zwischenspeicher wird geleert (Geocoding-Test)")
            self.geocoder.clear()
            try:
                os.remove(reset)
            except OSError:
                pass
        res = self.geocoder.lookup(vin, vals.get("latitude"), vals.get("longitude"))
        if res:
            with self.lock:
                vals.update(res)

    # ---------------------------------------------------------------- places (home, work, charging ...)
    def add_place(self, vin, vals):
        lat, lon = vals.get("latitude"), vals.get("longitude")
        places = self.cfg.get("places") or []
        p, dist = core.match_place(self.cfg, lat, lon)
        st = self.place_state.setdefault(vin, {"id": None, "since": core.now_ts()})
        pid = p.get("id") if p else None
        if pid != st["id"]:
            if st["id"] is not None:
                old = next((x for x in places if x.get("id") == st["id"]), None)
                LOG.info("%s: Abfahrt von %s", core.vehicle_name(self.cfg, vin), old.get("name") if old else st["id"])
            if p:
                LOG.info("%s: Ankunft bei %s", core.vehicle_name(self.cfg, vin), p.get("name"))
            st["id"], st["since"] = pid, core.now_ts()
        idx = next((i for i, x in enumerate(places) if x.get("id") == pid), None)
        vals["place"] = p.get("name", "") if p else ""
        vals["place_type"] = core.PLACE_TYPES.get(p.get("type"), "") if p else ""
        vals["place_code"] = idx + 1 if idx is not None else 0
        vals["place_since"] = st["since"]
        vals["place_since_lox"] = core.lox_time(st["since"])
        for typ in ("home", "work", "charging"):
            vals["at_" + typ] = 1 if p and p.get("type") == typ else 0
        home = core.home_place(self.cfg)
        if home and lat is not None and lon is not None:
            vals["distance_home_km"] = round(core.distance_m(float(home["lat"]), float(home["lon"]),
                                                             float(lat), float(lon)) / 1000.0, 2)
        # one output pair per saved place (place_at_<ort>, place_dist_<ort>); outputs of deleted /
        # renamed places are removed from the values and their retained MQTT topics are cleared
        pv = core.place_values(self.cfg, lat, lon)
        stale = [k for k in vals if core.is_place_output(k) and k not in pv]
        for k in stale:
            vals.pop(k, None)
        vals.update(pv)
        if stale:
            self.clear_topics(vin, stale)
        self.learn_stop(vin, vals)

    def clear_topics(self, vin, keys):
        """Delete retained MQTT topics of values that no longer exist."""
        vid = self.vid(vin)
        for k in keys:
            topic = "%s/%s/%s" % (self.topic, vid, k)
            self.pub_cache.pop(topic, None)
            if self.local is not None:
                try:
                    self.local.publish(topic, b"", retain=True)
                except Exception:  # noqa: BLE001
                    pass
        LOG.info("%s: Ausgaben entfernter Orte gelöscht: %s", core.vehicle_name(self.cfg, vin), ", ".join(keys))

    # ---------------------------------------------------------------- Fahrtenbuch (trip log)
    def trip_update(self, vin, vals):
        if not self.cfg.get("logbook", True):
            return
        if self.recorder is None:
            import logbook
            self.recorder = logbook.TripRecorder()
        try:
            stop_min = max(1, min(60, int(self.cfg.get("logbook_stop_minutes", 5))))
        except (TypeError, ValueError):
            stop_min = 5
        done = self.recorder.update(vin, core.vehicle_name(self.cfg, vin), vals, stop_min)
        vals["trip_active"] = 1 if self.recorder.is_active(vin) else 0
        if done:
            LOG.info("Fahrtenbuch %s: %.1f km, %d min, %s → %s", core.vehicle_name(self.cfg, vin),
                     done["distance_km"] or 0, done["duration_min"], done["start_address"] or "?",
                     done["end_address"] or "?")
            self.last_trip[vin] = done
        lt = self.last_trip.get(vin)
        if lt:
            vals["last_trip_km"] = lt.get("distance_km")
            vals["last_trip_min"] = lt.get("duration_min")
            vals["last_trip_end_lox"] = core.lox_time(lt.get("end_ts"))

    def charge_update(self, vin, vals):
        """Charge log and "last charge" outputs; a problem here must never stop the polling."""
        try:
            if self.charges is None:
                self.charges = charges.ChargeRecorder()
            done = self.charges.update(vin, core.vehicle_name(self.cfg, vin), vals)
            if done:
                LOG.info("Ladung %s: %s kWh, %s %%, %d min", core.vehicle_name(self.cfg, vin),
                         "?" if done["kwh"] is None else done["kwh"],
                         "?" if done["percent"] is None else done["percent"], done["duration_min"])
            vals.update(charges.values(self.charges.last.get(vin)))
        except Exception as e:  # noqa: BLE001
            LOG.warning("Ladeliste: %s", e)

    def logbook_interval(self):
        try:
            iv = max(30, min(600, int(self.cfg.get("logbook_interval", 60))))
        except (TypeError, ValueError):
            iv = 60
        # while driving a denser interval is allowed, but never below half of the budget interval
        return max(iv, self.min_interval_budget() // 2)

    def learn_stop(self, vin, vals):
        """Learn recurring parking spots: a stop of >= 10 min counts as visit of a cluster."""
        if not self.cfg.get("places_learning", True):
            return
        lat, lon = vals.get("latitude"), vals.get("longitude")
        if lat is None or lon is None:
            return
        if self.learner is None:
            self.learner = core.PlaceLearner()
        reset = os.path.join(core.DATADIR, "places_reset.json")
        if os.path.exists(reset):
            LOG.info("Gelernte Orte werden zurückgesetzt")
            self.learner.clear()
            self.stops.clear()
            try:
                os.remove(reset)
            except OSError:
                pass
        lat, lon = float(lat), float(lon)
        stopped = vals.get("moving") != 1 and vals.get("engine") != 1
        stop = self.stops.get(vin)
        if not stopped:
            self.stops.pop(vin, None)
            return
        if stop is None or core.distance_m(stop["lat"], stop["lon"], lat, lon) > core.LEARN_CLUSTER_M:
            self.stops[vin] = stop = {"lat": lat, "lon": lon, "start": time.time(), "cluster": None,
                                      "night": False, "workday": False, "charging": False}
        if stop["cluster"] is None and time.time() - stop["start"] >= core.LEARN_MIN_STOP_MIN * 60:
            stop["cluster"] = self.learner.add_visit(lat, lon, vals.get("address") or "")
        if stop["cluster"] is not None:
            lt = time.localtime()
            if 1 <= lt.tm_hour <= 4 and not stop["night"]:
                self.learner.mark(stop["cluster"], "nights")
                stop["night"] = True
            if lt.tm_wday < 5 and 10 <= lt.tm_hour <= 14 and not stop["workday"]:
                self.learner.mark(stop["cluster"], "workdays")
                stop["workday"] = True
            if vals.get("charging") == 1 and not stop["charging"]:
                self.learner.mark(stop["cluster"], "charging")
                stop["charging"] = True
        self.learner.save()

    def check_ha_sync(self):
        """Once a day: take over changes of the Home Assistant integration (in a thread).
        Checked every 10 minutes only (reads the status file)."""
        if self.sync_running or time.time() < getattr(self, "ha_check_at", 0):
            return
        self.ha_check_at = time.time() + 600
        if not ha_sync.due(self.cfg):
            return
        self.sync_running = True

        def work():
            try:
                st = ha_sync.sync(self.cfg.get("ha_sync_channel", "stable"))
                if st.get("changes"):
                    LOG.info("HA-Sync: Änderungen übernommen – Daemon startet neu")
                    self.restart_requested = True
            except Exception as e:  # noqa: BLE001
                LOG.warning("HA-Sync fehlgeschlagen: %s", e)
                st = ha_sync.status()
                st.update(checked=core.now_ts(), message="Fehler: %s" % e)
                try:
                    core.write_json(ha_sync.STATUS_FILE, st)
                except OSError:
                    pass
            finally:
                self.sync_running = False

        threading.Thread(target=work, name="ha-sync", daemon=True).start()

    def check_autostop(self, vin, vals):
        limit = int(((self.cfg.get("vehicles") or {}).get(vin) or {}).get("charge_limit", 0) or 0)
        if vals.get("charging") != 1:
            self.autostop_sent.pop(vin, None)
            return
        if clouds.is_cloud_account(core.account(self.cfg, self.vehicle_account(vin))):
            return                      # no "stop charging" command there; Leapmotor keeps the limit in the car
        if limit and vals.get("battery") is not None and vals["battery"] >= limit and not self.autostop_sent.get(vin):
            LOG.info("Ladelimit %s%% erreicht (%s%%) – Laden wird gestoppt", limit, vals["battery"])
            self.autostop_sent[vin] = True
            self.cmd_queue.put({"vin": vin, "cmd": "charge_stop", "source": "autostop"})

    def min_interval_budget(self):
        """Smallest poll interval that keeps every account within its daily request budget
        (one status request per vehicle and poll, plus ~5 % for vehicle list, maintenance, tokens)."""
        try:
            budget = max(300, int(self.cfg.get("api_daily_budget", 3000)))
        except (TypeError, ValueError):
            budget = 3000
        worst = 0
        for acc_id, av in self.acc_vehicles.items():
            n = len(av.get("list") or [])
            if n:
                worst = max(worst, int(86400 * n * 1.05 / budget) + 1)
        return worst

    def interval(self):
        try:
            iv = max(30, min(3600, int(self.cfg.get("poll_interval", 60))))
        except (TypeError, ValueError):
            iv = 60
        if self.cfg.get("eco_poll") and self.all_parked():
            iv = max(iv, 300)
        return max(iv, self.min_interval_budget())

    def all_parked(self):
        """Every vehicle parked and not charging (unknown counts as "not parked")."""
        with self.lock:
            vals = [self.values.get(v["vin"]) or {} for v in self.vehicles]
        return bool(vals) and all(v.get("engine") == 0 and not v.get("moving") and not v.get("charging") for v in vals)

    def gateway_info(self):
        """MQTT Gateway version / subscription status, re-checked at most every 60 s."""
        now = time.time()
        if now - getattr(self, "_gw_at", 0) > 60:
            self._gw_at = now
            try:
                self._gw = core.mqtt_gateway_info(self.topic) if self.cfg.get("mqtt_enabled", True) else None
            except Exception:  # noqa: BLE001
                self._gw = None
        return getattr(self, "_gw", None)

    def current_rights(self):
        """Rights dict; re-read when the CLI ('Abo prüfen' in the web UI) has updated the file."""
        try:
            m = os.path.getmtime(core.RIGHTS_FILE)
        except OSError:
            return self.rights
        if m != self.rights_mtime:
            self.rights_mtime = m
            self.rights = core.load_rights()
        return self.rights

    def write_state(self):
        rights = self.current_rights()
        places_out = core.place_outputs(self.cfg)
        with self.lock:
            state = {
                "ts": int(time.time()),
                "pid": os.getpid(),
                "error": self.error,
                "local_mqtt": self.local_connected,
                "mqtt_enabled": bool(self.cfg.get("mqtt_enabled", True)),
                "remote_enabled": bool(self.cfg.get("remote_commands")),
                "remote_connected": self.remote_connected,
                "remote_status": self.remote_status,
                "vehicles": [dict(v, name=core.vehicle_name(self.cfg, v["vin"]), id=self.vid(v["vin"]))
                             for v in self.vehicles],
                "accounts": [{"id": a["id"], "name": a.get("name") or a["id"], "brand": a["brand"],
                              "country": a["country"], "error": self.acc_errors.get(a["id"]),
                              "vehicles": len((self.acc_vehicles.get(a["id"]) or {}).get("list", [])),
                              "remote_connected": self.links[a["id"]].connected if a["id"] in self.links else False,
                              "remote_status": self.links[a["id"]].status if a["id"] in self.links else "",
                              "api": core.RATE.stats(a["id"]),
                              "servers": core.HEALTH.stats(a["id"]),
                              "limits": self.limits(a),
                              "cloud": clouds.CLOUD_BRANDS[a["brand"]]["cloud"] if clouds.is_cloud_account(a) else None}
                             for a in core.accounts(self.cfg)],
                "udp": dict(self.udp_state),
                "abrp": {vin: dict(x) for vin, x in self.abrp_state.items()},
                "poll_interval_effective": self.interval(),
                # copies: MQTT event threads may change the values while the file is written
                "values": {vin: dict(vals) for vin, vals in self.values.items()},
                "history": [dict(h) for h in self.history[:20]],
                "contact": dict(self.contact),
                "outage": {k: self.outage[k] for k in ("since", "names") if k in self.outage},
                "deferred": [{"vin": d["vin"], "cmd": d["cmd"], "until": int(d["until"])} for d in list(self.deferred.values())],
                "rights": {v["vin"]: core.rights_summary(rights.get(v["vin"])) for v in self.vehicles},
                "mqtt_gateway": self.gateway_info(),
                # labels of the per-place outputs for values page / Loxone tab
                "place_outputs": [{"key": o["key_at"], "label": "Am Ort „%s“" % o["label"], "type": "bool"} for o in places_out] +
                                 [{"key": o["key_dist"], "label": "Entfernung zu „%s“" % o["label"], "type": "km"} for o in places_out],
            }
        try:
            core.write_json(core.STATE_FILE, state)
        except Exception as e:  # noqa: BLE001
            LOG.error("state.json: %s", e)

    def limits(self, acc):
        """Used / allowed: commands, wake-ups, OTP codes and API requests of one account."""
        d = core.CMD_COUNT.stats(acc["id"], [v["vin"] for v in self.vehicles if v.get("account") == acc["id"]])
        d["requests_max"] = max(300, int(self.cfg.get("api_daily_budget") or 3000))
        d["otp"] = None if clouds.is_cloud_account(acc) else core.otp_usage(core.load_tokens(acc["id"]))
        return d

    def check_servers(self):
        """Value daemon/server_online (MQTT + UDP): 0 while a Stellantis server is down."""
        now = time.time()
        if now < getattr(self, "_servers_at", 0):
            return
        self._servers_at = now + 5
        accs = [a["id"] for a in core.accounts(self.cfg) if not clouds.is_cloud_account(a)]
        stats = {a: core.HEALTH.stats(a) for a in accs}
        if not any(stats.values()):
            return                                    # nothing requested yet
        self.notify_servers(stats)
        flag = 0 if any(core.HEALTH.offline(a) for a in accs) else 1
        sig = {a: {k: (v["state"], v["code"]) for k, v in s.items()} for a, s in stats.items()}
        if sig != self.server_sig:
            self.server_sig = sig
            self.write_state()
        if flag != self.server_flag or now >= self.server_send_at:
            if flag != self.server_flag and (self.server_flag is not None or not flag):
                if flag:                              # reconnect at once instead of after the waiting time
                    for link in self.links.values():
                        if link.client is None:
                            link.retry_at = min(link.retry_at, now)
                LOG.log(logging.INFO if flag else logging.WARNING, "Stellantis-Server %s",
                        "wieder erreichbar" if flag else "gestört oder offline")
            self.server_flag, self.server_send_at = flag, now + 300
            self.publish("daemon/server_online", flag, force=True)
            self.udp_daemon("server_online", flag)

    def notify_servers(self, stats):
        """LoxBerry notification (and e-mail) for an outage of a Stellantis server and its end. Short
        interruptions are not reported; the outage is stored, so a daemon restart repeats nothing."""
        now = time.time()
        if self.outage_thread is not None and self.outage_thread.is_alive():
            return
        failing = [(a, v) for a, s in stats.items() for k, v in s.items() if k != "remote" and v["state"] != "ok"]
        down = [(a, v) for a, v in failing if v["state"] == "offline" and v["internet"]]
        o = self.outage
        if down and not o.get("since"):
            self.outage = o = {"since": min(v["since"] for _a, v in down), "names": sorted({v["name"] for _a, v in down})}
            core.write_json(SERVER_NOTIFY_FILE, o)
            self.write_state()
        if not o.get("since"):
            return
        if failing:
            self.outage_ok_at = 0
        elif not self.outage_ok_at:
            self.outage_ok_at = now
        try:
            delay = max(0, min(1440, int(self.cfg.get("notify_server_minutes", 15)))) * 60
        except (TypeError, ValueError):
            delay = 900
        clock = lambda t: time.strftime("%d.%m.%Y %H:%M", time.localtime(t))  # noqa: E731
        if down and not o.get("reported") and now - o["since"] >= delay and now >= self.outage_retry_at:
            names = sorted({"%s%s" % (v["name"], " HTTP " + v["code"] if v["code"].isdigit() else "") for _a, v in down})
            text = ("Stellantis Vehicles: Stellantis ist offline seit %s Uhr (%s). Fahrzeugdaten und Remote-Befehle können "
                    "ausfallen. Bitte nicht neu anmelden, das Plugin macht von selbst weiter." % (clock(o["since"]), ", ".join(names)))
            self._send_outage(text if self.cfg.get("notify_server_down", True) else None, True, dict(o, reported=int(now)))
        elif self.outage_ok_at and now - self.outage_ok_at >= SERVER_STABLE and now >= self.outage_retry_at:
            end = self.outage_ok_at
            if not o.get("logged"):
                import outages
                outages.add(o["since"], end, o.get("names") or [])
                o["logged"] = True
            text = None
            if o.get("reported") and self.cfg.get("notify_server_up", True):
                m = max(1, int((end - o["since"]) // 60))
                text = "Stellantis Vehicles: Stellantis ist wieder verfügbar seit %s Uhr (Ausfall: %s)." % (
                    clock(end), "%d min" % m if m < 60 else "%d h %02d min" % (m // 60, m % 60))
            self._send_outage(text, False, {}, clear=bool(o.get("reported")))

    def _send_outage(self, text, error, new, clear=False):
        """In its own thread (sending an e-mail takes a while); a failed attempt is repeated after 10 min."""
        self.outage_retry_at = time.time() + 600

        def work():
            try:
                if text or clear:
                    import notify
                    notify.clear("server")            # keep only the latest message in the LoxBerry menu
                    if text:
                        notify.send(text, error=error, name="server")
                        LOG.info("LoxBerry-Benachrichtigung gesendet: %s", text)
                core.write_json(SERVER_NOTIFY_FILE, new)
                self.outage, self.outage_ok_at, self.outage_retry_at = new, 0, 0
            except Exception as e:  # noqa: BLE001
                LOG.warning("LoxBerry-Benachrichtigung: %s", e)

        self.outage_thread = threading.Thread(target=work, name="notify-server", daemon=True)
        self.outage_thread.start()

    def _auto_backup(self):
        try:
            import backup
            backup.auto_all(self.cfg)
        except Exception as e:  # noqa: BLE001
            LOG.warning("Automatisches Backup: %s", e)

    def heartbeat(self, force=False):
        """Touch LOGDIR/heartbeat (RAM disk) at most every 30 s. The watchdog (stellantis.sh check)
        restarts the daemon when it is older than 15 min, e.g. after a hanging DNS lookup, which no
        requests timeout covers."""
        if not force and time.time() - getattr(self, "_hb_at", 0) < 30:
            return
        if not force and self.polling() and time.time() - self.poll_started > POLL_HANG:
            return                               # hanging poll thread: let the watchdog restart us
        self._hb_at = time.time()
        try:
            with open(os.path.join(core.LOGDIR, "heartbeat"), "w") as f:
                f.write(str(int(self._hb_at)))
        except OSError:
            pass

    def process_spool(self):
        for path in sorted(glob.glob(os.path.join(core.SPOOL_DIR, "*.json"))):
            item = core.read_json(path)
            try:
                os.remove(path)
            except OSError:
                pass
            if not item or time.time() - item.get("ts", 0) >= 300:
                continue
            if item.get("cmd") == "login_test":
                self.login_test()
            elif item.get("cmd") == "deferred_clear":
                self.clear_deferred()
            else:
                self.cmd_queue.put(item)

    # ---------------------------------------------------------------- expired login
    def expired_logins(self):
        """{account id: (name, time)} of all logins rejected by the manufacturer."""
        out = {}
        for acc in core.accounts(self.cfg):
            if clouds.is_cloud_account(acc):
                ts = clouds.load_credentials(acc["id"]).get("rejected")
            else:
                ts = (core.load_tokens(acc["id"]).get("oauth") or {}).get("expired")
            if ts:
                out[acc["id"]] = (acc.get("name") or acc["id"], int(ts))
        return out

    def check_login(self):
        """Tell the user about an expired login: value daemon/login_expired (MQTT + UDP, for a push
        message by Loxone) and one LoxBerry notification per expiry; removed after the new login."""
        now = time.time()
        if now < getattr(self, "_login_at", 0) and self.login_send_at:
            return
        self._login_at = now + 5
        expired = self.expired_logins()
        flag = 1 if expired or now < self.login_test_until else 0
        if flag != self.login_flag or now >= self.login_send_at:
            self.login_flag, self.login_send_at = flag, now + 300
            self.publish("daemon/login_expired", flag, force=True)
            self.udp_daemon("login_expired", flag)
        self.notify_logins(expired)

    def udp_daemon(self, key, value):
        """One plugin value (no vehicle) as UDP datagram '<topic>/daemon/<key>=<value>'."""
        if not self.cfg.get("udp_enabled"):
            return
        ip = core.resolve_miniserver_ip(self.cfg.get("udp_ms", "1"))
        if not ip:
            return
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.sendto(templates.udp_line(self.topic, "daemon", key, value).encode("utf-8"),
                         (ip, int(self.cfg.get("udp_port", 7050))))
        except (OSError, ValueError, TypeError) as e:
            LOG.warning("UDP an %s fehlgeschlagen: %s", ip, e)

    def notify_logins(self, expired):
        new = {k: v for k, v in expired.items() if self.login_notified.get(k) != v[1]} \
            if self.cfg.get("notify_login", True) else {}
        gone = [k for k in self.login_notified if k not in expired]
        if not (new or gone) or time.time() < self.notify_retry_at or \
                (self.notify_thread is not None and self.notify_thread.is_alive()):
            return
        self.notify_retry_at = time.time() + 600          # only used again if this attempt fails

        def work():
            try:
                import notify
                if gone:
                    notify.clear()
                    # other accounts may still be expired: their message was removed too -> send it again
                    self.login_notified = {}
                else:
                    for k, (name, ts) in new.items():
                        notify.send("Stellantis Vehicles: Die Anmeldung für „%s“ ist abgelaufen (%s Uhr). Es kommen keine "
                                    "Fahrzeugdaten mehr. Bitte im Plugin im Tab „Anmeldung“ neu anmelden."
                                    % (name, time.strftime("%d.%m.%Y %H:%M", time.localtime(ts))))
                        self.login_notified = dict(self.login_notified, **{k: ts})
                        LOG.info("LoxBerry-Benachrichtigung gesendet: Anmeldung für %s abgelaufen", name)
                core.write_json(LOGIN_NOTIFY_FILE, self.login_notified)
                self.notify_retry_at = 0
            except Exception as e:  # noqa: BLE001
                LOG.warning("LoxBerry-Benachrichtigung: %s", e)

        self.notify_thread = threading.Thread(target=work, name="notify", daemon=True)
        self.notify_thread.start()

    def login_test(self):
        """Test button: login_expired = 1 for one minute (the LoxBerry message is sent by the CLI)."""
        LOG.info("Test: login_expired wird für 60 Sekunden auf 1 gesetzt")
        self.login_test_until = time.time() + 60
        self.login_send_at = 0

    # ---------------------------------------------------------------- poll thread
    def polling(self):
        return self.poll_thread is not None and self.poll_thread.is_alive()

    def start_poll(self):
        self.poll_started = time.time()
        # requests for an earlier poll arriving while this one runs (min(next_poll, ...)) are kept
        self.next_poll = float("inf")
        self.poll_thread = threading.Thread(target=self.poll_once, name="poll", daemon=True)
        self.poll_thread.start()

    def poll_once(self):
        """One poll incl. error handling; sets the time of the next one."""
        wait = 60
        try:
            self.poll()
            self.backoff = 0
            if time.time() >= self.pub_full_at:       # this poll published everything
                self.pub_full_at = time.time() + 900
            if time.time() >= self.udp_full_at:
                self.udp_full_at = time.time() + 300
            wait = self.interval()
            if self.recorder is not None and self.recorder.any_active():
                # trip in progress: record the position in the Fahrtenbuch interval
                wait = min(wait, self.logbook_interval())
        except core.AuthError as e:
            if not self.error:
                self.set_error("Anmeldung nötig: %s" % e)
            # no login / rejected login: poll() only reads the token files (no request to
            # Stellantis), so check every minute and pick up a new login quickly
            wait = 60
        except Exception as e:  # noqa: BLE001
            self.backoff = min(self.backoff + 1, 5)
            if str(e) != self.error:                  # poll() has already reported account errors
                self.set_error("Abfrage fehlgeschlagen: %s" % e)
            wait = (60, 120, 300, 600, 900)[self.backoff - 1]
            accs = [a["id"] for a in core.accounts(self.cfg)]
            if any(core.HEALTH.failing(a, "login") for a in accs):
                wait = min(wait, 120)     # only a check without login data, see login_server_up()
            elif any(core.HEALTH.failing(a, "api") for a in accs):
                wait = min(wait, 300)
        finally:
            self.next_poll = min(self.next_poll, time.time() + wait)
        try:
            self.write_state()
        except Exception as e:  # noqa: BLE001
            LOG.exception("state.json: %s", e)

    # ---------------------------------------------------------------- main loop
    def acquire_single_instance(self):
        """Exclusive lock: boot script, watchdog and web UI may start the daemon at the same time."""
        try:
            import fcntl
        except ImportError:  # pragma: no cover (Windows test runs)
            return True
        self.lock_fh = open(os.path.join(core.DATADIR, "daemon.lock"), "a+")
        try:
            fcntl.flock(self.lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        with open(os.path.join(core.DATADIR, "daemon.pid"), "w") as f:
            f.write(str(os.getpid()))
        return True

    def run(self):
        core.ensure_dirs()
        if not self.acquire_single_instance():
            LOG.info("Daemon läuft bereits – dieser Start wird beendet (PID %d)", os.getpid())
            return
        LOG.info("Stellantis-Daemon gestartet (PID %d, Python %s)", os.getpid(), sys.version.split()[0])
        signal.signal(signal.SIGTERM, lambda *_: self.stop.set())
        signal.signal(signal.SIGINT, lambda *_: self.stop.set())
        # Raspberry Pi has no RTC: wait for NTP before TLS / token expiry / OTP counters are used
        self.heartbeat(force=True)
        waited = 0
        while time.localtime().tm_year < 2025 and not self.stop.is_set() and waited < 600:
            self.heartbeat(force=True)
            if waited % 60 == 0:
                LOG.info("Warte auf gültige Systemzeit (NTP) …")
            self.stop.wait(5)
            waited += 5
        self.reload_config_if_changed()
        try:
            import outages
            outages.start_recording()
            self.restore_state()
        except Exception as e:  # noqa: BLE001
            LOG.warning("Letzter Stand nicht übernommen: %s", e)
        try:                                  # chosen plugin logo (the installer re-creates the icons on upgrade)
            import logo
            if logo.ensure_applied(self.cfg):
                LOG.info("Plugin-Logo wiederhergestellt")
        except Exception as e:  # noqa: BLE001
            LOG.warning("Plugin-Logo: %s", e)
        self.start_local()
        self.start_udp_listener()
        while not self.stop.is_set():
            self.heartbeat()
            # every step is guarded: one failing part must never end the daemon
            for step in (self.reload_config_if_changed, self.process_spool, self.check_login, self.check_servers, self.update_data_age):
                if step == self.reload_config_if_changed and self.polling():
                    continue                     # new settings right after the running poll
                try:
                    step()
                except Exception as e:  # noqa: BLE001
                    LOG.exception("%s: %s", step.__name__, e)
            while not self.cmd_queue.empty():
                try:
                    self.send_command(self.cmd_queue.get_nowait())
                except Exception as e:  # noqa: BLE001
                    LOG.exception("Befehl fehlgeschlagen: %s", e)
            if time.time() >= self.next_poll and not self.polling():
                self.start_poll()
            if time.time() >= self.remote_check_at:      # token file etc. only every 5 s, not every second
                self.remote_check_at = time.time() + 5
                try:
                    self.remote_tick()
                    self.send_deferred()
                    self.expire_pending()
                except Exception as e:  # noqa: BLE001
                    LOG.exception("Remote: %s", e)
            try:
                self.check_ha_sync()
            except Exception as e:  # noqa: BLE001
                LOG.exception("HA-Sync: %s", e)
            if time.time() >= self.backup_check_at:       # daily settings backup (checked hourly)
                self.backup_check_at = time.time() + 3600
                # own thread: a hanging network share (PC/NAS target) must not block polling and commands
                if getattr(self, "backup_thread", None) is None or not self.backup_thread.is_alive():
                    self.backup_thread = threading.Thread(target=self._auto_backup, name="backup", daemon=True)
                    self.backup_thread.start()
            if self.restart_requested:
                break
            self.stop.wait(1)
        LOG.info("Daemon wird beendet")
        if self.polling():
            # let a running poll finish (a token renewal must not be cut off); "stop" kills after 15 s
            self.poll_thread.join(12 if self.stop.is_set() else 120)
        try:
            if self.learner:
                self.learner.save(force=True)
            if self.recorder:
                self.recorder.flush()
            core.RATE.flush()
            self.write_state()
        except Exception:  # noqa: BLE001
            pass
        self.stop_remote()
        self.stop_udp_listener()
        self.stop_local()
        if self.restart_requested and not self.stop.is_set():
            # same PID (keeps the pid file valid), fresh interpreter with the new values
            LOG.info("Daemon startet neu")
            time.sleep(1.5)
            os.execv(sys.executable, [sys.executable] + sys.argv)


# ==========================================================================
# CLI
# ==========================================================================
def qr_svg(text):
    """QR code as inline SVG (Debian package python3-qrcode, no PIL needed); "" if missing."""
    try:
        import io
        import qrcode
        import qrcode.image.svg
    except ImportError:
        return ""
    try:
        qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_L, box_size=10, border=2)
        qr.add_data(text)
        qr.make(fit=True)
        img = qr.make_image(image_factory=qrcode.image.svg.SvgPathFillImage)
        buf = io.BytesIO()
        img.save(buf)
        svg = buf.getvalue().decode("utf-8")
        return svg[svg.index("<svg"):] if "<svg" in svg else ""
    except Exception as e:                      # never break the login page because of the QR code
        LOG.debug("QR-Code: %s", e)
        return ""


def login_with_code(cl, code):
    """Exchange the code, then list the vehicles. Once the code is exchanged the login is done and
    stored - a vehicle list that cannot be loaded (Stellantis servers down) is only a warning."""
    try:
        cl.exchange_code(code)
    except (requests.exceptions.RequestException, core.ServerDown) as e:
        LOG.error("exchange: %s", e)
        raise core.StellantisError("Der Anmeldeserver von Stellantis antwortet gerade nicht – "
                                   "bitte später mit einem neuen Code noch einmal versuchen.")
    try:
        # one attempt only: the user is waiting, the daemon fetches the vehicles later anyway
        cl.session.mount("https://", requests.adapters.HTTPAdapter(max_retries=0))
        return {"ok": True, "vehicles": cl.vehicles()}
    except core.AuthError:
        raise
    except (requests.exceptions.RequestException, core.StellantisError) as e:
        LOG.warning("Angemeldet, aber Fahrzeugliste nicht abrufbar: %s", e)
        return {"ok": True, "vehicles": [], "warning":
                "Angemeldet – Stellantis liefert die Fahrzeuge gerade nicht. "
                "Das Plugin versucht es automatisch weiter, eine neue Anmeldung ist nicht nötig."}


def read_secret_input():
    """Secrets (password, PIN) come as JSON on stdin, so they never show up in the process list."""
    if sys.stdin is None or sys.stdin.isatty():
        return {}
    try:
        data = json.loads(sys.stdin.read() or "{}")
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def out(obj, code=0):
    print(json.dumps(obj, ensure_ascii=False))
    sys.exit(code)


def udp_send_all(cfg):
    """Button: every value now, also unchanged ones (e.g. after importing the template)."""
    if not cfg.get("udp_enabled"):
        raise core.StellantisError("Der UDP-Versand ist ausgeschaltet. Bitte einschalten und speichern.")
    host, port = core.resolve_miniserver_ip(cfg.get("udp_ms", "1")), int(cfg.get("udp_port", 7050))
    if not host:
        raise core.StellantisError("UDP: keine Miniserver-Adresse – bitte in den Einstellungen festlegen")
    topic = cfg.get("topic") or "stellantis"
    state = core.read_json(core.STATE_FILE, {}) or {}
    values = state.get("values") or {}
    ids = core.vehicle_ids(cfg, [v["vin"] for v in state.get("vehicles") or []] or list(values))
    lines = [templates.udp_line(topic, ids.get(vin, vin), k, v)
             for vin, vals in values.items() for k, v in templates.udp_values(vals).items()]
    expired = any(clouds.load_credentials(a["id"]).get("rejected") if clouds.is_cloud_account(a)
                  else core.oauth_expired(core.load_tokens(a["id"])) for a in core.accounts(cfg))
    lines.append(templates.udp_line(topic, "daemon", "login_expired", int(expired)))
    states = [v.get("state") for a in state.get("accounts") or [] for k, v in (a.get("servers") or {}).items()
              if k != "remote"]
    if states:
        lines.append(templates.udp_line(topic, "daemon", "server_online", int("offline" not in states)))
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            for i, line in enumerate(lines):
                if i and i % 10 == 0:
                    time.sleep(0.02)
                s.sendto(line.encode("utf-8"), (host, port))
    except OSError as e:
        raise core.StellantisError("UDP an %s:%s fehlgeschlagen: %s" % (host, port, e))
    return {"ok": True, "count": len(lines), "host": host, "port": port}


def logo_defaults(cfg):
    """Logo proposal from the first account / vehicle (brand app, vehicle symbol, electric?)."""
    acc = core.accounts(cfg)[0] if core.accounts(cfg) else {}
    brand = {"MyOpel": "opel", "MyPeugeot": "peugeot", "MyCitroen": "citroen", "MyDS": "ds",
             "MyVauxhall": "vauxhall"}.get(acc.get("brand", ""), "plugin")
    state = core.read_json(core.STATE_FILE, {}) or {}
    veh = (state.get("vehicles") or [{}])[0]
    vtype = ((cfg.get("vehicles") or {}).get(veh.get("vin", ""), {}) or {}).get("map_icon") or "car"
    motor = str(veh.get("motorization") or "").lower()
    return {"brand": brand, "type": vtype if vtype in ("car", "sedan", "suv", "van", "cargo", "sport") else "car",
            "body": "#ffffff", "ev": ("electric" in motor or "elec" in motor or "bev" in motor or vtype == "ev")}


# Read-only actions the web UI may bundle into one call ("multi"): one Python start instead of up to
# five per page - on a Raspberry Pi every start costs about 1-3 s.
MULTI_ACTIONS = ("catalog", "accounts", "info", "auth-url", "miniservers", "mqtt-gateway", "backups",
                 "ha-sync-status", "logo-catalog", "logo-svg")


def run_multi(names, account=None):
    import contextlib
    import io
    results = {}
    for name in [n.strip() for n in (names or "").split(",") if n.strip()]:
        if name not in MULTI_ACTIONS:
            results[name] = {"ok": False, "error": "nicht erlaubt"}
            continue
        argv = [sys.argv[0], name] + (["--account", account] if account else [])
        buf, saved = io.StringIO(), sys.argv
        try:
            sys.argv = argv
            with contextlib.redirect_stdout(buf):
                try:
                    main()
                except SystemExit:
                    pass
        finally:
            sys.argv = saved
        lines = [ln for ln in buf.getvalue().splitlines() if ln.strip()]
        try:
            results[name] = json.loads(lines[-1]) if lines else {"ok": False, "error": "keine Antwort"}
        except ValueError:
            results[name] = {"ok": False, "error": "ungültige Antwort"}
    return {"ok": True, "results": results}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action")
    ap.add_argument("--code")
    ap.add_argument("--email")
    ap.add_argument("--password")
    ap.add_argument("--sms")
    ap.add_argument("--pin")
    ap.add_argument("--vin")
    ap.add_argument("--cmd")
    ap.add_argument("--param")
    ap.add_argument("--type")
    ap.add_argument("--src", default="")            # backups: "" = local, "target" = backup target (PC/NAS)
    ap.add_argument("--lbhost", default="loxberry")
    ap.add_argument("--lbip", default="")
    ap.add_argument("--folder", default=core.PLUGIN_FOLDER)
    ap.add_argument("--account", default=None)
    a = ap.parse_args()

    if a.action == "daemon":
        Daemon().run()
        return
    if a.action == "multi":
        out(run_multi(a.param, a.account))

    cfg = core.load_config()
    core.setup_logging(cfg.get("loglevel", "INFO"))
    try:
        cloud_acc = None
        try:
            if clouds.is_cloud_account(core.account(cfg, a.account)):
                cloud_acc = core.account(cfg, a.account)
        except core.StellantisError:
            pass
        if a.action == "catalog":
            out({"ok": True, "brands": dict(brands.catalog(), **clouds.catalog()), "commands": core.COMMAND_LABELS})
        if a.action == "cloud-login":
            # Uconnect / Leapmotor: e-mail + password (+ PIN) via stdin, checked by a real login
            if not cloud_acc:
                raise core.StellantisError("Dieses Konto meldet sich über die Stellantis-Anmeldeseite an")
            sec = read_secret_input()
            vehicles = clouds.login(cfg, cloud_acc["id"], sec.get("email"), sec.get("password"), sec.get("pin"))
            if clouds.has_pin(cloud_acc["id"]) and not cfg.get("remote_commands"):
                cfg = core.load_config()
                cfg["remote_commands"] = True
                core.save_config(cfg)
            out({"ok": True, "vehicles": vehicles})
        if a.action == "cloud-pin":
            if not cloud_acc:
                raise core.StellantisError("Nur für Uconnect- und Leapmotor-Konten")
            sec = read_secret_input()
            clouds.set_pin(cfg, cloud_acc["id"], sec.get("pin") or "")
            if sec.get("pin"):
                cfg = core.load_config()
                cfg["remote_commands"] = True
                core.save_config(cfg)
            out({"ok": True, "pin": bool(sec.get("pin"))})
        if a.action == "auth-url" and cloud_acc:
            out({"ok": True, "cloud": clouds.cloud_of(cloud_acc), "url": "", "redirect": ""})
        if a.action == "vehicles" and cloud_acc:
            out({"ok": True, "vehicles": clouds.client(cfg, cloud_acc["id"]).vehicles()})
        if a.action == "info" and cloud_acc:
            out(dict(clouds.info(cloud_acc["id"]), ok=True, account=cloud_acc["id"], otp_installed=True,
                     otp_message="", customer_id=False, mqtt_token=False, otp_used_24h=0))
        if a.action in ("exchange", "sms-request", "otp-activate") and cloud_acc:
            raise core.StellantisError("Für %s nicht nötig – Anmeldung mit E-Mail und Passwort"
                                       % clouds.CLOUD_BRANDS[cloud_acc["brand"]]["label"])
        if a.action == "app-login-link":
            # iPhone: the script "Stellantis Login" in the free app Scriptable shows the login page,
            # catches the redirect with the code and opens <back>&stlogin=<redirect> in Safari.
            sec = read_secret_input()
            back = str(sec.get("back") or "")
            if not re.match(r"^https?://[A-Za-z0-9.\-\[\]:]+/[A-Za-z0-9/_.\-]*index\.php\?tab=login&acc=[A-Za-z0-9_\-]+$", back):
                raise core.StellantisError("Ungültige Rücksprung-Adresse")
            cl = core.StellantisClient(cfg, a.account)
            link = "scriptable:///run?" + urllib.parse.urlencode(
                {"scriptName": "Stellantis Login", "auth": cl.authorize_url(), "back": back}, quote_via=urllib.parse.quote)
            out({"ok": True, "link": link, "svg": qr_svg(link)})
        if a.action == "auth-url":
            cl = core.StellantisClient(cfg, a.account)
            out({"ok": True, "url": cl.authorize_url(), "redirect": cl.redirect_uri})
        if a.action == "exchange":
            cl = core.StellantisClient(cfg, a.account)
            out(login_with_code(cl, a.code))
        if a.action == "vehicles":
            out({"ok": True, "vehicles": core.StellantisClient(cfg, a.account).vehicles()})
        if a.action in ("logo-catalog", "logo-svg", "logo-apply", "logo-reset"):
            import logo
            if a.action == "logo-catalog":
                out(dict(logo.catalog(), ok=True, current=logo.normalize(cfg.get("logo") or logo_defaults(cfg)),
                         custom=bool((cfg.get("logo") or {}).get("custom"))))
            opts = json.loads(a.param) if a.param else (cfg.get("logo") or logo_defaults(cfg))
            if a.action == "logo-svg":
                out({"ok": True, "svg": logo.svg(opts), "vehicle": logo.svg(opts, with_background=False),
                     "settings": logo.normalize(opts)})
            if a.action == "logo-apply":
                d = logo.apply(opts)
                cfg["logo"] = dict(logo.normalize(opts), custom=True)
                core.save_config(cfg)
                out({"ok": True, "dir": d, "settings": cfg["logo"]})
            n = logo.reset()
            cfg["logo"] = dict(cfg.get("logo") or {}, custom=False)
            core.save_config(cfg)
            out({"ok": True, "restored": n})
        if a.action == "mqtt-gateway":
            out(dict(core.mqtt_gateway_info(cfg.get("topic") or "stellantis"), ok=True))
        if a.action == "rights":
            # subscription check for the vehicles of one account (or all logged-in accounts); force = now
            result = {}
            accs = [core.account(cfg, a.account)] if a.account else core.accounts(cfg)
            rights = core.load_rights()
            for acc in accs:
                if clouds.is_cloud_account(acc) or not core.logged_in(core.load_tokens(acc["id"])):
                    continue
                cl = core.StellantisClient(cfg, acc["id"])
                vins = [v["vin"] for v in cl.vehicles()]
                rights = cl.refresh_rights(vins, rights, force=a.param == "force")
                for vin in vins:
                    result[vin] = dict(core.rights_summary(rights.get(vin)), account=acc["id"],
                                       name=core.vehicle_name(cfg, vin))
            out({"ok": True, "rights": result})
        if a.action == "sms-request":
            cid = core.StellantisClient(cfg, a.account).request_sms()
            out({"ok": True, "customer_id": core.mask(cid, 6)})
        if a.action == "otp-activate":
            sec = read_secret_input()
            core.StellantisClient(cfg, a.account).activate_otp(sec.get("sms") or a.sms, sec.get("pin") or a.pin)
            cfg = core.load_config()
            cfg["remote_commands"] = True
            core.save_config(cfg)
            out({"ok": True})
        if a.action == "otp-install":
            out({"ok": True, "source": core.install_otp()})
        if a.action == "otp-check":
            ok, msg = core.otp_status()
            out({"ok": ok, "source": msg} if ok else {"ok": False, "error": msg}, 0 if ok else 1)
        if a.action == "info":
            acc_id = core.account(cfg, a.account)["id"]
            tok = core.load_tokens(acc_id)
            otp_ok, otp_msg = core.otp_status()
            out({"ok": True,
                 "logged_in": core.logged_in(tok),
                 "login_expired": core.oauth_expired(tok),
                 "oauth_expires": (tok.get("oauth") or {}).get("expires_at"),
                 "customer_id": bool(tok.get("customer_id")),
                 "otp_installed": otp_ok,
                 "otp_message": otp_msg,
                 "otp_activated": os.path.exists(core.otp_file(acc_id)), "account": acc_id,
                 "mqtt_token": bool((tok.get("mqtt") or {}).get("refresh_token")),
                 "otp_used_24h": core.otp_usage(tok)["used"], "otp": core.otp_usage(tok),
                 "mqtt_refresh_expires": (tok.get("mqtt") or {}).get("refresh_expires_at")})
        if a.action == "setup-check":
            import setupcheck
            out(setupcheck.check(cfg))
        if a.action == "diagnose":
            import diagnose
            out(diagnose.create(cfg))
        if a.action == "outages":
            import outages
            out(outages.report((core.read_json(core.STATE_FILE, {}) or {}).get("outage")))
        if a.action == "deferred-clear":
            core.write_json(os.path.join(core.SPOOL_DIR, "%d_clear.json" % (time.time() * 1000)),
                            {"cmd": "deferred_clear", "ts": core.now_ts()})
            out({"ok": True})
        if a.action == "notify-test" and a.param == "server":
            import notify
            notify.send("Stellantis Vehicles: Test – so meldet sich das Plugin, wenn Stellantis offline oder wieder "
                        "verfügbar ist.", error=False, name="test")
            out({"ok": True})
        if a.action == "notify-test":
            core.write_json(os.path.join(core.SPOOL_DIR, "%d_test.json" % (time.time() * 1000)),
                            {"cmd": "login_test", "ts": core.now_ts()})
            import notify
            notify.send("Stellantis Vehicles: Test – so meldet sich das Plugin, wenn die Anmeldung abgelaufen ist.",
                        error=False, name="test")
            out({"ok": True})
        if a.action == "command":
            if not a.cmd:
                raise core.StellantisError("--cmd fehlt")
            if a.cmd == "set_charge_limit":
                core.write_json(os.path.join(core.SPOOL_DIR, "%d_limit.json" % (time.time() * 1000)),
                                {"vin": a.vin, "cmd": a.cmd, "param": a.param, "ts": core.now_ts()})
                out({"ok": True})
            out({"ok": True, "queued": core.queue_command(a.vin, a.cmd, a.param, "web")})
        if a.action == "template":
            state = core.read_json(core.STATE_FILE, {}) or {}
            all_vins = [v["vin"] for v in state.get("vehicles") or []]
            vins = all_vins
            if a.vin:
                sel = core.resolve_vehicle(cfg, a.vin, all_vins) or a.vin
                vins = [sel]
            name, mime, content = templates.build(a.type, cfg, vins, a.lbhost, a.lbip, a.folder, all_vins or vins)
            out({"ok": True, "filename": name, "mimetype": mime, "content": content})
        if a.action == "geocode-test":
            state = core.read_json(core.STATE_FILE, {}) or {}
            vins = [v["vin"] for v in state.get("vehicles") or []]
            vin = core.resolve_vehicle(cfg, a.vin, vins) if a.vin else (vins[0] if vins else None)
            vals = (state.get("values") or {}).get(vin) or {}
            if vals.get("latitude") is None or vals.get("longitude") is None:
                raise core.StellantisError("Keine Position vorhanden – erst Fahrzeugdaten abrufen lassen")
            g = core.Geocoder(cfg, (clouds.client(cfg, cloud_acc["id"]) if cloud_acc else core.StellantisClient(cfg, a.account)).app.get("locale", "de").split("-")[0])
            res = g.diagnose(float(vals["latitude"]), float(vals["longitude"]))
            res["vin"] = vin
            res["current"] = {k: vals.get(k) for k in core.ADDRESS_KEYS}
            # make the daemon look the address up again at the next poll
            core.write_json(os.path.join(core.DATADIR, "geocode_reset.json"), {"ts": core.now_ts()})
            out(dict(res, ok=True))
        if a.action == "places":
            # configured places, learned suggestions and current vehicle positions for the 'Orte' tab
            state = core.read_json(core.STATE_FILE, {}) or {}
            learned = (core.read_json(core.PLACES_LEARN_FILE, {}) or {}).get("clusters") or []
            vehicles = []
            for v in state.get("vehicles") or []:
                vals = (state.get("values") or {}).get(v["vin"]) or {}
                vehicles.append({"vin": v["vin"], "name": v.get("name") or v["vin"], "lat": vals.get("latitude"),
                                 "lon": vals.get("longitude"), "place": vals.get("place"),
                                 "address": vals.get("address")})
            out({"ok": True, "places": cfg.get("places") or [], "types": core.PLACE_TYPES,
                 "outputs": {o["id"]: {"at": o["key_at"], "dist": o["key_dist"]} for o in core.place_outputs(cfg)},
                 "topic": cfg.get("topic") or "stellantis",
                 "learning": cfg.get("places_learning", True), "learned_count": len(learned),
                 "suggestions": core.place_suggestions(cfg, learned), "vehicles": vehicles})
        if a.action == "geocode-search":
            sec = read_secret_input()          # the address comes via stdin as well (no shell quoting issues)
            query = sec.get("q") or a.param or ""
            g = core.Geocoder(cfg, (clouds.client(cfg, cloud_acc["id"]) if cloud_acc else core.StellantisClient(cfg, a.account)).app.get("locale", "de").split("-")[0])
            out({"ok": True, "results": g.search(query, sec.get("countrycodes") or "")})
        if a.action == "ha-sync":
            st = ha_sync.sync(cfg.get("ha_sync_channel", "stable"), force=(a.param == "force"))
            out(dict(st, ok=True))
        if a.action == "ha-sync-status":
            st = ha_sync.status()
            try:
                app = brands.app_config(cfg.get("brand"), cfg.get("country"))
            except ValueError:
                app = {}
            out(dict(st, ok=True, source=app.get("source", "builtin"),
                     overrides=core.read_json(ha_sync.OVERRIDES_FILE, {}) or {}))
        if a.action == "places-reset":
            core.write_json(os.path.join(core.DATADIR, "places_reset.json"), {"ts": core.now_ts()})
            try:
                os.remove(core.PLACES_LEARN_FILE)
            except OSError:
                pass
            out({"ok": True})
        if a.action == "udp-check":
            import udpports
            q = json.loads(a.param) if a.param else {}
            res = udpports.check(cfg, q.get("port"), q.get("cmd_port"), q.get("ms"), bool(q.get("refresh")))
            out(dict(res, sent=(core.read_json(core.STATE_FILE, {}) or {}).get("udp") or {}))
        if a.action == "udp-all":
            out(udp_send_all(cfg))
        if a.action == "miniservers":
            out({"ok": True, "miniservers": core.miniservers()})
        if a.action in ("logout", "account-delete-files"):
            # logout of one account: delete its tokens, OTP device and stored credentials
            acc_id = a.account or core.accounts(cfg)[0]["id"]
            for f in (core.token_file(acc_id), core.otp_file(acc_id), core.credentials_file(acc_id),
                      core.lock_file(acc_id)):
                if os.path.exists(f):
                    os.remove(f)
            if a.action == "logout" and not any(os.path.exists(core.otp_file(x["id"])) or clouds.has_pin(x["id"])
                                                for x in core.accounts(cfg)):
                cfg["remote_commands"] = False
                core.save_config(cfg)
            out({"ok": True, "account": acc_id})
        if a.action == "backup":
            import backup
            name, data = backup.create(a.type or "config")
            os.makedirs(backup.BACKUP_DIR, exist_ok=True)
            path = os.path.join(backup.BACKUP_DIR, "download_" + name)
            with open(path, "wb") as fh:
                fh.write(data)
            out({"ok": True, "name": name, "path": path, "size": len(data)})
        if a.action == "backups":
            import backup
            out({"ok": True, "backups": backup.list_backups(), "target": backup.target_info(cfg)})
        if a.action == "backup-path":
            import backup
            out({"ok": True, "path": backup.target_backup_path(cfg, a.param) if a.src == "target"
                 else backup.backup_path(a.param)})
        if a.action == "backup-targets":
            import backup
            out({"ok": True, "targets": backup.list_storages(), "storage_dir": backup.STORAGE_DIR})
        if a.action == "backup-target-test":
            import backup
            out(dict(backup.test_target(a.param), ok=True))
        if a.action == "backup-target-now":
            import backup
            out({"ok": True, "file": backup.target_now(cfg, a.type or None), "path": cfg.get("backup_target")})
        if a.action == "restore":
            import backup
            if a.src == "target":
                path = backup.target_backup_path(cfg, a.param)
            else:
                path = a.param if a.param and os.path.isabs(a.param) else backup.backup_path(a.param)
            res = backup.restore(path, a.type or "all")
            out({"ok": True, "restored": len(res["restored"]), "kind": res["manifest"].get("kind"),
                 "created": res["manifest"].get("created")})
        if a.action == "backup-inspect":
            import backup
            m = backup.inspect(a.param)
            m.pop("entries", None)
            out(dict(m, ok=True))
        if a.action in ("logbook", "logbook-xlsx"):
            import logbook
            sec = read_secret_input()          # filter: {"from": "YYYY-MM-DD", "to": "...", "vin": "..."}
            start_ts = logbook.parse_day(sec.get("from"))
            end_ts = logbook.parse_day(sec.get("to"), end=True)
            vin = None
            if sec.get("vin"):
                state = core.read_json(core.STATE_FILE, {}) or {}
                vins = [v["vin"] for v in state.get("vehicles") or []]
                vin = core.resolve_vehicle(cfg, sec["vin"], vins) or sec["vin"]
            trips = logbook.query(start_ts, end_ts, vin)
            if a.action == "logbook":
                total = round(sum(t.get("distance_km") or 0 for t in trips), 1)
                out({"ok": True, "trips": trips, "total_km": total, "purposes": logbook.PURPOSES,
                     "count": len(trips)})
            period = "%s – %s" % (time.strftime("%d.%m.%Y", time.localtime(start_ts)) if start_ts else "Anfang",
                                  time.strftime("%d.%m.%Y", time.localtime(end_ts)) if end_ts else "heute")
            title = "Fahrtenbuch" + (" – %s" % core.vehicle_name(cfg, vin) if vin else "")
            data = logbook.export_xlsx(trips, title, period)
            os.makedirs(os.path.join(core.DATADIR, "backups"), exist_ok=True)
            name = "Fahrtenbuch_%s_%s.xlsx" % (sec.get("from") or "Anfang", sec.get("to") or time.strftime("%Y-%m-%d"))
            path = os.path.join(core.DATADIR, "backups", "download_" + name)
            with open(path, "wb") as fh:
                fh.write(data)
            out({"ok": True, "path": path, "name": name, "count": len(trips)})
        if a.action == "charges":
            import logbook
            sec = read_secret_input()
            lst = charges.query(logbook.parse_day(sec.get("from")), logbook.parse_day(sec.get("to"), end=True),
                                sec.get("vin") or None)
            out({"ok": True, "charges": lst, "total_kwh": round(sum(c.get("kwh") or 0 for c in lst), 1)})
        if a.action == "logbook-route":
            import logbook
            sec = read_secret_input()          # {"from": "YYYY-MM-DDTHH:MM", "to": "...", "vin": "..."}
            vin = None
            if sec.get("vin"):
                state = core.read_json(core.STATE_FILE, {}) or {}
                vins = [v["vin"] for v in state.get("vehicles") or []]
                vin = core.resolve_vehicle(cfg, sec["vin"], vins) or sec["vin"]
            out(dict(logbook.route(logbook.parse_dt(sec.get("from")), logbook.parse_dt(sec.get("to"), end=True), vin),
                     ok=True))
        if a.action == "logbook-trip":
            import logbook
            t = next((x for x in logbook.query(with_points=True) if x.get("id") == a.param), None)
            if not t:
                raise core.StellantisError("Fahrt nicht gefunden")
            out({"ok": True, "trip": t})
        if a.action == "logbook-update":
            import logbook
            sec = read_secret_input()
            out({"ok": True, "trip": logbook.update_trip(a.param, sec.get("purpose"), sec.get("note"))})
        if a.action == "logbook-delete":
            import logbook
            logbook.delete_trip(a.param)
            out({"ok": True})
        if a.action == "accounts":
            # all accounts with login / remote state for the web UI
            res = []
            for acc in core.accounts(cfg):
                if clouds.is_cloud_account(acc):
                    ci = clouds.info(acc["id"])
                    res.append(dict(acc, logged_in=ci["logged_in"], login_expired=ci["login_expired"],
                                    otp_activated=ci["pin"], cloud=clouds.cloud_of(acc),
                                    label=clouds.CLOUD_BRANDS[acc["brand"]]["label"]))
                    continue
                tok = core.load_tokens(acc["id"])
                res.append(dict(acc, logged_in=core.logged_in(tok), login_expired=core.oauth_expired(tok),
                                otp_activated=os.path.exists(core.otp_file(acc["id"])),
                                label=brands.BRANDS.get(acc["brand"], {}).get("label", acc["brand"])))
            out({"ok": True, "accounts": res, "brands": dict(brands.catalog(), **clouds.catalog())})
        out({"ok": False, "error": "Unbekannte Aktion %s" % a.action}, 2)
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        LOG.error("%s: %s", a.action, e)
        out({"ok": False, "error": str(e)}, 1)


if __name__ == "__main__":
    main()
