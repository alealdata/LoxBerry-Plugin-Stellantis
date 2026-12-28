<?php
require_once "loxberry_web.php";
require_once "common.php";

$tab = isset($_GET['tab']) ? $_GET['tab'] : 'vehicles';
$tabs = array('vehicles' => 'Fahrzeuge', 'logbook' => 'Fahrtenbuch', 'places' => 'Orte', 'settings' => 'Einstellungen', 'login' => 'Anmeldung',
              'remote' => 'Remote-Befehle', 'loxone' => 'Loxone', 'log' => 'Log');
$navbar = array();
$i = 1;
foreach ($tabs as $k => $label) {
    $navbar[$i] = array('Name' => $label, 'URL' => 'index.php?tab=' . $k);
    if ($k == $tab) $navbar[$i]['active'] = true;
    $i++;
}

// "?" at the top right: short help from templates/<lang>/help.html, link to the full documentation
LBWeb::lbheader("Stellantis Vehicles", "doku.html", "help.html");

// all CLI data this tab needs in ONE Python start (each start costs 1-3 s on a Raspberry Pi)
$cfg = st_config();
$acc = st_account_id($cfg, isset($_GET['acc']) ? $_GET['acc'] : '');
$preNeed = array('settings' => array('miniservers', 'logo-catalog'), 'login' => array('accounts', 'info', 'auth-url'),
                 'remote' => array('accounts', 'info'), 'loxone' => array('mqtt-gateway'));
st_preload(array_merge(array('catalog'), isset($preNeed[$tab]) ? $preNeed[$tab] : array()), $acc);
$catalog = st_r('catalog', $acc);   // also creates missing keys in the config
$cfg = st_config();
if (empty($cfg['map_key'])) {
    $cfg['map_key'] = bin2hex(random_bytes(16));
    st_save_config($cfg);
}
$state = st_state();
$mapUrl = (!empty($_SERVER['HTTPS']) && $_SERVER['HTTPS'] !== 'off' ? 'https' : 'http') . '://' . $_SERVER['HTTP_HOST'] . '/plugins/' . basename(LBPHTMLDIR) . '/map.php?key=' . $cfg['map_key'];
$brands = isset($catalog['brands']) ? $catalog['brands'] : array();
$cmdlabels = isset($catalog['commands']) ? $catalog['commands'] : array();
$host = $_SERVER['HTTP_HOST'];
$topic = isset($cfg['topic']) ? $cfg['topic'] : 'stellantis';
// accounts (several brand apps / logins); the selected one applies to the login and remote tabs
$accs = st_accounts($cfg);
$acc = st_account_id($cfg, isset($_GET['acc']) ? $_GET['acc'] : '');
$accCur = $accs[0];
foreach ($accs as $a_) if ($a_['id'] === $acc) $accCur = $a_;
$brandLabel = function ($b) use ($brands) { return isset($brands[$b]['label']) ? $brands[$b]['label'] : $b; };
// Vehicle id used in MQTT topics, UDP, input names and links: the VIN - or, with "Namen statt VIN",
// the id built from the friendly name. Shown as <Fahrzeug> plus the real ids of the user's vehicles.
$useNames = !empty($cfg['use_vehicle_names']);
$VEH = '&lt;Fahrzeug&gt;';
$vehIds = array();
foreach ((isset($state['vehicles']) ? $state['vehicles'] : array()) as $v_) {
    $vehIds[] = array('vin' => $v_['vin'], 'id' => isset($v_['id']) ? $v_['id'] : $v_['vin'],
                      'name' => isset($v_['name']) ? $v_['name'] : $v_['vin']);
}
$vehEx = $vehIds ? h($vehIds[0]['id']) : $VEH;            // concrete example (first vehicle)
function st_veh_legend($vehIds, $useNames, $short = false) {
    $what = $useNames ? '<b>Name-Kennung</b> (Einstellung „Namen statt VIN“ ist aktiv; ohne gültigen Namen die VIN)'
                      : '<b>VIN</b> (mit der Einstellung „Namen statt VIN“ stattdessen die Kennung aus dem Fahrzeugnamen)';
    $h = '<code>&lt;Fahrzeug&gt;</code> = Fahrzeug-Kennung, derzeit die ' . $what . '.';
    if ($vehIds && !$short) {
        $h .= ' Deine Fahrzeuge: ' . implode(', ', array_map(function ($v) {
            return '<code>' . h($v['id']) . '</code>' . ($v['id'] !== $v['vin'] ? ' (' . h($v['name']) . ', VIN ' . h($v['vin']) . ')' : ($v['name'] !== $v['vin'] ? ' (' . h($v['name']) . ')' : ''));
        }, $vehIds)) . '.';
    }
    return $h . ' Befehle, Karte und Werteseite akzeptieren VIN, Kennung und Namen.';
}
?>
<style>
.st-card{border:1px solid #ccc;border-radius:6px;padding:12px 16px;margin:12px 0;background:#fafafa}
.st-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:4px 16px}
.st-grid div{padding:3px 0;border-bottom:1px dotted #ddd;font-size:13px}
.st-grid b{display:inline-block;min-width:110px;font-weight:normal;color:#666}
.st-btn{display:inline-block;margin:3px;padding:6px 10px;border:1px solid #6dac20;border-radius:4px;background:#fff;color:#333;cursor:pointer}
.st-limit{display:inline-flex;align-items:center;gap:6px;margin:3px 8px 3px 3px;padding:3px 8px;border:1px solid #ccc;border-radius:4px;vertical-align:middle;white-space:nowrap}
.st-limit input[type=range]{width:160px;accent-color:#6dac20;margin:0}.st-limit b{min-width:40px;text-align:right}
.st-hist.open{max-height:420px;overflow-y:auto;border:1px solid #eee;border-radius:4px}
.rg{display:inline-block;margin:2px 4px 2px 0;padding:3px 9px;border-radius:12px;font-size:13px;white-space:nowrap}
.rg.ok{background:#e8f5e9;color:#2e7d32}.rg.no{background:#ffebee;color:#c62828;text-decoration:line-through}.rg.unk{background:#eceff1;color:#607d8b}
.st-btn.st-noabo{opacity:.45;border-style:dashed}
.st-btn:hover{background:#6dac20;color:#fff}
.st-ok{color:#2e7d32}.st-warn{color:#b26a00}.st-err{color:#c62828}.st-muted{color:#777;font-size:12px}
.st-msg{margin:8px 0;padding:8px;border-radius:4px;display:none}
.st-msg.ok{display:block;background:#e8f5e9}.st-msg.err{display:block;background:#ffebee}
pre.st-log{max-height:520px;overflow:auto;background:#222;color:#ddd;padding:8px;font-size:12px}
table.st-t{border-collapse:collapse;width:100%}table.st-t td,table.st-t th{border-bottom:1px solid #ddd;padding:4px;text-align:left;font-size:13px}
code{background:#eee;padding:1px 4px;border-radius:3px}
.lg-iphone summary{cursor:pointer}.lgi-qr svg{width:240px;height:240px;background:#fff;padding:6px;border:1px solid #ddd;border-radius:8px}
.lg-steps ol.lg-sub{margin:6px 0 8px;padding-left:20px}.lg-steps ol.lg-sub li{margin:3px 0;list-style:decimal;border:0;padding:0;background:none}
</style>
<div id="msg" class="st-msg"></div>
<?php $expiredAccs = st_expired_logins($accs);
foreach ($expiredAccs as $ea): ?>
<div class="st-expired">
<div class="st-expired-ico">!</div>
<div><b>Anmeldung abgelaufen<?=count($accs) > 1 ? ': ' . h(isset($ea['name']) ? $ea['name'] : $ea['id']) : ''?></b><br>
Stellantis hat die gespeicherte Anmeldung am <?=h(date('d.m.Y \u\m H:i', $ea['expired_at']))?> Uhr abgelehnt.
Seitdem ruft das Plugin <b>keine Fahrzeugdaten</b> mehr ab, Remote-Befehle gehen nicht, angezeigte Werte sind veraltet.</div>
<?php if (!($tab == 'login' && $acc === $ea['id'])): ?>
<a class="st-expired-btn" data-ajax="false" href="index.php?tab=login&amp;acc=<?=h($ea['id'])?>">Jetzt neu anmelden</a>
<?php else: ?>
<span class="st-expired-btn st-expired-here">Neu anmelden: unten Schritt 2</span>
<?php endif; ?>
</div>
<?php endforeach; ?>
<style>
.st-expired{display:flex;align-items:center;gap:14px;margin:12px 0;padding:12px 16px;border-radius:6px;background:#ffebee;border:2px solid #c62828;color:#5f1111;font-size:14px;line-height:1.45}
.st-expired-ico{flex:0 0 34px;height:34px;border-radius:50%;background:#c62828;color:#fff;font:bold 22px/34px sans-serif;text-align:center}
.st-expired > div:nth-child(2){flex:1}
.st-expired-btn{flex:0 0 auto;padding:8px 14px;border-radius:4px;background:#c62828;color:#fff!important;font-weight:bold;text-decoration:none;white-space:nowrap}
.st-expired-btn:hover{background:#a51f1f}.st-expired-here{background:#fff;color:#c62828!important;border:1px solid #c62828}
</style>
<script>
// load plugin tabs as normal pages (no jQuery Mobile Ajax) - avoids double map/script initialisation
if (window.jQuery) {
    if ($.mobile) { $.mobile.ajaxEnabled = false; }
    $(function () { $('a[href*="index.php?tab="]').attr('data-ajax', 'false'); });
}
</script>
<script src="/plugins/<?=h(basename(LBPHTMLDIR))?>/icons.js"></script>
<script src="/plugins/<?=h(basename(LBPHTMLDIR))?>/ticker.js"></script>
<script>
$(function () {      // ticker "Stellantis offline" at the bottom of every tab
    stTicker(<?=json_encode(array('ts' => $state['ts'] ?? 0, 'accounts' => array_map(function ($a) {
        return array('name' => $a['name'] ?? '', 'servers' => $a['servers'] ?? null); }, $state['accounts'] ?? array())), JSON_HEX_TAG)?>);
    setInterval(function () { if (!document.hidden) $.post('ajax.php', {action: 'state'}, function (r) { stTicker(r.state); }, 'json'); }, 30000);
});
</script>
<style>.st-iconrow{padding-bottom:10px!important}.st-iconrow > *{vertical-align:middle;margin-right:6px}.st-iconprev svg{display:inline-block!important}</style>
<script>
var ACC = <?=json_encode($acc)?>;        // selected account (login / remote tabs)
function api(action, data, cb) {
    data = data || {}; data.action = action;
    if (data.account === undefined) data.account = ACC;
    $.post('ajax.php', data, function (r) { cb && cb(r); }, 'json')
     .fail(function (x) { showMsg(false, 'Fehler: ' + x.status + ' ' + x.responseText); });
}
function showMsg(ok, text) {
    $('#msg').removeClass('ok err').addClass(ok ? 'ok' : 'err').text(text);
    window.scrollTo(0, 0);
}
function res(r, okText) { if (r.ok) showMsg(true, okText || 'OK'); else showMsg(false, r.error || 'Fehler'); }
</script>

<?php if ($tab == 'settings'): ?>
<!-- ================================================================ SETTINGS -->
<div class="st-card">
<h3>Konten</h3>
<form id="fset" data-ajax="false" onsubmit="return false">
<table class="st-t">
<?php foreach ($accs as $a_): ?>
<tr><td><?=h($a_['name'] ?? $a_['id'])?></td><td><?=h($brandLabel($a_['brand']))?> (<?=h($a_['brand'])?>)</td><td><?=h($a_['country'])?></td></tr>
<?php endforeach; ?>
</table>
<p class="st-muted">Konten hinzufügen, ändern oder löschen und anmelden: Tab <a href="index.php?tab=login" data-ajax="false">Anmeldung</a> → „1. Konto“.</p>

<h3>Abfrage &amp; MQTT</h3>
<label>Abfrageintervall (Sekunden, 30–3600)</label>
<input type="number" name="poll_interval" min="30" max="3600" value="<?=h($cfg['poll_interval'] ?? 60)?>">
<label>Max. Anfragen an Stellantis pro Konto und Tag (300–20000)</label>
<input type="number" name="api_daily_budget" min="300" max="20000" value="<?=h($cfg['api_daily_budget'] ?? 3000)?>">
<label><input type="checkbox" name="eco_poll" value="1" data-role="none" <?=!empty($cfg['eco_poll']) ? 'checked' : ''?>> <b>Sparmodus</b> – nur alle 5 Minuten abfragen, solange alle Fahrzeuge parken und nicht laden</label>
<p class="st-muted">Spart bei 60 s Intervall bis zu 80 % der Abfragen. Mit Remote-Befehlen und Live-Events merkt das Plugin den Fahrtbeginn trotzdem sofort,
sonst bis zu 5 Minuten später (auch im Fahrtenbuch).</p>
<p class="st-muted">Stellantis begrenzt die Anfragen pro Tag und pro Sekunde (bei Überschreitung „HTTP 429“ und Sperre).
Das Plugin hält mindestens 1 s Abstand zwischen Anfragen, verlängert das Abfrageintervall automatisch, damit dieses Tageslimit
nicht überschritten wird, und pausiert bei einer 429-Antwort so lange, wie Stellantis vorgibt.
<?php if (!empty($state['accounts'])): ?><br>Aktuell: Intervall effektiv <b><?=h($state['poll_interval_effective'] ?? '?')?> s</b> ·
<?php foreach ($state['accounts'] as $sa): ?><?=h($sa['name'])?>: <b><?=h($sa['api']['requests_24h'] ?? 0)?></b> Anfragen in 24 h<?=!empty($sa['api']['paused_until']) ? ' – <span class="st-err">Pause bis ' . date('H:i', $sa['api']['paused_until']) . '</span>' : ''?><?=!empty($sa['api']['count_429']) ? ' (429 bisher: ' . h($sa['api']['count_429']) . '×)' : ''?> · <?php endforeach; ?><?php endif; ?></p>
<label><input type="checkbox" name="mqtt_enabled" value="1" data-role="none" <?=($cfg['mqtt_enabled'] ?? true) ? 'checked' : ''?>> <b>MQTT aktivieren</b> – Werte an den LoxBerry-MQTT-Broker senden und Befehle per MQTT empfangen</label>
<label>UDP-Eingangsport des MQTT Gateways am LoxBerry (für die MQTT-Befehlsvorlage)</label>
<input type="number" name="mqtt_gw_udp_port" min="1" max="65535" value="<?=h($cfg['mqtt_gw_udp_port'] ?? 11884)?>">
<label>MQTT-Basistopic</label>
<input type="text" name="topic" value="<?=h($topic)?>">
<p class="st-muted">Das Abonnement für das MQTT Gateway V1 (<code>mqtt_subscriptions.cfg</code>) passt das Plugin beim Daemon-Start automatisch an.
Beim <b>MQTT Gateway V2</b> (LoxBerry 4) nach einer Änderung das Abonnement <code>&lt;topic&gt;/#</code> in LoxBerry unter MQTT Gateway → Abonnements anpassen – siehe Tab Loxone.</p>
<label><input type="checkbox" name="mqtt_live_updates" value="1" data-role="none" <?=!empty($cfg['mqtt_live_updates']) ? 'checked' : ''?>> Live-Events über Stellantis-MQTT (nur mit Remote-Befehlen)</label><br>
<label><input type="checkbox" name="battery_values_correction" value="1" data-role="none" <?=!empty($cfg['battery_values_correction']) ? 'checked' : ''?>> kWh-Korrektur der Batteriewerte (×1,343)</label><br>
<h3>Meldung bei abgelaufener Anmeldung</h3>
<label><input type="checkbox" name="notify_login" value="1" data-role="none" <?=($cfg['notify_login'] ?? true) ? 'checked' : ''?>> LoxBerry-Benachrichtigung senden, wenn die Anmeldung abgelaufen ist</label>
<p class="st-muted">Die Meldung erscheint in der LoxBerry-Oberfläche und kommt auch per E-Mail, wenn in LoxBerry der Mailserver eingerichtet ist.
Für eine <b>Push-Nachricht aufs Handy</b> sendet das Plugin zusätzlich <code><?=h($topic)?>/daemon/login_expired</code> (1 = abgelaufen)
per MQTT und UDP an Loxone – Anleitung in der <a href="doku.html#login-meldung" data-ajax="false" target="_blank">Dokumentation</a>.</p>
<button class="st-btn" type="button" onclick="notifyTest()">Meldung testen</button>
<span class="st-muted">schickt eine Test-Benachrichtigung und setzt <code>login_expired</code> für etwa 1 Minute auf 1</span>
<h3>Meldung, wenn Stellantis offline ist</h3>
<label><input type="checkbox" name="notify_server_down" value="1" data-role="none" <?=($cfg['notify_server_down'] ?? true) ? 'checked' : ''?>> E-Mail / LoxBerry-Benachrichtigung, wenn der Stellantis-Server offline ist</label>
<label><input type="checkbox" name="notify_server_up" value="1" data-role="none" <?=($cfg['notify_server_up'] ?? true) ? 'checked' : ''?>> E-Mail / LoxBerry-Benachrichtigung, wenn er wieder verfügbar ist</label>
<label>Erst melden, wenn der Ausfall länger dauert als (Minuten, 0–1440)</label>
<input type="number" name="notify_server_minutes" min="0" max="1440" value="<?=h($cfg['notify_server_minutes'] ?? 15)?>">
<p class="st-muted">Kurze Aussetzer sind bei Stellantis häufig und werden nicht gemeldet. „Wieder verfügbar“ kommt, wenn der Server 5 Minuten lang stabil läuft,
und nur nach einem Ausfall, der länger als die eingestellte Zeit gedauert hat. Für die E-Mail muss in LoxBerry der Mailserver eingerichtet sein und dort das Senden von
Plugin-Fehlern (offline) und Plugin-Infos (wieder verfügbar) eingeschaltet sein.</p>
<button class="st-btn" type="button" onclick="notifyTest('server')">E-Mail testen</button>
<h3>Befehle nach einer Störung nachholen</h3>
<label>Nachholen bis höchstens (Minuten, 0 = aus, max. 120)</label>
<input type="number" name="defer_minutes" min="0" max="120" value="<?=h($cfg['defer_minutes'] ?? 30)?>">
<p class="st-muted">Gilt für Klimatisierung, Laden, Ladezeit und Ladelimit, wenn ein Befehl wegen einer Störung nicht gesendet werden konnte. Es zählt immer nur der neueste Befehl.
Verriegeln, Entriegeln, Hupe, Licht und Aufwecken werden aus Sicherheitsgründen <b>nie</b> nachgeholt.</p>
<h3>Adresse aus GPS-Position</h3>
<label><input type="checkbox" name="geocode" value="1" data-role="none" <?=($cfg['geocode'] ?? true) ? 'checked' : ''?>> Breiten-/Längengrad in Straße, Hausnummer, PLZ und Ort umrechnen</label>
<label>Geocoding-Server (Nominatim-kompatibel)</label>
<input type="text" name="geocode_url" value="<?=h($cfg['geocode_url'] ?? 'https://nominatim.openstreetmap.org/reverse')?>">
<label>Neue Abfrage erst ab Bewegung von (Meter)</label>
<input type="number" name="geocode_min_distance" min="5" max="5000" value="<?=h($cfg['geocode_min_distance'] ?? 25)?>">
<p class="st-muted">Die Koordinaten werden dafür an den angegebenen Server geschickt (Standard: OpenStreetMap). Abgefragt wird nur,
wenn sich das Fahrzeug bewegt hat, maximal 1 Anfrage pro Sekunde.</p>
<button class="st-btn" type="button" onclick="geoTest()">Geocoding testen (aktuelle Position)</button>
<span class="st-muted">fragt alle Varianten ab, zeigt die Rohantwort und leert den Adress-Zwischenspeicher</span>
<pre id="geoout" class="st-log" style="display:none;white-space:pre-wrap"></pre>
<h3 id="udp">UDP</h3>
<?php $msl = st_r('miniservers', $acc); $msl = isset($msl['miniservers']) ? $msl['miniservers'] : array(); $udpms = $cfg['udp_ms'] ?? '1'; ?>
<label><input type="checkbox" name="udp_enabled" value="1" data-role="none" <?=!empty($cfg['udp_enabled']) ? 'checked' : ''?>> <b>Werte per UDP senden</b> – Zahlenwerte direkt an den Miniserver, ohne MQTT Gateway</label>
<label>Miniserver (oder IP-Adresse)</label>
<select id="udp_ms_sel" data-role="none" onchange="document.getElementById('udp_ms').value=this.value; udpCheck()">
<?php foreach ($msl as $n => $m): ?>
    <option value="<?=h($n)?>" <?=$udpms == $n ? 'selected' : ''?>><?=h($m['name'])?> (<?=h($m['ip'])?>)</option>
<?php endforeach; ?>
    <option value="" <?=isset($msl[$udpms]) ? '' : 'selected'?>>andere IP …</option>
</select>
<input type="text" name="udp_ms" id="udp_ms" value="<?=h($udpms)?>" placeholder="Miniserver-Nr. oder IP">
<label>UDP-Port am Miniserver (virtueller UDP-Eingang)</label>
<input type="number" name="udp_port" min="1" max="65535" value="<?=h($cfg['udp_port'] ?? 7050)?>">
<div id="udp_box" class="st-udpbox" aria-live="polite">Prüfe, ob der Port frei ist …</div>
<p><a class="st-btn" data-ajax="false" href="ajax.php?action=template&amp;type=udp" onclick="return udpSaved()">Vorlage für UDP-Eingang herunterladen</a>
<button class="st-btn" type="button" onclick="udpAll(this)">Alle Werte jetzt senden</button>
<span class="st-muted" id="udp_sent"></span></p>
<label><input type="checkbox" name="udp_cmd_enabled" value="1" data-role="none" <?=!empty($cfg['udp_cmd_enabled']) ? 'checked' : ''?>> <b>Befehle per UDP empfangen</b> (virtueller UDP-Ausgang in Loxone)</label>
<label>UDP-Befehlsport am LoxBerry</label>
<input type="number" name="udp_cmd_port" min="1" max="65535" value="<?=h($cfg['udp_cmd_port'] ?? 7051)?>">
<div id="udp_cmdbox" class="st-udpbox" aria-live="polite"></div>
<label>Erlaubte Absender-IPs (Komma-getrennt, leer = nur der Miniserver oben, * = alle)</label>
<input type="text" name="udp_cmd_allow" value="<?=h($cfg['udp_cmd_allow'] ?? '')?>">
<p><a class="st-btn" data-ajax="false" href="ajax.php?action=template&amp;type=cmd-udp" onclick="return udpSaved()">Vorlage für UDP-Befehle herunterladen</a></p>
<details class="st-udpknown" id="udp-ports"><summary>Belegte UDP-Ports anzeigen</summary>
<div id="udp_known">Prüfe …</div>
<p><button class="st-btn" type="button" onclick="udpCheck(true)">Neu prüfen</button></p></details>
<p class="st-muted">Format der UDP-Werte: <code><?=h($topic)?>/<?=$VEH?>/&lt;wert&gt;=&lt;zahl&gt;</code> (ein Paket pro Wert),
z. B. <code><?=h($topic)?>/<?=$vehEx?>/battery=80</code>.
Texte (Adresse, Ladestatus-Text …) gehen per UDP nicht – dafür MQTT/HTTP nutzen.
Befehle per UDP: <code><?=$VEH?> lock</code> bzw. <code><?=$VEH?> set_charge_limit 80</code>.<br><?=st_veh_legend($vehIds, $useNames, true)?></p>
<label>UDP-Port des MQTT Gateways zum Miniserver (nur für die MQTT-UDP-Vorlage)</label>
<input type="number" name="mqtt_udp_port" min="1" max="65535" value="<?=h($cfg['mqtt_udp_port'] ?? 11883)?>">
<label><input type="checkbox" name="text_http_enabled" value="1" data-role="none" <?=!empty($cfg['text_http_enabled']) ? 'checked' : ''?>> Texte (Adresse, Ladestatus, Befehlsergebnis …) direkt an virtuelle Texteingänge des Miniservers senden (HTTP, Miniserver aus der Auswahl oben bzw. Nr. 1)</label>
<style>.st-udpbox{margin:6px 0 10px;padding:8px 12px;border-radius:8px;background:#eef3f8;font-size:13px}.st-udpbox:empty{display:none}
.st-udpbox.ok{background:#e8f5e9;color:#1b5e20}.st-udpbox.warn{background:#fff3e0;color:#7a3e00}.st-udpknown{margin:8px 0}.st-udpknown summary{cursor:pointer;color:#1f3a5f}.st-udplist{max-height:420px;overflow:auto;margin:6px 0 12px}.st-udplist td{vertical-align:top}.st-udplist tr.mine td{background:#e8f5e9}</style>
<label>Loglevel</label>
<select name="loglevel" data-role="none">
<?php foreach (array('DEBUG', 'INFO', 'WARNING', 'ERROR') as $l): ?>
    <option <?=($cfg['loglevel'] ?? 'INFO') == $l ? 'selected' : ''?>><?=$l?></option>
<?php endforeach; ?>
</select>

<?php if (!empty($state['vehicles'])): ?>
<h3>Fahrzeuge</h3>
<table class="st-t"><tr><th>VIN</th><th>Name (Friendly Name)</th><th>Topic-Kennung</th><th>Ladelimit % (0 = aus)</th><th>Ladezeit (verzögert)</th></tr>
<?php foreach ($state['vehicles'] as $v): $vc = $cfg['vehicles'][$v['vin']] ?? array(); ?>
<tr><td><?=h($v['vin'])?></td>
<td><input type="text" maxlength="40" name="vehicles[<?=h($v['vin'])?>][name]" value="<?=h($vc['name'] ?? '')?>" placeholder="z. B. e-208"></td>
<td><code><?=h($v['id'] ?? $v['vin'])?></code></td>
<td><input type="number" min="0" max="100" name="vehicles[<?=h($v['vin'])?>][charge_limit]" value="<?=h($vc['charge_limit'] ?? 0)?>"></td>
<td><input type="text" name="vehicles[<?=h($v['vin'])?>][charge_time]" value="<?=h($vc['charge_time'] ?? '22:00')?>"></td></tr>
<tr><td></td><td colspan="4" class="st-iconrow">
<span class="st-muted">Kartensymbol:</span>
<select data-role="none" class="st-iconsel" name="vehicles[<?=h($v['vin'])?>][map_icon]" data-cur="<?=h($vc['map_icon'] ?? 'car')?>" data-name="<?=h($vc['name'] ?? $v['vin'])?>"></select>
<input type="color" data-role="none" class="st-iconcol" name="vehicles[<?=h($v['vin'])?>][map_color]" value="<?=h($vc['map_color'] ?? '#1f3a5f')?>" title="Farbe im geparkten Zustand">
<span class="st-iconprev"></span>
<input type="text" style="max-width:340px" name="vehicles[<?=h($v['vin'])?>][map_icon_url]" value="<?=h($vc['map_icon_url'] ?? '')?>" placeholder="oder eigenes Bild (URL, z. B. Logo) – optional">
</td></tr>
<?php $ab = isset($state['abrp'][$v['vin']]) ? $state['abrp'][$v['vin']] : null; ?>
<tr><td></td><td colspan="4" class="st-iconrow">
<label style="display:inline"><input type="checkbox" data-role="none" name="vehicles[<?=h($v['vin'])?>][abrp_enabled]" value="1" <?=!empty($vc['abrp_enabled']) ? 'checked' : ''?>>
<b>ABRP</b> (A Better Routeplanner) – Live-Daten senden</label>
<input type="password" autocomplete="off" style="max-width:300px" name="vehicles[<?=h($v['vin'])?>][abrp_token]" value=""
       placeholder="<?=!empty($vc['abrp_token']) ? 'Token gespeichert – leer lassen zum Behalten' : 'ABRP-Token (36 Zeichen)'?>">
<?php if (!empty($vc['abrp_token'])): ?><label style="display:inline"><input type="checkbox" data-role="none" name="vehicles[<?=h($v['vin'])?>][abrp_clear]" value="1"> Token löschen</label><?php endif; ?>
<span class="st-muted"><?=$ab ? ($ab['ok'] ? '✓ zuletzt gesendet ' . date('d.m. H:i', $ab['ts']) : '✗ ' . h($ab['text'])) : ''?></span>
</td></tr>
<?php endforeach; ?>
</table>
<label><input type="checkbox" name="use_vehicle_names" value="1" data-role="none" <?=!empty($cfg['use_vehicle_names']) ? 'checked' : ''?>> Namen statt VIN in MQTT-Topics, UDP und Loxone-Eingängen verwenden
(z. B. <code><?=h($topic)?>/e-208/battery</code> statt <code><?=h($topic)?>/<?=h($vehIds ? $vehIds[0]['vin'] : 'VR3…')?>/battery</code>).
Die daraus entstehende Kennung steht in der Spalte „Topic-Kennung“ – sie ist überall gemeint, wo im Plugin <code>&lt;Fahrzeug&gt;</code> steht.</label>
<p class="st-muted">Der Name wird überall angezeigt (Fahrzeuge, Werteseite, Karte, Vorlagen). Für Topics wird daraus eine Kennung aus
Kleinbuchstaben, Ziffern, „_“ und „-“ gebildet; Umlaute werden umgeschrieben. Ist der Name leer, doppelt oder ungültig, bleibt die VIN.
Befehle akzeptieren VIN <i>und</i> Name. <b>Nach einer Umstellung die Loxone-Vorlagen neu herunterladen</b> – die alten MQTT-Topics werden automatisch gelöscht.<br>
Das Ladelimit stoppt das Laden automatisch (wie in der HA-Integration), benötigt Remote-Befehle.</p>
<?php endif; ?>
<br><button class="st-btn" onclick="saveSettings()">Speichern</button>
</form>
</div>
<div class="st-card">
<h3>Backup</h3>
<p><b>Sichern:</b>
<a class="st-btn" data-ajax="false" href="ajax.php?action=backup&amp;type=config">Einstellungen herunterladen</a>
<a class="st-btn" data-ajax="false" href="ajax.php?action=backup&amp;type=full" onclick="return confirm('Das vollständige Backup enthält auch Anmeldungen, Remote-Geräte und ggf. gespeicherte Passwörter. Datei sicher aufbewahren!')">Vollständig (inkl. Anmeldungen) herunterladen</a></p>
<p class="st-muted">„Einstellungen“: Konten, Fahrzeuge, Namen, Orte, Schlüssel, MQTT/UDP/Karte – ohne Anmeldedaten.
„Vollständig“: zusätzlich Anmeldungen, Remote-Geräte (OTP), gespeicherte Zugangsdaten, gelernte Orte und Adress-Zwischenspeicher –
damit läuft ein neuer LoxBerry sofort ohne neue Anmeldung und ohne neue SMS-Aktivierung.</p>
<p><b>Wiederherstellen:</b>
<input type="file" id="rfile" accept=".zip" data-role="none">
<select id="rmode" data-role="none"><option value="all">alles aus der Datei</option><option value="config">nur Einstellungen (Anmeldungen behalten)</option></select>
<button class="st-btn" type="button" data-role="none" onclick="restoreUpload()">Wiederherstellen</button></p>
<p><b>Automatische Backups</b> <span class="st-muted">(Einstellungen, täglich, die letzten 14 werden aufbewahrt)</span></p>
<table class="st-t" id="bklist"><tr><td class="st-muted">Lade …</td></tr></table>

<h3 style="margin-top:18px">Sicherung auf PC oder NAS</h3>
<p class="st-muted">Das tägliche Backup wird zusätzlich in einen eigenen Ordner geschrieben – z. B. eine Windows-Freigabe am PC,
eine NAS-Freigabe oder einen USB-Stick. So bleibt die Sicherung erhalten, auch wenn die SD-Karte des LoxBerry ausfällt.<br>
<b>Netzwerkfreigabe einrichten:</b> zuerst in LoxBerry unter <a href="/admin/system/netshares.cgi" target="_blank" data-ajax="false">System → Netzwerkfreigaben</a>
den PC bzw. das NAS (SMB/CIFS, Benutzer mit Schreibrechten) hinzufügen – danach erscheint die Freigabe hier in der Auswahl.</p>
<label>Ziel</label>
<select id="bt_pick" data-role="none" onchange="if(this.value!=='*') $('#bt_path').val(this.value)">
<option value="*">Lade Freigaben …</option></select>
<input type="text" id="bt_path" data-role="none" value="<?=h($cfg['backup_target'] ?? '')?>"
       placeholder="leer = aus · z. B. <?=h(LBHOMEDIR)?>/system/storage/smb/192.168.1.10/Backup/LoxBerry">
<p class="st-muted">Es kann auch ein Unterordner der Freigabe sein (muss bereits existieren). Das Plugin legt nur Dateien
<code>stellantis_backup_…zip</code> an und löscht beim Aufräumen nur diese.</p>
<label>Inhalt</label>
<select id="bt_kind" data-role="none">
<option value="config" <?=($cfg['backup_target_kind'] ?? 'config') == 'config' ? 'selected' : ''?>>Einstellungen + Fahrtenbuch (ohne Anmeldedaten)</option>
<option value="full" <?=($cfg['backup_target_kind'] ?? '') == 'full' ? 'selected' : ''?>>Vollständig (inkl. Anmeldungen und Remote-Gerät)</option>
</select>
<label>Anzahl aufbewahren</label>
<input type="number" id="bt_keep" data-role="none" min="1" max="365" value="<?=h($cfg['backup_target_keep'] ?? 30)?>">
<p>
<button class="st-btn" type="button" data-role="none" onclick="btSave()">Speichern</button>
<button class="st-btn" type="button" data-role="none" onclick="btTest()">Ziel testen</button>
<button class="st-btn" type="button" data-role="none" onclick="btNow()">Jetzt sichern</button>
</p>
<p id="bt_status" class="st-muted"></p>
<table class="st-t" id="bt_list"></table>
</div>
<script>
function fmtSize(b) { return b > 1048576 ? (b / 1048576).toFixed(1) + ' MB' : b > 1024 ? (b / 1024).toFixed(1) + ' KB' : b + ' B'; }
function esc(s) { return $('<i>').text(s == null ? '' : String(s)).html(); }
function btRender(t) {
    var st = t.status || {}, h = '';
    if (!t.path) h = 'Aus – kein Ziel eingetragen.';
    else if (t.error) h = '<span class="st-err">Ziel nicht erreichbar: ' + esc(t.error) + '</span>';
    else h = '<span class="st-ok">Ziel erreichbar</span> (' + esc(t.info) + ')';
    if (st.last_ok && st.path === t.path) h += ' · letzte Sicherung: ' + new Date(st.last_ok * 1000).toLocaleString() + ' (' + esc(st.last_file) + ')';
    if (st.ok === false && st.error && st.path === t.path) h += '<br><span class="st-err">Letzter Versuch ' + new Date(st.ts * 1000).toLocaleString() + ' fehlgeschlagen: ' + esc(st.error) + '</span>';
    $('#bt_status').html(h);
    var tb = $('#bt_list').empty();
    (t.files || []).forEach(function (b) {
        tb.append('<tr><td>' + esc(b.name) + '</td><td>' + new Date(b.ts * 1000).toLocaleString() + '</td><td>' + fmtSize(b.size) +
            '</td><td><a class="st-btn" data-ajax="false" href="ajax.php?action=backup-stored&amp;src=target&amp;name=' + encodeURIComponent(b.name) + '">Download</a>' +
            '<span class="st-btn" onclick="restoreStored(\'' + b.name + '\',\'target\')">Wiederherstellen</span></td></tr>');
    });
}
function btLoadTargets() {
    api('backup-targets', {}, function (r) {
        var s = $('#bt_pick').empty(), cur = $('#bt_path').val();
        s.append($('<option>').val('*').text((r.targets || []).length ? '– Freigabe / Datenträger auswählen –' : '– keine Freigaben gefunden (eigenen Pfad eintragen) –'));
        (r.targets || []).forEach(function (t) {
            var txt = t.label + (t.mounted ? '' : ' (nicht eingehängt)') + (t.writable ? '' : ' (nur lesen)');
            s.append($('<option>').val(t.path).text(txt).prop('selected', cur && cur.indexOf(t.path) === 0));
        });
        s.append($('<option>').val('').text('Aus (keine Sicherung auf PC/NAS)'));
    });
}
function btArgs() { return {path: $('#bt_path').val().trim(), kind: $('#bt_kind').val(), keep: $('#bt_keep').val()}; }
function btSave() {
    if ($('#bt_kind').val() == 'full' && !confirm('Das vollständige Backup enthält Anmeldungen und das Remote-Gerät. Nur auf eine Freigabe sichern, auf die keine anderen Personen Zugriff haben. Fortfahren?')) return;
    api('backup-target-save', btArgs(), function (r) { res(r, r.path ? 'Gespeichert – tägliche Sicherung nach ' + r.path : 'Sicherung auf PC/NAS ausgeschaltet'); if (r.ok) loadBackups(); });
}
function btTest() {
    var p = $('#bt_path').val().trim();
    if (!p) { showMsg(false, 'Bitte zuerst ein Ziel auswählen oder eintragen'); return; }
    api('backup-target-test', {path: p}, function (r) {
        res(r, 'Ziel OK: ' + r.path + ' (' + r.info + (r.free ? ', frei: ' + (r.free / 1073741824).toFixed(1) + ' GB' : '') + ')');
    });
}
function btNow() {
    showMsg(true, 'Sichere …');
    api('backup-target-now', {}, function (r) { res(r, 'Gesichert: ' + r.file); loadBackups(); });
}
function loadBackups() {
    api('backups', {}, function (r) {
        if (r.target) btRender(r.target);
        var t = $('#bklist').empty(), list = (r.backups || []).filter(function (b) { return b.name.indexOf('auto_') === 0; });
        if (!list.length) { t.append('<tr><td class="st-muted">Noch keine automatischen Backups (das erste entsteht kurz nach dem Start des Daemons).</td></tr>'); return; }
        list.forEach(function (b) {
            t.append('<tr><td>' + $('<i>').text(b.name).html() + '</td><td>' + new Date(b.ts * 1000).toLocaleString() + '</td><td>' + fmtSize(b.size) +
                '</td><td><a class="st-btn" data-ajax="false" href="ajax.php?action=backup-stored&amp;name=' + encodeURIComponent(b.name) + '">Download</a>' +
                '<span class="st-btn" onclick="restoreStored(\'' + b.name + '\')">Wiederherstellen</span></td></tr>');
        });
    });
}
function restoreDone(r) {
    res(r, 'Wiederhergestellt: ' + r.restored + ' Datei(en) aus dem Backup vom ' + (r.created || '?') + ' – Seite wird neu geladen.');
    if (r.ok) setTimeout(function () { location.reload(); }, 2000);
}
function restoreUpload() {
    var f = $('#rfile')[0].files[0];
    if (!f) { showMsg(false, 'Bitte eine Backup-Datei (.zip) auswählen'); return; }
    if (!confirm('Backup „' + f.name + '“ wiederherstellen? Die aktuellen Einstellungen werden überschrieben.')) return;
    var fd = new FormData();
    fd.append('action', 'restore'); fd.append('mode', $('#rmode').val()); fd.append('file', f);
    showMsg(true, 'Stelle wieder her …');
    $.ajax({url: 'ajax.php', type: 'POST', data: fd, processData: false, contentType: false, dataType: 'json'})
     .done(restoreDone).fail(function (x) { showMsg(false, 'Fehler: ' + x.status + ' ' + x.responseText); });
}
function restoreStored(name, src) {
    if (!confirm('Backup „' + name + '“ wiederherstellen? Die aktuellen Einstellungen werden überschrieben (Anmeldungen bleiben).')) return;
    showMsg(true, 'Stelle wieder her …');
    api('restore', {name: name, mode: 'config', src: src || ''}, restoreDone);
}
loadBackups(); btLoadTargets();
</script>
<?php $lc = st_r('logo-catalog', $acc); $lcur = isset($lc['current']) ? $lc['current'] : array(); ?>
<div class="st-card">
<h3>Plugin-Logo</h3>
<p class="st-muted">Logo des Plugins im LoxBerry-Menü und in der Plugin-Übersicht: Markenfarbe, Fahrzeugtyp und Lackfarbe deines Fahrzeugs.
Eigene Zeichnungen – Markenlogos sind bewusst nicht enthalten.</p>
<div style="display:flex;gap:18px;flex-wrap:wrap;align-items:flex-start">
<div id="lg_prev" style="width:128px;height:128px;flex:none"></div>
<div style="flex:1;min-width:260px">
<label>Marke (Hintergrundfarbe)</label>
<select id="lg_brand" data-role="none">
<?php foreach ((isset($lc['brands']) ? $lc['brands'] : array()) as $k => $b): ?>
<option value="<?=h($k)?>" data-color="<?=h($b['color'])?>" <?=($lcur['brand'] ?? '') === $k ? 'selected' : ''?>><?=h($b['label'])?></option>
<?php endforeach; ?>
</select>
<label>Fahrzeugtyp</label>
<select id="lg_type" data-role="none">
<?php foreach ((isset($lc['types']) ? $lc['types'] : array()) as $k => $l): ?>
<option value="<?=h($k)?>" <?=($lcur['type'] ?? '') === $k ? 'selected' : ''?>><?=h($l)?></option>
<?php endforeach; ?>
</select>
<label>Lackfarbe</label>
<div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">
<?php foreach ((isset($lc['body_colors']) ? $lc['body_colors'] : array()) as $c): ?>
<span class="lg-swatch" data-c="<?=h($c['color'])?>" title="<?=h($c['label'])?>" style="background:<?=h($c['color'])?>"></span>
<?php endforeach; ?>
<input type="color" id="lg_body" data-role="none" value="<?=h($lcur['body'] ?? '#ffffff')?>" title="eigene Farbe">
</div>
<label style="margin-top:8px"><input type="checkbox" id="lg_bgown" data-role="none" <?=!empty($lcur['bg']) ? 'checked' : ''?>> eigene Hintergrundfarbe</label>
<input type="color" id="lg_bg" data-role="none" value="<?=h(!empty($lcur['bg']) ? $lcur['bg'] : '#1f3a5f')?>">
<label><input type="checkbox" id="lg_ev" data-role="none" <?=!empty($lcur['ev']) ? 'checked' : ''?>> Elektro-Blitz (für E-Fahrzeuge)</label>
<p>
<button class="st-btn" type="button" data-role="none" onclick="logoApply()"><b>Als Plugin-Logo übernehmen</b></button>
<button class="st-btn" type="button" data-role="none" onclick="logoReset()">Original-Logo wiederherstellen</button>
</p>
<p class="st-muted" id="lg_state"><?=!empty($lc['custom']) ? 'Eigenes Logo aktiv.' : 'Original-Logo aktiv.'?>
Nach dem Übernehmen die LoxBerry-Seite neu laden (ggf. Strg+F5), damit der Browser das neue Logo zeigt.
Nach einem Plugin-Update stellt das Plugin das gewählte Logo automatisch wieder her.</p>
</div>
</div>
</div>
<style>.lg-swatch{display:inline-block;width:26px;height:26px;border-radius:50%;border:2px solid #999;cursor:pointer;box-sizing:border-box}
.lg-swatch.sel{outline:3px solid #6dac20;outline-offset:1px}</style>
<script>
function logoOpts() {
    return {brand: $('#lg_brand').val(), type: $('#lg_type').val(), body: $('#lg_body').val(),
            bg: $('#lg_bgown').is(':checked') ? $('#lg_bg').val() : '', ev: $('#lg_ev').is(':checked') ? '1' : '0'};
}
var lgTimer = null;
function logoPreview() {
    $('.lg-swatch').removeClass('sel').filter('[data-c="' + $('#lg_body').val().toLowerCase() + '"]').addClass('sel');
    if (!$('#lg_bgown').is(':checked')) $('#lg_bg').val($('#lg_brand option:selected').data('color'));
    clearTimeout(lgTimer);
    lgTimer = setTimeout(function () {
        api('logo-svg', logoOpts(), function (r) { if (r.ok) $('#lg_prev').html(r.svg.replace('<svg ', '<svg width="128" height="128" ')); });
    }, 150);
}
function logoApply() {
    showMsg(true, 'Erzeuge Logo …');
    api('logo-apply', logoOpts(), function (r) { res(r, 'Plugin-Logo übernommen – Seite neu laden (Strg+F5), um es im Menü zu sehen.'); if (r.ok) $('#lg_state').text('Eigenes Logo aktiv.'); });
}
function logoReset() {
    api('logo-reset', {}, function (r) { res(r, r.restored ? 'Original-Logo wiederhergestellt.' : 'Kein gesichertes Original gefunden.'); if (r.ok) $('#lg_state').text('Original-Logo aktiv.'); });
}
$('.lg-swatch').on('click', function () { $('#lg_body').val($(this).data('c')); logoPreview(); });
$('#lg_brand, #lg_type, #lg_body, #lg_bg, #lg_bgown, #lg_ev').on('change input', logoPreview);
logoPreview();
</script>
<div class="st-card">
<h3>Abgleich mit der Home-Assistant-Integration</h3>
<p>Das Plugin prüft einmal täglich das neueste Release von
<a href="https://github.com/andreadegiovine/homeassistant-stellantis-vehicles/releases" target="_blank">homeassistant-stellantis-vehicles</a>
und übernimmt automatisch: Marken-/Länderkonfiguration (Client-IDs), OTP-Modul für Remote-Befehle sowie geänderte Server, API-Pfade und MQTT-Topics.
Alles wird vorher geprüft – bei Fehlern bleibt der bisherige Stand aktiv.</p>
<table class="st-t" id="hasync"><tr><td>Lade …</td></tr></table>
<label><input type="checkbox" id="hs_enabled" data-role="none" <?=($cfg['ha_sync'] ?? true) ? 'checked' : ''?>> täglich automatisch abgleichen</label>
<label style="margin-left:16px">Kanal
<select id="hs_channel" data-role="none">
<option value="stable" <?=($cfg['ha_sync_channel'] ?? 'stable') == 'stable' ? 'selected' : ''?>>Stabile Releases</option>
<option value="beta" <?=($cfg['ha_sync_channel'] ?? '') == 'beta' ? 'selected' : ''?>>auch Beta-Releases</option>
</select></label>
<br><button class="st-btn" type="button" data-role="none" onclick="haSync(false)">Jetzt prüfen</button>
<button class="st-btn" type="button" data-role="none" onclick="if(confirm('Aktuelles HA-Release erneut vollständig übernehmen?')) haSync(true)">Erneut übernehmen</button>
</div>
<script>
function fmtTs(t) { return t ? new Date(t * 1000).toLocaleString() : '–'; }
function haStatus() {
    api('ha-sync-status', {}, function (r) {
        var e = function (s) { return $('<i>').text(s == null ? '' : s).html(); };
        var h = '<tr><td>Übernommenes HA-Release</td><td><b>' + e(r.applied_tag || 'noch keins (eingebaute Werte)') + '</b>' +
                (r.applied ? ' <span class="st-muted">am ' + fmtTs(r.applied) + '</span>' : '') + '</td></tr>' +
                '<tr><td>Neuestes Release</td><td>' + e(r.latest || '–') + ' <span class="st-muted">geprüft ' + fmtTs(r.checked) + '</span></td></tr>' +
                '<tr><td>Marken-Konfiguration aus</td><td>' + (r.source == 'ha_sync' ? 'HA-Sync' : 'eingebauter Tabelle') + '</td></tr>' +
                '<tr><td>Status</td><td>' + e(r.message || '–') + '</td></tr>';
        if ((r.changes || []).length) h += '<tr><td>Letzte Änderungen</td><td>' + r.changes.map(e).join('<br>') + '</td></tr>';
        var ov = Object.keys(r.overrides || {});
        if (ov.length) h += '<tr><td>Übernommene Konstanten</td><td>' + ov.map(function (k) { return e(k + ' = ' + r.overrides[k]); }).join('<br>') + '</td></tr>';
        if ((r.errors || []).length) h += '<tr><td>Hinweise</td><td class="st-err">' + r.errors.map(e).join('<br>') + '</td></tr>';
        $('#hasync').html(h);
    });
}
function haSync(force) {
    $('#hasync').html('<tr><td>Prüfe GitHub … (kann bis zu einer Minute dauern)</td></tr>');
    api('ha-sync', {force: force ? '1' : '0'}, function (r) {
        res(r, r.message || 'Abgleich abgeschlossen'); haStatus();
    });
}
$('#hs_enabled, #hs_channel').on('change', function () {
    api('ha-sync-settings', {enabled: $('#hs_enabled').is(':checked') ? '1' : '0', channel: $('#hs_channel').val()}, function (r) { res(r, 'Gespeichert'); });
});
haStatus();
</script>
<div class="st-card">
<h3>Daemon</h3>
Status: <b id="dstat">…</b>
<button class="st-btn" onclick="daemon('restart')">Neu starten</button>
<button class="st-btn" onclick="daemon('stop')">Stoppen</button>
</div>
<script>
function iconPreview(row) {
    var sel = row.find('.st-iconsel'), col = row.find('.st-iconcol').val();
    if (!window.stIconBadge) return;
    var h = '';
    ['parked', 'charging', 'moving'].forEach(function (s) {
        h += '<span title="' + {parked: 'geparkt', charging: 'lädt', moving: 'fährt'}[s] + '" style="display:inline-block;margin-right:4px">' +
             stIconBadge(sel.val(), s, 34, sel.data('name'), s === 'parked' ? col : '') + '</span>';
    });
    row.find('.st-iconprev').html(h);
}
$(function () {
    $('.st-iconsel').each(function () {
        var s = $(this), cur = s.data('cur') || 'car';
        Object.keys(window.ST_ICONS || {car: {label: 'Auto'}}).forEach(function (k) {
            s.append($('<option>').val(k).text(ST_ICONS[k].label).prop('selected', k == cur));
        });
        iconPreview(s.closest('tr'));
    }).on('change', function () { iconPreview($(this).closest('tr')); });
    $('.st-iconcol').on('input change', function () { iconPreview($(this).closest('tr')); });
});
function saveSettings() {
    var d = {};
    $('#fset').serializeArray().forEach(function (f) { d[f.name] = f.value; });
    var names = ['mqtt_live_updates', 'battery_values_correction', 'geocode', 'notify_login', 'eco_poll', 'notify_server_down', 'notify_server_up', 'udp_enabled', 'udp_cmd_enabled', 'mqtt_enabled', 'text_http_enabled'];
    if ($('[name=use_vehicle_names]').length) names.push('use_vehicle_names');
    names.forEach(function (k) { if (!d[k]) d[k] = '0'; });
    var was = udpForm();
    api('save', d, function (r) { if (r.ok) udpOrig = was; res(r, 'Gespeichert – der Daemon übernimmt die Änderungen automatisch.'); });
}
var udpSeq = 0, udpTimer = 0, udpOrig = '';
function udpField(n) { return $('#fset [name=' + n + ']'); }
function udpForm() {     // everything that changes the templates or the target
    return ['udp_enabled', 'udp_ms', 'udp_port', 'udp_cmd_enabled', 'udp_cmd_port', 'topic', 'use_vehicle_names'].map(function (n) {
        var f = udpField(n); return f.is(':checkbox') ? f.prop('checked') : f.val();
    }).join('|');
}
function udpSaved() {
    if (udpForm() === udpOrig) return true;
    showMsg(false, 'Bitte zuerst speichern, danach passen Vorlage und Versand zu den neuen Einstellungen.');
    return false;
}
function udpUse(n, v) { udpField(n).val(v); udpCheck(); }
function udpList(l) { return l.map(function (k) { return '<b>' + esc(k.source) + '</b>: ' + esc(k.what); }).join('<br>'); }
function udpFree(field, port, now) {
    return port && port !== now ? '<br><button class="st-btn" type="button" onclick="udpUse(\'' + field + '\',' + Number(port) + ')">Freien Port ' + Number(port) + ' übernehmen</button>' : '';
}
// one row per port: who sends to it and which virtual UDP input listens there
function udpOverview(r) {
    var rows = {}, lb = {}, own = 'Stellantis Vehicles (dieses Plugin)';
    function add(list, port, col, text, mine) {
        var x = list[port] = list[port] || {a: [], b: [], mine: false};
        if (x[col].indexOf(text) < 0) x[col].push(text);
        if (mine) x.mine = true;
    }
    r.known.forEach(function (k) {
        var other = k.ms && r.ip && k.ms !== r.ip ? ' → ' + k.ms : '';
        if (k.side === 'loxberry') add(lb, k.port, 'a', k.source + ': ' + k.what);
        else if (k.side === 'miniserver' && k.source === 'Loxone-Projekt') add(rows, k.port, 'b', k.what.replace(/^UDP-Eingang /, '') + other);
        else if (k.side === 'miniserver') add(rows, k.port, 'a', (k.source === 'Miniserver' ? '' : k.source + ': ') + k.what + other);
    });
    if (udpField('udp_enabled').prop('checked')) add(rows, r.port, 'a', own, true);
    if (udpField('udp_cmd_enabled').prop('checked')) add(lb, r.cmd_port, 'a', own + ': Befehle', true);
    function table(list, two) {
        return '<div class="st-udplist"><table class="st-t"><tr><th>Port</th><th>' + (two ? 'Sender' : 'Programm') + '</th>' + (two ? '<th>UDP-Eingang in Loxone</th>' : '') + '</tr>' +
            Object.keys(list).map(Number).sort(function (x, y) { return x - y; }).map(function (p) {
                var x = list[p];
                return '<tr' + (x.mine ? ' class="mine"' : '') + '><td><b>' + p + '</b></td><td>' + (x.a.map(esc).join('<br>') || '–') + '</td>' + (two ? '<td>' + (x.b.map(esc).join('<br>') || '–') + '</td>' : '') + '</tr>';
            }).join('') + '</table></div>';
    }
    return '<p><b>' + Object.keys(rows).length + ' Ports am Miniserver belegt.</b>' + (r.free ? ' Nächster freier Port: <b>' + r.free + '</b>' : '') + '</p>' + table(rows, true) +
           '<p><b>Am LoxBerry (Empfang)</b></p>' + table(lb, false);
}
function udpCheck(refresh) {
    var my = ++udpSeq, box = $('#udp_box'), cbox = $('#udp_cmdbox');
    api('udp-check', {port: udpField('udp_port').val(), cmd_port: udpField('udp_cmd_port').val(), ms: $('#udp_ms').val(), refresh: refresh === true ? '1' : '0'}, function (r) {
        if (my !== udpSeq) return;           // a newer check is running
        if (!r.ok) { box.attr('class', 'st-udpbox warn').text('Port nicht prüfbar: ' + (r.error || '')); cbox.attr('class', 'st-udpbox').empty(); return; }
        var read = r.projects.some(function (p) { return p.file; }), h;
        if (!r.ip) {
            box.attr('class', 'st-udpbox warn').text('Die Miniserver-Adresse „' + r.host + '“ ist nicht auflösbar.');
        } else if (r.conflicts.length) {
            box.attr('class', 'st-udpbox warn').html('Port ' + r.port + ' ist schon belegt:<br>' + udpList(r.conflicts) + udpFree('udp_port', r.suggest, r.port));
        } else {
            h = 'Port ' + r.port + ' ist frei.';
            if (r.own_inputs.indexOf(r.port) >= 0) h = 'Port ' + r.port + ' passt: Der Stellantis-Eingang ist im Loxone-Projekt angelegt.';
            else if (r.own_inputs.length) h += ' Achtung: Der Stellantis-Eingang im Loxone-Projekt hört auf Port ' + r.own_inputs.join(', ') + '.' + udpFree('udp_port', r.suggest, r.port);
            else if (read) h += ' Im Loxone-Projekt fehlt noch der UDP-Eingang – Vorlage herunterladen und einlesen.';
            box.attr('class', 'st-udpbox ' + (r.own_inputs.length && r.own_inputs.indexOf(r.port) < 0 ? 'warn' : 'ok')).html(h);
        }
        if (r.cmd_conflicts.length) cbox.attr('class', 'st-udpbox warn').html('Port ' + r.cmd_port + ' ist schon belegt:<br>' + udpList(r.cmd_conflicts) + udpFree('udp_cmd_port', r.cmd_suggest, r.cmd_port));
        else cbox.attr('class', 'st-udpbox ok').text('Port ' + r.cmd_port + ' ist frei bzw. wird schon von diesem Plugin genutzt.');
        h = udpOverview(r) + r.projects.map(function (p) {
            var d = /_(\d{4})(\d\d)(\d\d)(\d\d)(\d\d)\d\d\.zip$/i.exec(p.file);
            return '<p class="st-muted">' + esc(p.name) + ': ' + (d ? 'Loxone-Projekt vom ' + d[3] + '.' + d[2] + '.' + d[1] + ' ' + d[4] + ':' + d[5] + ' mit ' + p.inputs + ' UDP-Eingängen gelesen. ' : '') +
                   (p.error ? '<span class="st-err">' + esc(p.error) + '</span>' : '') + '</p>';
        }).join('');
        $('#udp_known').html(h);
        var s = r.sent || {};
        $('#udp_sent').text(s.error ? 'Senden fehlgeschlagen: ' + s.error : s.ts ? 'Zuletzt gesendet: ' + new Date(s.ts * 1000).toLocaleString('de-AT') : '');
    });
}
function udpAll(b) {
    if (!udpSaved()) return;
    b.disabled = true;
    api('udp-all', {}, function (r) { b.disabled = false; res(r, (r.count || 0) + ' Werte an ' + r.host + ', Port ' + r.port + ' gesendet.'); });
}
$(function () {
    udpOrig = udpForm();
    $('#fset').on('input', '[name=udp_port],[name=udp_cmd_port],[name=udp_ms]', function () { clearTimeout(udpTimer); udpTimer = setTimeout(udpCheck, 600); });
    $('#fset').on('change', '[name=udp_enabled],[name=udp_cmd_enabled]', function () { udpCheck(); });
    udpCheck();
});
function notifyTest(what) {
    if (what === 'server') { api('notify-test', {what: 'server'}, function (r) { res(r, 'Test gesendet: Benachrichtigung im LoxBerry und E-Mail, falls eingerichtet.'); }); return; }
    api('notify-test', {}, function (r) { res(r, 'Test gesendet: Benachrichtigung im LoxBerry, login_expired ist etwa 1 Minute lang 1.'); });
}
function geoTest() {
    $('#geoout').show().text('Frage OpenStreetMap ab …');
    api('geocode-test', {}, function (r) {
        if (!r.ok) { $('#geoout').text('Fehler: ' + r.error); return; }
        var t = 'Fahrzeug ' + r.vin + '  Position ' + r.lat + ', ' + r.lon + '\nServer: ' + r.server +
                '\n\nAktuell im Plugin: ' + JSON.stringify(r.current, null, 1) + '\n';
        (r.variants || []).forEach(function (v) {
            t += '\n=== ' + v.variant + ' ===\n';
            if (v.error) { t += 'Fehler: ' + v.error + '\n'; return; }
            t += 'Treffer: ' + (v.type || '') + ' ' + (v.name || '') + '\n' + (v.display_name || '') + '\n';
            t += 'Rohdaten: ' + JSON.stringify(v.address, null, 1) + '\n';
            t += 'Ergebnis: ' + (v.parsed ? v.parsed.address : '') + '\n';
        });
        t += '\nDer Zwischenspeicher wurde geleert – die Adresse wird bei der nächsten Abfrage neu ermittelt.';
        $('#geoout').text(t);
    });
}
function daemon(w) { api('daemon', {what: w}, function (r) { $('#dstat').text(r.result); }); }
daemon('status');
</script>

<?php elseif ($tab == 'login'): ?>
<!-- ================================================================ LOGIN -->
<?php $noAccBar = true; include 'accountbar.inc.php'; ?>
<?php $info = st_r('info', $acc);
      $au = st_r('auth-url', $acc);
      $redir = isset($au['redirect']) ? $au['redirect'] : 'mymap://oauth2redirect/at'; ?>
<style>
.lg-ok{background:#e8f5e9;border:1px solid #a5d6a7;border-radius:8px;padding:10px 14px;margin:10px 0}
.lg-steps{counter-reset:s;list-style:none;padding:0;margin:0}
.lg-steps>li{counter-increment:s;position:relative;padding:12px 12px 12px 58px;margin:10px 0;border:1px solid #ddd;border-radius:8px;background:#fff}
.lg-steps>li::before{content:counter(s);position:absolute;left:12px;top:12px;width:34px;height:34px;border-radius:50%;background:#1f3a5f;color:#fff;font:bold 18px/34px sans-serif;text-align:center}
.lg-steps>li.done::before{content:"✓";background:#3f8f1f}
.lg-steps h4{margin:0 0 6px;font-size:16px}
.lg-big{display:inline-block;padding:10px 18px;font-size:15px;font-weight:bold;border-radius:6px;border:0;background:#6dac20;color:#fff;cursor:pointer}
.lg-big:hover{background:#5a9318}
.lg-steps>li.lg-now{border-color:#6dac20;box-shadow:0 0 0 2px #6dac2055}
.lg-alt{margin-top:8px}.lg-alt summary{cursor:pointer;color:#1f3a5f;font-size:13px}
.lg-key{display:inline-block;border:1px solid #bbb;border-bottom-width:3px;border-radius:4px;padding:0 6px;font:bold 12px monospace;background:#f7f7f7}
.lg-console{background:#fff0f0;border-left:4px solid #e53935;font:12px/1.5 monospace;padding:8px 10px;margin:6px 0;color:#b71c1c;word-break:break-all}
.lg-console b{background:#ffe082;color:#000}
.lg-helper{margin:10px 0;padding:10px 14px;border:2px solid #6dac20;border-radius:8px;background:#f6fbef}
.lg-helper h4{margin:0 0 6px;font-size:16px}
#lgcode{width:100%;min-height:64px;font:13px monospace;padding:8px;box-sizing:border-box;border:2px dashed #6dac20;border-radius:6px}
.lg-help summary{cursor:pointer;color:#1f3a5f;font-weight:bold}
.lg-browser{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:8px 0;padding:8px 12px;background:#eef3f8;border-radius:8px}
.lg-browser select{padding:5px 8px;font-size:14px;max-width:100%}
.lg-flow{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:0}
.lg-flow span{padding:4px 10px;border-radius:14px;background:#eef3f8;color:#1f3a5f}
.lg-flow span.cur{background:#1f3a5f;color:#fff;font-weight:bold}
.lg-flow span.cur a{color:#fff}
.lg-flow span.ok{background:#e8f5e9;color:#2e7d32}
.lg-sec{display:inline-block;min-width:26px;height:26px;margin-right:6px;border-radius:50%;background:#1f3a5f;color:#fff;font:bold 15px/26px sans-serif;text-align:center}
#acctable tr.acc-cur td{background:#f1f8e9}
#acctable td{vertical-align:middle}
</style>
<?php $loggedIn = !empty($info['logged_in']);
      $remoteOn = !empty($accState[$acc]['otp_activated']); ?>

<div class="st-card">
<p class="lg-flow"><b>Inbetriebnahme:</b>
<span class="ok">1. Konto festlegen</span> →
<span class="<?=$loggedIn ? 'ok' : 'cur'?>">2. Anmelden<?=$loggedIn ? ' ✓' : ''?></span> →
<span class="<?=$remoteOn ? 'ok' : ($loggedIn ? 'cur' : '')?>">3. Remote-Befehle (optional, Tab <a href="index.php?tab=remote&amp;acc=<?=h($acc)?>" data-ajax="false">Remote</a>)<?=$remoteOn ? ' ✓' : ''?></span> →
<span>4. Loxone einrichten (Tab <a href="index.php?tab=loxone" data-ajax="false">Loxone</a>)</span></p>
</div>

<div class="st-card">
<h3><span class="lg-sec">1</span>Konto (Marken-App) festlegen</h3>
<p class="st-muted">Ein Konto entspricht einer Marken-App mit eigener Anmeldung (z. B. MyOpel Österreich, MyPeugeot Deutschland).
Marke und Land müssen zur App passen, mit der das Fahrzeug am Handy verbunden ist – erst dann anmelden.
Alle Fahrzeuge aller Konten erscheinen gemeinsam unter „Fahrzeuge“, in MQTT, UDP, Karte und Vorlagen.</p>
<table class="st-t" id="acctable">
<tr><th>Name</th><th>App / Marke</th><th>Land</th><th>Status</th><th></th></tr>
<?php foreach ($accs as $a_): $s_ = isset($accState[$a_['id']]) ? $accState[$a_['id']] : array(); $isCur = $a_['id'] === $acc; ?>
<tr data-id="<?=h($a_['id'])?>"<?=$isCur ? ' class="acc-cur"' : ''?>>
<td><input type="text" data-role="none" class="acc-name" value="<?=h($a_['name'] ?? '')?>" maxlength="40"></td>
<td><select data-role="none" class="acc-brand" data-cur="<?=h($a_['brand'])?>"></select></td>
<td><select data-role="none" class="acc-country" data-cur="<?=h($a_['country'])?>"></select></td>
<td><?=!empty($s_['logged_in']) ? '<span class="st-ok">angemeldet</span>' : (!empty($s_['login_expired']) ? '<span class="st-err">Anmeldung abgelaufen</span>' : '<span class="st-err">nicht angemeldet</span>')?><?=!empty($s_['otp_activated']) ? ' · Remote' : ''?></td>
<td><button class="st-btn" data-role="none" type="button" onclick="accSave(this)">Speichern</button>
<?php if ($isCur): ?><b class="st-ok">◀ wird unten angemeldet</b>
<?php else: ?><a class="st-btn" data-ajax="false" href="index.php?tab=login&amp;acc=<?=h($a_['id'])?>">Dieses Konto anmelden</a><?php endif; ?>
<?php if (count($accs) > 1): ?><button class="st-btn" data-role="none" type="button" onclick="accDelete(this)">Löschen</button><?php endif; ?></td>
</tr>
<?php endforeach; ?>
<tr data-id="">
<td><input type="text" data-role="none" class="acc-name" placeholder="Name, z. B. Peugeot von Anna" maxlength="40"></td>
<td><select data-role="none" class="acc-brand" data-cur="MyPeugeot"></select></td>
<td><select data-role="none" class="acc-country" data-cur="<?=h($cfg['country'] ?? 'AT')?>"></select></td>
<td class="st-muted">neu</td>
<td><button class="st-btn" data-role="none" type="button" onclick="accSave(this)"><b>+ Weiteres Konto</b></button></td>
</tr>
</table>
<p class="st-muted">Nach dem Ändern von Marke oder Land „Speichern“ drücken – bei einem bereits angemeldeten Konto ist danach eine neue Anmeldung nötig.
Ein weiteres Konto ist nur für Fahrzeuge in einer <i>anderen</i> App nötig; mehrere Fahrzeuge in derselben App kommen automatisch.</p>
</div>

<?php $isCloud = !empty($brands[$accCur['brand']]['cloud']);
      $cloudName = $isCloud && $brands[$accCur['brand']]['cloud'] === 'leapmotor' ? 'Leapmotor' : 'Uconnect';
      $regionLabel = isset($brands[$accCur['brand']]['region_labels'][$accCur['country']]) ? $brands[$accCur['brand']]['region_labels'][$accCur['country']] : $accCur['country']; ?>
<?php if ($isCloud): ?>
<div class="st-card">
<h3><span class="lg-sec">2</span>Anmelden: <?=h($accCur['name'] ?? $acc)?> (<?=h($brandLabel($accCur['brand']))?>, <?=h($regionLabel)?>)</h3>
<?php if (!empty($info['logged_in'])): ?>
<div class="lg-ok">✔ <b>Angemeldet</b><?=!empty($info['email']) ? ' als ' . h($info['email']) : ''?>.
<?=!empty($info['pin']) ? 'PIN für Remote-Befehle gespeichert.' : 'Ohne PIN – Remote-Befehle sind aus.'?>
<button class="st-btn" data-role="none" type="button" onclick="if(confirm('Dieses Konto abmelden und E-Mail, Passwort und PIN vom LoxBerry löschen?')) api('logout', {}, function(r){res(r,'Abgemeldet'); setTimeout(function(){location.reload()},800)})">Abmelden</button></div>
<?php elseif (!empty($info['login_expired'])): ?>
<div class="st-err" style="margin:8px 0"><b>Anmeldung abgelehnt:</b> <?=h($info['rejected_reason'] ?? '')?> – bitte unten E-Mail und Passwort neu eingeben.
Bis dahin versucht das Plugin keine weitere Anmeldung (sonst kann der Hersteller das Konto sperren).</div>
<?php endif; ?>
<p>Die <?=h($brandLabel($accCur['brand']))?>-App (<?=$cloudName?>) hat keine Anmeldeseite mit Code wie die Stellantis-Apps (MyPeugeot, MyOpel …).
Das Plugin meldet sich deshalb – wie die Home-Assistant-Integration – mit <b>E-Mail und Passwort der App</b> an.
Beides wird nur auf diesem LoxBerry gespeichert (Datei nur für das Plugin lesbar, im Voll-Backup enthalten) und nur an den Hersteller geschickt.</p>
<table class="st-t" style="max-width:600px">
<tr><td><label for="cl_email">E-Mail der App</label></td><td><input type="email" id="cl_email" data-role="none" autocomplete="username" style="width:100%"></td></tr>
<tr><td><label for="cl_pw">Passwort der App</label></td><td><input type="password" id="cl_pw" data-role="none" autocomplete="current-password" style="width:100%"
    placeholder="<?=!empty($info['logged_in']) ? 'leer lassen = gespeichertes behalten' : ''?>"></td></tr>
<tr><td><label for="cl_pin">PIN der App</label> <span class="st-muted">(optional)</span></td><td><input type="password" id="cl_pin" data-role="none" inputmode="numeric" autocomplete="off" maxlength="8" style="width:120px"
    placeholder="<?=!empty($info['pin']) ? 'gespeichert' : '4-stellig'?>"> <span class="st-muted">nur für Remote-Befehle (Verriegeln, Klima …)</span></td></tr>
</table>
<p><button class="lg-big" data-role="none" type="button" onclick="cloudLogin()">🔑 Anmelden und prüfen</button>
<?php if (!empty($info['logged_in'])): ?> <button class="st-btn" data-role="none" type="button" onclick="cloudPin()">Nur PIN speichern</button><?php endif; ?>
<span id="cl_state" class="st-muted"></span></p>
<?php if ($cloudName === 'Leapmotor'): ?>
<p class="st-muted">Leapmotor verlangt für die Anmeldung das Zertifikat der offiziellen App. Wie in Home Assistant lädt das Plugin es bei der ersten
Anmeldung einmal von GitHub (<code>markoceri/leapmotor-certs</code>) und speichert es auf dem LoxBerry.
Benötigt das Paket <code>python3-cryptography</code> (wird mit dem Plugin installiert).</p>
<?php else: ?>
<p class="st-muted">Region = die App, mit der das Fahrzeug verbunden ist (Europa: „My Uconnect“, „Jeep“, „Alfa Romeo“, „Maserati Connect“).
Die Uconnect-Cloud liefert immer den zuletzt vom Fahrzeug gesendeten Stand – das Plugin fragt sie alle 5 Minuten ab.</p>
<?php endif; ?>
</div>
<script>
function cloudLogin() {
    var email = $('#cl_email').val().trim(), pw = $('#cl_pw').val(), pin = $('#cl_pin').val().trim();
    if (!email) { $('#cl_state').html('<span class="st-err">Bitte die E-Mail-Adresse eingeben.</span>'); return; }
    if (pin && !/^\d{4,8}$/.test(pin)) { $('#cl_state').html('<span class="st-err">Die PIN besteht aus 4–8 Ziffern.</span>'); return; }
    $('#cl_state').text('Anmeldung läuft … (bis zu 1 Minute)');
    api('cloud-login', {email: email, password: pw, pin: pin}, function (r) {
        if (r.ok) {
            $('#cl_pw, #cl_pin').val('');
            $('#cl_state').html('<span class="st-ok"><b>✔ Angemeldet – ' + (r.vehicles ? r.vehicles.length : 0) + ' Fahrzeug(e) gefunden.</b></span>');
            showMsg(true, 'Angemeldet – die Daten erscheinen in etwa einer Minute im Tab Fahrzeuge.');
            setTimeout(function () { location.reload(); }, 2500);
        } else {
            $('#cl_state').html('<span class="st-err">' + $('<i>').text(r.error || 'Fehler').html() + '</span>');
        }
    });
}
function cloudPin() {
    var pin = $('#cl_pin').val().trim();
    if (pin && !/^\d{4,8}$/.test(pin)) { $('#cl_state').html('<span class="st-err">Die PIN besteht aus 4–8 Ziffern.</span>'); return; }
    api('cloud-pin', {pin: pin}, function (r) {
        res(r, pin ? 'PIN gespeichert – Remote-Befehle sind aktiv.' : 'PIN gelöscht.');
        if (r.ok) setTimeout(function () { location.reload(); }, 1200);
    });
}
$('#cl_pw, #cl_pin').on('keydown', function (e) { if (e.key === 'Enter') cloudLogin(); });
</script>
<?php else: ?>
<div class="st-card">
<h3><span class="lg-sec">2</span>Anmelden: <?=h($accCur['name'] ?? $acc)?> (<?=h($brandLabel($accCur['brand']))?>, <?=h($accCur['country'])?>)</h3>
<?php if (!empty($info['logged_in'])): ?>
<div class="lg-ok">✔ <b>Angemeldet.</b> Eine neue Anmeldung ist nur nötig, wenn das Plugin „Anmeldung abgelaufen“ meldet.
<button class="st-btn" data-role="none" type="button" onclick="if(confirm('Dieses Konto abmelden und seine Tokens löschen?')) api('logout', {}, function(r){res(r,'Abgemeldet'); setTimeout(function(){location.reload()},800)})">Abmelden</button></div>
<?php endif; ?>
<p class="st-muted">Am PC/Laptop (nicht am Handy). Dauer: etwa 1 Minute.
<a href="doku.html#manuell" target="_blank" data-ajax="false">Ausführliche Anleitung mit Beispielen</a></p>
<?php $appName = h($brandLabel($accCur['brand'])) . '-App';
      $K = function () { return implode(' + ', array_map(function ($k) { return '<span class="lg-key">' . $k . '</span>'; }, func_get_args())); }; ?>
<div class="lg-browser">
<label for="lgbrowser"><b>Dein Browser:</b></label>
<select id="lgbrowser" data-role="none">
<option value="chromium-win">Chrome / Edge / Brave / Opera – Windows oder Linux</option>
<option value="chromium-mac">Chrome / Edge / Brave / Opera – Mac</option>
<option value="firefox-win">Firefox – Windows oder Linux</option>
<option value="firefox-mac">Firefox – Mac</option>
<option value="safari">Safari – Mac</option>
</select>
<span class="st-muted" id="lgbrowser_hint">automatisch erkannt – bei Bedarf ändern</span>
</div>

<details class="lg-helper lg-iphone" id="lgiphone">
<summary><b>📱 Am einfachsten: mit dem iPhone anmelden</b> – ohne Entwicklertools, mit der kostenlosen App „Scriptable“</summary>
<p style="margin:8px 0 4px"><b>Einmalig einrichten</b> (ca. 1 Minute, am iPhone):</p>
<ol class="lg-sub">
<li>Die kostenlose App <a href="https://apps.apple.com/app/scriptable/id1405459188" target="_blank" rel="noopener"><b>Scriptable</b></a> aus dem App Store installieren.</li>
<li>Das Anmelde-Skript kopieren: <button class="st-btn" data-role="none" type="button" onclick="lgiCopy()">📋 Skript kopieren</button>
<span id="lgi_copied" class="st-ok"></span>
<textarea id="lgi_script" data-role="none" readonly style="width:100%;height:70px;font:11px monospace;margin-top:4px"><?=h((string)@file_get_contents(__DIR__ . '/stellantis-login.js'))?></textarea></li>
<li>Scriptable öffnen → oben rechts <b>+</b> → Text einfügen → oben auf den Namen tippen und ihn genau <b>Stellantis Login</b> nennen → <b>Fertig</b>.</li>
</ol>
<p style="margin:8px 0 4px"><b>Anmelden</b> (jedes Mal):</p>
<div id="lgi_box" class="st-muted">wird geladen …</div>
<p class="st-muted" style="margin:6px 0 0">Das Skript zeigt die offizielle <?=$appName?>-Anmeldeseite, fängt danach den Code ab und öffnet damit diese Seite in Safari – die Anmeldung läuft von selbst.
Es sieht dein Passwort nicht, speichert nichts und gibt den Code nur an einen LoxBerry im Heimnetz weiter. Das iPhone muss den LoxBerry erreichen (gleiches WLAN).</p>
</details>
<script>
var lgiInfo = null, lgiTimer = null;
$('#lgiphone').on('toggle', function () {
    if (!this.open || lgiInfo) return;
    lgiInfo = 'loading';
    api('app-login-link', {}, function (r) {
        if (!r.ok) { $('#lgi_box').html('<span class="st-err">' + $('<i>').text(r.error || 'Fehler').html() + '</span>'); lgiInfo = null; return; }
        lgiInfo = r;
        var ios = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
        var h = '';
        if (ios) {
            h += '<p><a class="lg-big" data-ajax="false" onclick="lgiPending()" href="' + $('<i>').text(r.link).html() + '">🔑 Mit Scriptable anmelden</a></p>';
        } else {
            h += r.svg ? '<div class="lgi-qr">' + r.svg + '</div>' : '';
            h += '<p>' + (r.svg ? '<b>QR-Code mit der iPhone-Kamera scannen</b> → „In Scriptable öffnen“ → anmelden → in Safari „OK“ bestätigen.' :
                 'QR-Code nicht verfügbar (Paket python3-qrcode fehlt) – diese Seite am iPhone öffnen und dort den Knopf verwenden.') +
                 ' Diese Seite hier aktualisiert sich danach von selbst.</p>';
            lgiWatch();
        }
        $('#lgi_box').removeClass('st-muted').html(h);
    });
});
function lgiCopy() {
    var t = document.getElementById('lgi_script'), ok = false;
    t.focus(); t.select(); t.setSelectionRange(0, t.value.length);
    try { ok = document.execCommand('copy'); } catch (e) {}
    if (!ok && navigator.clipboard) { navigator.clipboard.writeText(t.value); ok = true; }
    $('#lgi_copied').text(ok ? '✔ kopiert' : 'Bitte den markierten Text selbst kopieren');
}
function lgiPending() {      // same Safari comes back with the code -> no confirmation needed
    try { localStorage.setItem('st_login_pending', JSON.stringify({acc: ACC, ts: Date.now()})); } catch (e) {}
}
// PC: notice the login done on the iPhone (new token expiry) and reload
function lgiWatch() {
    var start = null, n = 0;
    clearInterval(lgiTimer);
    lgiTimer = setInterval(function () {
        if (++n > 120) { clearInterval(lgiTimer); return; }       // about 10 minutes
        api('info', {}, function (r) {
            if (!r.ok) return;
            var v = (r.logged_in ? 1 : 0) + ':' + (r.oauth_expires || '');
            if (start === null) { start = v; return; }
            if (v !== start && r.logged_in) { clearInterval(lgiTimer); showMsg(true, 'Am iPhone angemeldet ✔'); setTimeout(function () { location.reload(); }, 1200); }
        });
    }, 5000);
}
</script>

<ol class="lg-steps">
<li id="lgs1"><h4>Anmeldeseite öffnen</h4>
<button class="lg-big" data-role="none" type="button" onclick="openAuth()">🔑 <?=$appName?>-Anmeldeseite öffnen</button>
<span class="st-muted">öffnet einen neuen Tab – dieser Tab hier bleibt offen</span>
<details class="lg-alt"><summary>Neuer Tab geht nicht auf? Adresse kopieren</summary>
<button class="st-btn" data-role="none" type="button" onclick="copyAuth()">📋 Adresse kopieren</button>
<input type="text" id="authurl" data-role="none" readonly value="<?=h(isset($au['url']) ? $au['url'] : '')?>"
       style="width:100%;font-size:11px;margin-top:6px" onclick="this.select()">
<p class="st-muted" style="margin:4px 0 0">Dann selbst einen neuen Tab öffnen, zuerst die Entwicklertools (Schritt 2), danach die Adresse oben einfügen.</p>
</details>
</li>

<li id="lgs2"><h4>Im neuen Tab: zuerst <span data-b="chromium-win chromium-mac">Entwicklertools → Netzwerk öffnen</span><span data-b="firefox-win firefox-mac safari">Netzwerk-Ansicht öffnen</span>, dann anmelden</h4>
<div data-b="chromium-win">
Solange die Anmeldeseite angezeigt wird: <?=$K('F12')?> drücken → oben den Reiter <b>Netzwerk</b> (<i>Network</i>) wählen →
danach mit E-Mail und Passwort der <b><?=$appName?></b> anmelden.
<p class="st-muted" style="margin:6px 0 0">Edge fragt beim ersten Mal, ob die Entwicklertools geöffnet werden sollen → „Öffnen“.
Klappt F12 nicht (z. B. Laptop-Taste mit Fn): <?=$K('Strg', 'Umschalt', 'I')?>.
Tipp: „<b>Protokoll beibehalten</b>“ (<i>Preserve log</i>) anhaken, dann geht der Eintrag nicht verloren.</p>
</div>
<div data-b="chromium-mac">
Solange die Anmeldeseite angezeigt wird: <?=$K('⌥', '⌘', 'I')?> drücken → oben den Reiter <b>Netzwerk</b> (<i>Network</i>) wählen →
danach mit E-Mail und Passwort der <b><?=$appName?></b> anmelden.
<p class="st-muted" style="margin:6px 0 0">Tipp: „<b>Protokoll beibehalten</b>“ (<i>Preserve log</i>) anhaken, dann geht der Eintrag nicht verloren.</p>
</div>
<div data-b="firefox-win">
Solange die Anmeldeseite angezeigt wird: <?=$K('Strg', 'Umschalt', 'E')?> (Reiter <b>Netzwerkanalyse</b>) →
im Zahnrad-Menü <b>⚙</b> <b>„Logs beibehalten“</b> (<i>Persist Logs</i>) einschalten → danach mit E-Mail und Passwort der <b><?=$appName?></b> anmelden.
<p class="st-muted" style="margin:6px 0 0">Firefox zeigt die Weiterleitung nicht zuverlässig in der Konsole – deshalb hier die Netzwerkanalyse.</p>
</div>
<div data-b="firefox-mac">
Solange die Anmeldeseite angezeigt wird: <?=$K('⌥', '⌘', 'E')?> (Reiter <b>Netzwerkanalyse</b>) →
im Zahnrad-Menü <b>⚙</b> <b>„Logs beibehalten“</b> (<i>Persist Logs</i>) einschalten → danach mit E-Mail und Passwort der <b><?=$appName?></b> anmelden.
<p class="st-muted" style="margin:6px 0 0">Firefox zeigt die Weiterleitung nicht zuverlässig in der Konsole – deshalb hier die Netzwerkanalyse.</p>
</div>
<div data-b="safari">
Einmalig: <b>Safari → Einstellungen → Erweitert</b> → „<b>Funktionen für Webentwickler anzeigen</b>“ aktivieren.<br>
Solange die Anmeldeseite angezeigt wird: <?=$K('⌥', '⌘', 'I')?> → Reiter <b>Netzwerk</b> → „<b>Protokoll beibehalten</b>“ einschalten →
danach mit E-Mail und Passwort der <b><?=$appName?></b> anmelden.
<p class="st-muted" style="margin:6px 0 0">Mit Chrome, Edge oder Firefox klappt es meist einfacher.</p>
</div>
</li>

<li id="lgs3"><h4><span data-b="chromium-win chromium-mac">Anforderungs-URL des roten Eintrags kopieren und hier einfügen</span><span data-b="firefox-win firefox-mac safari">Weiterleitungs-Adresse (Location) kopieren und hier einfügen</span></h4>
<div data-b="chromium-win chromium-mac">
Nach der Anmeldung zeigt die Seite z. B. „Anmeldung erfolgreich abgeschlossen“ mit einem Knopf <i>Weiter</i> oder bleibt leer – <b>nicht</b> auf Weiter klicken.
<ol class="lg-sub">
<li>Im Reiter <b>Netzwerk</b> in der Liste <b>Name</b> den <b style="color:#c62828">rot</b> geschriebenen Eintrag <code>at?code=…</code> suchen
(meist ganz unten; bei vielen Einträgen ins Filterfeld <code>code=</code> tippen).</li>
<li><b>Rechtsklick</b> darauf → <b>Kopieren</b> → <b>URL kopieren</b> (<i>Copy → Copy URL</i>).</li>
<li>Zurück in diesen Tab wechseln und unten einfügen – die Anmeldung startet automatisch. Der andere Tab kann danach geschlossen werden.</li>
</ol>
<p class="st-muted" style="margin:4px 0 8px">Alternativ den Eintrag anklicken → rechts <b>Header</b> → <b>Allgemein</b> → Wert bei <b>Anforderungs-URL</b> (<i>Request URL</i>) kopieren. So sieht er aus:</p>
<div class="lg-console"><b><?=h($redir)?>?code=…&amp;scope=openid%20profile…</b></div>
</div>
<div data-b="firefox-win firefox-mac">
Nach der Anmeldung bleibt die Seite leer oder Firefox fragt, mit welcher Anwendung der Link geöffnet werden soll („Abbrechen“).
In der <b>Netzwerkanalyse</b> ins Filterfeld <code>code=</code> tippen → den Eintrag mit Status <b>302</b> anklicken → rechts <b>Kopfzeilen</b> →
unter <b>Antwort-Kopfzeilen</b> den Wert von <b>Location</b> kopieren (Rechtsklick → Kopieren):
<div class="lg-console">Location: <b><?=h($redir)?>?code=…</b></div>
Hier einfügen – fertig (die ganze Zeile oder nur die Adresse, beides geht):
</div>
<div data-b="safari">
Nach der Anmeldung meldet Safari evtl. „Safari kann die Seite nicht öffnen“ – das ist richtig.
Im Reiter <b>Netzwerk</b> ins Filterfeld <code>code=</code> tippen → den Eintrag anklicken → <b>Header</b> →
unter <b>Antwort</b> den Wert von <b>Location</b> kopieren:
<div class="lg-console">Location: <b><?=h($redir)?>?code=…</b></div>
Hier einfügen – fertig:
</div>
<textarea id="lgcode" data-role="none" placeholder="Hier einfügen – die Anmeldung startet automatisch"></textarea>
<button class="st-btn" data-role="none" type="button" onclick="exchange()">Anmelden</button>
<span id="lgstate" class="st-muted"></span>
</li>
</ol>

<details class="lg-help"><summary>Klappt nicht? Die häufigsten Ursachen</summary>
<ul>
<li><b>In der Konsole / Netzwerkanalyse steht nichts:</b> Die Entwicklertools wurden im falschen Tab oder erst nach dem Anmelden geöffnet → Anmeldeseite neu öffnen, <b>zuerst</b> die Entwicklertools, dann anmelden.</li>
<li><b>Die Anmeldeseite meldet mich sofort an, ohne Passwort:</b> Das ist in Ordnung (der Browser merkt sich die Anmeldung) – der rote Eintrag kommt trotzdem, wenn die Entwicklertools vorher offen waren. Sonst Entwicklertools öffnen und die Seite mit <span class="lg-key">F5</span> neu laden.</li>
<li><b>Chrome/Edge: kein roter Eintrag <code>at?code=…</code> im Netzwerk:</b> Alternativ steht der Code im Reiter <b>Konsole</b> in einer roten Zeile <code>Failed to launch '…?code=…'</code> – auch diese Zeile kann hier eingefügt werden. Oder beim Eintrag <code>authorize</code> unter Antwortheader den Wert von <b>location</b> kopieren.</li>
<li><b>Firefox/Safari: Eintrag verschwunden:</b> „Logs beibehalten“ bzw. „Protokoll beibehalten“ war nicht eingeschaltet → einschalten und Schritt 1–3 wiederholen.</li>
<li><b>Anderer Browser</b> (Vivaldi, Opera GX …): Chromium-basierte Browser wie Chrome behandeln; im Zweifel Chrome, Edge oder Firefox verwenden.</li>
<li><b>„invalid_grant“ / abgelaufen:</b> Der Code gilt nur wenige Minuten und nur einmal → Schritt 1–3 zügig neu durchführen.</li>
<li><b>Falsches Passwort:</b> Es sind die Zugangsdaten der <?=h($brandLabel($accCur['brand']))?>-App (wie am Handy).</li>
<li><b>Falsche Marke:</b> Oben unter „1. Konto“ Marke und Land korrigieren, speichern und neu anmelden.</li>
</ul>
</details>
</div>

<?php endif; ?>
<script>
function lgDone(n) { $('#lgs' + n).addClass('done'); }
// browser choice: shows the matching keys / developer tool in steps 2 and 3 (auto-detected, remembered)
var LG_NEXT = {
    'chromium-win': 'neuer Tab (Strg+T), F12 → Reiter Netzwerk, Adresse einfügen (Strg+V).',
    'chromium-mac': 'neuer Tab (⌘T), ⌥⌘I → Reiter Netzwerk, Adresse einfügen (⌘V).',
    'firefox-win': 'neuer Tab (Strg+T), Strg+Umschalt+E (Netzwerkanalyse, „Logs beibehalten“), Adresse einfügen (Strg+V).',
    'firefox-mac': 'neuer Tab (⌘T), ⌥⌘E (Netzwerkanalyse, „Logs beibehalten“), Adresse einfügen (⌘V).',
    'safari': 'neuer Tab (⌘T), ⌥⌘I → Netzwerk („Protokoll beibehalten“), Adresse einfügen (⌘V).'
};
var LG_OPEN = {
    'chromium-win': 'Im neuen Tab jetzt F12 drücken → Reiter Netzwerk, dann anmelden.',
    'chromium-mac': 'Im neuen Tab jetzt ⌥⌘I drücken → Reiter Netzwerk, dann anmelden.',
    'firefox-win': 'Im neuen Tab jetzt Strg+Umschalt+E („Logs beibehalten“), dann anmelden.',
    'firefox-mac': 'Im neuen Tab jetzt ⌥⌘E („Logs beibehalten“), dann anmelden.',
    'safari': 'Im neuen Tab jetzt ⌥⌘I → Netzwerk („Protokoll beibehalten“), dann anmelden.'
};
var lgOpened = false;
function openAuth() {
    var url = $('#authurl').val();
    if (!url) { showMsg(false, 'Keine Login-Adresse – Seite neu laden.'); return; }
    var w = window.open(url, '_blank');
    if (!w) { $('.lg-alt').prop('open', true); showMsg(false, 'Der Browser hat den neuen Tab blockiert – bitte die Adresse kopieren.'); return; }
    lgOpened = true; lgDone(1);
    showMsg(true, LG_OPEN[$('#lgbrowser').val()] || LG_OPEN['chromium-win']);
}
// ---- arrival with the code from the iPhone (Scriptable opens index.php?tab=login&stlogin=<redirect URL>)
var LG_REDIR = <?=json_encode($redir)?>;
function lgArrival() {
    var m = /[?&]stlogin=(.*)$/.exec(location.search);
    if (!m) return;
    var raw = m[1], pend = null;
    try { raw = decodeURIComponent(raw); } catch (e) {}
    try { pend = JSON.parse(localStorage.getItem('st_login_pending') || 'null'); } catch (e) {}
    var fresh = pend && pend.acc && (Date.now() - pend.ts) < 30 * 60 * 1000;
    if (fresh && pend.acc !== ACC) {   // login was started for another account -> switch to it
        location.replace('index.php?tab=login&acc=' + encodeURIComponent(pend.acc) + '&stlogin=' + encodeURIComponent(raw));
        return;
    }
    history.replaceState(null, '', 'index.php?tab=login&acc=' + encodeURIComponent(ACC));
    var scheme = (/^([a-z]+):/i.exec(raw) || [])[1], want = LG_REDIR.split(':')[0];
    if (scheme && scheme.toLowerCase() !== want.toLowerCase()) {
        showMsg(false, 'Der empfangene Code gehört zu einer anderen App (' + scheme + ') als dieses Konto (' + want + ') – bitte beim richtigen Konto anmelden.');
        return;
    }
    // not started from this page (e.g. a link on another website): only after confirmation
    if (!fresh && !confirm('Eine Anmeldung ist vom iPhone eingetroffen. Für das Konto „' + <?=json_encode($accCur['name'] ?? $acc)?> + '“ übernehmen?')) return;
    try { localStorage.removeItem('st_login_pending'); } catch (e) {}
    lgOpened = false; lgDone(1); lgDone(2);
    $('#lgcode').val(raw);
    lgViaHelper = true;
    exchange();
}
var lgViaHelper = false;
// back from the login tab: step 3 is next, put the cursor in the paste field
$(window).on('focus', function () {
    if (!lgOpened || lgBusy) return;
    lgDone(2);
    $('#lgs3').addClass('lg-now');
    var f = $('#lgcode');
    if (!f.val()) f.trigger('focus');
});
function lgDetectBrowser() {
    var ua = navigator.userAgent || '', mac = /Macintosh|Mac OS X/.test(ua);
    if (/Firefox\//.test(ua)) return mac ? 'firefox-mac' : 'firefox-win';
    if (/Safari\//.test(ua) && !/(Chrome|Chromium|CriOS|Edg|OPR|Brave)\//.test(ua)) return 'safari';
    return mac ? 'chromium-mac' : 'chromium-win';
}
function lgShowBrowser(b) {
    $('[data-b]').each(function () { $(this).toggle((' ' + $(this).attr('data-b') + ' ').indexOf(' ' + b + ' ') >= 0); });
    $('#lgcode').attr('placeholder', 'Hier einfügen (' + (/mac|safari/.test(b) ? '⌘V' : 'Strg+V') + ') – die Anmeldung startet automatisch');
}
(function () {
    var b = null;
    try { b = localStorage.getItem('st_login_browser'); } catch (e) {}
    if (!b || !LG_NEXT[b]) b = lgDetectBrowser(); else $('#lgbrowser_hint').text('zuletzt gewählt – bei Bedarf ändern');
    $('#lgbrowser').val(b).on('change', function () {
        try { localStorage.setItem('st_login_browser', this.value); } catch (e) {}
        $('#lgbrowser_hint').text('');
        lgShowBrowser(this.value);
    });
    lgShowBrowser(b);
})();
function copyAuth() {
    var f = $('#authurl')[0], url = f.value;
    var ok = function () { lgDone(1); showMsg(true, 'Login-Adresse kopiert ✓ – jetzt Schritt 2: ' + (LG_NEXT[$('#lgbrowser').val()] || LG_NEXT['chromium-win'])); };
    f.select();
    if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(url).then(ok, function () { try { document.execCommand('copy'); ok(); } catch (e) {} });
    } else {
        try { document.execCommand('copy'); ok(); } catch (e) { showMsg(true, 'Bitte die markierte Adresse mit Strg+C kopieren.'); }
    }
}
var lgBusy = false;
function exchange() {
    var v = $('#lgcode').val().trim();
    if (!v || lgBusy) return;
    if (!/code=|^[A-Za-z0-9._~\-]{6,}$/.test(v)) {
        $('#lgstate').html('<span class="st-err">Darin ist kein Code zu finden – bitte die Anforderungs-URL mit „…?code=…“ kopieren.</span>');
        return;
    }
    lgBusy = true; lgDone(2);
    $('#lgstate').text('Anmeldung läuft …');
    api('exchange', {code: v}, function (r) {
        lgBusy = false;
        if (r.ok && r.warning) {          // logged in, only the vehicle list could not be loaded
            lgDone(3);
            $('#lgstate').html('<span class="st-ok"><b>✔ ' + $('<i>').text(r.warning).html() + '</b></span>');
            showMsg(true, r.warning);
            setTimeout(function () { location.reload(); }, 8000);
        } else if (r.ok) {
            lgDone(3);
            $('#lgstate').html('<span class="st-ok"><b>✔ Angemeldet – ' + (r.vehicles ? r.vehicles.length : 0) + ' Fahrzeug(e) gefunden.</b></span>');
            showMsg(true, 'Angemeldet – ' + (r.vehicles ? r.vehicles.length : 0) + ' Fahrzeug(e) gefunden. Die Daten erscheinen in etwa einer Minute im Tab Fahrzeuge.');
            setTimeout(function () { location.reload(); }, 2500);
        } else {
            var msg = r.error || 'Fehler';
            if (/invalid_grant|abgelaufen/i.test(msg)) msg = 'Code abgelaufen oder schon benutzt – bitte Schritt 1–3 noch einmal zügig durchführen.';
            $('#lgstate').html('<span class="st-err">' + $('<i>').text(msg).html() + '</span>');
            res({ok: false, error: msg});
        }
    });
}
// paste = done: start automatically as soon as something with a code is pasted
$('#lgcode').on('paste', function () { setTimeout(exchange, 50); })
            .on('keydown', function (e) { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); exchange(); } });
lgArrival();
</script>

<script>
var BRANDS = <?=json_encode($brands)?>;
function accFill(row) {
    var b = row.find('.acc-brand'), c = row.find('.acc-country');
    if (!b.children().length) {
        Object.keys(BRANDS).forEach(function (k) { b.append($('<option>').val(k).text(BRANDS[k].label + ' (' + k + ')').prop('selected', k == b.data('cur'))); });
    }
    var cur = c.val() || c.data('cur');
    c.empty();
    var bi = BRANDS[b.val()] || {}, rl = bi.region_labels || {};
    (bi.countries || []).forEach(function (cc) { c.append($('<option>').val(cc).text(rl[cc] || cc).prop('selected', cc == cur)); });
}
$('#acctable tr[data-id]').each(function () { accFill($(this)); });
$('#acctable').on('change', '.acc-brand', function () { accFill($(this).closest('tr')); });
function accSave(btn) {
    var row = $(btn).closest('tr'), id = row.data('id') || '';
    api('account-save', {id: id, name: row.find('.acc-name').val(), brand: row.find('.acc-brand').val(), country: row.find('.acc-country').val(), account: ''}, function (r) {
        if (!r.ok) return res(r);
        showMsg(true, id ? (r.relogin ? 'Gespeichert – bitte dieses Konto neu anmelden.' : 'Gespeichert.') : 'Konto angelegt – jetzt anmelden.');
        setTimeout(function () { location.href = 'index.php?tab=login&acc=' + encodeURIComponent(r.id); }, 900);
    });
}
function accDelete(btn) {
    var row = $(btn).closest('tr');
    if (!confirm('Konto „' + row.find('.acc-name').val() + '“ löschen? Anmeldung, Remote-Gerät und gespeicherte Zugangsdaten dieses Kontos werden entfernt.')) return;
    api('account-delete', {id: row.data('id'), account: ''}, function (r) {
        res(r, 'Konto gelöscht.');
        if (r.ok) setTimeout(function () { location.href = 'index.php?tab=login'; }, 900);
    });
}
</script>

<?php elseif ($tab == 'remote'): ?>
<!-- ================================================================ REMOTE -->
<?php include 'accountbar.inc.php'; ?>
<?php $info = st_r('info', $acc);
$accSt = array();
foreach ((isset($state['accounts']) ? $state['accounts'] : array()) as $as_) if ($as_['id'] === $acc) $accSt = $as_;
$state['remote_connected'] = !empty($accSt['remote_connected']);
$state['remote_status'] = isset($accSt['remote_status']) ? $accSt['remote_status'] : ($state['remote_status'] ?? ''); ?>
<?php if (!empty($info['cloud'])): ?>
<div class="st-card">
<h3>Remote-Befehle (Verriegeln, Klimatisierung, Hupe …)</h3>
<p>Bei diesem Konto laufen Remote-Befehle direkt über die Hersteller-Cloud (wie in Home Assistant) – ohne SMS und ohne Geräte-Registrierung.
Nötig ist nur die <b>PIN der App</b>, die im Tab <a href="index.php?tab=login&amp;acc=<?=h($acc)?>" data-ajax="false">Anmeldung</a> gespeichert wird.
Welche Befehle ein Fahrzeug kann, meldet der Hersteller; das Plugin schickt nur diese.</p>
<table class="st-t">
<tr><td>Angemeldet</td><td><?=!empty($info['logged_in']) ? '<span class="st-ok">ja</span>' : '<span class="st-err">nein</span>'?></td></tr>
<tr><td>PIN gespeichert</td><td><?=!empty($info['pin']) ? '<span class="st-ok">ja</span>' : 'nein'?></td></tr>
<tr><td>Remote-Befehle</td><td><?=!empty($cfg['remote_commands']) ? '<span class="st-ok">aktiv</span> <button class="st-btn" onclick="setRemote(0)">deaktivieren</button>' : 'inaktiv' . (!empty($info['pin']) ? ' <button class="st-btn" onclick="setRemote(1)">aktivieren</button>' : '')?></td></tr>
</table>
</div>
<?php else: ?>
<div class="st-card">
<h3>Remote-Befehle (Verriegeln, Laden, Klimatisierung, Hupe, Licht …)</h3>
<p>Remote-Befehle laufen wie in der HA-Integration über den Stellantis-MQTT-Server. Dafür muss das Plugin einmalig
mit einem SMS-Code und der PIN deiner Marken-App (4-stellige App-PIN) als „Gerät“ registriert werden.
<b>Stellantis erlaubt nur wenige SMS/OTP-Anfragen pro Tag.</b></p>
<table class="st-t">
<tr><td>Angemeldet</td><td><?=!empty($info['logged_in']) ? '<span class="st-ok">ja</span>' : '<span class="st-err">nein</span>'?></td></tr>
<tr><td>OTP-Modul</td><td><?=!empty($info['otp_installed'])
    ? '<span class="st-ok">installiert</span> <span class="st-muted">(' . h($info['otp_message'] ?? '') . ')</span> <button class="st-btn" onclick="otpInstall()">Neu herunterladen</button>'
    : '<span class="st-err">nicht verfügbar</span> <button class="st-btn" onclick="otpInstall()">Jetzt herunterladen</button><br><span class="st-muted">' . h($info['otp_message'] ?? '') . '</span>'?></td></tr>
<tr><td>Gerät aktiviert</td><td><?=!empty($info['otp_activated']) ? '<span class="st-ok">ja</span>' : 'nein'?></td></tr>
<tr><td>MQTT-Token</td><td><?=!empty($info['mqtt_token']) ? '<span class="st-ok">vorhanden</span>' . (!empty($info['mqtt_refresh_expires']) ? ' (Refresh bis ' . date('d.m.Y H:i', $info['mqtt_refresh_expires']) . ')' : '') : 'nein'?></td></tr>
<tr><td>Remote-Befehle</td><td><?=!empty($cfg['remote_commands']) ? '<span class="st-ok">aktiv</span> <button class="st-btn" onclick="setRemote(0)">deaktivieren</button>' : 'inaktiv' . (!empty($info['otp_activated']) ? ' <button class="st-btn" onclick="setRemote(1)">aktivieren</button>' : '')?></td></tr>
<tr><td>Verbindung</td><td><?=!empty($state['remote_connected']) ? '<span class="st-ok">verbunden</span>' : '<span class="st-err">' . h(!empty($state['remote_status']) ? $state['remote_status'] : 'getrennt') . '</span>'?></td></tr>
<?php $otp_ = $info['otp'] ?? array('used' => 0, 'max' => 6, 'free_at' => 0); $lim_ = $accSt['limits'] ?? null;
foreach (($accSt['servers'] ?? array()) as $sv_): ?>
<tr><td><?=h($sv_['name'])?></td><td><?=$sv_['state'] === 'ok' ? '<span class="st-ok">online</span>'
    : '<span class="' . ($sv_['state'] === 'offline' ? 'st-err' : 'st-warn') . '">' . ($sv_['state'] === 'offline' ? ($sv_['code'] === '401' ? 'lehnt ab' : 'offline') : 'gestört')
      . ' seit ' . date('d.m. H:i', $sv_['since']) . ($sv_['code'] !== '' ? ' (' . h(ctype_digit($sv_['code']) ? 'HTTP ' . $sv_['code'] : $sv_['code']) . ')' : '') . '</span>'?></td></tr>
<?php endforeach; ?>
<tr><td>OTP-Codes (24 h)</td><td><span class="<?=$otp_['used'] >= $otp_['max'] ? 'st-err' : ''?>"><b><?=h($otp_['used'])?></b> von <?=h($otp_['max'])?> verbraucht</span><?=!empty($otp_['free_at']) ? ', nächster frei ab ' . date('d.m. H:i', $otp_['free_at']) : ''?></td></tr>
<?php if ($lim_): $names_ = array(); foreach (($state['vehicles'] ?? array()) as $v_) $names_[$v_['vin']] = $v_['name'] ?? $v_['vin']; ?>
<tr><td>Remote-Befehle (24 h)</td><td><b><?=h($lim_['commands_24h'])?></b> gesendet <span class="st-muted">(Stellantis nennt dafür kein festes Limit)</span></td></tr>
<?php foreach (($lim_['wakeups'] ?? array()) as $vin_ => $w_): ?>
<tr><td>Aufwecken<?=count($lim_['wakeups']) > 1 ? ' ' . h($names_[$vin_] ?? $vin_) : ''?></td><td><span class="<?=$w_['used'] >= $lim_['wakeup_max'] ? 'st-err' : ''?>"><b><?=h($w_['used'])?></b> von <?=h($lim_['wakeup_max'])?> in <?=h($lim_['wakeup_minutes'])?> min</span><?=!empty($w_['free_at']) ? ', wieder möglich ab ' . date('H:i', $w_['free_at']) : ''?></td></tr>
<?php endforeach; ?>
<tr><td>Abfragen (24 h)</td><td><b><?=h($accSt['api']['requests_24h'] ?? 0)?></b> von <?=h($lim_['requests_max'])?> <span class="st-muted">(eigene Obergrenze, Tab Einstellungen)</span></td></tr>
<?php endif; ?>
</table>
</div>
<?php $accRights = array();
foreach ((isset($state['vehicles']) ? $state['vehicles'] : array()) as $v_) {
    if (($v_['account'] ?? 'main') !== $acc) continue;
    $accRights[$v_['vin']] = array_merge(isset($state['rights'][$v_['vin']]) ? $state['rights'][$v_['vin']] : array('known' => false, 'groups' => array()),
                                         array('name' => $v_['name'] ?? $v_['vin']));
} ?>
<div class="st-card">
<h3>Was erlaubt das Abo?</h3>
<p class="st-muted">Einige Remote-Befehle setzen beim Hersteller ein aktives Abo voraus (z. B. „Connect Plus“, „e-Remote“, „Remote-Paket“).
Das Plugin fragt – wie die Home-Assistant-Integration – einmal täglich ab, welche Dienste für das Fahrzeug freigeschaltet sind.
Das klappt auch schon vor der Geräte-Aktivierung, damit du siehst, ob sich die SMS-Aktivierung lohnt.</p>
<div id="rights_box"></div>
<p><button class="st-btn" type="button" data-role="none" onclick="rightsCheck()">Jetzt beim Hersteller prüfen</button>
<span class="st-muted">✓ freigeschaltet · ✗ laut Abo nicht verfügbar · ? unbekannt (noch nicht geprüft oder vom Hersteller nicht gemeldet)</span></p>
</div>
<?php endif; ?>
<script>
function rightsChips(r) {
    if (!r || !r.known) return '<span class="rg unk">? noch nicht geprüft' + (r && r.error ? ' – ' + $('<i>').text(r.error).html() : '') + '</span>';
    var h = (r.groups || []).map(function (g) {
        return '<span class="rg ' + (g.ok === true ? 'ok' : g.ok === false ? 'no' : 'unk') + '">' + (g.ok === true ? '✓ ' : g.ok === false ? '✗ ' : '? ') + g.label + '</span>';
    }).join('');
    if (r.services && r.services.length) h += '<br><span class="st-muted">Dienste laut Hersteller: ' + r.services.map(function (s) { return $('<i>').text(s.name).html(); }).join(', ') + '</span>';
    else h += '<br><span class="st-muted">Der Hersteller meldet für dieses Fahrzeug keine Remote-Dienste.</span>';
    if (r.ts) h += ' <span class="st-muted">(geprüft ' + new Date(r.ts * 1000).toLocaleString() + ')</span>';
    return h;
}
function rightsRender(map) {
    var vins = Object.keys(map || {}), h = '';
    if (!vins.length) h = '<p class="st-muted">Noch keine Fahrzeuge für dieses Konto – zuerst anmelden.</p>';
    vins.forEach(function (vin) { h += '<p><b>' + $('<i>').text(map[vin].name || vin).html() + '</b><br>' + rightsChips(map[vin]) + '</p>'; });
    $('#rights_box').html(h);
}
function rightsCheck() {
    showMsg(true, 'Frage beim Hersteller nach …');
    api('rights', {force: '1'}, function (r) { res(r, 'Abo-Daten aktualisiert'); if (r.ok) rightsRender(r.rights); });
}
rightsRender(<?=json_encode($accRights ?: new stdClass())?>);
</script>
<div class="st-card">
<h3>Gerät aktivieren</h3>
<ol>
<li><button class="st-btn" onclick="sms()">SMS-Code anfordern</button></li>
<li>SMS-Code und App-PIN eingeben:</li>
</ol>
<input type="text" id="sms" placeholder="SMS-Code">
<input type="password" id="pin" placeholder="PIN der App" autocomplete="new-password">
<button class="st-btn" onclick="activate()">Aktivieren</button>
</div>
<script>
function otpInstall() {
    showMsg(true, 'Lade OTP-Modul …');
    api('otp-install', {}, function (r) {
        res(r, 'OTP-Modul installiert: ' + r.source);
        if (r.ok) setTimeout(function () { location.reload(); }, 1500);
    });
}
function sms() { api('sms-request', {}, function (r) { res(r, 'SMS wurde angefordert.'); }); }
function activate() {
    showMsg(true, 'Aktivierung läuft …');
    api('otp-activate', {sms: $('#sms').val(), pin: $('#pin').val()}, function (r) {
        $('#pin').val('');
        res(r, 'Remote-Befehle aktiviert.');
        if (r.ok) setTimeout(function () { location.reload(); }, 1500);
    });
}
function setRemote(v) {
    api('set-remote', {value: String(v)}, function (r) { res(r); setTimeout(function () { location.reload(); }, 800); });
}
</script>

<?php elseif ($tab == 'loxone'): ?>
<!-- ================================================================ LOXONE -->
<?php $vin = $vehEx;   // example id of the first vehicle (VIN or name id) ?>
<div class="st-card">
<h3>Fahrzeug-Kennung in Topics, Eingängen und Links</h3>
<p><?=st_veh_legend($vehIds, $useNames)?></p>
<?php if ($vehIds): ?>
<table class="st-t"><tr><th>Fahrzeug</th><th>VIN</th><th>Kennung (<code>&lt;Fahrzeug&gt;</code>)</th><th>Beispiel MQTT-Topic</th><th>Beispiel Loxone-Eingang</th></tr>
<?php foreach ($vehIds as $v_): ?>
<tr><td><?=h($v_['name'])?></td><td><?=h($v_['vin'])?></td><td><code><?=h($v_['id'])?></code></td>
<td><code><?=h($topic)?>/<?=h($v_['id'])?>/battery</code></td><td><code><?=h($topic)?>_<?=h($v_['id'])?>_battery</code></td></tr>
<?php endforeach; ?>
</table>
<p class="st-muted">Wird „Namen statt VIN“ (Einstellungen → Fahrzeuge) ein- oder ausgeschaltet oder ein Name geändert, ändern sich Topics und
Eingangsnamen – dann die Loxone-Vorlagen neu herunterladen.</p>
<?php endif; ?>
</div>
<div class="st-card">
<h3>Werte in Loxone (über MQTT Gateway)</h3>
<?php $gw = st_r('mqtt-gateway', $acc); $gwSub = isset($gw['subscription']) ? $gw['subscription'] : $topic . '/#'; ?>
<p>Alle Werte werden als <code><?=h($topic)?>/<?=$VEH?>/&lt;wert&gt;</code> (retained) an den LoxBerry-MQTT-Broker gesendet,
z. B. <code><?=h($topic)?>/<?=$vehEx?>/battery</code>.
Damit das <b>MQTT Gateway</b> sie an den Miniserver weiterleitet, braucht es das Abonnement <code><?=h($gwSub)?></code>.</p>
<?php if (!empty($gw['ok']) && (int)$gw['version'] === 2): ?>
<div class="<?=!empty($gw['subscribed']) ? 'lg-okbox' : 'lg-warnbox'?>">
<b>MQTT Gateway V2</b> (neue MQTT-Integration ab LoxBerry 4):
<?php if (!empty($gw['subscribed'])): ?>
<?php if (!empty($gw['partial'])): ?>✔ Einzelne Topics abonniert (<?=count($gw['entries'])?>): <code><?=h(implode(', ', array_slice($gw['entries'], 0, 10)))?></code><?=count($gw['entries']) > 10 ? ' …' : ''?>.
Nur diese Werte kommen im Miniserver an. Für alle Werte <code><?=h($gw['subscription'])?></code> abonnieren.
<?php else: ?>✔ Abonnement vorhanden (<code><?=h(implode(', ', $gw['entries']))?></code>).<?php endif; ?>
<?php else: ?>
✗ <b>Abonnement fehlt.</b> Gateway V2 übernimmt Abonnements von Plugins <b>nicht</b> automatisch – bitte einmalig selbst eintragen:
<ol style="margin:6px 0 0">
<li><a href="<?=h($gw['ui_url'])?>" target="_blank" data-ajax="false">LoxBerry → MQTT Gateway → Abonnements</a> öffnen.</li>
<li>Neues Abonnement <code id="gwsub"><?=h($gwSub)?></code>
<span class="st-btn" onclick="navigator.clipboard && navigator.clipboard.writeText($('#gwsub').text()).then(function(){showMsg(true,'Kopiert: '+$('#gwsub').text())})">kopieren</span>
eintragen, den Miniserver auswählen und speichern.</li>
<li>Diese Seite neu laden – hier erscheint dann ✔.</li>
</ol>
<?php endif; ?>
</div>
<?php elseif (!empty($gw['ok'])): ?>
<p class="st-muted">MQTT Gateway V1: Das Plugin trägt <code><?=h($gwSub)?></code> automatisch ein (Datei <code>mqtt_subscriptions.cfg</code>);
es erscheint im MQTT Gateway unter Abonnements ganz unten bei „Subscriptions durch Plugins“.
Wird später auf Gateway V2 umgestellt, muss das Abonnement dort einmalig von Hand eingetragen werden.</p>
<?php endif; ?>
<p>Im MQTT Gateway erscheinen die Werte als
<code><?=h($topic)?>_<?=$vin?>_battery</code> usw. – diese Namen als <b>virtuelle UDP-/HTTP-Eingänge</b> im Loxone Config anlegen
(siehe „Incoming Overview“ im MQTT Gateway).</p>
<style>.lg-okbox{background:#e8f5e9;border:1px solid #a5d6a7;border-radius:8px;padding:10px 14px;margin:8px 0}
.lg-warnbox{background:#fff8e1;border:1px solid #ffcc80;border-radius:8px;padding:10px 14px;margin:8px 0}</style>
<table class="st-t">
<tr><th>Wert</th><th>Bedeutung</th></tr>
<?php
require_once LBPHTMLDIR . '/labels.inc.php';
$doc = st_value_labels(isset($state['place_outputs']) ? $state['place_outputs'] : null);
foreach ($doc as $k => $d) echo '<tr><td><code>' . h($k) . '</code></td><td>' . h($d) . '</td></tr>';
?>
</table>
<p class="st-muted">Zusätzlich: <code><?=h($topic)?>/daemon/online</code>, <code>…/daemon/error</code>, <code>…/daemon/login_expired</code> (1 = Anmeldung abgelaufen), <code>…/daemon/server_online</code> (0 = Stellantis-Server gestört), <code>…/&lt;Fahrzeug&gt;/data_age_min</code> (Alter der Daten in Minuten, 0 = aktuell), <code>…/daemon/commands_24h</code>, <code>…/daemon/remote_connected</code>.</p>
</div>
<div class="st-card">
<h3>Loxone-Vorlagen (Templates)</h3>
<p>Vorlagen herunterladen und in Loxone Config unter <b>Virtuelle Ein-/Ausgänge</b> über „Vorlage importieren“ einlesen
(bzw. Datei in den Ordner <i>Templates</i> von Loxone Config kopieren). Alle Befehle und Werte sind dann schon angelegt.</p>
<?php
$tvins = !empty($state['vehicles']) ? array_map(function ($v) { return $v['vin']; }, $state['vehicles']) : array();
$tnames = array();
foreach ((!empty($state['vehicles']) ? $state['vehicles'] : array()) as $tvv) $tnames[$tvv['vin']] = !empty($tvv['name']) ? $tvv['name'] : substr($tvv['vin'], -6);
$tpl = array(
    'udp' => array('UDP – Werte vom Plugin', 'Virtueller UDP-Eingang, Port ' . ($cfg['udp_port'] ?? 7050) . (!empty($cfg['udp_enabled']) ? '' : ' (UDP-Versand in den Einstellungen aktivieren!)')),
    'mqtt-udp' => array('MQTT – über MQTT Gateway (UDP-Modus)', 'Virtueller UDP-Eingang, Port ' . ($cfg['mqtt_udp_port'] ?? 11883) . ', Erkennung <code>MQTT:\i' . h($topic) . '/…=\i\v</code>'),
    'mqtt-http' => array('MQTT – über MQTT Gateway (HTTP-Modus)', 'Liste der virtuellen Eingänge und Texteingänge (zum Anlegen in Loxone Config, .txt)'),
    'text' => array('Virtuelle Texteingänge', 'Namen aller Texteingänge (Adresse, Ladestatus, Befehlsergebnis …) für HTTP-Textversand und MQTT Gateway (.txt)' . (!empty($cfg['text_http_enabled']) ? '' : ' – Textversand in den Einstellungen aktivieren oder MQTT Gateway im HTTP-Modus nutzen')),
    'cmd-mqtt' => array('Befehle – MQTT', 'Virtueller UDP-Ausgang an das MQTT Gateway (Port ' . ($cfg['mqtt_gw_udp_port'] ?? 11884) . '), sendet <code>publish ' . h($topic) . '/' . $VEH . '/cmd/&lt;befehl&gt; 1</code>' . (($cfg['mqtt_enabled'] ?? true) ? '' : ' (MQTT in den Einstellungen aktivieren!)')),
    'cmd-http' => array('Befehle – HTTP', 'Virtueller Ausgang über cmd.php (inkl. Schlüssel)'),
    'cmd-udp' => array('Befehle – UDP', 'Virtueller UDP-Ausgang an Port ' . ($cfg['udp_cmd_port'] ?? 7051) . (!empty($cfg['udp_cmd_enabled']) ? '' : ' (UDP-Befehlsempfang in den Einstellungen aktivieren!)')),
);
?>
<?php if (!$tvins): ?>
<p class="st-err">Noch keine Fahrzeuge bekannt – erst anmelden, dann sind die Vorlagen verfügbar.</p>
<?php else: ?>
<table class="st-t"><tr><th>Vorlage</th><th>Inhalt</th><th>Download</th></tr>
<?php foreach ($tpl as $t => $d): ?>
<tr><td><?=h($d[0])?></td><td class="st-muted"><?=$d[1]?></td><td>
<?php if (count($tvins) > 1): ?><a class="st-btn" data-ajax="false" href="ajax.php?action=template&amp;type=<?=$t?>">alle</a><?php endif; ?>
<?php foreach ($tvins as $tv): ?><a class="st-btn" data-ajax="false" href="ajax.php?action=template&amp;type=<?=$t?>&amp;vin=<?=h($tv)?>"><?=h(count($tvins) > 1 ? $tnames[$tv] : 'Download')?></a><?php endforeach; ?>
</td></tr>
<?php endforeach; ?>
</table>
<p><b>Aufbau der Befehls-Vorlagen</b> (HTTP, UDP und MQTT gleich): <b>Schalter</b> mit Ein-/Aus-Befehl:
Verriegelt (Ein = verriegeln, Aus = entriegeln), Laden (Ein = starten, Aus = stoppen), Ladelimit Fahrzeug, Klimatisierung ·
<b>Taster</b> (nur Ein-Befehl): Aufwecken, Hupe, Licht · <b>Analog</b>: Ladelimit Plugin % (0 = aus).
<b>UDP-Eingänge</b>: kein Digitaleingang, Ja/Nein-Werte (0/1) mit Anzeige &lt;v&gt;.
<span class="st-err">Achtung: Beim Schalter „Verriegelt“ entriegelt das Ausschalten das Fahrzeug – in Loxone nur bewusst schalten
(z. B. über einen Taster mit Bestätigung).</span></p>
<p class="st-muted">Hinweis: Die Befehls-Vorlage für HTTP enthält den Befehlsschlüssel. Nach „Neuer Schlüssel“ die Vorlage neu herunterladen.
Den UDP-Port des MQTT Gateways findest du in den Gateway-Einstellungen („Miniserver UDP-Port“).</p>
<?php endif; ?>
</div>
<div class="st-card">
<h3>Links: moderne Ansicht, Werteseite &amp; Karte</h3>
<?php include 'mapcard.inc.php'; ?>
<p>Für die Loxone-App: Baustein <b>Webpage</b> anlegen und diesen Link als URL eintragen.</p>
</div>
<div class="st-card">
<h3>Befehle aus Loxone</h3>
<p class="st-muted">In den Beispielen steht <code><?=$vin?></code> für das erste Fahrzeug. Statt der Kennung darf in Befehlen auch die VIN oder der Name stehen.</p>
<p><b>Variante 1 – Virtueller HTTP-Ausgang</b> (Adresse <code>http://<?=h($host)?></code>), Befehl bei EIN:</p>
<code>/plugins/<?=h(basename(LBPHTMLDIR))?>/cmd.php?key=<span id="ckey"><?=h($cfg['cmd_key'] ?? '')?></span>&amp;vin=<?=$vin?>&amp;cmd=lock</code>
<button class="st-btn" onclick="if(confirm('Neuen Schlüssel erzeugen? Bestehende Loxone-Befehle müssen angepasst werden.')) api('newkey',{},function(r){$('#ckey').text(r.key)})">Neuen Schlüssel</button>
<p class="st-muted">Der Schlüssel schützt die Befehle (z. B. Entriegeln) – nicht weitergeben.</p>
<p><b>Variante 2 – MQTT</b>: über das MQTT Gateway (UDP/HTTP-Interface) auf
<code><?=h($topic)?>/<?=$vin?>/cmd/&lt;befehl&gt;</code> den Wert <code>1</code> publizieren
(z. B. UDP: <code>publish <?=h($topic)?>/<?=$vin?>/cmd/lock 1</code>).
Ladezeit: <code>…/cmd/charge_time</code> mit <code>22:30</code>, Ladelimit: <code>…/cmd/charge_limit</code> mit <code>80</code>.</p>
<table class="st-t"><tr><th>Befehl</th><th>Funktion</th></tr>
<?php foreach ($cmdlabels as $k => $l) echo '<tr><td><code>' . h($k) . '</code></td><td>' . h($l) . '</td></tr>'; ?>
<tr><td><code>set_charge_limit</code></td><td>Ladelimit setzen (param=80, nur HTTP)</td></tr>
</table>
</div>

<?php elseif ($tab == 'logbook'): ?>
<!-- ================================================================ LOGBOOK -->
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
#lbmap{height:340px;border:1px solid #ccc;border-radius:6px;margin:8px 0;position:relative;z-index:0}
.leaflet-container img,.leaflet-container svg{max-width:none!important;max-height:none!important;border:0!important;box-shadow:none!important;margin:0!important;padding:0!important}
.leaflet-container a{text-decoration:none!important;font-weight:normal!important}
.leaflet-control-zoom a{color:#333!important;background:#fff!important}
.leaflet-container{font:12px/1.4 sans-serif;background:#ddd}
#lbtable input,#lbtable select{padding:2px;font-size:12px;max-width:100%}
#lbtable td{vertical-align:middle;font-size:12px}
#lbtable tr.sel{background:#e8f5e9}
.lb-filter > *{vertical-align:middle;margin:2px 6px 2px 0}
</style>
<div class="st-card">
<h3>Fahrtenbuch</h3>
<p>Fahrten werden automatisch erkannt: Eine Fahrt beginnt, sobald sich das Fahrzeug bewegt, und endet nach der eingestellten Standzeit.
Start- und Zieladresse, Orte (Zuhause, Arbeit …), km-Stand, Strecke, Dauer und Akku-/Tankstand werden gespeichert.</p>
<div class="lb-filter">
<label><input type="checkbox" id="lb_en" data-role="none" <?=($cfg['logbook'] ?? true) ? 'checked' : ''?>> Fahrtenbuch aktiv</label>
<label>Standort während der Fahrt erfassen alle
<input type="number" id="lb_int" data-role="none" min="30" max="600" style="width:70px" value="<?=h($cfg['logbook_interval'] ?? 60)?>"> s</label>
<label>Fahrt endet nach
<input type="number" id="lb_stop" data-role="none" min="1" max="60" style="width:60px" value="<?=h($cfg['logbook_stop_minutes'] ?? 5)?>"> min Stillstand</label>
<button class="st-btn" type="button" data-role="none" onclick="lbSaveSettings()">Speichern</button>
</div>
<p class="st-muted">Kürzere Erfassungsintervalle ergeben genauere Strecken, bedeuten aber mehr Abfragen beim Stellantis-Server (nur während der Fahrt).</p>
</div>

<div class="st-card">
<div class="lb-filter">
<b>Zeitraum</b>
<input type="date" id="lb_from" data-role="none"> bis <input type="date" id="lb_to" data-role="none">
<select id="lb_vin" data-role="none"><option value="">alle Fahrzeuge</option>
<?php foreach ((!empty($state['vehicles']) ? $state['vehicles'] : array()) as $lv): ?>
<option value="<?=h($lv['vin'])?>"><?=h(!empty($lv['name']) ? $lv['name'] : $lv['vin'])?></option>
<?php endforeach; ?>
</select>
<span class="st-btn" onclick="lbRange('month')">dieser Monat</span>
<span class="st-btn" onclick="lbRange('lastmonth')">letzter Monat</span>
<span class="st-btn" onclick="lbRange('year')">dieses Jahr</span>
<button class="st-btn" type="button" data-role="none" onclick="lbLoad()">Anzeigen</button>
<a class="st-btn" id="lb_xlsx" data-ajax="false" href="#"><b>Excel herunterladen</b></a>
</div>
<p id="lb_sum" class="st-muted"></p>
<div class="lb-filter lb-route">
<b>Route auf der Karte</b>
von <input type="datetime-local" id="rt_from" data-role="none"> bis <input type="datetime-local" id="rt_to" data-role="none">
<span class="st-btn" onclick="rtRange('today')">heute</span>
<span class="st-btn" onclick="rtRange('yesterday')">gestern</span>
<span class="st-btn" onclick="rtRange('7d')">letzte 7 Tage</span>
<span class="st-btn" onclick="rtRange('table')">wie Tabelle</span>
<button class="st-btn" type="button" data-role="none" onclick="rtLoad()"><b>Route anzeigen</b></button>
<label><input type="checkbox" id="rt_live" data-role="none"> live (laufende Fahrt alle 30 s aktualisieren)</label>
</div>
<div id="lbmap"></div>
<div id="rt_legend" class="st-muted"></div>
<table class="st-t" id="lbtable">
<tr><th>Start</th><th>Ende</th><th>Fahrzeug</th><th>Von</th><th>Nach</th><th>km</th><th>min</th><th>Zweck</th><th>Notiz</th><th></th></tr>
</table>
</div>
<div class="st-card">
<h3>Ladungen</h3>
<p class="st-muted">Gleicher Zeitraum und gleiches Fahrzeug wie oben. Ladungen werden automatisch erkannt. Angezeigt wird die Energie,
die im Akku ankommt – ohne Ladeverluste, der Zähler der Wallbox zeigt also etwas mehr. „≈“ = aus Prozent und Akkugröße geschätzt.</p>
<p id="ch_sum"></p>
<div style="overflow-x:auto"><table class="st-t" id="chtable"></table></div>
</div>
<script>
var LBP = {}, lbmap, lbLayer = L.layerGroup();
function pad(n) { return (n < 10 ? '0' : '') + n; }
function isoDay(d) { return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()); }
function lbRange(w) {
    var n = new Date(), f, t;
    if (w == 'month') { f = new Date(n.getFullYear(), n.getMonth(), 1); t = n; }
    else if (w == 'lastmonth') { f = new Date(n.getFullYear(), n.getMonth() - 1, 1); t = new Date(n.getFullYear(), n.getMonth(), 0); }
    else { f = new Date(n.getFullYear(), 0, 1); t = n; }
    $('#lb_from').val(isoDay(f)); $('#lb_to').val(isoDay(t)); lbLoad();
}
function chNum(x, d) { return x === null || x === undefined ? '–' : Number(x).toLocaleString('de-DE', {maximumFractionDigits: d || 0}); }
function chLoad() {
    api('charges', lbFilter(), function (r) {
        var l = (r.charges || []).slice().reverse(), e = function (t) { return $('<i>').text(t || '').html(); };
        if (!r.ok) { $('#ch_sum').text(r.error || 'Fehler'); $('#chtable').empty(); return; }
        $('#ch_sum').html(l.length ? '<b>' + l.length + ' Ladung(en), ' + chNum(r.total_kwh, 1) + ' kWh</b>' : 'Noch keine Ladung in diesem Zeitraum.');
        $('#chtable').html(!l.length ? '' : '<tr><th>Start</th><th>Ende</th><th>Fahrzeug</th><th>Ort</th><th>Akku</th><th>kWh</th><th>Ø kW</th><th>min</th><th>+ km</th></tr>' +
            l.map(function (c) {
                return '<tr><td>' + fmtCh(c.start_ts) + '</td><td>' + fmtCh(c.end_ts) + '</td><td>' + e(c.vehicle) + '</td><td>' + e(c.place || c.address) +
                    '</td><td>' + chNum(c.start_percent) + ' → ' + chNum(c.end_percent) + ' %</td><td>' + (c.estimated ? '≈ ' : '') + chNum(c.kwh, 1) +
                    '</td><td>' + chNum(c.avg_kw, 1) + '</td><td>' + chNum(c.duration_min) + '</td><td>' + chNum(c.km) + '</td></tr>';
            }).join(''));
    });
}
function fmtCh(t) { return new Date(t * 1000).toLocaleString('de-DE', {day: '2-digit', month: '2-digit', year: '2-digit', hour: '2-digit', minute: '2-digit'}); }
function lbFilter() { return {from: $('#lb_from').val(), to: $('#lb_to').val(), vin: $('#lb_vin').val()}; }
function lbXlsxLink() {
    var f = lbFilter();
    $('#lb_xlsx').attr('href', 'ajax.php?action=logbook-xlsx&from=' + encodeURIComponent(f.from) + '&to=' + encodeURIComponent(f.to) + '&vin=' + encodeURIComponent(f.vin));
}
function esc2(s) { return $('<i>').text(s == null ? '' : s).html(); }
function fmtDT(ts) { var d = new Date(ts * 1000); return pad(d.getDate()) + '.' + pad(d.getMonth() + 1) + '.' + d.getFullYear() + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes()); }
function lbLoad() {
    lbXlsxLink();
    chLoad();
    api('logbook', lbFilter(), function (r) {
        if (!r.ok) return res(r);
        LBP = r.purposes || {};
        var t = $('#lbtable'); t.find('tr:gt(0)').remove();
        $('#lb_sum').text(r.count + ' Fahrt(en), ' + (r.total_km || 0).toLocaleString('de-DE') + ' km im gewählten Zeitraum.');
        rtRange('table');                       // show the driven routes of the table period on the map
        if (!r.trips.length) { t.append('<tr><td colspan="10" class="st-muted">Keine Fahrten im gewählten Zeitraum.</td></tr>'); return; }
        r.trips.slice().reverse().forEach(function (tr) {
            var sel = '<select data-role="none" class="lb-purpose">' + Object.keys(LBP).map(function (k) {
                return '<option value="' + k + '"' + (tr.purpose == k ? ' selected' : '') + '>' + esc2(LBP[k] || '–') + '</option>'; }).join('') + '</select>';
            var from = (tr.start_place ? '<b>' + esc2(tr.start_place) + '</b><br>' : '') + esc2(tr.start_address || '');
            var to = (tr.end_place ? '<b>' + esc2(tr.end_place) + '</b><br>' : '') + esc2(tr.end_address || '');
            t.append('<tr data-id="' + tr.id + '"><td>' + fmtDT(tr.start_ts) + '</td><td>' + fmtDT(tr.end_ts) + '</td><td>' + esc2(tr.vehicle) +
                '</td><td>' + from + '</td><td>' + to + '</td><td>' + (tr.distance_km != null ? tr.distance_km.toLocaleString('de-DE') : '') +
                '</td><td>' + (tr.duration_min || '') + '</td><td>' + sel + '</td><td><input data-role="none" class="lb-note" value="' + esc2(tr.note) +
                '" maxlength="200"></td><td><span class="st-btn" onclick="lbShow(\'' + tr.id + '\', this)">Karte</span><span class="st-btn" onclick="lbDel(\'' + tr.id + '\')">✕</span></td></tr>');
        });
        t.find('.lb-purpose, .lb-note').on('change', function () {
            var row = $(this).closest('tr');
            api('logbook-update', {id: row.data('id'), purpose: row.find('.lb-purpose').val(), note: row.find('.lb-note').val()},
                function (r) { res(r, 'Fahrt gespeichert.'); });
        });
    });
}
function lbShow(id, el) {
    $('#lbtable tr').removeClass('sel'); $(el).closest('tr').addClass('sel');
    api('logbook-trip', {id: id}, function (r) {
        if (!r.ok) return res(r);
        var tr = r.trip, pts = (tr.points || []).map(function (p) { return [p[0], p[1]]; });
        lbLayer.clearLayers();
        if (pts.length) {
            var line = L.polyline(pts, {color: '#1976d2', weight: 4}).addTo(lbLayer);
            L.circleMarker(pts[0], {radius: 7, color: '#2e7d32', fillOpacity: 1}).addTo(lbLayer).bindTooltip('Start: ' + esc2(tr.start_address || ''));
            L.circleMarker(pts[pts.length - 1], {radius: 7, color: '#c62828', fillOpacity: 1}).addTo(lbLayer).bindTooltip('Ziel: ' + esc2(tr.end_address || ''));
            lbmap.invalidateSize();
            lbmap.fitBounds(line.getBounds(), {padding: [30, 30], maxZoom: 16});
        }
        $('html, body').animate({scrollTop: $('#lbmap').offset().top - 20}, 200);
    });
}
// ---------------------------------------------------------------- route map with its own time range
var RTCOL = ['#1976d2', '#8e24aa', '#00897b', '#f57c00', '#5d4037', '#3949ab', '#c0ca33', '#d81b60', '#00acc1', '#6d4c41'];
var rtTimer = null, rtSegs = [];
function isoLocal(d) { return isoDay(d) + 'T' + pad(d.getHours()) + ':' + pad(d.getMinutes()); }
function rtRange(w) {
    var n = new Date(), f, t = n;
    if (w == 'today') { f = new Date(n.getFullYear(), n.getMonth(), n.getDate()); }
    else if (w == 'yesterday') { f = new Date(n.getFullYear(), n.getMonth(), n.getDate() - 1); t = new Date(n.getFullYear(), n.getMonth(), n.getDate() - 1, 23, 59); }
    else if (w == '7d') { f = new Date(n.getTime() - 7 * 86400000); }
    else {                                   // like the table filter
        $('#rt_from').val(($('#lb_from').val() || isoDay(n)) + 'T00:00');
        $('#rt_to').val(($('#lb_to').val() || isoDay(n)) + 'T23:59');
        rtLoad(); return;
    }
    $('#rt_from').val(isoLocal(f)); $('#rt_to').val(isoLocal(t)); rtLoad();
}
function fmtHM(ts) { var d = new Date(ts * 1000); return pad(d.getHours()) + ':' + pad(d.getMinutes()); }
function rtLoad(keepView) {
    api('logbook-route', {from: $('#rt_from').val(), to: $('#rt_to').val(), vin: $('#lb_vin').val()}, function (r) {
        if (!r.ok) return res(r);
        lbLayer.clearLayers();
        $('#lbtable tr').removeClass('sel');
        rtSegs = r.segments || [];
        var bounds = [], leg = [];
        rtSegs.forEach(function (s, i) {
            var pts = s.points.map(function (p) { return [p[0], p[1]]; });
            var col = s.active ? '#e53935' : RTCOL[i % RTCOL.length];
            var info = esc2(s.vehicle) + ' · ' + fmtDT(s.start_ts) + '–' + fmtHM(s.end_ts) + (s.distance_km != null ? ' · ' + s.distance_km.toLocaleString('de-DE') + ' km' : '') + (s.active ? ' · <b>läuft</b>' : '');
            L.polyline(pts, {color: col, weight: s.active ? 5 : 4, opacity: .85, dashArray: s.active ? '8 6' : null}).addTo(lbLayer).bindTooltip(info, {sticky: true});
            L.circleMarker(pts[0], {radius: 5, color: '#2e7d32', fillColor: '#fff', fillOpacity: 1, weight: 3}).addTo(lbLayer).bindTooltip('Start ' + fmtDT(s.start_ts) + (s.start_address ? '<br>' + esc2(s.start_address) : ''));
            L.circleMarker(pts[pts.length - 1], {radius: s.active ? 8 : 5, color: s.active ? '#e53935' : '#c62828', fillColor: s.active ? '#e53935' : '#fff', fillOpacity: 1, weight: 3})
             .addTo(lbLayer).bindTooltip((s.active ? 'Aktuelle Position ' : 'Ziel ') + fmtDT(s.end_ts) + (s.end_address ? '<br>' + esc2(s.end_address) : ''));
            bounds = bounds.concat(pts);
            leg.push('<span class="st-btn" style="border-color:' + col + '" onclick="rtZoom(' + i + ')"><span style="color:' + col + '">■</span> ' + info + '</span>');
        });
        if (bounds.length && !keepView) {
            lbmap.invalidateSize();          // size may still be wrong while jQuery Mobile lays out the page
            lbmap.fitBounds(bounds, {padding: [30, 30], maxZoom: 16});
            setTimeout(function () { lbmap.invalidateSize(); lbmap.fitBounds(bounds, {padding: [30, 30], maxZoom: 16}); }, 450);
        }
        $('#rt_legend').html(rtSegs.length ? rtSegs.length + ' Route(n), ' + r.gps_km.toLocaleString('de-DE') + ' km nach GPS-Punkten, ' + r.points + ' Punkte:<br>' + leg.join(' ')
                                            : 'Keine gefahrene Route im gewählten Zeitraum.');
    });
}
function rtZoom(i) {
    var s = rtSegs[i]; if (!s) return;
    lbmap.invalidateSize();
    lbmap.fitBounds(s.points.map(function (p) { return [p[0], p[1]]; }), {padding: [30, 30], maxZoom: 17});
}
$('#rt_live').on('change', function () {
    if (rtTimer) { clearInterval(rtTimer); rtTimer = null; }
    if (this.checked) { rtLoad(true); rtTimer = setInterval(function () { if (!document.hidden) rtLoad(true); }, 30000); }
});
function lbDel(id) {
    if (!confirm('Diese Fahrt aus dem Fahrtenbuch löschen?')) return;
    api('logbook-delete', {id: id}, function (r) { res(r, 'Fahrt gelöscht.'); lbLoad(); });
}
function lbSaveSettings() {
    api('logbook-settings', {enabled: $('#lb_en').is(':checked') ? '1' : '0', interval: $('#lb_int').val(), stop: $('#lb_stop').val()},
        function (r) { res(r, 'Gespeichert – der Daemon übernimmt die Einstellungen automatisch.'); });
}
if (window._stLbMap) { try { window._stLbMap.remove(); } catch (e) {} }
lbmap = L.map('lbmap').setView([47.7, 13.3], 7);
window._stLbMap = lbmap;
L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {maxZoom: 19, attribution: '&copy; OpenStreetMap'}).addTo(lbmap);
lbLayer.addTo(lbmap);
[100, 400, 1200].forEach(function (t) { setTimeout(function () { lbmap.invalidateSize(); }, t); });
$('#lb_from, #lb_to, #lb_vin').on('change', lbXlsxLink);
$('#lb_vin').on('change', function () { rtLoad(); });
lbRange('month');
</script>

<?php elseif ($tab == 'places'): ?>
<!-- ================================================================ PLACES -->
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script src="/plugins/<?=h(basename(LBPHTMLDIR))?>/placeicons.js"></script>
<style>
#ptable tr.pl-sym td{border-top:0;padding-top:0}
#ptable tr.pl-sym td > *{vertical-align:middle;margin-right:6px}
#ptable .pl-prev{display:inline-block}
#ptable tr.pl-sym select{width:auto;max-width:240px}
#ptable tr.pl-sym input[type=color]{width:42px;height:28px;padding:0}
#ptable tr.pl-sym input[data-f=icon_url]{width:300px;max-width:100%}
#pmap{height:380px;border:1px solid #ccc;border-radius:6px;margin:8px 0;position:relative;z-index:0}
/* jQuery Mobile / LoxBerry styles break Leaflet tiles and controls - reset them inside the map */
.leaflet-container img,.leaflet-container svg{max-width:none!important;max-height:none!important;
  border:0!important;box-shadow:none!important;margin:0!important;padding:0!important}
.leaflet-container .leaflet-tile{visibility:inherit}
.leaflet-container a{text-decoration:none!important;font-weight:normal!important}
.leaflet-control-zoom a{color:#333!important;background:#fff!important}
.leaflet-tooltip{font-size:12px;text-shadow:none}
.leaflet-container{font:12px/1.4 sans-serif;background:#ddd}
#ptable input,#ptable select{width:100%;box-sizing:border-box;padding:3px}
#ptable td{vertical-align:middle}
.pl-sug{background:#fffbe6}
</style>
<div class="st-card">
<h3>Orte (Zuhause, Arbeit, Ladestandort …)</h3>
<p>Steht ein Fahrzeug innerhalb des Radius eines Ortes, gibt das Plugin den Ort aus – z. B. <code><?=h($topic)?>/<?=$vehEx?>/place</code> = „Zuhause“,
<code>at_home</code> = 1, <code>place_code</code> = Nummer des Ortes, <code>distance_home_km</code>.<br>
Zusätzlich gibt es <b>für jeden gespeicherten Ort</b> eigene Werte per MQTT, UDP, Werteseite und Loxone-Vorlagen:
<code>place_at_&lt;ort&gt;</code> = 1, solange das Fahrzeug im Radius steht (sonst 0), und <code>place_dist_&lt;ort&gt;</code> = Entfernung in km –
die genauen Namen stehen unter jedem Ort. Nach Umbenennen oder Löschen eines Ortes die Loxone-Vorlagen neu herunterladen.<br>
Neuen Ort anlegen: Adresse eingeben und suchen, in die Karte klicken oder die Fahrzeugposition übernehmen.</p>
<div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">
<input type="text" id="paddr" data-role="none" style="flex:1;min-width:220px;padding:6px" placeholder="Adresse, z. B. Hauptstraße 5, 4020 Linz">
<label style="white-space:nowrap"><input type="checkbox" id="pcc" data-role="none" checked> nur <?=h($cfg['country'] ?? '')?></label>
<button class="st-btn" data-role="none" type="button" id="psearch">Adresse suchen</button>
</div>
<div id="presults"></div>
<div id="pmap"></div>
<table class="st-t" id="ptable">
<tr><th style="width:4%">Nr.</th><th>Name</th><th style="width:16%">Typ</th><th style="width:13%">Breite</th><th style="width:13%">Länge</th><th style="width:10%">Radius m</th><th style="width:12%"></th></tr>
</table>
<p>
<button class="st-btn" data-role="none" type="button" onclick="addPlace()">+ Ort hinzufügen</button>
<button class="st-btn" data-role="none" type="button" onclick="addFromVehicle()">+ Aktuelle Fahrzeugposition übernehmen</button>
<button class="st-btn" data-role="none" type="button" onclick="savePlaces()"><b>Speichern</b></button>
</p>
<label><input type="checkbox" id="plearn" data-role="none"> Wiederkehrende Standorte automatisch erkennen (Parkstopps ab 10 Minuten werden lokal gesammelt)</label>
</div>
<div class="st-card">
<h3>Erkannte wiederkehrende Standorte</h3>
<p class="st-muted">Orte, an denen das Fahrzeug mindestens 3-mal geparkt hat und die noch keinem Ort zugeordnet sind. Der vorgeschlagene Typ ergibt sich
aus Übernachtungen (→ Zuhause), Aufenthalten werktags tagsüber (→ Arbeit) und Ladevorgängen (→ Ladestandort).</p>
<table class="st-t" id="stable"><tr><th>Vorschlag</th><th>Adresse</th><th>Besuche</th><th>Nächte</th><th>Werktage</th><th>Laden</th><th></th></tr></table>
<p class="st-muted" id="lcount"></p>
<button class="st-btn" data-role="none" type="button" onclick="if(confirm('Alle gesammelten Parkstopps löschen?')) api('places-reset',{},function(r){res(r,'Gelernte Standorte gelöscht'); loadPlaces();})">Gelernte Standorte löschen</button>
</div>
<script>
var PL = [], TYPES = {}, pmap, players = L.layerGroup(), vlayers = L.layerGroup(), slayers = L.layerGroup(), fitted = false;
var POUT = {}, PTOPIC = 'stellantis', VEHEX = <?=json_encode($vehIds ? $vehIds[0]['id'] : '<Fahrzeug>')?>;   // per-place output keys
var TCOL = {home: '#1f3a5f', work: '#8e24aa', charging: '#3f8f1f', shopping: '#d9731a', family: '#c2185b', other: '#546e7a'};
function newId() { return Math.random().toString(16).slice(2, 10); }
function esc(s) { return $('<i>').text(s == null ? '' : s).html(); }
function render() {
    var t = $('#ptable'); t.find('tr:gt(0)').remove();
    PL.forEach(function (p, i) {
        var sel = '<select data-role="none" data-f="type">' + Object.keys(TYPES).map(function (k) {
            return '<option value="' + k + '"' + (p.type == k ? ' selected' : '') + '>' + esc(TYPES[k]) + '</option>'; }).join('') + '</select>';
        t.append('<tr data-i="' + i + '"><td>' + (i + 1) + '</td><td><input data-role="none" data-f="name" value="' + esc(p.name) + '"></td><td>' + sel +
            '</td><td><input data-role="none" data-f="lat" value="' + p.lat + '"></td><td><input data-role="none" data-f="lon" value="' + p.lon +
            '"></td><td><input data-role="none" type="number" data-f="radius" value="' + p.radius + '"></td><td>' +
            '<span class="st-btn" onclick="zoomTo(' + i + ')">Karte</span><span class="st-btn" onclick="PL.splice(' + i + ',1);render()">✕</span></td></tr>');
        t.append('<tr class="pl-sym" data-i="' + i + '"><td></td><td colspan="6"><span class="st-muted">Symbol:</span>' +
            '<span class="pl-prev"></span>' + symbolSelect(p) +
            '<input type="color" data-role="none" data-f="color" value="' + (window.stPlaceColor ? stPlaceColor(p) : '#546e7a') + '" title="Farbe des Symbols">' +
            '<span class="st-btn" data-reset="' + i + '" title="Farbe des Symbols verwenden">Standardfarbe</span>' +
            '<input type="text" data-role="none" data-f="icon_url" value="' + esc(p.icon_url || '') + '" placeholder="oder eigenes Bild (URL), optional">' +
            (POUT[p.id] ? '<br><span class="st-muted">Ausgaben: <code>' + esc(PTOPIC) + '/' + esc(VEHEX) + '/' + esc(POUT[p.id].at) + '</code> (0/1) · <code>' +
                          esc(POUT[p.id].dist) + '</code> (km)</span>' : '<br><span class="st-muted">Ausgaben erscheinen nach dem Speichern.</span>') +
            '</td></tr>');
    });
    t.find('input,select').on('change', function () {
        var i = $(this).closest('tr').data('i'), f = $(this).data('f'), v = $(this).val();
        PL[i][f] = (f == 'lat' || f == 'lon') ? parseFloat(v) : (f == 'radius' ? parseInt(v, 10) : v);
        if (f == 'type' && !PL[i].icon) { render(); return; }    // automatic symbol follows the type
        if (f == 'icon') PL[i].color = '';                        // new symbol -> its own colour
        if (f == 'icon') t.find('tr.pl-sym[data-i=' + i + '] input[data-f=color]').val(stPlaceColor(PL[i]));
        updatePreview(i);
        drawPlaces();
    });
    t.find('[data-reset]').on('click', function () {
        var i = $(this).data('reset'); PL[i].color = '';
        t.find('tr.pl-sym[data-i=' + i + '] input[data-f=color]').val(stPlaceColor(PL[i]));
        updatePreview(i); drawPlaces();
    });
    PL.forEach(function (p, i) { updatePreview(i); });
    drawPlaces();
}
function symbolSelect(p) {
    if (!window.ST_PLACE_ICONS) return '';
    var auto = ST_PLACE_ICONS[ST_PLACE_ICON_BY_TYPE[p.type] || 'pin'];
    var h = '<select data-role="none" data-f="icon"><option value="">automatisch nach Typ (' + esc(auto.label) + ')</option>';
    Object.keys(ST_PLACE_ICONS).forEach(function (k) {
        h += '<option value="' + k + '"' + (p.icon == k ? ' selected' : '') + '>' + esc(ST_PLACE_ICONS[k].label) + '</option>';
    });
    return h + '</select>';
}
function updatePreview(i) {
    if (!window.stPlaceMarkerHtml) return;
    $('#ptable tr.pl-sym[data-i=' + i + '] .pl-prev').html(stPlaceMarkerHtml(PL[i], 30));
}
function drawPlaces() {
    players.clearLayers();
    PL.forEach(function (p, i) {
        if (isNaN(p.lat) || isNaN(p.lon)) return;
        var c = window.stPlaceColor ? stPlaceColor(p) : (TCOL[p.type] || '#546e7a');
        L.circle([p.lat, p.lon], {radius: p.radius || 100, color: c, weight: 2, fillOpacity: .15}).addTo(players);
        var m = window.stPlaceMarkerHtml
            ? L.marker([p.lat, p.lon], {icon: L.divIcon({className: '', html: stPlaceMarkerHtml(p, 30), iconSize: [30, 30], iconAnchor: [15, 15], tooltipAnchor: [0, -16]})})
            : L.circleMarker([p.lat, p.lon], {radius: 5, color: c});
        m.addTo(players).bindTooltip((i + 1) + ': ' + esc(p.name) + ' (' + esc(TYPES[p.type] || '') + ')', {permanent: true, direction: 'top'});
    });
}
function zoomTo(i) { pmap.setView([PL[i].lat, PL[i].lon], 17); }
function addPlace(lat, lon, name, type) {
    var c = pmap.getCenter();
    PL.push({id: newId(), name: name || 'Neuer Ort', type: type || 'other', lat: +(lat || c.lat).toFixed(6), lon: +(lon || c.lng).toFixed(6), radius: 100});
    render();
}
var SEARCHCC = <?=json_encode(strtolower($cfg['country'] ?? ''))?>, searchLayer = L.layerGroup();
function searchAddress() {
    var q = $('#paddr').val().trim();
    if (q.length < 3) { showMsg(false, 'Bitte eine Adresse eingeben'); return; }
    $('#presults').html('<p class="st-muted">Suche …</p>');
    api('geocode-search', {q: q, countrycodes: $('#pcc').is(':checked') ? SEARCHCC : ''}, function (r) {
        searchLayer.clearLayers();
        if (!r.ok) { $('#presults').html(''); return res(r); }
        var list = r.results || [];
        if (!list.length) { $('#presults').html('<p class="st-err">Keine Treffer – Schreibweise prüfen oder Länderfilter abschalten.</p>'); return; }
        var h = '<table class="st-t">';
        list.forEach(function (x, i) {
            h += '<tr><td>' + esc(x.address || x.display_name) + '<br><span class="st-muted">' + esc(x.display_name) + '</span></td>' +
                 '<td style="width:22%"><span class="st-btn" data-r="' + i + '">als Ort anlegen</span><span class="st-btn" data-z="' + i + '">zeigen</span></td></tr>';
            L.circleMarker([x.lat, x.lon], {radius: 7, color: '#1976d2', fillOpacity: .6}).addTo(searchLayer).bindTooltip(esc(x.address || x.display_name));
        });
        $('#presults').html(h + '</table>');
        $('#presults [data-z]').on('click', function () { var x = list[$(this).data('z')]; pmap.setView([x.lat, x.lon], 17); });
        $('#presults [data-r]').on('click', function () {
            var x = list[$(this).data('r')];
            addPlace(x.lat, x.lon, x.address ? x.address.split(',').pop().trim() : (x.name || 'Neuer Ort'));
            pmap.setView([x.lat, x.lon], 17);
            searchLayer.clearLayers(); $('#presults').html('');
            showMsg(true, 'Ort angelegt – Name, Typ und Radius anpassen und „Speichern“ klicken.');
        });
        if (list.length == 1) pmap.setView([list[0].lat, list[0].lon], 17);
        else pmap.fitBounds(list.map(function (x) { return [x.lat, x.lon]; }), {padding: [40, 40], maxZoom: 16});
    });
}
$('#psearch').on('click', searchAddress);
$('#paddr').on('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); searchAddress(); } });
var VEH = [];
function addFromVehicle() {
    var v = VEH.filter(function (x) { return x.lat != null; })[0];
    if (!v) { showMsg(false, 'Keine Fahrzeugposition vorhanden'); return; }
    addPlace(v.lat, v.lon, v.address ? v.address.split(',').pop().trim() : 'Neuer Ort');
    pmap.setView([v.lat, v.lon], 17);
}
function savePlaces() {
    api('places-save', {places: JSON.stringify(PL), learning: $('#plearn').is(':checked') ? '1' : '0'}, function (r) {
        res(r, r.count + ' Ort(e) gespeichert – der Daemon übernimmt sie bei der nächsten Abfrage.'); loadPlaces();
    });
}
function loadPlaces() {
    api('places', {}, function (r) {
        if (!r.ok) return res(r);
        PL = r.places || []; TYPES = r.types || {}; VEH = r.vehicles || [];
        POUT = r.outputs || {}; PTOPIC = r.topic || 'stellantis';
        $('#plearn').prop('checked', r.learning !== false);
        render();
        vlayers.clearLayers();
        var pts = [];
        VEH.forEach(function (v) {
            if (v.lat == null) return;
            pts.push([v.lat, v.lon]);
            L.marker([v.lat, v.lon], {icon: L.divIcon({className: '', html: window.stIconBadge ? stIconBadge('car', 'parked', 34) : '🚗',
                iconSize: [34, 34], iconAnchor: [17, 17]})}).addTo(vlayers)
             .bindTooltip(esc(v.name) + (v.place ? ' – ' + esc(v.place) : ''));
        });
        slayers.clearLayers();
        var st = $('#stable'); st.find('tr:gt(0)').remove();
        (r.suggestions || []).forEach(function (s, i) {
            L.circleMarker([s.lat, s.lon], {radius: 8, color: '#f9a825', fillOpacity: .7}).addTo(slayers).bindTooltip('Vorschlag: ' + esc(s.suggested_name));
            st.append('<tr class="pl-sug"><td>' + esc(TYPES[s.suggested_type] || s.suggested_type) + '</td><td>' + esc(s.address || (s.lat + ', ' + s.lon)) +
                '</td><td>' + s.count + '</td><td>' + (s.nights || 0) + '</td><td>' + (s.workdays || 0) + '</td><td>' + (s.charging || 0) +
                '</td><td><span class="st-btn" data-s="' + i + '">übernehmen</span></td></tr>');
        });
        st.find('[data-s]').on('click', function () {
            var s = r.suggestions[$(this).data('s')];
            addPlace(s.lat, s.lon, s.suggested_name, s.suggested_type);
            showMsg(true, 'Vorschlag übernommen – zum Übernehmen „Speichern“ klicken.');
        });
        if (!(r.suggestions || []).length) st.append('<tr><td colspan="7" class="st-muted">Noch keine Vorschläge – das Plugin sammelt Parkstopps mit der Zeit.</td></tr>');
        $('#lcount').text(r.learned_count + ' Parkplätze bisher erfasst.');
        if (!fitted) {
            PL.forEach(function (p) { pts.push([p.lat, p.lon]); });
            (r.suggestions || []).forEach(function (s) { pts.push([s.lat, s.lon]); });
            if (pts.length) pmap.fitBounds(pts, {padding: [40, 40], maxZoom: 16});
            fitted = true;
        }
    });
}
// jQuery Mobile may load this tab via Ajax: remove an old map instance first
if (window._stPlacesMap) { try { window._stPlacesMap.remove(); } catch (e) {} }
var pel = document.getElementById('pmap');
if (pel && pel._leaflet_id) { pel._leaflet_id = null; }
pmap = L.map('pmap').setView([47.7, 13.3], 7);
window._stPlacesMap = pmap;
L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {maxZoom: 19, attribution: '&copy; OpenStreetMap'}).addTo(pmap);
players.addTo(pmap); vlayers.addTo(pmap); slayers.addTo(pmap); searchLayer.addTo(pmap);
pmap.on('click', function (e) { addPlace(e.latlng.lat, e.latlng.lng); });
// size is often wrong while jQuery Mobile is still laying out the page
[100, 400, 1200].forEach(function (t) { setTimeout(function () { pmap.invalidateSize(); }, t); });
$(window).on('resize orientationchange', function () { pmap.invalidateSize(); });
$(document).on('pageshow', function () { pmap.invalidateSize(); });
loadPlaces();
</script>

<?php elseif ($tab == 'log'): ?>
<!-- ================================================================ LOG -->
<div class="st-card">
<button class="st-btn" onclick="loadLog()">Aktualisieren</button>
<pre class="st-log" id="log">…</pre>
</div>
<div class="st-card"><h3>Störungsverlauf</h3><div id="outages">Lade …</div></div>
<div class="st-card"><h3>Diagnosepaket</h3>
<p>Erstellt eine ZIP-Datei mit Log, Serverstatus und Einrichtungs-Check, zum Beispiel für eine Anfrage im Forum oder auf GitHub.
Fahrgestellnummer, Namen, Adressen, Koordinaten, Fahrten, IP-Adressen und Zugangsdaten werden entfernt.</p>
<a class="st-btn" href="ajax.php?action=diagnose" data-ajax="false">Diagnosepaket herunterladen</a>
<span class="st-muted">Die Datei bleibt bei dir, das Plugin schickt sie nirgends hin. Bitte vor dem Weitergeben kurz durchsehen.</span></div>
<script>
function loadLog() { api('log', {}, function (r) { $('#log').text(r.log); var e = $('#log')[0]; e.scrollTop = e.scrollHeight; }); }
loadLog();
function outShow(r) {
    if (!r.ok) { $('#outages').text(r.error || 'Fehler'); return; }
    var e = function (t) { return $('<i>').text(t).html(); }, now = Date.now() / 1000;
    var dur = function (s) { var m = Math.max(1, Math.floor(s / 60)); return m < 60 ? m + ' min' : Math.floor(m / 60) + ' h ' + ('0' + m % 60).slice(-2) + ' min'; };
    var dt = function (t) { return new Date(t * 1000).toLocaleString([], {day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit'}); };
    var days = Math.max(1, Math.round((now - r.since) / 86400));
    var h = '<p>' + (r.availability === null ? 'Die Aufzeichnung hat gerade begonnen.' : 'Verfügbarkeit der Stellantis-Server: <b>' + String(r.availability).replace('.', ',') + ' %</b> in ' +
            (days === 1 ? 'den letzten 24 Stunden' : 'den letzten ' + days + ' Tagen') + (r.down ? ', ausgefallen insgesamt ' + dur(r.down) : '')) + '</p>';
    if (!r.rows.length) h += '<p class="st-muted">Keine Ausfälle aufgezeichnet.</p>';
    else h += '<table class="st-t"><tr><th>Beginn</th><th>Ende</th><th>Dauer</th><th>Betroffen</th></tr>' + r.rows.map(function (x) {
        return '<tr><td>' + dt(x.from) + '</td><td>' + (x.to ? dt(x.to) : '<span class="st-err">dauert an</span>') + '</td><td>' + dur((x.to || now) - x.from) + '</td><td>' + e((x.names || []).join(', ')) + '</td></tr>';
    }).join('') + '</table>';
    $('#outages').html(h + '<p class="st-muted">Aufgezeichnet seit ' + dt(r.since) + ', höchstens ' + r.days + ' Tage. Kurze Aussetzer unter etwa 2 Minuten zählen nicht.</p>');
}
api('outages', {}, outShow);
</script>

<?php else: ?>
<!-- ================================================================ VEHICLES -->
<p style="margin:10px 0 0"><a class="st-btn" href="app.php" target="_blank" data-ajax="false" style="background:#2f6fde;color:#fff;border-color:#2f6fde">🖥 Moderne Fahrzeug-Ansicht öffnen</a>
<span class="st-muted">Dashboard für den PC: Akku, Reichweite, Bedienung, Karte und Fahrtenbuch – mit hellem und dunklem Modus.</span></p>
<details class="st-card" id="setup"><summary><b>Einrichtungs-Check</b> <span id="setup_sum" class="st-muted">wird geprüft …</span></summary>
<div id="setup_box"></div>
<button class="st-btn" type="button" data-role="none" onclick="setupCheck()">Neu prüfen</button></details>
<style>#setup summary{cursor:pointer}#setup table{margin:8px 0}#setup td:first-child{width:22px;text-align:center;font-weight:bold}#setup td:nth-child(2){white-space:nowrap;padding-right:14px}
.su-ok{color:#2e7d32}.su-err{color:#c62828}.su-warn{color:#b26a00}.su-info{color:#607d8b}</style>
<script>
// setup check: loaded in the background, kept for 10 minutes in this browser tab
function setupShow(r) {
    var e = function (t) { return $('<i>').text(t).html().replace(/"/g, '&quot;'); }, c = r.count, sym = {ok: '✓', err: '✗', warn: '!', info: '○'}, t = [];
    if (c.err) t.push('<span class="su-err">' + c.err + (c.err === 1 ? ' Punkt fehlt' : ' Punkte fehlen') + '</span>');
    if (c.warn) t.push('<span class="su-warn">' + c.warn + (c.warn === 1 ? ' Hinweis' : ' Hinweise') + '</span>');
    if (!t.length) t.push('<span class="su-ok">✓ alles in Ordnung</span>');
    $('#setup_sum').html(t.join(' · '));
    $('#setup_box').html('<table class="st-t">' + r.items.map(function (i) {
        return '<tr><td class="su-' + i.state + '" title="' + {ok: 'in Ordnung', err: 'fehlt', warn: 'Hinweis', info: 'optional'}[i.state] + '">' + sym[i.state] + '</td><td>' + e(i.title) + '</td><td>' + e(i.text) +
               (i.link ? ' <a href="' + e(i.link) + '" data-ajax="false">' + e(i.label) + '</a>' : '') + '</td></tr>';
    }).join('') + '</table><p class="st-muted">✓ in Ordnung · ✗ fehlt · ! Hinweis · ○ optional – geprüft ' + new Date(r.ts * 1000).toLocaleString() + '</p>');
    if (c.err) $('#setup').attr('open', 'open');
}
function setupCheck(cached) {
    var old = null;
    try { old = cached && JSON.parse(sessionStorage.getItem('st_setup')); } catch (e) {}
    if (old && Date.now() / 1000 - old.ts < 600 && !old.count.err) { setupShow(old); return; }
    $('#setup_sum').text('wird geprüft …');
    $.post('ajax.php', {action: 'setup-check'}, function (r) {
        if (!r.ok) { $('#setup_sum').text('Prüfung fehlgeschlagen: ' + (r.error || '')); return; }
        try { sessionStorage.setItem('st_setup', JSON.stringify(r)); } catch (e) {}
        setupShow(r);
    }, 'json').fail(function () { $('#setup_sum').text('Prüfung fehlgeschlagen'); });
}
$(function () { setupCheck(true); });
</script>
<div id="vehicles">Lade …</div>
<div class="st-card">
<h3>Links: moderne Ansicht, Werteseite &amp; Karte</h3>
<?php include 'mapcard.inc.php'; ?>
<iframe src="<?=h($mapUrl)?>&amp;refresh=30" style="width:100%;height:380px;border:1px solid #ccc;border-radius:6px"></iframe>
</div>
<script>
var cmdlabels = <?=json_encode($cmdlabels)?>;
var labels = {battery:'Akku %',autonomy:'Reichweite km',charging_status:'Ladestatus',plugged:'Kabel',charging_rate:'Laderate km/h',
  charging_remaining_min:'Restladezeit min',charge_limit_setting:'Ladelimit %',fuel:'Tank %',mileage:'km-Stand',temperature:'Außen °C',
  doors_locked:'Verriegelt',preconditioning:'Klima',engine:'Zündung',moving:'Fährt',place:'Ort',distance_home_km:'km nach Hause',address_postcode:'PLZ',address_city:'Ort',address_street:'Straße',address_housenumber:'Hausnummer',latitude:'Breite',longitude:'Länge',
  battery_capacity:'Kapazität kWh',battery_health_capacity:'SoH %',service_battery_voltage:'12V',days_before_maintenance:'Tage bis Wartung',
  mileage_before_maintenance:'km bis Wartung',last_charge_kwh:'Letzte Ladung kWh',last_charge_percent:'Letzte Ladung %',last_charge_min:'Letzte Ladung min',
  charge_schedule:'Ladeplan',battery_preheating:'Akku-Vorheizung'};
var CLOUD_ONLY = ['charge_schedule_on', 'charge_schedule_off', 'battery_preheat_on', 'battery_preheat_off'];
function fmtTs(t) { return t ? new Date(t * 1000).toLocaleString() : '-'; }
var HIST_SHORT = 4, histOpen = false, lastR = null;   // command list: newest 4, expandable
try { histOpen = localStorage.getItem('st_hist_open') === '1'; } catch (e) {}
function histToggle() {
    histOpen = !histOpen;
    try { localStorage.setItem('st_hist_open', histOpen ? '1' : '0'); } catch (e) {}
    if (lastR) render(lastR);
}
function hm(t) {      // time of today, otherwise with date
    var d = new Date(t * 1000), x = ('0' + d.getHours()).slice(-2) + ':' + ('0' + d.getMinutes()).slice(-2);
    return d.toDateString() === new Date().toDateString() ? x : ('0' + d.getDate()).slice(-2) + '.' + ('0' + (d.getMonth() + 1)).slice(-2) + '. ' + x;
}
function serverLine(s) {      // state of the Stellantis servers, per account
    var e = function (t) { return $('<i>').text(t).html(); }, many = (s.accounts || []).length > 1;
    var out = (s.accounts || []).map(function (a) {
        var sv = a.servers || {}, k = Object.keys(sv), bad = k.filter(function (x) { return sv[x].state !== 'ok'; });
        if (!k.length) return '';
        var t = !bad.length ? '<span class="st-ok">online</span>' : bad.map(function (x) {
            var v = sv[x], off = v.state === 'offline', c = /^\d+$/.test(v.code) ? 'HTTP ' + v.code : v.code;
            return '<span class="' + (off ? 'st-err' : 'st-warn') + '">' + e(v.name) + ' ' + (off ? (v.code == 401 ? 'lehnt ab' : 'offline') : 'gestört') +
                   ' seit ' + hm(v.since) + (c ? ' (' + e(c) + ')' : '') + '</span>';
        }).join(', ');
        return (many ? e(a.name) + ': ' : '') + t;
    }).filter(Boolean);
    return out.length ? '<br>Stellantis-Server: ' + out.join(' · ') : '';
}
function limitLine(s) {       // used / allowed in the last 24 h, per account
    var many = (s.accounts || []).length > 1;
    return (s.accounts || []).map(function (a) {
        var l = a.limits, used = (a.api || {}).requests_24h || 0;
        if (!l) return '';
        var n = function (u, m) { return '<span class="' + (u >= m ? 'st-err' : u >= m * .8 ? 'st-warn' : '') + '"><b>' + u + '</b>/' + m + '</span>'; };
        var w = Object.keys(l.wakeups || {}).map(function (v) { return l.wakeups[v]; }).sort(function (x, y) { return y.used - x.used; })[0];
        var p = ['Remote-Befehle <b>' + l.commands_24h + '</b>'];
        if (w) p.push('Aufwecken ' + n(w.used, l.wakeup_max) + ' in ' + l.wakeup_minutes + ' min');
        if (l.otp) p.push('OTP-Codes ' + n(l.otp.used, l.otp.max) + (l.otp.free_at ? ' (nächster ab ' + hm(l.otp.free_at) + ')' : ''));
        p.push('Abfragen ' + n(used, l.requests_max));
        return '<br>Verbrauch 24 h' + (many ? ' ' + $('<i>').text(a.name).html() : '') + ': ' + p.join(' · ');
    }).join('');
}
function render(r) {
    lastR = r;
    var s = r.state || {}, h = '';
    stTicker(s);
    h += '<div class="st-card">Daemon: <b>' + r.daemon + '</b> · LoxBerry-MQTT: ' + (s.mqtt_enabled === false ? 'deaktiviert' : (s.local_mqtt ? '<span class="st-ok">verbunden</span>' : '<span class="st-err">getrennt</span>')) +
         ' · Remote: ' + (s.remote_enabled ? (s.remote_connected ? '<span class="st-ok">verbunden</span>' : '<span class="st-err">' + $('<i>').text(s.remote_status || 'getrennt').html() + '</span>') : 'inaktiv') +
         ' · Stand: ' + fmtTs(s.ts) +
         ' · Intervall ' + (s.poll_interval_effective || '?') + ' s' + serverLine(s) + limitLine(s) +
         (s.error ? '<br><span class="st-err">' + $('<i>').text(s.error).html() + '</span>' : '') +
         (s.mqtt_gateway && s.mqtt_gateway.version == 2 && s.mqtt_gateway.subscribed === false
            ? '<br><span class="st-err">MQTT Gateway V2: Abonnement <code>' + $('<i>').text(s.mqtt_gateway.subscription).html() +
              '</code> fehlt – die Werte kommen nicht im Miniserver an. <a href="index.php?tab=loxone" data-ajax="false">Anleitung</a></span>' : '') + '</div>';
    (s.vehicles || []).forEach(function (v) {
        var vals = (s.values || {})[v.vin] || {};
        h += '<div class="st-card"><h3>' + $('<i>').text((v.name && v.name != v.vin ? v.name + ' – ' : '') + (v.brand || '') + ' ' + (v.label || '') + ' – ' + v.vin).html() + '</h3>';
        h += '<p class="st-muted">' + (v.motorization || '') + ((s.accounts || []).length > 1 && vals.account ? ' · Konto ' + $('<i>').text(vals.account).html() : '') +
             ' · aktualisiert ' + fmtTs(vals.updated) + (vals.data_age_min ? ' · <span class="st-err">Daten sind ' + (vals.data_age_min < 120 ? vals.data_age_min + ' Minuten' : Math.floor(vals.data_age_min / 60) + ' Stunden') + ' alt</span>' : '') + '</p><div class="st-grid">';
        Object.keys(labels).forEach(function (k) {
            if (vals[k] === null || vals[k] === undefined) return;
            h += '<div><b>' + labels[k] + '</b>' + $('<i>').text(vals[k]).html() + '</div>';
        });
        h += '</div>';
        var rt = (s.rights || {})[v.vin];
        h += '<p style="margin:8px 0 4px"><span class="st-muted">Abo / Remote-Dienste:</span> ' + vehRightsChips(rt) + '</p>';
        if (s.remote_enabled) {
            h += '<p>';
            Object.keys(cmdlabels).forEach(function (c) {
                if (c == 'charge_time') return;
                // Uconnect / Leapmotor list their commands; the other brands never have the Leapmotor ones
                if (v.commands ? v.commands.indexOf(c) < 0 : CLOUD_ONLY.indexOf(c) >= 0) return;
                var no = rt && rt.known && rt.commands && rt.commands[c] === false;
                h += '<span class="st-btn' + (no ? ' st-noabo' : '') + '"' + (no ? ' title="Laut Abo nicht freigeschaltet – das Fahrzeug lehnt den Befehl vermutlich ab"' : '') +
                     ' onclick="cmd(\'' + v.vin + '\',\'' + c + '\',' + (no ? 'true' : 'false') + ')">' + cmdlabels[c] + '</span>';
                if (c == 'charge_limit_off') h += limitSlider(v.vin, vals.charge_limit_setting);
            });
            if (v.commands && v.commands.indexOf('set_charge_limit') >= 0) h += limitSlider(v.vin, vals.charge_limit_setting, 15);
            h += '</p>';
        }
        h += '</div>';
    });
    if (!(s.vehicles || []).length) h += '<div class="st-card">Noch keine Fahrzeuge – bitte unter <a href="index.php?tab=login" data-ajax="false">Anmeldung</a> einloggen.</div>';
    if ((s.deferred || []).length) {
        h += '<div class="st-card" style="border-color:#ffb74d;background:#fff8e1"><b>Wartet auf Stellantis:</b> ' + s.deferred.map(function (d) {
            return $('<i>').text(cmdlabels[d.cmd] || d.cmd).html() + ' (bis ' + hm(d.until) + ' Uhr)'; }).join(', ') +
            ' <button class="st-btn" type="button" data-role="none" onclick="api(\'deferred-clear\', {}, function (r) { res(r, \'Wartende Befehle werden abgebrochen.\'); })">Abbrechen</button></div>';
    }
    if ((s.history || []).length) {
        // newest 4 visible; "Alle anzeigen" expands the list (state survives the 10 s refresh)
        var all = s.history, shown = histOpen ? all : all.slice(0, HIST_SHORT);
        h += '<div class="st-card"><h3>Befehle <span class="st-muted" style="font-weight:normal;font-size:13px">(' +
             (histOpen || all.length <= HIST_SHORT ? all.length : HIST_SHORT + ' von ' + all.length) + ')</span></h3>' +
             '<div class="st-hist' + (histOpen ? ' open' : '') + '"><table class="st-t">';
        shown.forEach(function (e) { h += '<tr><td>' + fmtTs(e.ts) + '</td><td>' + (cmdlabels[e.cmd] || e.cmd) + '</td><td>' + $('<i>').text(e.result).html() + '</td></tr>'; });
        h += '</table></div>';
        if (all.length > HIST_SHORT)
            h += '<span class="st-btn" onclick="histToggle()">' + (histOpen ? '▲ Weniger anzeigen' : '▼ Alle ' + all.length + ' anzeigen') + '</span>';
        h += '</div>';
    }
    $('#vehicles').html(h);
}
function vehRightsChips(r) {
    if (!r || !r.known) return '<span class="rg unk">? noch nicht geprüft</span> <a href="index.php?tab=remote" data-ajax="false">prüfen</a>';
    return (r.groups || []).map(function (g) {
        return '<span class="rg ' + (g.ok === true ? 'ok' : g.ok === false ? 'no' : 'unk') + '">' + (g.ok === true ? '✓ ' : g.ok === false ? '✗ ' : '? ') + g.label + '</span>';
    }).join('');
}
function cmd(vin, c, noAbo) {
    if (noAbo && !confirm('Dieser Befehl ist laut Abo nicht freigeschaltet. Trotzdem senden?')) return;
    if ((c == 'unlock') && !confirm('Fahrzeug wirklich entriegeln?')) return;
    api('command', {vin: vin, cmd: c}, function (r) { res(r, 'Befehl gesendet: ' + (cmdlabels[c] || c)); });
}
// Plugin charge limit slider (5 % steps, 0 = aus) - sends set_charge_limit when released
var sliding = 0, pendingLimit = {};   // sliding = time of last move; pauses the 10 s refresh while dragging
function limitText(p) { p = parseInt(p, 10) || 0; return p ? p + ' %' : 'aus'; }
function limitSlider(vin, cur, min) {     // min: Leapmotor keeps the limit in the car (15-100 %)
    var p = pendingLimit[vin];
    if (p && (Date.now() - p.t > 120000 || parseInt(cur, 10) == p.v)) { delete pendingLimit[vin]; p = null; }
    var val = p ? p.v : Math.round((parseInt(cur, 10) || 0) / 5) * 5;
    return '<span class="st-limit" title="' + (min ? 'Ladelimit im Fahrzeug' : 'Plugin-Ladelimit: stoppt das Laden bei diesem Akkustand (0 = aus)') + '">' +
           '<span class="st-muted">Ladelimit</span> ' +
           '<input type="range" min="' + (min || 0) + '" max="100" step="5" data-role="none" value="' + val + '" ' +
           'oninput="sliding=Date.now();$(this).next().text(limitText(this.value))" ' +
           'onchange="setLimit(\'' + vin + '\',this.value)">' +
           '<b>' + limitText(val) + '</b></span>';
}
function setLimit(vin, val) {
    sliding = 0;
    pendingLimit[vin] = {v: parseInt(val, 10), t: Date.now()};
    api('command', {vin: vin, cmd: 'set_charge_limit', param: val},
        function (r) { res(r, 'Ladelimit gesetzt: ' + limitText(val)); });
}
function refresh() { if (Date.now() - sliding > 30000) api('state', {}, render); }
refresh(); setInterval(function () { if (!document.hidden) refresh(); }, 10000);
document.addEventListener('visibilitychange', function () { if (!document.hidden) refresh(); });
</script>
<?php endif; ?>

<p class="st-muted" style="margin-top:24px"><a href="doku.html" target="_blank" data-ajax="false"><b>Dokumentation</b></a> ·
Kurzhilfe über das <b>?</b> rechts oben · Basierend auf der Home-Assistant-Integration
<a href="https://github.com/andreadegiovine/homeassistant-stellantis-vehicles" target="_blank">homeassistant-stellantis-vehicles</a> (MIT).
Inoffiziell – keine Verbindung zu Stellantis.</p>
<?php LBWeb::lbfooter(); ?>
