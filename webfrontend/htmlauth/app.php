<?php
// Modern vehicle dashboard for the PC (LoxBerry login protected, same data/commands as the plugin tabs).
require_once "common.php";
$cfg = st_config();
st_preload(array('catalog', 'logo-svg'));
$catalog = st_r('catalog');
$logoSvg = st_r('logo-svg');
$cmdlabels = isset($catalog['commands']) ? $catalog['commands'] : array();
$folder = basename(LBPHTMLDIR);
$mapJson = '/plugins/' . $folder . '/map.php?key=' . rawurlencode($cfg['map_key'] ?? '') . '&json=1';
header('Cache-Control: no-store');
?><!doctype html>
<html lang="de">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Stellantis Vehicles</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script src="/plugins/<?=h($folder)?>/icons.js"></script>
<script src="/plugins/<?=h($folder)?>/placeicons.js"></script>
<script src="/plugins/<?=h($folder)?>/ticker.js"></script>
<style>
:root{--bg:#eef1f5;--card:#fff;--text:#18202a;--muted:#6b7684;--line:#e2e7ee;--accent:#2f6fde;--ok:#2e9d4c;--warn:#e09a17;--err:#d93a3a;
  --soft:#f4f6f9;--shadow:0 1px 2px rgba(16,24,40,.06),0 4px 16px rgba(16,24,40,.06);--radius:16px}
@media (prefers-color-scheme: dark){:root:not([data-theme=light]){--bg:#0f141a;--card:#18202a;--text:#e8edf3;--muted:#93a0b0;--line:#26313d;--soft:#1f2934;--shadow:0 1px 2px rgba(0,0,0,.4)}}
:root[data-theme=dark]{--bg:#0f141a;--card:#18202a;--text:#e8edf3;--muted:#93a0b0;--line:#26313d;--soft:#1f2934;--shadow:0 1px 2px rgba(0,0,0,.4)}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.45 -apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif}
a{color:var(--accent);text-decoration:none}
header{position:sticky;top:0;z-index:1000;display:flex;align-items:center;gap:14px;padding:10px 22px;background:var(--card);border-bottom:1px solid var(--line)}
header .logo{width:38px;height:38px;flex:none}
header h1{font-size:17px;margin:0;font-weight:650;white-space:nowrap}
.tabs{display:flex;gap:6px;flex-wrap:wrap;margin-left:10px}
.tab{padding:6px 14px;border-radius:999px;background:var(--soft);color:var(--text);cursor:pointer;border:1px solid transparent;font-size:14px}
.tab.on{background:var(--accent);color:#fff}
.spacer{flex:1}
.pill{display:inline-flex;align-items:center;gap:6px;padding:4px 11px;border-radius:999px;background:var(--soft);font-size:13px;color:var(--muted);white-space:nowrap}
.dot{width:8px;height:8px;border-radius:50%;background:var(--muted)}.dot.ok{background:var(--ok)}.dot.warn{background:var(--warn)}.dot.err{background:var(--err)}
.iconbtn{border:0;background:var(--soft);color:var(--text);border-radius:10px;padding:7px 10px;cursor:pointer;font-size:14px}
main{max-width:1400px;margin:0 auto;padding:22px;display:grid;grid-template-columns:repeat(12,1fr);gap:18px}
.card{background:var(--card);border-radius:var(--radius);box-shadow:var(--shadow);padding:18px 20px;min-width:0}
.card h2{font-size:14px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);margin:0 0 12px;font-weight:600}
.span8{grid-column:span 8}.span4{grid-column:span 4}.span6{grid-column:span 6}.span12{grid-column:span 12}
@media (max-width:1100px){.span8,.span4,.span6{grid-column:span 12}}
.hero{display:grid;grid-template-columns:minmax(220px,1.3fr) 1fr;gap:20px;align-items:center}
@media (max-width:700px){.hero{grid-template-columns:1fr}}
.car{width:100%;max-height:230px;display:flex;align-items:center;justify-content:center}
.car img{max-width:100%;max-height:230px;object-fit:contain}
.car svg{width:100%;max-height:200px}
.vname{font-size:26px;font-weight:700;margin:0}
.vsub{color:var(--muted);font-size:14px;margin:2px 0 12px}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
.chip{display:inline-flex;align-items:center;gap:6px;padding:5px 11px;border-radius:999px;background:var(--soft);font-size:13px}
.chip.ok{background:rgba(46,157,76,.14);color:var(--ok)}.chip.warn{background:rgba(224,154,23,.16);color:var(--warn)}.chip.err{background:rgba(217,58,58,.14);color:var(--err)}
.energy{display:flex;align-items:center;gap:22px}
.ring{position:relative;width:150px;height:150px;flex:none}
.ring svg{transform:rotate(-90deg)}
.ring .val{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center}
.ring .val b{font-size:34px;line-height:1}.ring .val span{color:var(--muted);font-size:13px}
.big{font-size:30px;font-weight:700}.lbl{color:var(--muted);font-size:13px}
.actions{display:grid;grid-template-columns:repeat(auto-fill,minmax(120px,1fr));gap:10px}
.act{display:flex;flex-direction:column;align-items:center;gap:8px;padding:14px 8px;border-radius:14px;border:1px solid var(--line);background:var(--soft);color:var(--text);
  cursor:pointer;font-size:13.5px;font-weight:550;transition:transform .08s,background .15s}
.act:hover{transform:translateY(-1px);border-color:var(--accent)}
.act svg{width:28px;height:28px}
.act.on{background:rgba(47,111,222,.12);border-color:var(--accent)}
.act.noabo{opacity:.5;border-style:dashed}
.act[disabled]{opacity:.4;cursor:not-allowed;transform:none}
.act.busy{position:relative;pointer-events:none;opacity:.7}
.act.busy::after{content:"";position:absolute;top:8px;right:8px;width:12px;height:12px;border:2px solid var(--accent);border-top-color:transparent;border-radius:50%;animation:spin .8s linear infinite}
@keyframes spin{to{transform:rotate(360deg)}}
.slider{display:flex;align-items:center;gap:12px;margin-top:14px;padding:12px 14px;border-radius:12px;background:var(--soft)}
.slider input{flex:1;accent-color:var(--accent)}
.slider b{min-width:46px;text-align:right}
.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px}
.tile{padding:12px 14px;border-radius:12px;background:var(--soft)}
.tile .v{font-size:19px;font-weight:650;margin-top:2px}
#map{height:320px;border-radius:12px;overflow:hidden;z-index:0}
.addr{margin-top:10px;font-weight:600}.muted{color:var(--muted);font-size:13px}
table{width:100%;border-collapse:collapse;font-size:14px}
td,th{padding:8px 6px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
th{color:var(--muted);font-weight:550;font-size:12.5px;text-transform:uppercase;letter-spacing:.04em}
.banner{grid-column:span 12;padding:12px 16px;border-radius:12px;background:rgba(224,154,23,.14);color:var(--text)}
#toast{position:fixed;right:22px;bottom:22px;display:flex;flex-direction:column;gap:8px;z-index:2000}
.toast{background:var(--card);border-left:4px solid var(--accent);box-shadow:var(--shadow);padding:10px 14px;border-radius:10px;max-width:380px;font-size:14px}
.toast.ok{border-color:var(--ok)}.toast.err{border-color:var(--err)}
.leaflet-container{background:var(--soft)}
header{flex-wrap:wrap;row-gap:8px}
@media (max-width:760px){header{padding:8px 12px}header h1{display:none}main{padding:12px;gap:12px}.toolbar .spacer{display:none}}
.views{display:flex;gap:2px;background:var(--soft);border-radius:12px;padding:3px;margin-left:8px}
.view{padding:6px 14px;border-radius:9px;cursor:pointer;font-size:14px;color:var(--muted);font-weight:550}
.view.on{background:var(--card);color:var(--text);box-shadow:0 1px 3px rgba(0,0,0,.12)}
.toolbar{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.toolbar .preset{padding:6px 12px;border-radius:999px;background:var(--soft);cursor:pointer;font-size:13.5px;border:1px solid transparent}
.toolbar .preset.on{border-color:var(--accent);color:var(--accent)}
.toolbar input,.toolbar select,td select,td input{background:var(--soft);color:var(--text);border:1px solid var(--line);border-radius:8px;padding:6px 8px;font:inherit;font-size:13.5px}
.btn{display:inline-flex;align-items:center;gap:6px;padding:7px 14px;border-radius:10px;background:var(--accent);color:#fff;border:0;cursor:pointer;font-size:13.5px;font-weight:550}
.btn.ghost{background:var(--soft);color:var(--text)}
.sum{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:10px;margin-top:14px}
#lbtable{max-height:620px;overflow:auto}
#lbtable tr.trip{cursor:pointer}#lbtable tr.trip:hover td{background:var(--soft)}
#lbtable tr.sel td{background:rgba(47,111,222,.10)}
#lbtable td input{width:100%;min-width:90px}
#lbmap{height:440px;border-radius:12px;overflow:hidden;z-index:0}
.del{border:0;background:none;color:var(--muted);cursor:pointer;font-size:16px}.del:hover{color:var(--err)}
#authbanner{max-width:1400px;margin:18px auto 0;padding:0 22px}
#authbanner .in{display:flex;align-items:center;gap:14px;padding:14px 18px;border-radius:var(--radius);background:rgba(217,58,58,.12);border:2px solid var(--err);color:var(--text)}
#authbanner .ico{flex:none;width:34px;height:34px;border-radius:50%;background:var(--err);color:#fff;font:bold 22px/34px sans-serif;text-align:center}
#authbanner .txt{flex:1}
#authbanner .btn{background:var(--err)}
@media (max-width:760px){#authbanner{padding:0 12px;margin-top:12px}#authbanner .in{flex-wrap:wrap}}
.span7{grid-column:span 7}.span5{grid-column:span 5}
@media (max-width:1100px){.span7,.span5{grid-column:span 12}}
</style>
</head>
<body>
<header>
<div class="logo"><?=isset($logoSvg['svg']) ? $logoSvg['svg'] : ''?></div>
<h1>Stellantis Vehicles</h1>
<nav class="views"><span class="view" data-view="overview">Übersicht</span><span class="view" data-view="logbook">Fahrtenbuch</span></nav>
<div class="tabs" id="tabs"></div>
<div class="spacer"></div>
<span class="pill" id="status"><span class="dot"></span>lädt …</span>
<button class="iconbtn" id="theme" title="Hell / Dunkel">◐</button>
<a class="iconbtn" href="index.php" title="Klassische Plugin-Ansicht">Plugin ⚙</a>
</header>
<div id="authbanner" style="display:none"></div>
<main id="main">
<div class="card span12">Lade Fahrzeugdaten …</div>
</main>
<div id="toast"></div>
<script>
var CMD = <?=json_encode($cmdlabels)?>, MAPJSON = <?=json_encode($mapJson)?>;
var VEHSVG = <?=json_encode(isset($logoSvg['vehicle']) ? $logoSvg['vehicle'] : '')?>;
var S = null, CUR = null, map = null, vMarker = null, placesDrawn = false, pending = {}, tripsCache = {}, sliding = 0;

// ---------------------------------------------------------------- helpers
function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]; }); }
function api(action, data) {
    var p = new URLSearchParams(data || {}); p.set('action', action);
    return fetch('ajax.php', {method: 'POST', body: p, credentials: 'same-origin'}).then(function (r) { return r.json(); });
}
function toast(text, kind) {
    var t = document.createElement('div'); t.className = 'toast ' + (kind || ''); t.textContent = text;
    document.getElementById('toast').appendChild(t); setTimeout(function () { t.remove(); }, 6000);
}
function ago(ts) {
    if (!ts) return '–';
    var s = Math.max(0, Date.now() / 1000 - ts);
    return s < 90 ? 'gerade eben' : s < 3600 ? 'vor ' + Math.round(s / 60) + ' min' : s < 86400 ? 'vor ' + Math.round(s / 3600) + ' h' : new Date(ts * 1000).toLocaleString('de-DE');
}
function num(v, d) { return (v === null || v === undefined || v === '') ? '–' : Number(v).toLocaleString('de-DE', {maximumFractionDigits: d == null ? 0 : d}); }
var IC = {
    lock: '<path d="M7 11V8a5 5 0 0 1 10 0v3"/><rect x="5" y="11" width="14" height="10" rx="2"/>',
    unlock: '<path d="M7 11V8a5 5 0 0 1 9.6-1.9"/><rect x="5" y="11" width="14" height="10" rx="2"/>',
    plug: '<path d="M9 2v6M15 2v6M7 8h10v4a5 5 0 0 1-10 0zM12 17v5"/>',
    stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>',
    climate: '<path d="M12 2v20M4.9 4.9l14.2 14.2M2 12h20M4.9 19.1 19.1 4.9"/>',
    horn: '<path d="M3 10v4h4l6 4V6L7 10zM16 9a4 4 0 0 1 0 6M19 6a8 8 0 0 1 0 12"/>',
    light: '<path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-4 10.5c.8.8 1 1.5 1 2.5h6c0-1 .2-1.7 1-2.5A6 6 0 0 0 12 3z"/>',
    wake: '<path d="M12 6v6l4 2"/><circle cx="12" cy="12" r="9"/>',
    limit: '<path d="M4 18h16M6 18V9M10 18V5M14 18v-6M18 18v-9"/>'
};
function icon(k) { return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">' + IC[k] + '</svg>'; }

// ---------------------------------------------------------------- render
function vehicles() { return (S && S.state && S.state.vehicles) || []; }
function vals(vin) { return ((S.state.values || {})[vin]) || {}; }
function rights(vin) { return ((S.state.rights || {})[vin]) || null; }

function renderTabs() {
    var vs = vehicles(), h = '';
    if (vs.length > 1) vs.forEach(function (v) {
        h += '<span class="tab' + (v.vin === CUR ? ' on' : '') + '" data-vin="' + esc(v.vin) + '">' + esc(v.name && v.name !== v.vin ? v.name : (v.label || v.vin)) + '</span>';
    });
    document.getElementById('tabs').innerHTML = h;
    document.querySelectorAll('.tab').forEach(function (t) { t.onclick = function () {
        CUR = t.dataset.vin; try { localStorage.setItem('st_app_vin', CUR); } catch (e) {} placesDrawn = false;
        if (VIEW === 'logbook') { var s = document.getElementById('lb-vin'); if (s) { s.value = CUR; lbLoad(); } renderTabs(); return; }
        render(true);
    }; });
}
function renderStatus() {
    var st = S.state, el = document.getElementById('status'), v = vals(CUR), ok = S.daemon === 'running' && !st.error;
    var cls = !ok ? 'err' : (v.online === 0 ? 'warn' : 'ok');
    el.innerHTML = '<span class="dot ' + cls + '"></span>' + (S.daemon !== 'running' ? 'Daemon gestoppt' : st.error ? esc(st.error.split(' – ')[0].slice(0, 90)) : 'aktualisiert ' + ago(v.updated || st.ts));
    el.title = st.error || '';
    // rejected login: the daemon stops polling until the user logs in again -> say so clearly
    var exp = (st.accounts || []).filter(function (a) { return /^Anmeldung abgelaufen/.test(a.error || ''); });
    var b = document.getElementById('authbanner');
    if (!exp.length) { b.style.display = 'none'; b.innerHTML = ''; return; }
    var who = (st.accounts || []).length > 1 ? ': ' + exp.map(function (a) { return esc(a.name || a.id); }).join(', ') : '';
    b.innerHTML = '<div class="in"><div class="ico">!</div><div class="txt"><b>Anmeldung abgelaufen' + who + '</b><br>'
        + 'Stellantis hat die gespeicherte Anmeldung abgelehnt. Bis zur neuen Anmeldung werden keine Fahrzeugdaten abgerufen, '
        + 'Remote-Befehle gehen nicht und die angezeigten Werte sind veraltet.</div>'
        + '<a class="btn" href="index.php?tab=login&amp;acc=' + encodeURIComponent(exp[0].id) + '">Jetzt neu anmelden</a></div>';
    b.style.display = 'block';
}
function actionsHtml(v, vin) {
    var st = S.state, r = rights(vin), remote = !!st.remote_enabled;
    var own = (vehicles().filter(function (x) { return x.vin === vin; })[0] || {}).commands;   // Uconnect / Leapmotor only
    function btn(cmd, label, ic, on) {
        if (own && own.indexOf(cmd) < 0) return '';
        var no = r && r.known && r.commands && r.commands[cmd] === false;
        return '<button class="act' + (on ? ' on' : '') + (no ? ' noabo' : '') + (pending[cmd] ? ' busy' : '') + '" data-cmd="' + cmd + '"' +
               (no ? ' data-noabo="1" title="Laut Abo nicht freigeschaltet"' : '') + (remote ? '' : ' disabled') + '>' + icon(ic) + label + '</button>';
    }
    var locked = v.doors_locked == 1, charging = v.charging == 1, clim = v.preconditioning == 1, lim = v.charging_limit == 1;
    var h = '<div class="actions">' +
        (locked ? btn('unlock', 'Entriegeln', 'unlock', true) : btn('lock', 'Verriegeln', 'lock', false)) +
        (charging ? btn('charge_stop', 'Laden stoppen', 'stop', true) : btn('charge_start', 'Laden starten', 'plug', false)) +
        (clim ? btn('precond_stop', 'Klima aus', 'climate', true) : btn('precond_start', 'Klima an', 'climate', false)) +
        (lim ? btn('charge_limit_off', 'Teilladung aus', 'limit', true) : btn('charge_limit_on', 'Teilladung an', 'limit', false)) +
        btn('horn', 'Hupe', 'horn') + btn('lights', 'Licht', 'light') + btn('wakeup', 'Aufwecken', 'wake') +
        (own ? (v.charge_schedule == 1 ? btn('charge_schedule_off', 'Ladeplan aus', 'plug', true) : btn('charge_schedule_on', 'Ladeplan ein', 'plug', false)) +
               (v.battery_preheating == 1 ? btn('battery_preheat_off', 'Vorheizen aus', 'climate', true) : btn('battery_preheat_on', 'Akku vorheizen', 'climate', false)) : '') + '</div>';
    var lv = Math.round((parseInt(v.charge_limit_setting, 10) || 0) / 5) * 5;
    if (!own || own.indexOf('set_charge_limit') >= 0)
        h += '<div class="slider"><span class="lbl">Ladelimit (' + (own ? 'Fahrzeug' : 'Plugin') + ')</span><input type="range" min="' + (own ? 15 : 0) + '" max="100" step="5" value="' + lv + '" id="limit"><b id="limitv">' + (lv ? lv + ' %' : 'aus') + '</b></div>';
    if (!remote) h += '<p class="muted">Fernbefehle sind nicht aktiviert – im Plugin unter <a href="index.php?tab=remote">Remote-Befehle</a> einrichten.</p>';
    return h;
}
function render(full) {
    var vs = vehicles();
    if (!vs.length) {
        document.getElementById('main').innerHTML = '<div class="card span12">Noch keine Fahrzeuge – bitte im Plugin unter <a href="index.php?tab=login">Anmeldung</a> einloggen.</div>';
        renderStatus(); return;
    }
    if (!CUR || !vs.some(function (x) { return x.vin === CUR; })) {
        var saved = null; try { saved = localStorage.getItem('st_app_vin'); } catch (e) {}
        CUR = vs.some(function (x) { return x.vin === saved; }) ? saved : vs[0].vin;
    }
    renderTabs(); renderStatus();
    if (VIEW === 'logbook') { if (!document.getElementById('lb-root')) lbBuild(); return; }
    if (sliding && Date.now() - sliding < 30000 && !full) return;
    var veh = vs.filter(function (x) { return x.vin === CUR; })[0], v = vals(CUR), st = S.state;
    var parts = sections(veh, v, st);
    var layout = document.getElementById('s-hero');
    if (!full && layout && layout.dataset.vin === CUR) {          // refresh: only the contents, the map stays
        ['hero', 'act', 'tiles', 'hist', 'mapinfo'].forEach(function (k) { document.getElementById('s-' + k).innerHTML = parts[k]; });
        bindActions();
        if (vMarker && v.latitude != null) {
            vMarker.setLatLng([Number(v.latitude), Number(v.longitude)]);
            vMarker.setIcon(vehicleIcon(v));
        }
        drawTrips();
        return;
    }
    var h = '<section class="card span8" id="s-hero" data-vin="' + esc(CUR) + '">' + parts.hero + '</section>' +
            '<section class="card span4"><h2>Bedienung</h2><div id="s-act">' + parts.act + '</div></section>' +
            '<section class="card span6"><h2>Standort</h2><div id="map"></div><div id="s-mapinfo">' + parts.mapinfo + '</div></section>' +
            '<section class="card span6"><h2>Fahrzeug</h2><div id="s-tiles">' + parts.tiles + '</div></section>' +
            '<section class="card span6"><h2>Letzte Fahrten</h2><div id="trips" class="muted">lade …</div></section>' +
            '<section class="card span6"><h2>Befehle</h2><div id="s-hist">' + parts.hist + '</div></section>';
    if (map) { map.remove(); map = null; vMarker = null; }
    document.getElementById('main').innerHTML = h;
    bindActions();
    drawMap(v);
    drawTrips();
}
var vehIconInfo = {};
function vehicleIcon(v) {
    var state = v.charging == 1 ? 'charging' : (v.moving == 1 ? 'moving' : 'parked'), i = vehIconInfo[CUR] || {};
    var html = i.icon_url ? '<img src="' + esc(i.icon_url) + '" style="width:40px;height:40px;border-radius:50%;border:3px solid #1f3a5f;background:#fff">'
             : (window.stIconBadge ? stIconBadge(i.icon || 'car', state, 44, i.name, state === 'parked' ? i.icon_color : '') : '🚗');
    return L.divIcon({className: '', html: html, iconSize: [44, 44], iconAnchor: [22, 22]});
}
function sections(veh, v, st) {
    var bat = v.battery != null ? Number(v.battery) : null, fuel = v.fuel != null ? Number(v.fuel) : null;
    var pct = bat != null ? bat : (fuel != null ? fuel : 0), C = 2 * Math.PI * 64;
    var ringCol = pct < 20 ? 'var(--err)' : pct < 40 ? 'var(--warn)' : 'var(--ok)';
    var doorsOpen = [['door_driver', 'Fahrertür'], ['door_passenger', 'Beifahrertür'], ['door_rear_left', 'hinten links'], ['door_rear_right', 'hinten rechts'], ['door_trunk', 'Heckklappe']]
        .filter(function (d) { return v[d[0]] == 1; }).map(function (d) { return d[1]; });
    var chips = [];
    chips.push(v.doors_locked == 1 ? '<span class="chip ok">🔒 verriegelt</span>' : v.doors_locked == 0 ? '<span class="chip warn">🔓 offen</span>' : '');
    if (v.charging == 1) chips.push('<span class="chip ok">⚡ lädt</span>');
    else if (v.plugged == 1) chips.push('<span class="chip">🔌 Kabel gesteckt</span>');
    if (v.preconditioning == 1) chips.push('<span class="chip ok">❄ Klimatisierung</span>');
    if (v.moving == 1) chips.push('<span class="chip warn">fährt ' + num(v.speed) + ' km/h</span>');
    if (doorsOpen.length) chips.push('<span class="chip err">offen: ' + esc(doorsOpen.join(', ')) + '</span>');
    if (v.place) chips.push('<span class="chip">📍 ' + esc(v.place) + '</span>');
    var pic = veh.picture ? '<img src="' + esc(veh.picture) + '" alt="" onerror="this.parentNode.innerHTML=VEHSVG">' : VEHSVG;
    var P = {};
    P.hero = '<div class="hero"><div class="car">' + pic + '</div><div>' +
         '<p class="vname">' + esc(veh.name && veh.name !== veh.vin ? veh.name : (veh.label || 'Fahrzeug')) + '</p>' +
         '<p class="vsub">' + esc([veh.brand, veh.label, veh.motorization].filter(Boolean).join(' · ')) + '<br><span class="muted">VIN ' + esc(veh.vin) + '</span></p>' +
         '<div class="energy"><div class="ring"><svg width="150" height="150"><circle cx="75" cy="75" r="64" fill="none" stroke="var(--line)" stroke-width="12"/>' +
         '<circle cx="75" cy="75" r="64" fill="none" stroke="' + ringCol + '" stroke-width="12" stroke-linecap="round" stroke-dasharray="' + (C * pct / 100) + ' ' + C + '"/></svg>' +
         '<div class="val"><b>' + (bat != null ? num(bat) : fuel != null ? num(fuel) : '–') + '<small style="font-size:16px">%</small></b><span>' + (bat != null ? 'Akku' : 'Tank') + '</span></div></div>' +
         '<div><div class="big">' + num(v.autonomy) + ' km</div><div class="lbl">Reichweite</div>' +
         (v.charging == 1 ? '<div style="margin-top:10px"><b>' + num(v.charging_rate) + ' km/h</b> <span class="lbl">Laderate</span><br><b>' + num(v.charging_remaining_min) + ' min</b> <span class="lbl">bis voll' +
              (v.charging_end ? ' (' + new Date(v.charging_end * 1000).toLocaleTimeString('de-DE', {hour: '2-digit', minute: '2-digit'}) + ')' : '') + '</span></div>' : '') +
         '</div></div><div class="chips">' + chips.join('') + '</div></div></div>';
    P.act = actionsHtml(v, CUR);
    P.mapinfo = '<div class="addr">' + esc(v.address || '') + '</div>' +
         '<div class="muted">' + (v.place ? esc(v.place) + ' · ' : '') + (v.distance_home_km != null ? num(v.distance_home_km, 1) + ' km nach Hause · ' : '') + 'Position ' + ago(v.position_updated || v.updated) + '</div>';
    P.tiles = '<div class="tiles">' + [
        ['Kilometerstand', num(v.mileage) + ' km'], ['Außentemperatur', v.temperature != null ? num(v.temperature, 1) + ' °C' : '–'],
        ['Ladestatus', esc(v.charging_status || '–')], ['Lademodus', esc(v.charging_mode || '–')],
        ['Teilladung', v.charging_limit == 1 ? 'aktiv' : v.charging_limit == 0 ? 'aus' : '–'], ['12-V-Batterie', v.service_battery_voltage != null ? num(v.service_battery_voltage, 1) : '–'],
        ['Wartung in', (v.mileage_before_maintenance != null ? num(v.mileage_before_maintenance) + ' km' : '–') + (v.days_before_maintenance != null ? ' / ' + num(v.days_before_maintenance) + ' Tg.' : '')],
        ['SoH Akku', v.battery_health_capacity != null ? num(v.battery_health_capacity) + ' %' : '–'],
        ['Zündung', v.engine == 1 ? 'an' : v.engine == 0 ? 'aus' : '–'], ['Letzte Fahrt', v.last_trip_km != null ? num(v.last_trip_km, 1) + ' km · ' + num(v.last_trip_min) + ' min' : '–'],
        ['Letzte Ladung', v.last_charge_min != null ? (v.last_charge_kwh != null ? num(v.last_charge_kwh, 1) + ' kWh · ' : '') + (v.last_charge_percent != null ? '+' + num(v.last_charge_percent) + ' % · ' : '') + num(v.last_charge_min) + ' min' : '–']
    ].map(function (t) { return '<div class="tile"><div class="lbl">' + t[0] + '</div><div class="v">' + t[1] + '</div></div>'; }).join('') + '</div>';
    var hist = (st.history || []).filter(function (e) { return e.vin === CUR; }).slice(0, 8);
    P.hist = hist.length ? '<table><tr><th>Zeit</th><th>Befehl</th><th>Ergebnis</th></tr>' + hist.map(function (e) {
        return '<tr><td>' + new Date(e.ts * 1000).toLocaleString('de-DE', {day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit'}) + '</td><td>' + esc(CMD[e.cmd] || e.cmd) + '</td><td>' + esc(e.result) + '</td></tr>';
    }).join('') + '</table>' : '<p class="muted">Noch keine Befehle.</p>';
    return P;
}

// ---------------------------------------------------------------- map / trips
function drawMap(v) {
    if (v.latitude == null || !window.L) { document.getElementById('map').innerHTML = '<p class="muted" style="padding:20px">Keine Position.</p>'; return; }
    map = L.map('map', {zoomControl: true, attributionControl: true});
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {maxZoom: 19, attribution: '&copy; OpenStreetMap'}).addTo(map);
    var ll = [Number(v.latitude), Number(v.longitude)];
    map.setView(ll, 16);
    vMarker = L.marker(ll, {icon: vehicleIcon(v)}).addTo(map);
    fetch(MAPJSON, {cache: 'no-store'}).then(function (r) { return r.json(); }).then(function (d) {
        var veh = (d.vehicles || []).filter(function (x) { return x.vin === CUR; })[0];
        if (veh) { vehIconInfo[CUR] = veh; if (vMarker) vMarker.setIcon(vehicleIcon(vals(CUR))); }
        (d.places || []).forEach(function (p) {
            L.circle([p.lat, p.lon], {radius: p.radius || 100, color: window.stPlaceColor ? stPlaceColor(p) : '#546e7a', weight: 1, fillOpacity: .08, interactive: false}).addTo(map);
            if (window.stPlaceMarkerHtml) L.marker([p.lat, p.lon], {zIndexOffset: -100, icon: L.divIcon({className: '', html: stPlaceMarkerHtml(p, 28), iconSize: [28, 28], iconAnchor: [14, 14]})}).addTo(map).bindTooltip(esc(p.name));
        });
    }).catch(function () {});
    setTimeout(function () { if (map) map.invalidateSize(); }, 150);
}
function drawTrips() {
    var c = tripsCache[CUR];
    if (c && Date.now() - c.t < 120000) return showTrips(c.trips);
    var to = new Date(), from = new Date(Date.now() - 30 * 86400000);
    var f = function (d) { return d.toISOString().slice(0, 10); };
    api('logbook', {from: f(from), to: f(to), vin: CUR}).then(function (r) {
        var trips = (r.trips || []).slice(-6).reverse();
        tripsCache[CUR] = {t: Date.now(), trips: trips};
        showTrips(trips);
    }).catch(function () { var el = document.getElementById('trips'); if (el) el.textContent = 'Fahrtenbuch nicht verfügbar.'; });
}
function showTrips(trips) {
    var el = document.getElementById('trips'); if (!el) return;
    if (!trips.length) { el.innerHTML = 'Keine Fahrten in den letzten 30 Tagen.'; return; }
    el.className = '';
    el.innerHTML = '<table><tr><th>Start</th><th>Strecke</th><th>km</th><th>min</th></tr>' + trips.map(function (t) {
        return '<tr><td>' + new Date(t.start_ts * 1000).toLocaleString('de-DE', {day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit'}) + '</td><td>' +
            esc(t.start_place || t.start_address || '?') + ' → ' + esc(t.end_place || t.end_address || '?') + '</td><td>' + num(t.distance_km, 1) + '</td><td>' + num(t.duration_min) + '</td></tr>';
    }).join('') + '</table><p class="muted"><a href="index.php?tab=logbook">Ganzes Fahrtenbuch</a></p>';
}

// ---------------------------------------------------------------- commands
function bindActions() {
    document.querySelectorAll('.act').forEach(function (b) {
        b.onclick = function () {
            var cmd = b.dataset.cmd;
            if (b.dataset.noabo && !confirm('Dieser Befehl ist laut Abo nicht freigeschaltet. Trotzdem senden?')) return;
            if (cmd === 'unlock' && !confirm('Fahrzeug wirklich entriegeln?')) return;
            send(cmd);
        };
    });
    var lim = document.getElementById('limit');
    if (lim) {
        lim.oninput = function () { sliding = Date.now(); document.getElementById('limitv').textContent = +lim.value ? lim.value + ' %' : 'aus'; };
        lim.onchange = function () {
            sliding = 0;
            api('command', {vin: CUR, cmd: 'set_charge_limit', param: lim.value}).then(function (r) {
                toast(r.ok ? 'Ladelimit gesetzt: ' + (+lim.value ? lim.value + ' %' : 'aus') : (r.error || 'Fehler'), r.ok ? 'ok' : 'err');
            });
        };
    }
}
function send(cmd) {
    pending[cmd] = {t: Date.now() / 1000 - 2, vin: CUR};
    render();
    api('command', {vin: CUR, cmd: cmd}).then(function (r) {
        if (!r.ok) { delete pending[cmd]; toast(r.error || 'Fehler', 'err'); render(); return; }
        toast('Gesendet: ' + (CMD[cmd] || cmd) + ' – warte auf das Fahrzeug …');
        fastPoll(90);
    });
}
var fastUntil = 0;
function fastPoll(sec) { fastUntil = Date.now() + sec * 1000; }
function checkPending() {
    var hist = (S.state.history || []);
    Object.keys(pending).forEach(function (cmd) {
        var p = pending[cmd];
        var e = hist.filter(function (h) { return h.cmd === cmd && h.vin === p.vin && h.ts >= p.t; })[0];
        if (!e) { if (Date.now() / 1000 - p.t > 330) delete pending[cmd]; return; }
        var final = !/^läuft|schläft/.test(e.result);
        toast((CMD[cmd] || cmd) + ': ' + e.result, /OK/.test(e.result) ? 'ok' : (final && !/^wartet/.test(e.result) ? 'err' : ''));
        if (final) delete pending[cmd]; else p.t = e.ts + 1;
    });
}

// ---------------------------------------------------------------- Fahrtenbuch
var VIEW = (location.hash === '#fahrtenbuch') ? 'logbook' : 'overview', lbMap = null, lbLayer = null, LB = {trips: [], purposes: {}, sel: null, preset: 'month'};
function setView(v) {
    VIEW = v;
    history.replaceState(null, '', v === 'logbook' ? '#fahrtenbuch' : '#');
    document.querySelectorAll('.view').forEach(function (e) { e.classList.toggle('on', e.dataset.view === v); });
    if (v === 'logbook') { if (map) { map.remove(); map = null; vMarker = null; } }
    else if (lbMap) { lbMap.remove(); lbMap = null; }
    document.getElementById('main').innerHTML = '';
    if (S) render(true);
}
function ymd(d) { var z = function (n) { return (n < 10 ? '0' : '') + n; }; return d.getFullYear() + '-' + z(d.getMonth() + 1) + '-' + z(d.getDate()); }
function lbRange(p) {
    var now = new Date(), f = new Date(now), t = new Date(now);
    if (p === 'today') { /* today */ }
    else if (p === '7d') f.setDate(now.getDate() - 6);
    else if (p === 'month') f = new Date(now.getFullYear(), now.getMonth(), 1);
    else if (p === 'lastmonth') { f = new Date(now.getFullYear(), now.getMonth() - 1, 1); t = new Date(now.getFullYear(), now.getMonth(), 0); }
    else if (p === 'year') f = new Date(now.getFullYear(), 0, 1);
    LB.preset = p;
    document.getElementById('lb-from').value = ymd(f); document.getElementById('lb-to').value = ymd(t);
    document.querySelectorAll('.preset').forEach(function (e) { e.classList.toggle('on', e.dataset.p === p); });
    lbLoad();
}
function lbBuild() {
    var vs = vehicles();
    var opts = '<option value="">alle Fahrzeuge</option>' + vs.map(function (v) {
        return '<option value="' + esc(v.vin) + '"' + (v.vin === CUR ? ' selected' : '') + '>' + esc(v.name && v.name !== v.vin ? v.name : (v.label || v.vin)) + '</option>'; }).join('');
    document.getElementById('main').innerHTML =
        '<section class="card span12" id="lb-root"><div class="toolbar">' +
        [['today', 'Heute'], ['7d', '7 Tage'], ['month', 'Dieser Monat'], ['lastmonth', 'Letzter Monat'], ['year', 'Dieses Jahr']].map(function (p) {
            return '<span class="preset" data-p="' + p[0] + '">' + p[1] + '</span>'; }).join('') +
        '<span class="spacer"></span><input type="date" id="lb-from"> – <input type="date" id="lb-to">' +
        '<select id="lb-vin">' + opts + '</select><a class="btn" id="lb-xlsx" href="#">⬇ Excel</a></div>' +
        '<div class="sum" id="lb-sum"></div></section>' +
        '<section class="card span7"><h2>Fahrten</h2><div id="lbtable" class="muted">lade …</div></section>' +
        '<section class="card span5"><h2>Strecke</h2><div id="lbmap"></div><div id="lb-info" class="muted" style="margin-top:8px">Fahrt in der Liste anklicken.</div></section>';
    document.querySelectorAll('.preset').forEach(function (e) { e.onclick = function () { lbRange(e.dataset.p); }; });
    ['lb-from', 'lb-to'].forEach(function (id) { document.getElementById(id).onchange = function () {
        LB.preset = ''; document.querySelectorAll('.preset').forEach(function (e) { e.classList.remove('on'); }); lbLoad(); }; });
    document.getElementById('lb-vin').onchange = lbLoad;
    if (window.L) {
        lbMap = L.map('lbmap');
        L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {maxZoom: 19, attribution: '&copy; OpenStreetMap'}).addTo(lbMap);
        lbLayer = L.layerGroup().addTo(lbMap);
        var v = vals(CUR);
        lbMap.setView(v.latitude != null ? [Number(v.latitude), Number(v.longitude)] : [47.7, 13.3], v.latitude != null ? 12 : 7);
    }
    lbRange(LB.preset || 'month');
}
function lbLoad() {
    var f = document.getElementById('lb-from').value, t = document.getElementById('lb-to').value, vin = document.getElementById('lb-vin').value;
    document.getElementById('lb-xlsx').href = 'ajax.php?action=logbook-xlsx&from=' + encodeURIComponent(f) + '&to=' + encodeURIComponent(t) + '&vin=' + encodeURIComponent(vin);
    api('logbook', {from: f, to: t, vin: vin}).then(function (r) {
        if (!r.ok) { document.getElementById('lbtable').textContent = r.error || 'Fehler'; return; }
        LB.trips = (r.trips || []).slice().reverse(); LB.purposes = r.purposes || {};
        lbRender();
        if (LB.trips.length && (!LB.sel || !LB.trips.some(function (x) { return x.id === LB.sel; }))) lbShow(LB.trips[0].id);
        else if (!LB.trips.length && lbLayer) { lbLayer.clearLayers(); document.getElementById('lb-info').textContent = 'Keine Fahrten im Zeitraum.'; }
    });
}
function lbRender() {
    var T = LB.trips, km = 0, min = 0, biz = 0;
    T.forEach(function (t) { km += Number(t.distance_km) || 0; min += Number(t.duration_min) || 0; if (t.purpose === 'business') biz += Number(t.distance_km) || 0; });
    var multi = !document.getElementById('lb-vin').value && vehicles().length > 1;
    document.getElementById('lb-sum').innerHTML = [['Fahrten', num(T.length)], ['Strecke', num(km, 1) + ' km'],
        ['Fahrzeit', Math.floor(min / 60) + ' h ' + (min % 60) + ' min'], ['Ø pro Fahrt', T.length ? num(km / T.length, 1) + ' km' : '–'],
        ['davon dienstlich', num(biz, 1) + ' km']].map(function (x) {
        return '<div class="tile"><div class="lbl">' + x[0] + '</div><div class="v">' + x[1] + '</div></div>'; }).join('');
    if (!T.length) { document.getElementById('lbtable').innerHTML = '<p class="muted">Keine Fahrten im gewählten Zeitraum.</p>'; return; }
    var popts = function (cur) { return Object.keys(LB.purposes).map(function (k) {
        return '<option value="' + k + '"' + (k === (cur || '') ? ' selected' : '') + '>' + esc(LB.purposes[k] || '–') + '</option>'; }).join(''); };
    var h = '<table><tr><th>Datum</th><th>Strecke</th><th>km</th><th>Dauer</th><th>Zweck</th><th>Notiz</th><th></th></tr>';
    T.forEach(function (t) {
        var d = new Date(t.start_ts * 1000), e = new Date(t.end_ts * 1000), hm = {hour: '2-digit', minute: '2-digit'};
        h += '<tr class="trip' + (t.id === LB.sel ? ' sel' : '') + '" data-id="' + esc(t.id) + '"><td style="white-space:nowrap">' +
             d.toLocaleDateString('de-DE', {weekday: 'short', day: '2-digit', month: '2-digit'}) + '<br><span class="muted">' +
             d.toLocaleTimeString('de-DE', hm) + '–' + e.toLocaleTimeString('de-DE', hm) + '</span></td><td>' +
             (multi ? '<span class="muted">' + esc(t.vehicle || '') + '</span><br>' : '') +
             esc(t.start_place || t.start_address || '?') + '<br><span class="muted">→ ' + esc(t.end_place || t.end_address || '?') + '</span></td>' +
             '<td><b>' + num(t.distance_km, 1) + '</b></td><td style="white-space:nowrap">' + num(t.duration_min) + ' min' +
             (t.avg_speed ? '<br><span class="muted">Ø ' + num(t.avg_speed) + ' km/h</span>' : '') + '</td>' +
             '<td><select data-f="purpose">' + popts(t.purpose) + '</select></td>' +
             '<td><input data-f="note" value="' + esc(t.note || '') + '" maxlength="200" placeholder="Notiz"></td>' +
             '<td><button class="del" title="Fahrt löschen">🗑</button></td></tr>';
    });
    document.getElementById('lbtable').innerHTML = h + '</table>';
    document.querySelectorAll('#lbtable tr.trip').forEach(function (row) {
        var id = row.dataset.id;
        row.onclick = function (ev) { if (/SELECT|INPUT|BUTTON|OPTION/.test(ev.target.tagName)) return; lbShow(id); };
        row.querySelectorAll('[data-f]').forEach(function (el) {
            el.onchange = function () {
                var t = LB.trips.filter(function (x) { return x.id === id; })[0], data = {id: id, purpose: t.purpose || '', note: t.note || ''};
                data[el.dataset.f] = el.value;
                api('logbook-update', data).then(function (r) {
                    if (r.ok) { t[el.dataset.f] = el.value; toast('Fahrt gespeichert', 'ok'); lbRender(); } else toast(r.error || 'Fehler', 'err');
                });
            };
        });
        row.querySelector('.del').onclick = function () {
            if (!confirm('Diese Fahrt aus dem Fahrtenbuch löschen?')) return;
            api('logbook-delete', {id: id}).then(function (r) { toast(r.ok ? 'Fahrt gelöscht' : (r.error || 'Fehler'), r.ok ? 'ok' : 'err'); if (r.ok) lbLoad(); });
        };
    });
}
function lbShow(id) {
    LB.sel = id;
    document.querySelectorAll('#lbtable tr.trip').forEach(function (r) { r.classList.toggle('sel', r.dataset.id === id); });
    var t = LB.trips.filter(function (x) { return x.id === id; })[0];
    if (t) document.getElementById('lb-info').innerHTML = '<b>' + esc(t.start_place || t.start_address || '?') + ' → ' + esc(t.end_place || t.end_address || '?') + '</b><br>' +
        num(t.distance_km, 1) + ' km · ' + num(t.duration_min) + ' min' + (t.max_speed ? ' · max. ' + num(t.max_speed) + ' km/h' : '') +
        (t.start_battery != null && t.end_battery != null ? ' · Akku ' + num(t.start_battery) + ' % → ' + num(t.end_battery) + ' %' : '');
    if (!lbMap) return;
    api('logbook-trip', {id: id}).then(function (r) {
        lbLayer.clearLayers();
        var pts = ((r.trip || {}).points || []).filter(function (p) { return p && p[0] != null; }).map(function (p) { return [Number(p[0]), Number(p[1])]; });
        if (!pts.length && t && t.start_lat != null) pts = [[t.start_lat, t.start_lon], [t.end_lat, t.end_lon]];
        if (!pts.length) return;
        L.polyline(pts, {color: '#2f6fde', weight: 5, opacity: .85}).addTo(lbLayer);
        L.circleMarker(pts[0], {radius: 7, color: '#2e9d4c', fillColor: '#fff', fillOpacity: 1, weight: 4}).addTo(lbLayer).bindTooltip('Start');
        L.circleMarker(pts[pts.length - 1], {radius: 7, color: '#d93a3a', fillColor: '#d93a3a', fillOpacity: 1, weight: 4}).addTo(lbLayer).bindTooltip('Ziel');
        lbMap.invalidateSize();
        lbMap.fitBounds(pts, {padding: [30, 30], maxZoom: 16});
    });
}
document.querySelectorAll('.view').forEach(function (e) { e.onclick = function () { if (VIEW !== e.dataset.view) setView(e.dataset.view); }; });
document.querySelectorAll('.view').forEach(function (e) { e.classList.toggle('on', e.dataset.view === VIEW); });

// ---------------------------------------------------------------- loop / theme
var lastPoll = 0;
function poll(force) {
    var interval = Date.now() < fastUntil ? 3000 : 10000;
    if (!force && (document.hidden || Date.now() - lastPoll < interval - 200)) return;
    lastPoll = Date.now();
    api('state').then(function (r) {
        var first = !S; S = r; stTicker(r.state);
        if (Object.keys(pending).length) checkPending();
        render(first);
    }).catch(function () { var el = document.getElementById('status'); el.innerHTML = '<span class="dot err"></span>keine Verbindung zum LoxBerry'; });
}
(function () {
    var th = null; try { th = localStorage.getItem('st_app_theme'); } catch (e) {}
    if (th) document.documentElement.setAttribute('data-theme', th);
    document.getElementById('theme').onclick = function () {
        var dark = document.documentElement.getAttribute('data-theme') === 'dark' ||
                   (!document.documentElement.getAttribute('data-theme') && window.matchMedia('(prefers-color-scheme: dark)').matches);
        var n = dark ? 'light' : 'dark'; document.documentElement.setAttribute('data-theme', n);
        try { localStorage.setItem('st_app_theme', n); } catch (e) {}
    };
})();
poll(true);
setInterval(function () { poll(false); }, 1000);
document.addEventListener('visibilitychange', function () { if (!document.hidden) poll(false); });
</script>
</body>
</html>
