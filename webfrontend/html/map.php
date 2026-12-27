<?php
// Vehicle location map (no LoxBerry login needed, protected by the map key).
//   http://<loxberry>/plugins/stellantis/map.php?key=<map_key>
// Optional parameters:
//   vin=<vehicle>    show only this vehicle (VIN, topic id or friendly name)
//   zoom=16          initial zoom level (3-19)
//   refresh=30       update interval in seconds (min. 10)
//   follow=1         keep the vehicle centred (0 = map stays where you moved it)
//   json=1           return the positions as JSON instead of the map page
require_once "loxberry_system.php";
require_once "labels.inc.php";

$cfg = json_decode(@file_get_contents(LBPCONFIGDIR . '/stellantis.json'), true);
$key = isset($_GET['key']) ? (string)$_GET['key'] : '';
if (!is_array($cfg) || empty($cfg['map_key']) || !hash_equals((string)$cfg['map_key'], $key)) {
    http_response_code(403);
    header('Content-Type: text/plain; charset=utf-8');
    echo "forbidden - Kartenlink mit gültigem Schlüssel aus den Plugin-Einstellungen verwenden";
    exit;
}

$onlyVin = isset($_GET['vin']) ? st_vehicle_query($_GET['vin']) : '';

function vehicle_positions($onlyVin) {
    global $cfg;
    $state = json_decode(@file_get_contents(LBPLOGDIR . '/state.json'), true);   // RAM disk
    $out = array();
    if (!is_array($state) || empty($state['vehicles'])) return $out;
    foreach ($state['vehicles'] as $v) {
        $vin = $v['vin'];
        if (!st_vehicle_matches($v, $onlyVin)) continue;
        $val = isset($state['values'][$vin]) ? $state['values'][$vin] : array();
        if (!isset($val['latitude']) || !isset($val['longitude']) || $val['latitude'] === null) continue;
        $vc = isset($cfg['vehicles'][$vin]) ? $cfg['vehicles'][$vin] : array();
        $iconUrl = isset($vc['map_icon_url']) ? (string)$vc['map_icon_url'] : '';
        $out[] = array(
            'vin' => $vin,
            'icon' => !empty($vc['map_icon']) ? preg_replace('/[^a-z]/', '', $vc['map_icon']) : 'car',
            'icon_url' => preg_match('#^(https?://|/)#i', $iconUrl) ? $iconUrl : '',
            'icon_color' => (isset($vc['map_color']) && preg_match('/^#[0-9a-fA-F]{6}$/', $vc['map_color'])) ? $vc['map_color'] : '',
            'name' => (!empty($v['name']) && $v['name'] !== $vin) ? $v['name']
                      : trim((isset($v['brand']) ? $v['brand'] : '') . ' ' . (isset($v['label']) ? $v['label'] : '')),
            'lat' => (float)$val['latitude'],
            'lon' => (float)$val['longitude'],
            'address' => isset($val['address']) ? $val['address'] : '',
            'place' => isset($val['place']) ? $val['place'] : '',
            'battery' => isset($val['battery']) ? $val['battery'] : null,
            'fuel' => isset($val['fuel']) ? $val['fuel'] : null,
            'autonomy' => isset($val['autonomy']) ? $val['autonomy'] : null,
            'charging' => isset($val['charging']) ? $val['charging'] : null,
            'moving' => isset($val['moving']) ? $val['moving'] : null,
            'locked' => isset($val['doors_locked']) ? $val['doors_locked'] : null,
            'updated' => isset($val['position_updated']) && $val['position_updated'] ? $val['position_updated']
                         : (isset($val['updated']) ? $val['updated'] : null),
        );
    }
    return $out;
}

if (!empty($_GET['json'])) {
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: no-store');
    $places = array();
    foreach ((isset($cfg['places']) && is_array($cfg['places']) ? $cfg['places'] : array()) as $pl) {
        $iu = isset($pl['icon_url']) ? (string)$pl['icon_url'] : '';
        $places[] = array('name' => isset($pl['name']) ? $pl['name'] : '', 'type' => isset($pl['type']) ? $pl['type'] : 'other',
                          'lat' => (float)$pl['lat'], 'lon' => (float)$pl['lon'], 'radius' => (int)$pl['radius'],
                          'icon' => isset($pl['icon']) ? preg_replace('/[^a-z_]/', '', $pl['icon']) : '',
                          'color' => (isset($pl['color']) && preg_match('/^#[0-9a-fA-F]{6}$/', $pl['color'])) ? $pl['color'] : '',
                          'icon_url' => preg_match('#^(https?://|/)#i', $iu) ? $iu : '');
    }
    echo json_encode(array('ok' => true, 'ts' => time(), 'vehicles' => vehicle_positions($onlyVin), 'places' => $places),
                     JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
    exit;
}

$zoom = isset($_GET['zoom']) ? max(3, min(19, intval($_GET['zoom']))) : 16;
$refresh = isset($_GET['refresh']) ? max(10, intval($_GET['refresh'])) : 30;
$follow = !isset($_GET['follow']) || $_GET['follow'] !== '0';
$jsonUrl = 'map.php?' . http_build_query(array('key' => $key, 'vin' => $onlyVin, 'json' => 1));
header('Cache-Control: no-store');
?><!doctype html>
<html lang="de">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Fahrzeugstandort</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script src="icons.js"></script>
<script src="placeicons.js"></script>
<style>
html, body { height: 100%; margin: 0; font-family: -apple-system, "Segoe UI", Roboto, sans-serif; background: #e5e3df; }
#map { position: absolute; inset: 0; }
.info { position: absolute; z-index: 1000; left: 10px; right: 10px; bottom: 16px; max-width: 420px;
        background: rgba(255,255,255,.95); border-radius: 8px; padding: 10px 14px; box-shadow: 0 2px 8px rgba(0,0,0,.25);
        font-size: 14px; line-height: 1.4; }
.info h3 { margin: 0 0 4px; font-size: 15px; }
.info .muted { color: #666; font-size: 12px; }
.info .addr { font-weight: 600; }
.empty { position: absolute; z-index: 1000; top: 40%; left: 0; right: 0; text-align: center; font-size: 16px; color: #333; }
.car-icon { background: #1f3a5f; border: 3px solid #fff; border-radius: 50%; box-shadow: 0 1px 6px rgba(0,0,0,.5);
            color: #fff; font-size: 18px; line-height: 30px; text-align: center; }
.car-icon.charging { background: #6dac20; }
.img-icon { width: 38px; height: 38px; border-radius: 50%; border: 3px solid #1f3a5f; background: #fff; overflow: hidden;
            box-shadow: 0 1px 6px rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; }
.img-icon img { max-width: 30px; max-height: 30px; }
.leaflet-marker-icon svg { filter: drop-shadow(0 1px 3px rgba(0,0,0,.5)); }
.car-icon.moving { background: #e67e22; }
</style>
</head>
<body>
<div id="map"></div>
<div id="info" class="info" style="display:none"></div>
<div id="empty" class="empty" style="display:none">Noch keine Position verfügbar.</div>
<script>
var JSON_URL = <?=json_encode($jsonUrl)?>;
var ZOOM = <?=$zoom?>, REFRESH = <?=$refresh?> * 1000, FOLLOW = <?=$follow ? 'true' : 'false'?>;
var map = L.map('map', {zoomControl: true}).setView([48.2, 16.37], 6);
L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
}).addTo(map);
var markers = {}, first = true, userMoved = false, placesDrawn = false;
map.on('dragstart', function () { userMoved = true; });

function esc(s) { return String(s === null || s === undefined ? '' : s).replace(/[&<>"]/g, function (c) {
    return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
function fmt(ts) { return ts ? new Date(ts * 1000).toLocaleString('de-DE') : '-'; }
function icon(v) {
    var state = v.charging == 1 ? 'charging' : (v.moving == 1 ? 'moving' : 'parked');
    var html;
    if (v.icon_url) {   // own image (e.g. a logo the user provides)
        var ring = window.ST_ICON_COLORS ? ST_ICON_COLORS[state] : '#1f3a5f';
        html = '<div class="img-icon" style="border-color:' + ring + '"><img src="' + esc(v.icon_url) + '" alt=""></div>';
    } else if (window.stIconBadge) {
        html = stIconBadge(v.icon, state, 44, v.name, state === 'parked' ? v.icon_color : '');
    } else {
        html = '<div class="car-icon" style="width:30px;height:30px">&#128663;</div>';
    }
    return L.divIcon({className: '', html: html, iconSize: [44, 44], iconAnchor: [22, 22], popupAnchor: [0, -22]});
}
function details(v) {
    var parts = [];
    if (v.battery !== null) parts.push('Akku ' + esc(v.battery) + ' %');
    if (v.fuel !== null) parts.push('Tank ' + esc(v.fuel) + ' %');
    if (v.autonomy !== null) parts.push(esc(v.autonomy) + ' km');
    if (v.charging == 1) parts.push('lädt');
    if (v.moving == 1) parts.push('fährt');
    if (v.locked !== null) parts.push(v.locked == 1 ? 'verriegelt' : 'offen');
    return '<h3>' + esc(v.name || v.vin) + (v.place ? ' · ' + esc(v.place) : '') + '</h3>' +
        (v.address ? '<div class="addr">' + esc(v.address) + '</div>' : '') +
        '<div>' + parts.join(' · ') + '</div>' +
        '<div class="muted">Position vom ' + fmt(v.updated) + ' · ' + v.lat.toFixed(5) + ', ' + v.lon.toFixed(5) +
        ' · <a href="https://www.google.com/maps/search/?api=1&query=' + v.lat + ',' + v.lon + '" target="_blank">Google Maps</a></div>';
}
function update() {
    fetch(JSON_URL, {cache: 'no-store'}).then(function (r) { return r.json(); }).then(function (d) {
        var vs = d.vehicles || [], seen = {}, pts = [];
        if (!placesDrawn && d.places) {
            var col = {home: '#1f3a5f', work: '#8e24aa', charging: '#3f8f1f', shopping: '#d9731a', family: '#c2185b', other: '#546e7a'};
            var placePane = map.createPane('places');
            placePane.style.zIndex = 450;                     // below the vehicle markers (600)
            d.places.forEach(function (p) {
                var c = window.stPlaceColor ? stPlaceColor(p) : (col[p.type] || '#546e7a');
                L.circle([p.lat, p.lon], {radius: p.radius || 100, color: c, weight: 1, fillOpacity: .08,
                                          interactive: false}).addTo(map);
                if (window.stPlaceMarkerHtml) {
                    L.marker([p.lat, p.lon], {pane: 'places', keyboard: false, icon: L.divIcon({className: '', html: stPlaceMarkerHtml(p, 30),
                        iconSize: [30, 30], iconAnchor: [15, 15], tooltipAnchor: [0, -15]})})
                     .addTo(map).bindTooltip(esc(p.name), {direction: 'top'});
                }
            });
            placesDrawn = true;
        }
        document.getElementById('empty').style.display = vs.length ? 'none' : 'block';
        vs.forEach(function (v) {
            seen[v.vin] = true;
            pts.push([v.lat, v.lon]);
            if (!markers[v.vin]) markers[v.vin] = L.marker([v.lat, v.lon]).addTo(map);
            markers[v.vin].setLatLng([v.lat, v.lon]).setIcon(icon(v)).bindPopup(details(v));
        });
        Object.keys(markers).forEach(function (k) { if (!seen[k]) { map.removeLayer(markers[k]); delete markers[k]; } });
        var info = document.getElementById('info');
        if (vs.length === 1) { info.innerHTML = details(vs[0]); info.style.display = 'block'; }
        else info.style.display = 'none';
        if (pts.length && (first || (FOLLOW && !userMoved))) {
            if (pts.length === 1) map.setView(pts[0], first ? ZOOM : map.getZoom());
            else map.fitBounds(pts, {padding: [40, 40], maxZoom: ZOOM});
            first = false;
        }
    }).catch(function () { /* keep last state, retry later */ });
}
update();
setInterval(function () { if (!document.hidden) update(); }, REFRESH);
document.addEventListener('visibilitychange', function () { if (!document.hidden) update(); });
</script>
</body>
</html>
