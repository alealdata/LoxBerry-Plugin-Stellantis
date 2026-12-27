# -*- coding: utf-8 -*-
"""Which UDP ports are in use - finds a free one and warns about ports used twice.

Sources:
- fixed ports of the Loxone Miniserver
- LoxBerry MQTT Gateway (to the Miniserver, UDP-In on the LoxBerry)
- config files of the other installed plugins: keys containing "udp" and "port"
- virtual UDP inputs / UDP outputs of the Loxone project stored on the Miniserver (read only; only names
  and ports are kept, the project itself is never stored; the Miniserver user needs full access)
- UDP sockets open on this LoxBerry (/proc/net/udp), for the command port
"""
import html
import io
import os
import re
import socket
import struct
import time
import zipfile
import zlib

import requests

import stellantis_core as core

MINISERVER_PORTS = {7070: "Loxone Config", 7071: "Loxone Config", 7090: "Loxone-intern", 7091: "Loxone-intern",
                    7700: "Loxone-intern", 7777: "Loxone Link/Air"}
PLUGIN_NAMES = {"shellymgr": "Shelly Manager", "awtrixng": "AWTRIX Manager", "liveact": "Live Activities",
                "abfall": "Abfallkalender", "abfallkalender": "Abfallkalender", "upsbridge": "USV-Bridge",
                "strommanager": "Strommanager", "knxd": "KNXd", "weather4lox": "Weather4Lox",
                "pvsolcast_ng": "PV Solcast NG"}
PROJECT_FILE = os.path.join(core.DATADIR, "udp_projects.json")
PROJECT = "Loxone-Projekt"
MAX_PROJECT = 80 * 1024 * 1024
DENIED_WAIT = 86400          # login refused: automatic retry after a day ...
DENIED_MIN = 900             # ... and by button after 15 minutes (too many refusals lock the LoxBerry out)


class ProjectError(Exception):
    pass


class Denied(ProjectError):
    pass


def port_of(v):
    try:
        p = int(str(v).strip())
    except (TypeError, ValueError):
        return 0
    return p if 0 < p < 65536 else 0


def resolve(host):
    if not host or str(host).isdigit():
        return ""
    try:
        return socket.gethostbyname(host)
    except (OSError, UnicodeError):
        return ""


# ---------------------------------------------------------------- config files
def _scan_json(obj, path=""):
    """(key path, port) for keys containing udp + port, or port keys inside an udp object"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            kp = "%s.%s" % (path, k) if path else str(k)
            if isinstance(v, (dict, list)):
                yield from _scan_json(v, kp)
            elif "udp" in kp.lower() and "port" in str(k).lower() and port_of(v):
                yield kp, port_of(v)
    elif isinstance(obj, list):
        for i, v in enumerate(obj[:500]):
            yield from _scan_json(v, "%s[%d]" % (path, i))


_KV = re.compile(r"^\s*([\w.\-]*udp[\w.\-]*port[\w.\-]*|[\w.\-]*port[\w.\-]*udp[\w.\-]*)\s*[=:]\s*\"?(\d{1,5})\"?\s*$",
                 re.I | re.M)


def _installed(lbhome):
    """folders of the installed plugins; None if the database is not readable (then all folders count)"""
    db = core.read_json(os.path.join(lbhome, "data", "system", "plugindatabase.json")) or {}
    plugins = db.get("plugins") if isinstance(db, dict) else None
    if not isinstance(plugins, dict):
        return None
    return {p.get("folder") for p in plugins.values() if isinstance(p, dict)} or None


def known_ports(lbhome, own_folder):
    """[{"port", "ms": IP or "" (any), "side": "miniserver"|"loxberry"|"ref", "source", "what"}]"""
    out = []

    def add(port, source, what, ms="", side="miniserver"):
        entry = {"port": port_of(port), "ms": ms, "side": side, "source": source, "what": what}
        if entry["port"] and entry not in out:
            out.append(entry)

    for p, what in MINISERVER_PORTS.items():
        add(p, "Miniserver", what)
    sysdir = os.path.join(lbhome, "config", "system")
    gw = (core.read_json(os.path.join(sysdir, "mqttgateway.json")) or {}).get("Main") or {}
    gwport = port_of(gw.get("udpport")) or 11883
    add(gwport, "MQTT Gateway", "Werte an den Miniserver")
    mqtt = (core.read_json(os.path.join(sysdir, "general.json")) or {}).get("Mqtt") or {}
    add(port_of(mqtt.get("Udpinport")) or port_of(gw.get("udpinport")) or 11884, "MQTT Gateway",
        "UDP-Eingang am LoxBerry", side="loxberry")

    cfgroot = os.path.join(lbhome, "config", "plugins")
    installed = _installed(lbhome)
    try:
        folders = sorted(os.listdir(cfgroot))
    except OSError:
        folders = []
    for folder in folders:
        base = os.path.join(cfgroot, folder)
        if folder == own_folder or folder.startswith(".") or not os.path.isdir(base) \
                or (installed is not None and folder not in installed):
            continue
        name = PLUGIN_NAMES.get(folder, "Plugin " + folder)
        if folder == "shellymgr":            # devices sending on their own: {"device": "ip:port"}
            targets = core.read_json(os.path.join(lbhome, "data", "plugins", folder, "udp_ports.json"))
            for dev, dst in (targets if isinstance(targets, dict) else {}).items():
                m = re.fullmatch(r"(?:udp://)?([^:/]+):(\d+)/?", str(dst or ""))
                if m:
                    add(m.group(2), name, "Shelly %s" % dev, ms=m.group(1))
        for dirpath, _dirs, files in os.walk(base):
            if dirpath.count(os.sep) - base.count(os.sep) > 2:
                continue
            for fn in files:
                path, low = os.path.join(dirpath, fn), fn.lower()
                try:
                    if os.path.getsize(path) > 512 * 1024:
                        continue
                    if low.endswith(".json"):
                        found = list(_scan_json(core.read_json(path) or {}))
                    elif low.endswith((".cfg", ".ini", ".conf", ".txt")) or "." not in fn:
                        with open(path, encoding="utf-8", errors="replace") as f:
                            found = [(k, port_of(v)) for k, v in _KV.findall(f.read())]
                    else:
                        continue
                except OSError:
                    continue
                for key, p in found:
                    kl = key.lower()
                    if "loxone_ports" in kl:       # Shelly Manager: a copy of the Loxone project
                        continue
                    side = "loxberry" if any(w in kl for w in ("cmd", "in_port", "inport", "listen", "receive", "local")) \
                        else "miniserver"
                    if "mqtt" in kl and p == gwport:
                        side = "ref"               # only names the port of the gateway, sends nothing itself
                    add(p, name, "%s (%s)" % (key, os.path.relpath(path, base).replace(os.sep, "/")), side=side)
    return out


# ---------------------------------------------------------------- Loxone project
def _get(ms, path, timeout=8):
    try:
        # no redirects: the login must not travel to another address
        r = requests.get(ms["base"] + path, auth=(ms["user"], ms["password"]), timeout=timeout,
                         verify=ms["verify"], allow_redirects=False)
    except requests.exceptions.RequestException as e:
        raise ProjectError("Miniserver nicht erreichbar (%s)" % type(e).__name__) from None
    if r.status_code in (401, 403):
        raise Denied("Der Miniserver-Benutzer des LoxBerry darf das Projekt nicht lesen (braucht Vollzugriff)")
    if r.status_code != 200:
        raise ProjectError("Miniserver: HTTP %s" % r.status_code)
    return r.content


def unpack(raw):
    """LoxCC (header with sizes and checksum, then one LZ4 block) -> bytes"""
    try:
        magic, size, full, crc = struct.unpack("<LLLL", raw[:16])
        if magic != 0xAABBCCEE or full > MAX_PROJECT:
            raise ValueError
        data, res, i = raw[16:16 + size], bytearray(), 0

        def length(n, i):
            if n == 15:
                while True:
                    n += data[i]
                    i += 1
                    if data[i - 1] != 255:
                        break
            return n, i

        while i < len(data):
            token = data[i]
            n, i = length(token >> 4, i + 1)
            res += data[i:i + n]
            i += n
            if i >= len(data):
                break
            back = data[i] | data[i + 1] << 8
            n, i = length(token & 15, i + 2)
            n += 4
            if not back or back > len(res) or len(res) + n > full:
                raise ValueError
            start = len(res) - back
            res += res[start:start + n] if back >= n else (res[start:] * (n // back + 1))[:n]
    except (struct.error, IndexError, ValueError):
        raise ProjectError("Das Loxone-Projekt ist nicht lesbar") from None
    if zlib.crc32(res) != crc:
        raise ProjectError("Das Loxone-Projekt ist nicht lesbar (Prüfsumme)")
    return bytes(res)


def project_ports(xml):
    """-> {"in": [[port, name]], "out": [[address, port]]}"""
    ins, outs = set(), set()
    for tag in re.findall(r'<C Type="VirtualUdpIn"[^>]*>', xml):
        a = {k: html.unescape(v) for k, v in re.findall(r'(\w+)="([^"]*)"', tag)}
        if port_of(a.get("Port")):
            ins.add((port_of(a["Port"]), a.get("Title") or a.get("IName") or "ohne Namen"))
    for host, port in re.findall(r"/dev/udp/([^/\"\s]{1,80})/(\d{1,5})", xml):
        if port_of(port):
            outs.add((host, port_of(port)))
    return {"in": [list(x) for x in sorted(ins)], "out": [list(x) for x in sorted(outs)]}


def read_project(ms, old):
    """The project is only fetched when a newer one was saved."""
    listing = _get(ms, "/dev/fslist/prog").decode("utf-8", "replace")
    found = {m.group(0): m.group(1) for m in re.finditer(r"\bsps_\d+_(\d{14})\.zip\b", listing, re.I)}
    if not found:
        raise ProjectError("Kein Loxone-Projekt auf dem Miniserver gefunden")
    name = max(found, key=found.get)
    if old.get("file") == name:
        return old
    try:
        with zipfile.ZipFile(io.BytesIO(_get(ms, "/dev/fsget/prog/" + name, 60))) as z:
            f = next(i for i in z.infolist() if i.filename.lower() == "sps0.loxcc")
            if f.file_size > MAX_PROJECT:
                raise ValueError
            raw = z.read(f)
    except (zipfile.BadZipFile, StopIteration, ValueError):
        raise ProjectError("Das Loxone-Projekt ist nicht lesbar") from None
    return dict(project_ports(unpack(raw).decode("utf-8", "replace")), file=name)


def projects(refresh=False, now=None, read=read_project):
    """Projects of all LoxBerry Miniservers -> ({IP: ports}, [state for the page])"""
    now = now or time.time()
    book = core.read_json(PROJECT_FILE, {}) or {}
    new, by_ip, info = {}, {}, []
    for nr, m in core.miniservers().items():
        if not m["ip"]:                      # empty entry in LoxBerry
            continue
        e = book.get(nr) or {}
        if e.get("ip") != m["ip"]:
            e = {"ip": m["ip"]}
        wait = (DENIED_MIN if refresh else DENIED_WAIT) if e.get("denied") else (0 if refresh else 60)
        if not 0 <= now - (e.get("ts") or 0) < wait:
            ms = core.miniserver_http(nr)
            try:
                if not ms:
                    raise ProjectError("keine Adresse in LoxBerry eingetragen")
                e = dict(read(ms, e), ip=m["ip"], ts=now, error="", denied=False)
            except ProjectError as x:
                e = dict(e, ts=now, error=str(x), denied=isinstance(x, Denied))
        new[nr] = e
        if e.get("file"):
            by_ip[resolve(core.resolve_miniserver_ip(nr)) or m["ip"]] = e
        info.append({"name": m["name"], "file": e.get("file") or "", "inputs": len(e.get("in") or []),
                     "error": e.get("error") or ""})
    if new != book:
        core.write_json(PROJECT_FILE, new)
    return by_ip, info


# ---------------------------------------------------------------- check
def is_own_input(k):
    """virtual UDP input made from this plugin's template"""
    w = k["what"].lower()
    return k["source"] == PROJECT and "stellantis" in w and "mqtt" not in w


def open_ports(paths=("/proc/net/udp", "/proc/net/udp6")):
    """{port: number of sockets bound on this LoxBerry}"""
    res = {}
    for path in paths:
        try:
            with open(path) as f:
                rows = f.read().splitlines()[1:]
        except OSError:
            continue
        for row in rows:
            try:
                p = int(row.split()[1].rsplit(":", 1)[1], 16)
            except (IndexError, ValueError):
                continue
            res[p] = res.get(p, 0) + 1
    return res


def _free(start, used):
    return next((p for p in range(start, 7999) if p not in used), 0)


def check(cfg, port=None, cmd_port=None, ms=None, refresh=False, lbhome=None, opened=None, read=read_project):
    """State of both ports (values -> Miniserver, commands -> LoxBerry) and free suggestions."""
    port = port_of(port) or port_of(cfg.get("udp_port"))
    cmd_port = port_of(cmd_port) or port_of(cfg.get("udp_cmd_port"))
    host = core.resolve_miniserver_ip(ms or cfg.get("udp_ms", "1"))
    ip = resolve(host)
    known = known_ports(lbhome or core.LBHOME, core.PLUGIN_FOLDER)
    by_ip, info = projects(refresh, read=read)
    for addr, p in by_ip.items():
        known += [{"port": n, "ms": addr, "side": "miniserver", "source": PROJECT, "what": "UDP-Eingang „%s“" % name}
                  for n, name in p.get("in") or []]
        known += [{"port": n, "ms": h, "side": "ref", "source": PROJECT, "what": "UDP-Ausgang an %s" % h}
                  for h, n in p.get("out") or []]

    def here(k):
        return k["side"] == "miniserver" and (not k["ms"] or not ip or k["ms"] == ip)

    own = sorted({k["port"] for k in known if is_own_input(k) and here(k)})
    foreign = [k for k in known if here(k) and not is_own_input(k)]
    conflicts = [k for k in foreign if k["port"] == port]
    used = {k["port"] for k in known if not is_own_input(k)}

    opened = open_ports() if opened is None else opened
    listening = bool(cfg.get("udp_cmd_enabled")) and port_of(cfg.get("udp_cmd_port")) == cmd_port
    cmd_conflicts = [k for k in known if k["side"] == "loxberry" and k["port"] == cmd_port]
    if not cmd_conflicts and opened.get(cmd_port, 0) > (1 if listening else 0):
        cmd_conflicts = [{"port": cmd_port, "ms": "", "side": "loxberry", "source": "LoxBerry",
                          "what": "ein anderes Programm hört bereits auf diesem Port"}]
    # an input from our template that nobody else sends to is the best choice
    suggest = next((p for p in own if p not in used), 0) or _free(7050, used | {cmd_port})
    return {"ok": True, "port": port, "cmd_port": cmd_port, "host": host, "ip": ip,
            "conflicts": conflicts, "cmd_conflicts": cmd_conflicts, "own_inputs": own,
            "suggest": suggest, "cmd_suggest": _free(7051, used | set(opened) | {port, suggest}),
            "free": _free(7050, {k["port"] for k in known} | {port, cmd_port}), "projects": info, "known": sorted(known, key=lambda k: (k["port"], k["source"], k["what"]))}
