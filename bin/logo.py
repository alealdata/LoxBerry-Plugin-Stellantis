# -*- coding: utf-8 -*-
"""Plugin logo generator: brand colour + vehicle type + body colour (+ optional EV bolt).

Pure Python (no Pillow / Cairo needed on the LoxBerry): the drawing is a handful of filled
polygons, rasterised with anti-aliasing (4 sub-scanlines, exact horizontal coverage) and written
as PNG with zlib. The same shapes are also returned as SVG for the web UI.

The vehicle drawings are own artwork (side views, 64x64 design grid, same as webfrontend/html/icons.js).
Brand logos are deliberately not used - only brand colours.
"""

import json
import math
import os
import re
import shutil
import struct
import zlib

import stellantis_core as core

# --------------------------------------------------------------------------
# design data (64 x 64 grid)
# --------------------------------------------------------------------------
VEHICLES = {
    "car": {"label": "Kleinwagen",
            "body": ["M9 41 13 31Q15 27 20 27H37Q41 27 44 30L49 35 53 36Q57 37 57 41V44Q57 46 55 46H9Q7 46 7 44V43Q7 41 9 41Z"],
            "shade": ["M17 34 20 30H29V35H17Z", "M32 30H37Q39 30 41 32L44 35H32Z"],
            "wheels": [(19, 46, 6), (45, 46, 6)]},
    "sedan": {"label": "Limousine",
              "body": ["M6 41Q6 38 10 37L18 35 24 29Q26 27 30 27H38Q42 27 45 30L50 35 56 36Q59 37 59 40V44Q59 46 57 46H8Q6 46 6 44Z"],
              "shade": ["M22 35 27 30H33V35Z", "M36 30H38Q41 30 43 32L46 35H36Z"],
              "wheels": [(18, 46, 6), (47, 46, 6)]},
    "suv": {"label": "SUV",
            "body": ["M8 40 11 27Q12 23 17 23H40Q44 23 47 27L52 33 55 34Q58 35 58 39V44Q58 46 56 46H8Q6 46 6 44V42Q6 40 8 40Z"],
            "shade": ["M14 33 16 27H27V33Z", "M30 27H40Q43 27 45 30L47 33H30Z"],
            "wheels": [(19, 46, 7), (46, 46, 7)]},
    "van": {"label": "Transporter / Bus",
            "body": ["M7 21Q7 17 11 17H41Q45 17 48 21L56 31Q58 33 58 37V44Q58 46 56 46H9Q7 46 7 44Z"],
            "shade": ["M41 22H43Q45 22 46 24L51 31H41Z", "M12 22H22V31H12Z", "M25 22H36V31H25Z"],
            "wheels": [(18, 46, 6), (46, 46, 6)]},
    "cargo": {"label": "Hochdachkombi / Kastenwagen (z. B. Combo Cargo, Berlingo Van, Partner)",
              "body": ["M5 44V22Q5 17 10 17H35Q38.5 17 40.5 20L46.5 28.5 53.5 30.5Q58.5 32 58.5 37V44Q58.5 46.5 56 46.5H7.5Q5 46.5 5 44Z"],
              "shade": ["M35.5 20.5H37.5Q39 20.5 40 22L44.5 28.5H35.5Z", "M33 20.5H34.2V44H33Z", "M12 21.5H31V23H12Z",
                        "M7 36.5H56.5V39H7Z", "M52 32.5 57 34V35.5H52Z", "M38.5 31H42.5V32.6H38.5Z"],
              "wheels": [(17, 46.5, 6.2), (47, 46.5, 6.2)]},
    "sport": {"label": "Sportwagen / Coupé",
              "body": ["M5 42Q5 39 9 38L20 35Q25 30 31 30H38Q43 30 48 34L55 36Q59 37 59 41V44Q59 46 57 46H7Q5 46 5 44Z"],
              "shade": ["M24 35Q27 32 31 32H34V35Z", "M37 32H38Q41 32 44 35H37Z"],
              "wheels": [(17, 46, 6), (48, 46, 6)]},
}
BOLT = "M34 6 24 21H31L27 30 39 15H32L36 6Z"

# brand colours (no logos) - the user can override the background colour
BRANDS = {
    "plugin": ("Plugin-Standard (blau)", "#1f3a5f"),
    "opel": ("Opel", "#f7e400"),
    "peugeot": ("Peugeot", "#14213d"),
    "citroen": ("Citroën", "#c8102e"),
    "ds": ("DS Automobiles", "#2b2b2b"),
    "vauxhall": ("Vauxhall", "#e1001a"),
    "fiat": ("Fiat", "#9e1b32"),
    "jeep": ("Jeep", "#4b5320"),
    "alfa": ("Alfa Romeo", "#8f1d21"),
    "lancia": ("Lancia", "#1b3a6b"),
    "abarth": ("Abarth", "#b5121b"),
}
BODY_COLORS = [("#ffffff", "Weiß"), ("#c9ced6", "Silber"), ("#6b7280", "Grau"), ("#1f2328", "Schwarz"),
               ("#1f4fa0", "Blau"), ("#c62828", "Rot"), ("#2e7d32", "Grün"), ("#f2c200", "Gelb"), ("#e8e0cf", "Beige")]
DEFAULT_LOGO = {"brand": "plugin", "type": "car", "body": "#ffffff", "bg": "", "ev": True}
SIZES = (64, 128, 256, 512)
WINDOW = "#26313d"
TIRE = "#1b1e22"
RIM = "#c9ced6"
BOLT_COLOR = "#ffd54a"
OUTLINE = "#1b2430"
LOGO_STATE = "logo.json"            # marker in the icon folder: which settings were applied


# --------------------------------------------------------------------------
# settings
# --------------------------------------------------------------------------
def _hex(c, default):
    return c.lower() if isinstance(c, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c) else default


def normalize(opts):
    o = dict(DEFAULT_LOGO)
    o.update({k: v for k, v in (opts or {}).items() if k in DEFAULT_LOGO})
    o["brand"] = o["brand"] if o["brand"] in BRANDS else "plugin"
    o["type"] = o["type"] if o["type"] in VEHICLES else "car"
    o["body"] = _hex(o["body"], "#ffffff")
    o["bg"] = _hex(o.get("bg"), "") if o.get("bg") else ""
    o["ev"] = bool(o["ev"])
    return o


def background(o):
    return o["bg"] or BRANDS[o["brand"]][1]


def _lum(c):
    r, g, b = (int(c[i:i + 2], 16) / 255.0 for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


# --------------------------------------------------------------------------
# geometry
# --------------------------------------------------------------------------
def _path_polygons(d, steps=10):
    """Absolute SVG path (M L H V Q Z, implicit repeats) -> list of polygons [(x, y), ...]."""
    toks = re.findall(r"[MLHVQZmlhvqz]|-?\d*\.?\d+(?:e-?\d+)?", d)
    polys, cur, cmd, i, x, y = [], [], None, 0, 0.0, 0.0
    while i < len(toks):
        t = toks[i]
        if re.fullmatch(r"[A-Za-z]", t):
            cmd = t.upper()
            i += 1
            if cmd == "Z":
                if cur:
                    polys.append(cur)
                cur = []
                continue
        elif cmd is None:
            i += 1
            continue
        if cmd == "M":
            if cur:
                polys.append(cur)
            x, y = float(toks[i]), float(toks[i + 1])
            cur = [(x, y)]
            i += 2
            cmd = "L"                       # following pairs are line-tos
        elif cmd == "L":
            x, y = float(toks[i]), float(toks[i + 1])
            cur.append((x, y))
            i += 2
        elif cmd == "H":
            x = float(toks[i])
            cur.append((x, y))
            i += 1
        elif cmd == "V":
            y = float(toks[i])
            cur.append((x, y))
            i += 1
        elif cmd == "Q":
            cx, cy, ex, ey = (float(v) for v in toks[i:i + 4])
            x0, y0 = x, y
            for s in range(1, steps + 1):
                t2 = s / float(steps)
                a, b, c = (1 - t2) ** 2, 2 * (1 - t2) * t2, t2 ** 2
                cur.append((a * x0 + b * cx + c * ex, a * y0 + b * cy + c * ey))
            x, y = ex, ey
            i += 4
        else:
            i += 1
    if cur:
        polys.append(cur)
    return [p for p in polys if len(p) >= 3]


def _circle(cx, cy, r, n=40):
    return [(cx + r * math.cos(2 * math.pi * k / n), cy + r * math.sin(2 * math.pi * k / n)) for k in range(n)]


def _rounded_rect(x, y, w, h, r, n=10):
    pts = []
    for cx, cy, a0 in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180)):
        for k in range(n + 1):
            a = math.radians(a0 + 90.0 * k / n)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def _xf(poly, s, tx, ty):
    return [(px * s + tx, py * s + ty) for px, py in poly]


def layers(opts, with_background=True):
    """Drawing as [(colour, alpha, [polygons])] in the 64 grid."""
    o = normalize(opts)
    v = VEHICLES[o["type"]]
    out = []
    if with_background:
        out.append((background(o), 1.0, [_rounded_rect(0, 0, 64, 64, 12)]))
    s, tx, ty = 0.9, 3.2, 3.5                   # vehicle placement inside the logo
    body = [_xf(p, s, tx, ty) for d in v["body"] for p in _path_polygons(d)]
    bg = background(o)
    # outline when body and background are similar (white car on yellow, black car on dark blue ...)
    if not with_background or abs(_lum(o["body"]) - _lum(bg)) < 0.45:
        w = 1.1
        ring = []
        for dx, dy in ((w, 0), (-w, 0), (0, w), (0, -w), (w * .7, w * .7), (-w * .7, w * .7), (w * .7, -w * .7), (-w * .7, -w * .7)):
            ring += [_xf(p, 1, dx, dy) for p in body]
        # one layer (non-zero union) behind the body; light outline for dark cars
        out.append(("#e8edf2" if _lum(o["body"]) < 0.3 else OUTLINE, 1.0, ring))
    out.append((o["body"], 1.0, body))
    shade = WINDOW if _lum(o["body"]) > 0.25 else "#9fb3c8"
    out.append((shade, 0.88, [_xf(p, s, tx, ty) for d in v["shade"] for p in _path_polygons(d)]))
    for cx, cy, r in v["wheels"]:
        out.append((TIRE, 1.0, [_xf(_circle(cx, cy, r), s, tx, ty)]))
        out.append((RIM, 1.0, [_xf(_circle(cx, cy, r * 0.5), s, tx, ty)]))
    if o["ev"]:
        bolt = [_xf(p, 0.62, 38.5, 1.5) for p in _path_polygons(BOLT)]
        light_bg = with_background and _lum(bg) > 0.55          # yellow bolt would vanish on yellow / white
        rim, fill = ("#ffffff", OUTLINE) if light_bg else (OUTLINE, BOLT_COLOR)
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            out.append((rim, 1.0, [_xf(p, 1, dx * .9, dy * .9) for p in bolt]))
        out.append((fill, 1.0, bolt))
    return out


# --------------------------------------------------------------------------
# SVG
# --------------------------------------------------------------------------
SVG_TAG = "<!-- stellantis-plugin-logo -->"


def _is_ours(path):
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return SVG_TAG in f.read(4096)
    except OSError:
        return False


def svg(opts, size=None, with_background=True, tag=False):
    parts = [SVG_TAG] if tag else []
    for color, alpha, polys in layers(opts, with_background):
        d = " ".join("M" + " L".join("%.2f %.2f" % pt for pt in p) + " Z" for p in polys)
        parts.append('<path d="%s" fill="%s"%s/>' % (d, color, ' fill-opacity="%.2f"' % alpha if alpha < 1 else ""))
    size_attr = ' width="%d" height="%d"' % (size, size) if size else ""
    vb = "0 0 64 64" if with_background else "2 12 60 42"
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="%s"%s>%s</svg>' % (vb, size_attr, "".join(parts))


# --------------------------------------------------------------------------
# raster + PNG
# --------------------------------------------------------------------------
def _rgb(c):
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)


def render(opts, size=512):
    """RGBA bytearray (size x size), anti-aliased."""
    buf = bytearray(size * size * 4)                 # transparent
    scale = size / 64.0
    sub = 4
    for color, alpha, polys in layers(opts):
        r0, g0, b0 = _rgb(color)
        edges = []
        for p in polys:
            n = len(p)
            for k in range(n):
                x1, y1 = p[k][0] * scale, p[k][1] * scale
                x2, y2 = p[(k + 1) % n][0] * scale, p[(k + 1) % n][1] * scale
                if y1 != y2:
                    edges.append((x1, y1, x2, y2))
        if not edges:
            continue
        ymin = max(0, int(min(min(e[1], e[3]) for e in edges)))
        ymax = min(size - 1, int(max(max(e[1], e[3]) for e in edges)) + 1)
        solid = bytes((r0, g0, b0, 255))
        for row in range(ymin, ymax + 1):
            spans = []                               # per sub-scanline: [(a, b), ...]
            for sidx in range(sub):
                sy = row + (sidx + 0.5) / sub
                xs = []
                for x1, y1, x2, y2 in edges:
                    if (y1 <= sy < y2) or (y2 <= sy < y1):
                        xs.append((x1 + (sy - y1) * (x2 - x1) / (y2 - y1), 1 if y2 > y1 else -1))
                xs.sort()
                cur, wind, start = [], 0, None
                for xv, dirv in xs:                  # non-zero rule (subpaths of one layer = union)
                    prev = wind
                    wind += dirv
                    if prev == 0 and wind != 0:
                        start = xv
                    elif prev != 0 and wind == 0 and start is not None:
                        a, b = max(0.0, start), min(float(size), xv)
                        if b > a:
                            cur.append((a, b))
                        start = None
                spans.append(cur)
            if not any(spans):
                continue
            # pixels covered by every sub-scanline (one span each) are filled in one go
            full_lo = full_hi = 0
            if all(len(sp) == 1 for sp in spans):
                full_lo = int(math.ceil(max(sp[0][0] for sp in spans)))
                full_hi = int(math.floor(min(sp[0][1] for sp in spans)))
                if full_hi <= full_lo:
                    full_lo = full_hi = 0
            cov = {}
            for sp in spans:
                for a, b in sp:
                    ia, ib = int(a), int(b)
                    if ia == ib:
                        cov[ia] = cov.get(ia, 0) + (b - a) / sub
                        continue
                    cov[ia] = cov.get(ia, 0) + (ia + 1 - a) / sub
                    for xi in range(ia + 1, ib):
                        if full_lo <= xi < full_hi:
                            continue
                        cov[xi] = cov.get(xi, 0) + 1.0 / sub
                    if ib < size:
                        cov[ib] = cov.get(ib, 0) + (b - ib) / sub
            base = row * size * 4
            if full_hi > full_lo:
                if alpha >= 1.0:
                    buf[base + full_lo * 4:base + full_hi * 4] = solid * (full_hi - full_lo)
                else:
                    for xi in range(full_lo, full_hi):
                        cov[xi] = 1.0
            for xi, c in cov.items():
                if full_lo <= xi < full_hi and alpha >= 1.0:
                    continue
                a = min(1.0, c) * alpha
                if a <= 0.003:
                    continue
                o = base + xi * 4
                da = buf[o + 3] / 255.0
                oa = a + da * (1 - a)
                if oa <= 0:
                    continue
                buf[o] = int((r0 * a + buf[o] * da * (1 - a)) / oa + .5)
                buf[o + 1] = int((g0 * a + buf[o + 1] * da * (1 - a)) / oa + .5)
                buf[o + 2] = int((b0 * a + buf[o + 2] * da * (1 - a)) / oa + .5)
                buf[o + 3] = int(oa * 255 + .5)
    return buf


def downscale(buf, size):
    """Halve an RGBA image (premultiplied box filter)."""
    half = size // 2
    out = bytearray(half * half * 4)
    for y in range(half):
        r1, r2 = (2 * y) * size * 4, (2 * y + 1) * size * 4
        for x in range(half):
            i = 8 * x
            px = (r1 + i, r1 + i + 4, r2 + i, r2 + i + 4)
            a = sum(buf[p + 3] for p in px)
            o = (y * half + x) * 4
            if a:
                for ch in range(3):
                    out[o + ch] = int(sum(buf[p + ch] * buf[p + 3] for p in px) / a + .5)
            out[o + 3] = int(a / 4.0 + .5)
    return out


def png_bytes(buf, size):
    raw = b"".join(b"\x00" + bytes(buf[y * size * 4:(y + 1) * size * 4]) for y in range(size))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def pngs(opts):
    """{size: png bytes} for 512, 256, 128, 64 (rendered once at 512, then halved)."""
    out, buf, size = {}, render(opts, 512), 512
    while size >= 64:
        out[size] = png_bytes(buf, size)
        if size > 64:
            buf, size = downscale(buf, size), size // 2
        else:
            break
    return out


# --------------------------------------------------------------------------
# apply to the LoxBerry plugin icon folder
# --------------------------------------------------------------------------
def icon_dir():
    return os.path.join(core.LBHOME, "webfrontend", "html", "system", "images", "icons", core.PLUGIN_FOLDER)


ORIGINAL_DIR = os.path.join(core.DATADIR, "logo_original")


def _signature(o):
    return json.dumps(normalize(o), sort_keys=True)


# LoxBerry shows icon.svg if present (LoxBerry::System: PLUGINDB_ICONURI), otherwise icon_64/128.png
# -> all of them are replaced, otherwise the plugin overview keeps showing the shipped icon.svg
ICON_FILES = ["icon.svg"] + ["icon_%d.png" % s for s in SIZES]


def _write(path, data):
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def apply(opts):
    """Write icon.svg and icon_64/128/256/512.png into the LoxBerry icon folder (originals are kept once)."""
    o = normalize(opts)
    d = icon_dir()
    if not os.path.isdir(d):
        raise core.StellantisError("Icon-Ordner nicht gefunden: %s" % d)
    if not os.access(d, os.W_OK):
        raise core.StellantisError("Keine Schreibrechte für %s" % d)
    os.makedirs(ORIGINAL_DIR, exist_ok=True)
    fresh = not os.path.exists(os.path.join(d, LOGO_STATE))      # folder holds the shipped icons -> keep them
    for name in ICON_FILES:
        src = os.path.join(d, name)
        if not os.path.exists(src):
            continue
        if name == "icon.svg":                                   # 0.10.0/0.10.1 never replaced it -> still the original
            if not _is_ours(src) and (fresh or not os.path.exists(os.path.join(ORIGINAL_DIR, name))):
                shutil.copy2(src, os.path.join(ORIGINAL_DIR, name))
        elif fresh:
            shutil.copy2(src, os.path.join(ORIGINAL_DIR, name))
    _write(os.path.join(d, "icon.svg"), svg(o, tag=True).encode("utf-8"))
    for s, data in pngs(o).items():
        _write(os.path.join(d, "icon_%d.png" % s), data)
    core.write_json(os.path.join(d, LOGO_STATE), {"settings": o, "signature": _signature(o), "ts": core.now_ts()})
    return d


def reset():
    """Restore the plugin's original icons."""
    d = icon_dir()
    restored = 0
    for name in ICON_FILES:
        src = os.path.join(ORIGINAL_DIR, name)
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(d, name))
            restored += 1
    try:
        os.remove(os.path.join(d, LOGO_STATE))
    except OSError:
        pass
    return restored


def ensure_applied(cfg):
    """Daemon start / after an upgrade (the installer re-creates the icon folder): re-apply the chosen logo."""
    opts = cfg.get("logo")
    if not opts or not opts.get("custom"):
        return False
    d = icon_dir()
    st = core.read_json(os.path.join(d, LOGO_STATE), {}) or {}
    if st.get("signature") == _signature(opts) and all(os.path.exists(os.path.join(d, n)) for n in ICON_FILES) \
            and _is_ours(os.path.join(d, "icon.svg")):
        return False
    apply(opts)
    return True


def catalog():
    return {"brands": {k: {"label": v[0], "color": v[1]} for k, v in BRANDS.items()},
            "types": {k: v["label"] for k, v in VEHICLES.items()},
            "body_colors": [{"color": c, "label": l} for c, l in BODY_COLORS]}
