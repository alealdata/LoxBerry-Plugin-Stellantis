# -*- coding: utf-8 -*-
"""Backup and restore of the plugin settings.

Two kinds:
  config  - settings only (stellantis.json incl. accounts, vehicles, places, keys; MQTT subscriptions)
  full    - additionally logins/tokens, OTP devices, stored credentials, learned places, address cache,
            HA-sync state  -> contains secrets, keep the file safe!
A config backup is created automatically once a day (DATADIR/backups, the last 14 are kept).
"""

import datetime as dt
import io
import json
import logging
import os
import re
import time
import zipfile

import stellantis_core as core

LOG = logging.getLogger("stellantis")

BACKUP_DIR = os.path.join(core.DATADIR, "backups")
KEEP_AUTO = 14
FORMAT = 1

CONFIG_FILES = ("stellantis.json", "mqtt_subscriptions.cfg")
# data files of a full backup (patterns relative to DATADIR)
DATA_PATTERNS = (r"tokens(_[a-z0-9]+)?\.json", r"otp(_[a-z0-9]+)?\.pickle", r"credentials(_[a-z0-9]+)?\.json",
                 r"places_learn\.json", r"geocode\.json", r"ha_sync/(configs|status|overrides)\.json",
                 r"logbook\.jsonl", r"logbook_points/\d{4}-\d{2}\.jsonl", r"charges\.jsonl", r"outages\.json")
SECRET_PATTERNS = (r"tokens", r"otp", r"credentials")
# data without secrets that also belongs into the (daily) settings backup
PUBLIC_PATTERNS = (r"logbook\.jsonl", r"logbook_points/\d{4}-\d{2}\.jsonl", r"charges\.jsonl")


def _is_public(rel):
    return any(re.fullmatch(p, rel) for p in PUBLIC_PATTERNS)


def _data_files():
    out = []
    for root, _dirs, files in os.walk(core.DATADIR):
        rel_root = os.path.relpath(root, core.DATADIR).replace("\\", "/")
        if rel_root.startswith(("backups", "queue", "otp")) and rel_root != ".":
            continue
        for f in files:
            rel = f if rel_root == "." else rel_root + "/" + f
            if any(re.fullmatch(p, rel) for p in DATA_PATTERNS):
                out.append(rel)
    return sorted(out)


def create(kind="config"):
    """Return (filename, zip bytes)."""
    if kind not in ("config", "full"):
        raise core.StellantisError("Unbekannte Backup-Art: %s" % kind)
    cfg = core.load_config()
    buf = io.BytesIO()
    files = []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in CONFIG_FILES:
            p = os.path.join(core.CONFIGDIR, f)
            if os.path.exists(p):
                z.write(p, "config/" + f)
                files.append("config/" + f)
        for rel in [r for r in _data_files() if kind == "full" or _is_public(r)]:
            z.write(os.path.join(core.DATADIR, rel), "data/" + rel)
            files.append("data/" + rel)
        manifest = {"format": FORMAT, "plugin": "loxberry-stellantis", "kind": kind,
                    "created": dt.datetime.now().isoformat(timespec="seconds"),
                    "accounts": [{"id": a["id"], "brand": a["brand"], "country": a["country"]}
                                 for a in core.accounts(cfg)],
                    "vehicles": len(cfg.get("vehicles") or {}), "places": len(cfg.get("places") or []),
                    "files": files}
        z.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
    name = "stellantis_backup_%s_%s.zip" % (kind, time.strftime("%Y%m%d_%H%M%S"))
    return name, buf.getvalue()


def inspect(path):
    """Validate a backup file and return its manifest."""
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as e:
        raise core.StellantisError("Keine gültige Backup-Datei (%s)" % e)
    with z:
        names = z.namelist()
        if "manifest.json" not in names or "config/stellantis.json" not in names:
            raise core.StellantisError("Keine Backup-Datei dieses Plugins (manifest/stellantis.json fehlt)")
        try:
            manifest = json.loads(z.read("manifest.json").decode("utf-8"))
            cfg = json.loads(z.read("config/stellantis.json").decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as e:
            raise core.StellantisError("Backup beschädigt: %s" % e)
        if manifest.get("plugin") != "loxberry-stellantis" or not isinstance(cfg, dict):
            raise core.StellantisError("Backup gehört nicht zu diesem Plugin")
        for n in names:
            if n.startswith("/") or ".." in n.split("/") or "\\" in n:
                raise core.StellantisError("Ungültiger Pfad im Backup: %s" % n)
        manifest["entries"] = names
    return manifest


def restore(path, what="all"):
    """Restore a backup. what = all | config (only settings, keeps the current logins)."""
    manifest = inspect(path)
    restored = []
    with zipfile.ZipFile(path) as z:
        for n in z.namelist():
            if n.startswith("config/"):
                f = n[len("config/"):]
                if f not in CONFIG_FILES:
                    continue
                target = os.path.join(core.CONFIGDIR, f)
            elif n.startswith("data/") and (what == "all" or _is_public(n[len("data/"):])):
                rel = n[len("data/"):]
                if not any(re.fullmatch(p, rel) for p in DATA_PATTERNS):
                    continue
                target = os.path.join(core.DATADIR, *rel.split("/"))
            else:
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            tmp = target + ".restore.tmp"
            with open(tmp, "wb") as fh:
                fh.write(z.read(n))
            os.replace(tmp, target)
            if any(s in n for s in SECRET_PATTERNS):
                try:
                    os.chmod(target, 0o600)
                except OSError:
                    pass
            restored.append(n)
    LOG.info("Backup wiederhergestellt (%s, %d Dateien, erstellt %s)", manifest.get("kind"), len(restored),
             manifest.get("created"))
    return {"restored": restored, "manifest": manifest}


def cleanup_downloads(max_age=3600):
    """Remove temporary download files (backup / Fahrtenbuch export) left over by cancelled downloads."""
    removed = 0
    try:
        names = os.listdir(BACKUP_DIR)
    except OSError:
        return 0
    for f in names:
        p = os.path.join(BACKUP_DIR, f)
        if (f.startswith("download_") or f.endswith(".tmp")) and time.time() - os.path.getmtime(p) > max_age:
            try:
                os.remove(p)
                removed += 1
            except OSError:
                pass
    return removed


def auto_backup():
    """Daily config backup; keeps the last KEEP_AUTO files. Called hourly by the daemon."""
    os.makedirs(BACKUP_DIR, exist_ok=True)
    cleanup_downloads()
    today = time.strftime("%Y%m%d")
    if any(f.startswith("auto_config_%s" % today) for f in os.listdir(BACKUP_DIR)):
        return None
    name, data = create("config")
    path = os.path.join(BACKUP_DIR, "auto_config_%s.zip" % today)
    with open(path + ".tmp", "wb") as fh:
        fh.write(data)
    os.replace(path + ".tmp", path)
    autos = sorted(f for f in os.listdir(BACKUP_DIR) if f.startswith("auto_config_") and f.endswith(".zip"))
    for old in autos[:-KEEP_AUTO]:
        try:
            os.remove(os.path.join(BACKUP_DIR, old))
        except OSError:
            pass
    LOG.info("Automatisches Einstellungs-Backup erstellt: %s", os.path.basename(path))
    return path


def auto_all(cfg):
    """Hourly from the daemon: local daily backup + daily copy to the backup target (PC/NAS)."""
    try:
        auto_backup()
    finally:
        auto_target(cfg)


# --------------------------------------------------------------------------
# Backup target on a PC / NAS (LoxBerry network share), USB stick or any other folder
# --------------------------------------------------------------------------
TARGET_NAME_RE = r"stellantis_backup_(config|full)_\d{8}_\d{6}\.zip"
TARGET_STATUS_FILE = os.path.join(BACKUP_DIR, "target_status.json")
STORAGE_DIR = os.path.join(core.LBHOME, "system", "storage")       # LoxBerry: smb/<server>/<share>, usb/<device>
EXTERNAL_ROOTS = ("/media/", "/mnt/")


def _mount_point(path):
    p = os.path.abspath(path)
    while not os.path.ismount(p):
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    return p


def _is_external_location(path):
    p = os.path.abspath(path).replace("\\", "/") + "/"
    storage = os.path.abspath(STORAGE_DIR).replace("\\", "/") + "/"
    return p.startswith(storage) or p.startswith(EXTERNAL_ROOTS)


def validate_target(path):
    """Check a backup target folder. Returns (normalised path, info text); raises StellantisError."""
    path = (path or "").strip()
    if not path:
        raise core.StellantisError("Kein Pfad angegeben")
    if not os.path.isabs(path) or ".." in path.replace("\\", "/").split("/"):
        raise core.StellantisError("Bitte einen absoluten Pfad ohne „..“ angeben, z. B. "
                                   "%s/smb/192.168.1.10/Backup" % STORAGE_DIR)
    path = os.path.normpath(path)
    if not os.path.isdir(path):
        raise core.StellantisError("Ordner nicht gefunden: %s – Freigabe eingehängt bzw. Ordner vorhanden?" % path)
    mount = _mount_point(path)
    if _is_external_location(path) and mount in ("/", os.path.abspath(os.sep)):
        # an unmounted share / USB stick: the empty mount point lives on the SD card -> never write there
        raise core.StellantisError("%s ist keine eingehängte Freigabe bzw. kein eingesteckter Datenträger "
                                   "(liegt auf der SD-Karte)" % path)
    for own in (core.DATADIR, core.CONFIGDIR):
        if os.path.abspath(path).startswith(os.path.abspath(own)):
            raise core.StellantisError("Der Plugin-Ordner selbst ist kein sinnvolles Sicherungsziel")
    if not os.access(path, os.W_OK):
        raise core.StellantisError("Keine Schreibrechte für %s (Benutzer loxberry)" % path)
    info = "Netzwerkfreigabe/Datenträger" if mount not in ("/", os.path.abspath(os.sep)) else "lokaler Ordner"
    return path, "%s, eingehängt unter %s" % (info, mount)


def test_target(path):
    """Validate and really write + delete a small file (catches read-only shares)."""
    path, info = validate_target(path)
    probe = os.path.join(path, ".stellantis_test_%d" % os.getpid())
    try:
        with open(probe, "wb") as f:
            f.write(b"LoxBerry Stellantis Plugin - Schreibtest")
        os.remove(probe)
    except OSError as e:
        raise core.StellantisError("Schreiben nach %s fehlgeschlagen: %s" % (path, e))
    free = None
    try:
        st = os.statvfs(path)
        free = st.f_bavail * st.f_frsize
    except (AttributeError, OSError):
        pass
    return {"path": path, "info": info, "free": free}


def _target_files(path):
    out = []
    try:
        names = os.listdir(path)
    except OSError:
        return out
    for f in names:
        if re.fullmatch(TARGET_NAME_RE, f):
            p = os.path.join(path, f)
            try:
                out.append({"name": f, "size": os.path.getsize(p), "ts": int(os.path.getmtime(p))})
            except OSError:
                pass
    return sorted(out, key=lambda x: x["name"][-19:], reverse=True)      # newest first (by timestamp in the name)


def copy_to_target(cfg, kind=None):
    """Write a backup into the configured target folder and remove old ones there. Returns the file name."""
    path, _info = validate_target(cfg.get("backup_target"))
    kind = kind or cfg.get("backup_target_kind") or "config"
    name, data = create(kind)
    final = os.path.join(path, name)
    tmp = final + ".part"
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, final)
    except OSError as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise core.StellantisError("Schreiben nach %s fehlgeschlagen: %s" % (path, e))
    keep = max(1, min(365, int(cfg.get("backup_target_keep") or 30)))
    for old in _target_files(path)[keep:]:
        try:
            os.remove(os.path.join(path, old["name"]))
        except OSError:
            pass
    return name


def _target_status():
    return core.read_json(TARGET_STATUS_FILE, {}) or {}


def _set_target_status(ok, path, file=None, error=None):
    os.makedirs(BACKUP_DIR, exist_ok=True)
    st = _target_status()
    st.update({"ts": core.now_ts(), "ok": ok, "path": path, "error": error})
    if ok:
        st.update({"last_ok": core.now_ts(), "last_file": file, "error": None})
    core.write_json(TARGET_STATUS_FILE, st)


def target_now(cfg, kind=None):
    path = cfg.get("backup_target") or ""
    try:
        name = copy_to_target(cfg, kind)
    except core.StellantisError as e:
        _set_target_status(False, path, error=str(e))
        raise
    _set_target_status(True, path, file=name)
    LOG.info("Backup auf Sicherungsziel geschrieben: %s", os.path.join(path, name))
    return name


def auto_target(cfg):
    """Daily copy to the target (checked hourly: retried until it worked once that day)."""
    path = (cfg.get("backup_target") or "").strip()
    if not path:
        return None
    st = _target_status()
    if st.get("path") == path and st.get("last_ok") and \
            time.strftime("%Y%m%d", time.localtime(st["last_ok"])) == time.strftime("%Y%m%d"):
        return None
    try:
        return target_now(cfg)
    except core.StellantisError as e:
        LOG.warning("Backup auf Sicherungsziel: %s (neuer Versuch in 1 h)", e)
        return None


def target_info(cfg):
    path = (cfg.get("backup_target") or "").strip()
    info = {"path": path, "kind": cfg.get("backup_target_kind") or "config",
            "keep": int(cfg.get("backup_target_keep") or 30), "status": _target_status(), "files": [], "error": None}
    if path:
        try:
            p, info["info"] = validate_target(path)
            info["files"] = _target_files(p)
        except core.StellantisError as e:
            info["error"] = str(e)
    return info


def target_backup_path(cfg, name):
    if not re.fullmatch(TARGET_NAME_RE, name or ""):
        raise core.StellantisError("Ungültiger Backup-Name")
    path, _info = validate_target(cfg.get("backup_target"))
    p = os.path.join(path, name)
    if not os.path.exists(p):
        raise core.StellantisError("Backup nicht gefunden")
    return p


def list_storages():
    """Folders that can serve as backup target: LoxBerry network shares (PC/NAS), USB sticks, /media, /mnt."""
    out = []

    def add(p, label):
        if os.path.isdir(p):
            out.append({"path": p, "label": label, "writable": os.access(p, os.W_OK),
                        "mounted": _mount_point(p) not in ("/", os.path.abspath(os.sep))})

    smb = os.path.join(STORAGE_DIR, "smb")
    for server in sorted(_safe_listdir(smb)):
        for share in sorted(_safe_listdir(os.path.join(smb, server))):
            add(os.path.join(smb, server, share), "Netzwerkfreigabe %s / %s" % (server, share))
    usb = os.path.join(STORAGE_DIR, "usb")
    for dev in sorted(_safe_listdir(usb)):
        add(os.path.join(usb, dev), "USB-Datenträger %s" % dev)
    for root in ("/media", "/mnt"):
        for d in sorted(_safe_listdir(root)):
            p = os.path.join(root, d)
            if root == "/media" and not os.path.ismount(p):          # /media/<user>/<label>
                for sub in sorted(_safe_listdir(p)):
                    add(os.path.join(p, sub), "Datenträger %s" % sub)
            else:
                add(p, "Datenträger %s" % p)
    return out


def _safe_listdir(p):
    try:
        return [d for d in os.listdir(p) if not d.startswith(".")]
    except OSError:
        return []


def list_backups():
    if not os.path.isdir(BACKUP_DIR):
        return []
    out = []
    for f in sorted(os.listdir(BACKUP_DIR), reverse=True):
        if f.endswith(".zip") and not f.startswith("download_"):
            p = os.path.join(BACKUP_DIR, f)
            out.append({"name": f, "size": os.path.getsize(p), "ts": int(os.path.getmtime(p))})
    return out


def backup_path(name):
    """Path of a stored backup (name validated against path traversal)."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]+\.zip", name or ""):
        raise core.StellantisError("Ungültiger Backup-Name")
    p = os.path.join(BACKUP_DIR, name)
    if not os.path.exists(p):
        raise core.StellantisError("Backup nicht gefunden")
    return p
