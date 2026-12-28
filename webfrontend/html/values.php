<?php
// Overview page with all vehicle values and plugin settings (no LoxBerry login needed,
// protected by the read key = map key). Secrets are never shown.
//   http://<loxberry>/plugins/stellantis/values.php?key=<map_key>
// Optional: vin=<vehicle> (VIN, topic id or friendly name), refresh=<seconds, 0 = off, default 30>, json=1
require_once "loxberry_system.php";
require_once "labels.inc.php";

$cfg = json_decode(@file_get_contents(LBPCONFIGDIR . '/stellantis.json'), true);
$key = isset($_GET['key']) ? (string)$_GET['key'] : '';
if (!is_array($cfg) || empty($cfg['map_key']) || !hash_equals((string)$cfg['map_key'], $key)) {
    http_response_code(403);
    header('Content-Type: text/plain; charset=utf-8');
    echo "forbidden - Link mit gültigem Lese-Schlüssel aus den Plugin-Einstellungen verwenden";
    exit;
}

$state = json_decode(@file_get_contents(LBPLOGDIR . '/state.json'), true);
if (!is_array($state)) $state = array();
$onlyVin = isset($_GET['vin']) ? st_vehicle_query($_GET['vin']) : '';
$topic = !empty($cfg['topic']) ? $cfg['topic'] : 'stellantis';

// ---- settings without secrets
function st_public_settings($cfg) {
    $out = array();
    foreach ($cfg as $k => $v) {
        if (preg_match('/key|pass|token|secret/i', $k)) { $out[$k] = '***'; continue; }
        if ($k == 'places' && is_array($v)) {      // names only - no home/work coordinates on the public page
            $out[$k] = implode(', ', array_map(function ($pl) {
                return (isset($pl['name']) ? $pl['name'] : '?') . ' (' . (isset($pl['type']) ? $pl['type'] : '') . ')'; }, $v));
            continue;
        }
        $out[$k] = $v;
    }
    ksort($out);
    return $out;
}
$settings = st_public_settings($cfg);

$vehicles = array();
foreach ((isset($state['vehicles']) ? $state['vehicles'] : array()) as $v) {
    if (!st_vehicle_matches($v, $onlyVin)) continue;
    $v['values'] = isset($state['values'][$v['vin']]) ? $state['values'][$v['vin']] : array();
    unset($v['maintenance_url']);
    $vehicles[] = $v;
}
$daemon = array(
    'stand' => isset($state['ts']) ? $state['ts'] : null,
    'fehler' => isset($state['error']) ? $state['error'] : null,
    'mqtt_aktiv' => isset($state['mqtt_enabled']) ? $state['mqtt_enabled'] : null,
    'mqtt_verbunden' => isset($state['local_mqtt']) ? $state['local_mqtt'] : null,
    'remote_aktiv' => isset($state['remote_enabled']) ? $state['remote_enabled'] : null,
    'remote_verbunden' => isset($state['remote_connected']) ? $state['remote_connected'] : null,
    'remote_status' => isset($state['remote_status']) ? $state['remote_status'] : null,
);

if (!empty($_GET['json'])) {
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: no-store');
    echo json_encode(array('ok' => true, 'ts' => time(), 'daemon' => $daemon, 'vehicles' => $vehicles,
                           'history' => isset($state['history']) ? $state['history'] : array(),
                           'settings' => $settings), JSON_PRETTY_PRINT | JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
    exit;
}

function e($s) { return htmlspecialchars((string)$s, ENT_QUOTES, 'UTF-8'); }
function fmt_ts($t) { return $t ? date('d.m.Y H:i:s', (int)$t) : '–'; }
function fmt_value($v, $unit, $type) {
    if ($v === null || $v === '') return '<span class="na">–</span>';
    switch ($type) {
        case 'bool': return $v ? '<span class="yes">ja</span>' : '<span class="no">nein</span>';
        case 'unixtime': return e(fmt_ts($v));
        case 'loxtime': return e($v);
        case 'num': return e(is_float($v) ? rtrim(rtrim(number_format($v, 3, ',', '.'), '0'), ',') : $v) . ($unit ? ' ' . e($unit) : '');
        default: return e($v);
    }
}
function fmt_setting($v) {
    if (is_bool($v)) return $v ? 'ja' : 'nein';
    if (is_array($v)) return empty($v) ? '–' : json_encode($v, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
    if ($v === '' || $v === null) return '–';
    return $v;
}
$setting_labels = array(
    'brand' => 'Marke / App', 'country' => 'Land', 'poll_interval' => 'Abfrageintervall (s)', 'topic' => 'MQTT-Basistopic',
    'mqtt_enabled' => 'MQTT aktiv', 'mqtt_live_updates' => 'Live-Events (Stellantis-MQTT)', 'remote_commands' => 'Remote-Befehle aktiv',
    'battery_values_correction' => 'kWh-Korrektur', 'loglevel' => 'Loglevel', 'cmd_key' => 'Befehlsschlüssel', 'map_key' => 'Lese-Schlüssel',
    'geocode' => 'Adresse aus GPS', 'geocode_url' => 'Geocoding-Server',
    'geocode_min_distance' => 'Geocoding ab Bewegung (m)', 'udp_enabled' => 'UDP-Versand aktiv', 'udp_ms' => 'UDP-Ziel (Miniserver)',
    'udp_port' => 'UDP-Port Miniserver', 'udp_cmd_enabled' => 'UDP-Befehle aktiv', 'udp_cmd_port' => 'UDP-Befehlsport',
    'udp_cmd_allow' => 'UDP erlaubte Absender', 'mqtt_udp_port' => 'MQTT-Gateway UDP-Port (Miniserver)',
    'mqtt_gw_udp_port' => 'MQTT-Gateway UDP-Eingangsport', 'text_http_enabled' => 'Texte per HTTP an Miniserver', 'vehicles' => 'Fahrzeug-Einstellungen',
    'use_vehicle_names' => 'Namen statt VIN in Topics', 'api_daily_budget' => 'Max. Stellantis-Anfragen pro Konto/Tag',
    'eco_poll' => 'Sparmodus beim Parken', 'defer_minutes' => 'Befehle nachholen bis (min)', 'notify_login' => 'Meldung: Anmeldung abgelaufen', 'notify_server_down' => 'Meldung: Stellantis offline',
    'notify_server_up' => 'Meldung: Stellantis wieder verfügbar', 'notify_server_minutes' => 'Meldung erst nach Ausfall von (min)', 'logbook' => 'Fahrtenbuch aktiv', 'logbook_interval' => 'Fahrtenbuch: Erfassung alle (s)', 'logbook_stop_minutes' => 'Fahrtenbuch: Fahrtende nach (min)',
    'accounts' => 'Konten', 'ha_sync' => 'HA-Abgleich aktiv', 'ha_sync_channel' => 'HA-Abgleich Kanal', 'places' => 'Orte', 'places_learning' => 'Wiederkehrende Standorte lernen',
);
$refresh = isset($_GET['refresh']) ? max(0, intval($_GET['refresh'])) : 30;
if ($refresh > 0 && $refresh < 10) $refresh = 10;
$self = 'values.php?' . http_build_query(array('key' => $key, 'vin' => $onlyVin));
header('Cache-Control: no-store');
?><!doctype html>
<html lang="de">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<?php if ($refresh): ?><meta http-equiv="refresh" content="<?=$refresh?>"><?php endif; ?>
<title>Fahrzeugwerte</title>
<style>
:root { --bg:#f4f5f7; --card:#fff; --text:#1d2430; --muted:#6b7380; --line:#e3e6ea; --accent:#1f3a5f; --ok:#2e7d32; --bad:#c62828; }
@media (prefers-color-scheme: dark) { :root { --bg:#14181e; --card:#1d232b; --text:#e6e9ee; --muted:#9aa3ae; --line:#2c343e; --accent:#8fb3e0; --ok:#7bc67e; --bad:#ef7b7b; } }
* { box-sizing: border-box; }
body { margin:0; padding:16px; background:var(--bg); color:var(--text); font:14px/1.45 -apple-system,"Segoe UI",Roboto,sans-serif; }
h1 { font-size:20px; margin:0 0 4px; } h2 { font-size:16px; margin:0 0 10px; color:var(--accent); }
h3 { font-size:13px; margin:14px 0 4px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); }
.wrap { max-width:1100px; margin:0 auto; }
.card { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:14px 16px; margin:12px 0; }
.muted { color:var(--muted); font-size:12px; }
table { width:100%; border-collapse:collapse; }
td { padding:5px 6px; border-bottom:1px solid var(--line); vertical-align:top; }
td.k { width:45%; } td.v { font-weight:600; } td.n { width:30%; font-family:ui-monospace,Consolas,monospace; font-size:11px; color:var(--muted); word-break:break-all; }
.yes { color:var(--ok); } .no { color:var(--muted); } .na { color:var(--muted); font-weight:normal; } .bad { color:var(--bad); }
.grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(320px,1fr)); gap:0 24px; }
.top a { color:var(--accent); margin-right:12px; }
@media (max-width:600px) { td.n { display:none; } td.k { width:55%; } }
</style>
</head>
<body><div class="wrap">
<h1>Fahrzeugwerte</h1>
<div class="muted top">Stand <?=e(fmt_ts($daemon['stand']))?><?=$refresh ? ' · aktualisiert alle ' . $refresh . ' s' : ''?>
 · <a href="<?=e($self . '&json=1')?>">JSON</a><a href="<?=e(str_replace('values.php', 'map.php', $self))?>">Karte</a></div>

<div class="card">
<h2>Status</h2>
<table>
<tr><td class="k">Daemon-Fehler</td><td class="v"><?=$daemon['fehler'] ? '<span class="bad">' . e($daemon['fehler']) . '</span>' : '<span class="yes">keiner</span>'?></td></tr>
<tr><td class="k">LoxBerry-MQTT</td><td class="v"><?=$daemon['mqtt_aktiv'] === false ? 'deaktiviert' : ($daemon['mqtt_verbunden'] ? '<span class="yes">verbunden</span>' : '<span class="bad">getrennt</span>')?></td></tr>
<tr><td class="k">Remote-Befehle</td><td class="v"><?=!$daemon['remote_aktiv'] ? 'inaktiv' : ($daemon['remote_verbunden'] ? '<span class="yes">verbunden</span>' : '<span class="bad">' . e($daemon['remote_status'] ?: 'getrennt') . '</span>')?></td></tr>
</table>
</div>

<?php if (!$vehicles): ?>
<div class="card">Noch keine Fahrzeugdaten vorhanden.</div>
<?php endif; ?>

<?php foreach ($vehicles as $v): $vals = $v['values']; $shown = array(); ?>
<div class="card">
<h2><?=e((!empty($v['name']) && $v['name'] !== $v['vin']) ? $v['name'] . ' – ' : '')?><?=e(trim((isset($v['brand']) ? $v['brand'] : '') . ' ' . (isset($v['label']) ? $v['label'] : '')))?> – <?=e($v['vin'])?></h2>
<div class="muted"><?=e(isset($v['motorization']) ? $v['motorization'] : '')?> · MQTT <code><?=e($topic . '/' . (!empty($v['id']) ? $v['id'] : $v['vin']) . '/…')?></code></div>
<div class="grid">
<?php foreach (st_value_groups_all(isset($state['place_outputs']) ? $state['place_outputs'] : null) as $group => $items):
    $rows = '';
    foreach ($items as $k => $d) {
        $shown[$k] = true;
        if (!array_key_exists($k, $vals)) continue;
        $rows .= '<tr><td class="k">' . e($d[0]) . '</td><td class="v">' . fmt_value($vals[$k], $d[1], $d[2]) . '</td><td class="n">' . e($k) . '</td></tr>';
    }
    if ($rows === '') continue; ?>
<div><h3><?=e($group)?></h3><table><?=$rows?></table></div>
<?php endforeach;
$rest = '';
foreach ($vals as $k => $val) {
    if (isset($shown[$k])) continue;
    $rest .= '<tr><td class="k">' . e($k) . '</td><td class="v">' . fmt_value($val, '', is_bool($val) ? 'bool' : 'text') . '</td><td class="n">' . e($k) . '</td></tr>';
}
if ($rest !== ''): ?>
<div><h3>Weitere Werte</h3><table><?=$rest?></table></div>
<?php endif; ?>
</div>
</div>
<?php endforeach; ?>

<?php if (!empty($state['history'])): ?>
<div class="card">
<h2>Letzte Befehle</h2>
<table>
<?php foreach (array_slice($state['history'], 0, 10) as $h): if ($onlyVin !== '' && $h['vin'] !== $onlyVin) continue; ?>
<tr><td class="k"><?=e(fmt_ts($h['ts']))?> · <?=e($h['cmd'])?></td><td class="v"><?=e($h['result'])?></td><td class="n"><?=e($h['vin'])?></td></tr>
<?php endforeach; ?>
</table>
</div>
<?php endif; ?>

<div class="card">
<h2>Einstellungen</h2>
<table>
<?php foreach ($settings as $k => $val): ?>
<tr><td class="k"><?=e(isset($setting_labels[$k]) ? $setting_labels[$k] : $k)?></td><td class="v"><?=e(fmt_setting($val))?></td><td class="n"><?=e($k)?></td></tr>
<?php endforeach; ?>
</table>
<p class="muted">Schlüssel und Zugangsdaten werden nicht angezeigt. Ändern nur in der Plugin-Oberfläche (LoxBerry-Login).</p>
</div>
</div></body>
</html>
