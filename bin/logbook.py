# -*- coding: utf-8 -*-
"""Fahrtenbuch (trip log): automatic trip detection, storage and Excel export.

A trip starts when the vehicle moves (moving / ignition / speed / position or odometer change) and
ends when it has been standing still for `logbook_stop_minutes`. While a trip is active the daemon
polls every `logbook_interval` seconds and records the position as track point.

Storage: DATADIR/logbook.jsonl (one trip per line), active trips in DATADIR/logbook_active.json.
Export: real .xlsx (Office Open XML) written with the standard library only.
"""

import datetime as dt
import io
import json
import os
import threading
import time
import uuid
import zipfile
from xml.sax.saxutils import escape

import stellantis_core as core

LOGBOOK_FILE = os.path.join(core.DATADIR, "logbook.jsonl")          # trips without track points (small)
POINTS_DIR = os.path.join(core.DATADIR, "logbook_points")            # track points, one file per month
LOCK_FILE = os.path.join(core.DATADIR, "logbook.lock")
ACTIVE_FILE = os.path.join(core.DATADIR, "logbook_active.json")
MOVE_THRESHOLD_M = 150          # position change that counts as driving
MIN_TRIP_KM = 0.3               # shorter "trips" are GPS noise
MAX_POINTS = 400                # track points stored per trip
PURPOSES = {"": "", "private": "Privat", "business": "Dienstlich", "commute": "Arbeitsweg"}

_lock = threading.RLock()


class _FileLock:
    """Lock across processes (daemon writes trips, the web UI edits them) and threads."""

    def __enter__(self):
        _lock.acquire()
        core.ensure_dirs()
        self.fh = open(LOCK_FILE, "a+")
        try:
            import fcntl
            fcntl.flock(self.fh, fcntl.LOCK_EX)
        except ImportError:   # pragma: no cover (Windows test runs)
            pass
        return self

    def __exit__(self, *exc):
        try:
            import fcntl
            fcntl.flock(self.fh, fcntl.LOCK_UN)
        except ImportError:   # pragma: no cover
            pass
        self.fh.close()
        _lock.release()


def _month(ts):
    return time.strftime("%Y-%m", time.localtime(ts or 0))


def _points_file(month):
    return os.path.join(POINTS_DIR, "%s.jsonl" % month)


def _compact(points):
    """Round to ~1 m and drop exact duplicates -> about 30 bytes per point."""
    out = []
    for p in points or []:
        if len(p) < 3 or p[0] is None:
            continue
        q = [round(float(p[0]), 5), round(float(p[1]), 5), int(p[2] or 0)]
        if not out or out[-1][:2] != q[:2]:
            out.append(q)
    return out


def _load_points(trips):
    """Attach track points to trips (reads only the month files that are needed)."""
    need = {}
    for t in trips:
        if "points" not in t:
            need.setdefault(_month(t.get("start_ts")), set()).add(t.get("id"))
    found = {}
    for month, ids in need.items():
        try:
            with open(_points_file(month), "r", encoding="utf-8") as f:
                for line in f:
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    if d.get("id") in ids:
                        found[d["id"]] = d.get("p") or []
        except OSError:
            continue
    for t in trips:
        if "points" not in t:
            t["points"] = found.get(t.get("id"), [])
    return trips


# --------------------------------------------------------------------------
# storage
# --------------------------------------------------------------------------
def load_trips():
    trips = []
    try:
        with open(LOGBOOK_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    trips.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        pass
    return trips


def _write_all(trips):
    """Rewrite the trip list (caller holds the file lock)."""
    tmp = LOGBOOK_FILE + ".%d.tmp" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        for t in trips:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")
    os.replace(tmp, LOGBOOK_FILE)


def append_trip(trip):
    """Store a trip: metadata into logbook.jsonl, track points into the month file."""
    trip = dict(trip)
    points = _compact(trip.pop("points", None))
    with _FileLock():
        if points:
            os.makedirs(POINTS_DIR, exist_ok=True)
            with open(_points_file(_month(trip.get("start_ts"))), "a", encoding="utf-8") as f:
                f.write(json.dumps({"id": trip.get("id"), "p": points}, separators=(",", ":")) + "\n")
        with open(LOGBOOK_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(trip, ensure_ascii=False) + "\n")


def update_trip(trip_id, purpose=None, note=None):
    with _FileLock():
        trips = load_trips()
        found = None
        for t in trips:
            if t.get("id") == trip_id:
                if purpose is not None:
                    t["purpose"] = purpose if purpose in PURPOSES else ""
                if note is not None:
                    t["note"] = str(note)[:200]
                found = t
        if not found:
            raise core.StellantisError("Fahrt nicht gefunden")
        _write_all(trips)
        return found


def delete_trip(trip_id):
    with _FileLock():
        trips = load_trips()
        victim = next((t for t in trips if t.get("id") == trip_id), None)
        if not victim:
            raise core.StellantisError("Fahrt nicht gefunden")
        _write_all([t for t in trips if t.get("id") != trip_id])
        pf = _points_file(_month(victim.get("start_ts")))
        if os.path.exists(pf):
            with open(pf, "r", encoding="utf-8") as f:
                lines = [ln for ln in f if ('"id":"%s"' % trip_id) not in ln]
            tmp = pf + ".%d.tmp" % os.getpid()
            with open(tmp, "w", encoding="utf-8") as f:
                f.writelines(lines)
            os.replace(tmp, pf)


def query(start_ts=None, end_ts=None, vin=None, with_points=False):
    out = []
    for t in load_trips():
        if vin and t.get("vin") != vin:
            continue
        if start_ts and t.get("end_ts", 0) < start_ts:
            continue
        if end_ts and t.get("start_ts", 0) > end_ts:
            continue
        if not with_points:
            t.pop("points", None)            # trips from version 0.6.x still carry inline points
        out.append(t)
    if with_points:
        _load_points(out)
    out.sort(key=lambda x: x.get("start_ts", 0))
    return out


# --------------------------------------------------------------------------
# trip detection
# --------------------------------------------------------------------------
def _snapshot(vals):
    return {"ts": core.now_ts(), "lat": vals.get("latitude"), "lon": vals.get("longitude"),
            "mileage": vals.get("mileage"), "address": vals.get("address") or "", "place": vals.get("place") or "",
            "battery": vals.get("battery"), "fuel": vals.get("fuel"), "autonomy": vals.get("autonomy")}


def _dist(a, b):
    try:
        return core.distance_m(float(a["lat"]), float(a["lon"]), float(b["lat"]), float(b["lon"]))
    except (TypeError, ValueError, KeyError):
        return 0.0


class TripRecorder:
    def __init__(self):
        self.state = core.read_json(ACTIVE_FILE, {}) or {}     # vin -> {"active", "last", "trip"}
        self.saved = 0

    def _save(self, force=False):
        if not force and time.time() - self.saved < 120:
            return
        try:
            core.write_json(ACTIVE_FILE, self.state)
            self.saved = time.time()
        except OSError:
            pass

    def is_active(self, vin):
        return bool((self.state.get(vin) or {}).get("trip"))

    def any_active(self):
        return any(s.get("trip") for s in self.state.values())

    def update(self, vin, name, vals, stop_minutes=5):
        """Feed the latest values; returns a finished trip or None."""
        lat, lon = vals.get("latitude"), vals.get("longitude")
        if lat is None or lon is None:
            return None
        snap = _snapshot(vals)
        st = self.state.setdefault(vin, {"last": snap, "trip": None, "still_since": snap["ts"]})
        last = st.get("last") or snap
        moved_m = _dist(last, snap)
        odo_delta = 0.0
        try:
            if snap["mileage"] is not None and last.get("mileage") is not None:
                odo_delta = float(snap["mileage"]) - float(last["mileage"])
        except (TypeError, ValueError):
            pass
        driving = (vals.get("moving") == 1 or vals.get("engine") == 1 or (vals.get("speed") or 0) > 3
                   or moved_m > MOVE_THRESHOLD_M or odo_delta >= 0.3)
        finished = None
        trip = st.get("trip")
        if driving:
            st["still_since"] = snap["ts"]
            if not trip:
                # the trip started at the last known standing position
                trip = st["trip"] = {"id": uuid.uuid4().hex[:12], "vin": vin, "vehicle": name, "start": last,
                                     "points": [[last["lat"], last["lon"], last["ts"]]], "max_speed": 0}
            self._add_point(trip, snap)
            if vals.get("speed"):
                trip["max_speed"] = max(trip.get("max_speed") or 0, vals.get("speed") or 0)
            self._save(force=len(trip["points"]) <= 2)
        elif trip:
            if moved_m > 30:
                self._add_point(trip, snap)
                st["still_since"] = snap["ts"]
            if snap["ts"] - st.get("still_since", snap["ts"]) >= stop_minutes * 60:
                finished = self._finish(trip, snap)
                st["trip"] = None
                self._save(force=True)
        st["last"] = snap
        return finished

    @staticmethod
    def _add_point(trip, snap):
        pts = trip.setdefault("points", [])
        if not pts or pts[-1][0] != snap["lat"] or pts[-1][1] != snap["lon"]:
            pts.append([snap["lat"], snap["lon"], snap["ts"]])
        if len(pts) > MAX_POINTS:                       # keep start/end, thin out the middle
            trip["points"] = pts[:1] + pts[1:-1:2] + pts[-1:]

    @staticmethod
    def _finish(trip, end):
        start = trip["start"]
        km = None
        try:
            if end["mileage"] is not None and start.get("mileage") is not None:
                km = round(float(end["mileage"]) - float(start["mileage"]), 1)
        except (TypeError, ValueError):
            km = None
        gps_km = 0.0
        pts = trip.get("points") or []
        for a, b in zip(pts, pts[1:]):
            gps_km += core.distance_m(a[0], a[1], b[0], b[1]) / 1000.0
        if km is None or km <= 0:
            km = round(gps_km, 1)
        end_ts = (pts[-1][2] if pts else end["ts"])
        dur = max(0, end_ts - start["ts"])
        rec = {
            "id": trip["id"], "vin": trip["vin"], "vehicle": trip.get("vehicle") or trip["vin"],
            "start_ts": start["ts"], "end_ts": end_ts, "duration_min": round(dur / 60.0),
            "start_address": start.get("address", ""), "end_address": end.get("address", ""),
            "start_place": start.get("place", ""), "end_place": end.get("place", ""),
            "start_lat": start.get("lat"), "start_lon": start.get("lon"),
            "end_lat": end.get("lat"), "end_lon": end.get("lon"),
            "start_mileage": start.get("mileage"), "end_mileage": end.get("mileage"),
            "distance_km": km, "gps_km": round(gps_km, 1),
            "avg_speed": round(km / (dur / 3600.0), 1) if km and dur > 60 else None,
            "max_speed": trip.get("max_speed") or None,
            "start_battery": start.get("battery"), "end_battery": end.get("battery"),
            "start_fuel": start.get("fuel"), "end_fuel": end.get("fuel"),
            "purpose": "", "note": "", "points": pts,
        }
        if (km or 0) < MIN_TRIP_KM:
            return None
        append_trip(rec)
        return rec

    def flush(self):
        self._save(force=True)


# --------------------------------------------------------------------------
# Excel export (.xlsx, Office Open XML, standard library only)
# --------------------------------------------------------------------------
def _col(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _excel_date(ts):
    """Unix timestamp -> Excel serial date in local time."""
    d = dt.datetime.fromtimestamp(ts)
    return (d - dt.datetime(1899, 12, 30)).total_seconds() / 86400.0


COLUMNS = [  # header, width, style (0 text, 1 header, 2 datetime, 3 number 0.0, 4 integer), getter
    ("Datum / Start", 17, 2, lambda t: _excel_date(t["start_ts"])),
    ("Ende", 17, 2, lambda t: _excel_date(t["end_ts"])),
    ("Dauer (min)", 11, 4, lambda t: t.get("duration_min")),
    ("Fahrzeug", 16, 0, lambda t: t.get("vehicle")),
    ("VIN", 20, 0, lambda t: t.get("vin")),
    ("Start-Ort", 14, 0, lambda t: t.get("start_place")),
    ("Start-Adresse", 38, 0, lambda t: t.get("start_address")),
    ("Ziel-Ort", 14, 0, lambda t: t.get("end_place")),
    ("Ziel-Adresse", 38, 0, lambda t: t.get("end_address")),
    ("km-Stand Start", 14, 3, lambda t: t.get("start_mileage")),
    ("km-Stand Ende", 14, 3, lambda t: t.get("end_mileage")),
    ("Strecke (km)", 12, 3, lambda t: t.get("distance_km")),
    ("Ø km/h", 9, 3, lambda t: t.get("avg_speed")),
    ("Akku Start %", 12, 4, lambda t: t.get("start_battery")),
    ("Akku Ende %", 12, 4, lambda t: t.get("end_battery")),
    ("Tank Start %", 12, 4, lambda t: t.get("start_fuel")),
    ("Tank Ende %", 12, 4, lambda t: t.get("end_fuel")),
    ("Zweck", 12, 0, lambda t: PURPOSES.get(t.get("purpose") or "", "")),
    ("Notiz", 30, 0, lambda t: t.get("note")),
]


def _cell(ref, value, style):
    if value is None or value == "":
        return '<c r="%s" s="%d"/>' % (ref, style)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return '<c r="%s" s="%d"><v>%s</v></c>' % (ref, style, repr(float(value)) if isinstance(value, float) else value)
    return '<c r="%s" s="%d" t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>' % (
        ref, style, escape(str(value)))


def export_xlsx(trips, title="Fahrtenbuch", period=""):
    """Return the bytes of an .xlsx file."""
    rows = []
    rows.append('<row r="1"><c r="A1" s="5" t="inlineStr"><is><t>%s</t></is></c></row>' % escape(title))
    rows.append('<row r="2"><c r="A2" s="0" t="inlineStr"><is><t>%s</t></is></c></row>' % escape(
        "Zeitraum: %s   ·   erstellt %s   ·   %d Fahrt(en)" % (period, time.strftime("%d.%m.%Y %H:%M"), len(trips))))
    hr = 4
    rows.append('<row r="%d">%s</row>' % (hr, "".join(_cell("%s%d" % (_col(i + 1), hr), c[0], 1)
                                                    for i, c in enumerate(COLUMNS))))
    r = hr
    for t in trips:
        r += 1
        cells = []
        for i, c in enumerate(COLUMNS):
            try:
                v = c[3](t)
            except (KeyError, TypeError, ValueError):
                v = None
            cells.append(_cell("%s%d" % (_col(i + 1), r), v, c[2]))
        rows.append('<row r="%d">%s</row>' % (r, "".join(cells)))
    # totals
    km_col = _col(next(i for i, c in enumerate(COLUMNS) if c[0] == "Strecke (km)") + 1)
    dur_col = _col(next(i for i, c in enumerate(COLUMNS) if c[0] == "Dauer (min)") + 1)
    r += 2
    first, last = hr + 1, max(hr + 1, r - 2)
    rows.append('<row r="%d">%s%s%s</row>' % (
        r, _cell("A%d" % r, "Summe", 1),
        '<c r="%s%d" s="6"><f>SUM(%s%d:%s%d)</f></c>' % (dur_col, r, dur_col, first, dur_col, last),
        '<c r="%s%d" s="7"><f>SUM(%s%d:%s%d)</f></c>' % (km_col, r, km_col, first, km_col, last)))
    cols = "".join('<col min="%d" max="%d" width="%d" customWidth="1"/>' % (i + 1, i + 1, c[1])
                   for i, c in enumerate(COLUMNS))
    last_ref = "%s%d" % (_col(len(COLUMNS)), max(hr, r))
    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
             'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
             '<dimension ref="A1:%s"/>'
             '<sheetViews><sheetView workbookViewId="0"><pane ySplit="%d" topLeftCell="A%d" activePane="bottomLeft" '
             'state="frozen"/></sheetView></sheetViews>'
             '<cols>%s</cols><sheetData>%s</sheetData>'
             '<autoFilter ref="A%d:%s%d"/>'
             '<pageSetup orientation="landscape" fitToWidth="1" fitToHeight="0"/>'
             '</worksheet>') % (last_ref, hr, hr + 1, cols, "".join(rows), hr, _col(len(COLUMNS)), max(hr, r - 2))
    styles = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
              '<numFmts count="2"><numFmt numFmtId="164" formatCode="dd.mm.yyyy hh:mm"/>'
              '<numFmt numFmtId="165" formatCode="#,##0.0"/></numFmts>'
              '<fonts count="3"><font><sz val="11"/><name val="Calibri"/></font>'
              '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>'
              '<font><b/><sz val="14"/><name val="Calibri"/></font></fonts>'
              '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
              '<fill><patternFill patternType="solid"><fgColor rgb="FF1F3A5F"/><bgColor indexed="64"/></patternFill></fill></fills>'
              '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
              '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
              '<cellXfs count="8">'
              '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
              '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>'
              '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
              '<xf numFmtId="165" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
              '<xf numFmtId="1" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
              '<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
              '<xf numFmtId="1" fontId="1" fillId="2" borderId="0" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1"/>'
              '<xf numFmtId="165" fontId="1" fillId="2" borderId="0" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1"/>'
              '</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
              '</styleSheet>')
    workbook = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                '<sheets><sheet name="Fahrtenbuch" sheetId="1" r:id="rId1"/></sheets>'
                '<definedNames><definedName name="_xlnm._FilterDatabase" localSheetId="0" hidden="1">'
                'Fahrtenbuch!$A$%d:$%s$%d</definedName></definedNames></workbook>') % (
                    hr, _col(len(COLUMNS)), max(hr, r - 2))
    wb_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
               '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
               '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
               '</Relationships>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            '</Relationships>')
    ctypes = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
              '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
              '<Default Extension="xml" ContentType="application/xml"/>'
              '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
              '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
              '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
              '</Types>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ctypes)
        z.writestr("_rels/.rels", rels)
        z.writestr("xl/workbook.xml", workbook)
        z.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        z.writestr("xl/styles.xml", styles)
        z.writestr("xl/worksheets/sheet1.xml", sheet)
    return buf.getvalue()


MAX_ROUTE_POINTS = 6000         # total points returned for the route map


def parse_dt(s, end=False):
    """'2026-11-03T07:30' or '2026-11-03' -> unix timestamp (local time)."""
    if not s:
        return None
    s = s.strip().replace(" ", "T")
    if len(s) <= 10:
        return parse_day(s, end)
    d = dt.datetime.strptime(s[:16], "%Y-%m-%dT%H:%M")
    if end:
        d = d + dt.timedelta(seconds=59)
    return int(time.mktime(d.timetuple()))


def route(start_ts=None, end_ts=None, vin=None, include_active=True):
    """Driven routes in a time range: one segment per trip, points clipped to the range.
    Includes the trip currently in progress (live)."""
    segs = []
    candidates = query(start_ts, end_ts, vin, with_points=True)
    if include_active:
        for v, st in (core.read_json(ACTIVE_FILE, {}) or {}).items():
            tr = (st or {}).get("trip")
            if not tr or (vin and v != vin):
                continue
            pts = list(tr.get("points") or [])
            last = st.get("last") or {}
            if last.get("lat") is not None and (not pts or pts[-1][2] != last.get("ts")):
                pts.append([last["lat"], last["lon"], last.get("ts")])
            candidates.append({"id": tr.get("id"), "vin": v, "vehicle": tr.get("vehicle") or v, "active": True,
                               "start_ts": (tr.get("start") or {}).get("ts") or (pts[0][2] if pts else 0),
                               "end_ts": pts[-1][2] if pts else 0, "points": pts,
                               "start_address": (tr.get("start") or {}).get("address", ""), "end_address": "",
                               "distance_km": None})
    for t in candidates:
        pts = [p for p in (t.get("points") or []) if len(p) >= 3 and p[0] is not None
               and (start_ts is None or (p[2] or 0) >= start_ts) and (end_ts is None or (p[2] or 0) <= end_ts)]
        if len(pts) < 2:
            continue
        segs.append({"id": t.get("id"), "vin": t.get("vin"), "vehicle": t.get("vehicle"), "active": bool(t.get("active")),
                     "start_ts": pts[0][2], "end_ts": pts[-1][2], "distance_km": t.get("distance_km"),
                     "start_address": t.get("start_address", ""), "end_address": t.get("end_address", ""),
                     "points": [[round(p[0], 6), round(p[1], 6), p[2]] for p in pts]})
    segs.sort(key=lambda s: s["start_ts"])
    total = sum(len(s["points"]) for s in segs)
    if total > MAX_ROUTE_POINTS:                 # thin out evenly, keep first/last point of each trip
        step = total / float(MAX_ROUTE_POINTS)
        for s in segs:
            p = s["points"]
            keep = max(2, int(len(p) / step))
            idx = sorted(set([0, len(p) - 1] + [int(i * (len(p) - 1) / float(keep - 1)) for i in range(keep)]))
            s["points"] = [p[i] for i in idx]
    gps_km = 0.0
    for s in segs:
        for a, b in zip(s["points"], s["points"][1:]):
            gps_km += core.distance_m(a[0], a[1], b[0], b[1]) / 1000.0
    return {"segments": segs, "points": sum(len(s["points"]) for s in segs), "gps_km": round(gps_km, 1)}


def parse_day(s, end=False):
    """'2026-11-01' -> unix timestamp (start or end of that local day)."""
    if not s:
        return None
    d = dt.datetime.strptime(s[:10], "%Y-%m-%d")
    if end:
        d = d + dt.timedelta(days=1) - dt.timedelta(seconds=1)
    return int(time.mktime(d.timetuple()))
