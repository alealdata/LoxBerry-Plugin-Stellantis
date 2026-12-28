# -*- coding: utf-8 -*-
"""History of Stellantis outages (DATADIR/outages.json): start, end, affected servers."""
import os
import time

import stellantis_core as core

FILE = os.path.join(core.DATADIR, "outages.json")
KEEP = 200


def _load():
    d = core.read_json(FILE, {})
    d = d if isinstance(d, dict) else {}
    d.setdefault("since", 0)             # start of the recording (basis of the availability)
    if not isinstance(d.get("list"), list):
        d["list"] = []
    return d


def start_recording():
    d = _load()
    if not d["since"]:
        d["since"] = int(time.time())
        core.write_json(FILE, d)


def add(begin, end, names):
    d = _load()
    d["since"] = min(d["since"] or int(begin), int(begin))
    d["list"] = ([{"from": int(begin), "to": int(end), "names": list(names)}] + d["list"])[:KEEP]
    core.write_json(FILE, d)


def report(current=None, days=30, now=None):
    """Outages of the last days (newest first) and the availability in percent (None: too little data)."""
    now = int(now or time.time())
    d = _load()
    rows = list(d["list"])
    if current and current.get("since"):
        rows.insert(0, {"from": int(current["since"]), "to": 0, "names": current.get("names") or []})
    begin = max(now - days * 86400, min([d["since"] or now] + [r["from"] for r in rows]))
    rows = [r for r in rows if (r["to"] or now) > begin]
    down = sum((r["to"] or now) - max(r["from"], begin) for r in rows)
    span = now - begin
    return {"ok": True, "rows": rows, "since": begin, "days": days, "down": down,
            "availability": round(max(0.0, 100.0 - 100.0 * down / span), 1) if span >= 3600 else None}
