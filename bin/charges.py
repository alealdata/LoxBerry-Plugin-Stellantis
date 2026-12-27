# -*- coding: utf-8 -*-
"""Charge log: detects charges from the polled values and stores them (like the HA sensor "last charge").

A charge starts when the car reports "charging" and ends when it no longer does. The energy is what
arrived in the battery (charging losses are not included): from the residual energy if the car
reports it, otherwise estimated from the percent gained and the battery capacity ("estimated").
"""

import json
import os
import uuid

import stellantis_core as core

CHARGES_FILE = os.path.join(core.DATADIR, "charges.jsonl")
ACTIVE_FILE = os.path.join(core.DATADIR, "charges_active.json")
MIN_SECONDS = 180               # shorter "charges" without any gain are only status glitches


def _num(x):
    try:
        return float(x) if x is not None else None
    except (TypeError, ValueError):
        return None


def _gain(a, b):
    return b - a if a is not None and b is not None else None


def load():
    out = []
    try:
        with open(CHARGES_FILE, "r", encoding="utf-8") as f:
            for line in f:
                try:
                    c = json.loads(line)
                except ValueError:
                    continue                # damaged line (power cut)
                if isinstance(c, dict) and c.get("vin") and c.get("end_ts"):
                    out.append(c)
    except OSError:
        pass
    return out


def query(start_ts=None, end_ts=None, vin=None):
    return [c for c in load() if (not vin or c["vin"] == vin)
            and (start_ts is None or c["start_ts"] >= start_ts) and (end_ts is None or c["start_ts"] < end_ts)]


def _append(charge):
    core.ensure_dirs()
    with open(CHARGES_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(charge, ensure_ascii=False) + "\n")


def _event_time(vals):
    """Time of the status (the car reports start and end itself), if it is plausible."""
    now, upd = core.now_ts(), _num(vals.get("updated"))
    return int(upd) if upd and now - 3600 <= upd <= now else int(now)


def _snapshot(vals):
    return {k: _num(vals.get(k)) for k in ("battery", "battery_residual", "battery_capacity", "autonomy", "mileage")}


def values(charge):
    """Outputs for Loxone (MQTT / UDP / value page)."""
    if not charge:
        return {}
    return {"last_charge_kwh": charge.get("kwh"), "last_charge_percent": charge.get("percent"),
            "last_charge_min": charge.get("duration_min"), "last_charge_kw": charge.get("avg_kw"),
            "last_charge_km": charge.get("km"), "last_charge_end_lox": core.lox_time(charge.get("end_ts"))}


class ChargeRecorder(object):
    def __init__(self):
        self.active = core.read_json(ACTIVE_FILE, {}) or {}      # vin -> running charge (survives a restart)
        self.last = {}
        for c in load():
            self.last[c["vin"]] = c

    def update(self, vin, name, vals):
        """Feed the latest values; returns a finished charge or None."""
        charging = vals.get("charging")
        if charging is None:                    # status without charging data
            return None
        run = self.active.get(vin)
        if charging == 1:
            if not run:
                self.active[vin] = {"start_ts": _event_time(vals), "start": _snapshot(vals),
                                    "place": vals.get("place") or "", "address": vals.get("address") or ""}
                core.write_json(ACTIVE_FILE, self.active)
            elif vals.get("charging_mode") and run.get("mode") != vals["charging_mode"]:
                run["mode"] = vals["charging_mode"]
                core.write_json(ACTIVE_FILE, self.active)
            return None
        if not run:
            return None
        charge = self._finish(vin, name, run, vals)
        if charge:
            _append(charge)                     # first store it, then forget the running one
            self.last[vin] = charge
        self.active.pop(vin, None)
        core.write_json(ACTIVE_FILE, self.active)
        return charge

    @staticmethod
    def _finish(vin, name, run, vals):
        a, b = run.get("start") or {}, _snapshot(vals)
        end = _event_time(vals)
        if end <= run["start_ts"]:
            end = int(core.now_ts())
        secs = max(0, end - run["start_ts"])
        percent = _gain(a.get("battery"), b["battery"])
        kwh, estimated = _gain(a.get("battery_residual"), b["battery_residual"]), False
        if kwh is None or (kwh <= 0 and (percent or 0) > 0):
            cap = b["battery_capacity"] or a.get("battery_capacity")
            kwh, estimated = (percent * cap / 100.0, True) if cap and percent is not None else (None, False)
        km = _gain(a.get("autonomy"), b["autonomy"])
        if secs < MIN_SECONDS and (percent or 0) <= 0 and (kwh or 0) <= 0:
            return None
        return {"id": uuid.uuid4().hex[:12], "vin": vin, "vehicle": name, "start_ts": run["start_ts"], "end_ts": end,
                "duration_min": int(round(secs / 60.0)),
                "start_percent": a.get("battery"), "end_percent": b["battery"],
                "percent": round(percent, 1) if percent is not None else None,
                "kwh": round(kwh, 2) if kwh is not None else None, "estimated": estimated,
                "avg_kw": round(kwh / (secs / 3600.0), 2) if kwh is not None and secs >= 60 else None,
                "km": round(km) if km is not None else None, "mileage": b["mileage"],
                "place": run.get("place") or "", "address": run.get("address") or "", "mode": run.get("mode") or ""}
