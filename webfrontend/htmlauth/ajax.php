<?php
// JSON endpoint for the plugin web UI (password protected area)
require_once "common.php";
header('Content-Type: application/json; charset=utf-8');
@set_time_limit(330);   // slow CLI calls on small Raspberry models (backup, Fahrtenbuch export, OTP)

$a = isset($_POST['action']) ? $_POST['action'] : (isset($_GET['action']) ? $_GET['action'] : '');
$p = function ($k, $d = '') { return isset($_POST[$k]) ? trim($_POST[$k]) : $d; };
$substr40 = function ($s) { return function_exists('mb_substr') ? mb_substr($s, 0, 40) : substr($s, 0, 40); };
// account the request refers to (POST or GET), validated against the config
$acc = st_account_id(st_config(), isset($_POST['account']) ? $_POST['account'] : (isset($_GET['account']) ? $_GET['account'] : ''));

function st_download_file($path, $name, $delete = false) {
    if ($delete) ignore_user_abort(true);   // delete the temp file even if the browser cancels the download
    header('Content-Type: application/zip');
    header('Content-Disposition: attachment; filename="' . basename($name) . '"');
    header('Content-Length: ' . filesize($path));
    readfile($path);
    if ($delete) @unlink($path);
}

switch ($a) {
    case 'save':
        $cfg = st_config();
        if (isset($_POST['brand'])) $cfg['brand'] = $p('brand', 'MyPeugeot');
        if (isset($_POST['country'])) $cfg['country'] = strtoupper($p('country', 'AT'));
        $cfg['poll_interval'] = max(30, min(3600, intval($p('poll_interval', 60))));
        if (isset($_POST['api_daily_budget'])) $cfg['api_daily_budget'] = max(300, min(20000, intval($p('api_daily_budget', 3000))));
        $cfg['topic'] = preg_replace('/[^A-Za-z0-9_\-]/', '', $p('topic', 'stellantis')) ?: 'stellantis';
        $cfg['mqtt_live_updates'] = $p('mqtt_live_updates') === '1';
        $cfg['battery_values_correction'] = $p('battery_values_correction') === '1';
        $cfg['geocode'] = $p('geocode') === '1';
        $gurl = $p('geocode_url', 'https://nominatim.openstreetmap.org/reverse');
        $cfg['geocode_url'] = preg_match('#^https?://#i', $gurl) ? $gurl : 'https://nominatim.openstreetmap.org/reverse';
        $cfg['geocode_min_distance'] = max(5, min(5000, intval($p('geocode_min_distance', 25))));
        $port = function ($v, $d) { $v = intval($v); return ($v >= 1 && $v <= 65535) ? $v : $d; };
        $cfg['udp_enabled'] = $p('udp_enabled') === '1';
        $cfg['udp_ms'] = preg_replace('/[^A-Za-z0-9.\-:]/', '', $p('udp_ms', '1')) ?: '1';
        $cfg['udp_port'] = $port($p('udp_port'), 7050);
        $cfg['udp_cmd_enabled'] = $p('udp_cmd_enabled') === '1';
        $cfg['udp_cmd_port'] = $port($p('udp_cmd_port'), 7051);
        $cfg['udp_cmd_allow'] = preg_replace('/[^0-9A-Za-z.,:*\- ]/', '', $p('udp_cmd_allow', ''));
        $cfg['mqtt_udp_port'] = $port($p('mqtt_udp_port'), 11883);
        $cfg['mqtt_enabled'] = $p('mqtt_enabled') === '1';
        $cfg['mqtt_gw_udp_port'] = $port($p('mqtt_gw_udp_port'), 11884);
        $cfg['text_http_enabled'] = $p('text_http_enabled') === '1';
        if (isset($_POST['use_vehicle_names'])) $cfg['use_vehicle_names'] = $p('use_vehicle_names') === '1';
        $cfg['loglevel'] = in_array($p('loglevel'), array('DEBUG', 'INFO', 'WARNING', 'ERROR')) ? $p('loglevel') : 'INFO';
        if (isset($_POST['vehicles']) && is_array($_POST['vehicles'])) {
            foreach ($_POST['vehicles'] as $vin => $v) {
                $vin = preg_replace('/[^A-Z0-9]/', '', strtoupper($vin));
                $name = isset($v['name']) ? trim(preg_replace('/[\x00-\x1f<>"\'\\\\\/]/u', '', $v['name'])) : '';
                $old = isset($cfg['vehicles'][$vin]) && is_array($cfg['vehicles'][$vin]) ? $cfg['vehicles'][$vin] : array();
                // ABRP: an empty token field keeps the stored token (the page never shows it)
                $tok = isset($v['abrp_token']) ? trim($v['abrp_token']) : '';
                $abrpTok = preg_match('/^[0-9a-fA-F-]{36}$/', $tok) ? $tok : (isset($old['abrp_token']) ? $old['abrp_token'] : '');
                if (!empty($v['abrp_clear'])) $abrpTok = '';
                $cfg['vehicles'][$vin] = array_merge($old, array(
                    'abrp_token' => $abrpTok,
                    'abrp_enabled' => !empty($v['abrp_enabled']) && $abrpTok !== '',
                    'name' => $substr40($name),
                    'charge_limit' => max(0, min(100, intval(isset($v['charge_limit']) ? $v['charge_limit'] : 0))),
                    'charge_time' => preg_match('/^\d{1,2}:\d{2}$/', isset($v['charge_time']) ? $v['charge_time'] : '') ? $v['charge_time'] : '22:00',
                    'map_icon' => isset($v['map_icon']) ? substr(preg_replace('/[^a-z]/', '', $v['map_icon']), 0, 20) : 'car',
                    'map_color' => (isset($v['map_color']) && preg_match('/^#[0-9a-fA-F]{6}$/', $v['map_color'])) ? $v['map_color'] : '#1f3a5f',
                    'map_icon_url' => (isset($v['map_icon_url']) && preg_match('#^(https?://|/)[^"\'<>\s]*$#i', trim($v['map_icon_url']))) ? trim($v['map_icon_url']) : '',
                ));
            }
        }
        st_save_config($cfg);
        echo json_encode(array('ok' => true));
        break;

    // ------------------------------------------------------------------ accounts
    case 'accounts':
        echo json_encode(st_cli('accounts'));
        break;
    case 'account-save':
        // add a new account (id empty) or change name/brand/country of an existing one
        $cfg = st_config();
        $list = st_accounts($cfg);
        $id = $p('id');
        $brand = $p('brand');
        $country = strtoupper($p('country'));
        $name = trim(preg_replace('/[\x00-\x1f<>"\\\\]/u', '', $p('name')));
        // PSA apps: MyPeugeot … + country code; Uconnect / Leapmotor: brand + region (EU, US, USCA, ASIA …)
        if (!preg_match('/^(My[A-Za-z]{2,20}|Fiat|Jeep|AlfaRomeo|Maserati|Chrysler|Dodge|Ram|Leapmotor)$/', $brand)
            || !preg_match('/^[A-Z]{2,6}$/', $country)) {
            echo json_encode(array('ok' => false, 'error' => 'Marke oder Land ungültig'));
            break;
        }
        $changedLogin = false;
        if ($id === '') {
            if (count($list) >= 10) { echo json_encode(array('ok' => false, 'error' => 'Maximal 10 Konten')); break; }
            $id = 'a' . bin2hex(random_bytes(3));
            $list[] = array('id' => $id, 'brand' => $brand, 'country' => $country, 'name' => $name !== '' ? $substr40($name) : 'Konto ' . (count($list) + 1));
        } else {
            $found = false;
            foreach ($list as &$ac) {
                if ($ac['id'] === $id) {
                    $changedLogin = ($ac['brand'] !== $brand || $ac['country'] !== $country);
                    $ac['brand'] = $brand;
                    $ac['country'] = $country;
                    if ($name !== '') $ac['name'] = $substr40($name);
                    $found = true;
                }
            }
            unset($ac);
            if (!$found) { echo json_encode(array('ok' => false, 'error' => 'Konto nicht gefunden')); break; }
        }
        $cfg['accounts'] = array_values($list);
        $cfg['brand'] = $list[0]['brand'];          // first account mirrors the old single-account fields
        $cfg['country'] = $list[0]['country'];
        st_save_config($cfg);
        if ($changedLogin) st_cli('account-delete-files', array('account' => $id));   // other app -> old login invalid
        echo json_encode(array('ok' => true, 'id' => $id, 'relogin' => $changedLogin));
        break;
    case 'account-delete':
        $cfg = st_config();
        $list = st_accounts($cfg);
        if (count($list) <= 1) { echo json_encode(array('ok' => false, 'error' => 'Das letzte Konto kann nicht gelöscht werden')); break; }
        $id = $p('id');
        $new = array_values(array_filter($list, function ($x) use ($id) { return $x['id'] !== $id; }));
        if (count($new) == count($list)) { echo json_encode(array('ok' => false, 'error' => 'Konto nicht gefunden')); break; }
        st_cli('account-delete-files', array('account' => $id));
        $cfg['accounts'] = $new;
        $cfg['brand'] = $new[0]['brand'];
        $cfg['country'] = $new[0]['country'];
        st_save_config($cfg);
        st_daemon('restart');
        echo json_encode(array('ok' => true));
        break;

    // ------------------------------------------------------------------ backup
    case 'backup':                     // download a new backup (GET, type=config|full)
        $type = (isset($_GET['type']) && $_GET['type'] === 'full') ? 'full' : 'config';
        $r = st_cli('backup', array('type' => $type));
        if (empty($r['ok']) || !is_file($r['path'])) {
            header('Content-Type: text/plain; charset=utf-8');
            http_response_code(500);
            echo 'Fehler: ' . (isset($r['error']) ? $r['error'] : 'Backup konnte nicht erstellt werden');
            break;
        }
        st_download_file($r['path'], $r['name'], true);
        break;
    case 'backup-stored':              // download a stored backup (GET, name=..., src=target for the PC/NAS folder)
        $r = st_cli('backup-path', array('param' => isset($_GET['name']) ? $_GET['name'] : '',
                                         'src' => (isset($_GET['src']) && $_GET['src'] === 'target') ? 'target' : ''));
        if (empty($r['ok'])) {
            header('Content-Type: text/plain; charset=utf-8');
            http_response_code(404);
            echo 'Fehler: ' . (isset($r['error']) ? $r['error'] : 'nicht gefunden');
            break;
        }
        st_download_file($r['path'], basename($r['path']));
        break;
    case 'backups':
        echo json_encode(st_cli('backups'));
        break;
    case 'backup-targets':             // detected network shares / USB drives
        echo json_encode(st_cli('backup-targets'));
        break;
    case 'backup-target-test':
        echo json_encode(st_cli('backup-target-test', array('param' => $p('path'))));
        break;
    case 'backup-target-save':         // path "" = off; otherwise tested before it is stored
        $path = $p('path');
        if ($path !== '') {
            $t = st_cli('backup-target-test', array('param' => $path));
            if (empty($t['ok'])) { echo json_encode($t); break; }
            $path = $t['path'];
        }
        $cfg = st_config();
        $cfg['backup_target'] = $path;
        $cfg['backup_target_kind'] = $p('kind') === 'full' ? 'full' : 'config';
        $cfg['backup_target_keep'] = max(1, min(365, intval($p('keep', 30))));
        st_save_config($cfg);
        echo json_encode(array('ok' => true, 'path' => $path));
        break;
    case 'backup-target-now':
        echo json_encode(st_cli('backup-target-now'));
        break;
    case 'restore':                    // upload (multipart) or stored backup name
        $mode = $p('mode') === 'config' ? 'config' : 'all';
        if (!empty($_FILES['file']['tmp_name']) && is_uploaded_file($_FILES['file']['tmp_name'])) {
            if ($_FILES['file']['size'] > 20 * 1024 * 1024) { echo json_encode(array('ok' => false, 'error' => 'Datei zu groß')); break; }
            $tmp = LBPDATADIR . '/restore_upload_' . getmypid() . '.zip';
            move_uploaded_file($_FILES['file']['tmp_name'], $tmp);
            $insp = st_cli('backup-inspect', array('param' => $tmp));
            if (empty($insp['ok'])) { @unlink($tmp); echo json_encode($insp); break; }
            st_daemon('stop');
            $r = st_cli('restore', array('param' => $tmp, 'type' => $mode));
            @unlink($tmp);
        } elseif ($p('name') !== '') {
            st_daemon('stop');
            $r = st_cli('restore', array('param' => $p('name'), 'type' => $mode,
                                         'src' => $p('src') === 'target' ? 'target' : ''));
        } else {
            echo json_encode(array('ok' => false, 'error' => 'Keine Datei ausgewählt'));
            break;
        }
        st_daemon('start');
        echo json_encode($r);
        break;

    // ------------------------------------------------------------------ Fahrtenbuch
    case 'logbook':
        $f = array('from' => preg_replace('/[^0-9\-]/', '', $p('from')), 'to' => preg_replace('/[^0-9\-]/', '', $p('to')),
                   'vin' => substr(preg_replace('/[^A-Za-z0-9_\-]/', '', $p('vin')), 0, 40));
        echo json_encode(st_cli_secret('logbook', $f));
        break;
    case 'logbook-xlsx':               // GET download
        $f = array('from' => preg_replace('/[^0-9\-]/', '', isset($_GET['from']) ? $_GET['from'] : ''),
                   'to' => preg_replace('/[^0-9\-]/', '', isset($_GET['to']) ? $_GET['to'] : ''),
                   'vin' => substr(preg_replace('/[^A-Za-z0-9_\-]/', '', isset($_GET['vin']) ? $_GET['vin'] : ''), 0, 40));
        $r = st_cli_secret('logbook-xlsx', $f);
        if (empty($r['ok']) || !is_file($r['path'])) {
            header('Content-Type: text/plain; charset=utf-8');
            http_response_code(500);
            echo 'Fehler: ' . (isset($r['error']) ? $r['error'] : 'Export fehlgeschlagen');
            break;
        }
        ignore_user_abort(true);
        header('Content-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet');
        header('Content-Disposition: attachment; filename="' . basename($r['name']) . '"');
        header('Content-Length: ' . filesize($r['path']));
        readfile($r['path']);
        @unlink($r['path']);
        break;
    case 'logbook-route':
        $f = array('from' => preg_replace('/[^0-9\-T:]/', '', $p('from')), 'to' => preg_replace('/[^0-9\-T:]/', '', $p('to')),
                   'vin' => substr(preg_replace('/[^A-Za-z0-9_\-]/', '', $p('vin')), 0, 40));
        echo json_encode(st_cli_secret('logbook-route', $f));
        break;
    case 'logbook-trip':
    case 'logbook-delete':
        echo json_encode(st_cli($a, array('param' => preg_replace('/[^a-f0-9]/', '', $p('id')))));
        break;
    case 'logbook-update':
        echo json_encode(st_cli_secret('logbook-update', array('purpose' => $p('purpose'), 'note' => $p('note')),
                                       array('param' => preg_replace('/[^a-f0-9]/', '', $p('id')))));
        break;
    case 'logbook-settings':
        $cfg = st_config();
        $cfg['logbook'] = $p('enabled') === '1';
        $cfg['logbook_interval'] = max(30, min(600, intval($p('interval', 60))));
        $cfg['logbook_stop_minutes'] = max(1, min(60, intval($p('stop', 5))));
        st_save_config($cfg);
        echo json_encode(array('ok' => true));
        break;

    // ------------------------------------------------------------------ misc
    case 'template':
        // file download (not JSON)
        $type = isset($_GET['type']) ? preg_replace('/[^a-z\-]/', '', $_GET['type']) : '';
        $vin = isset($_GET['vin']) ? substr(preg_replace('/[^A-Za-z0-9_\-]/', '', $_GET['vin']), 0, 40) : '';
        $r = st_cli('template', array('type' => $type, 'vin' => $vin,
                                      'lbhost' => $_SERVER['HTTP_HOST'], 'lbip' => $_SERVER['SERVER_ADDR'],
                                      'folder' => basename(LBPHTMLDIR)));
        if (empty($r['ok'])) {
            header('Content-Type: text/plain; charset=utf-8');
            http_response_code(400);
            echo 'Fehler: ' . (isset($r['error']) ? $r['error'] : 'unbekannt');
            break;
        }
        header('Content-Type: ' . $r['mimetype']);
        header('Content-Disposition: attachment; filename="' . basename($r['filename']) . '"');
        echo $r['content'];
        break;
    case 'set-remote':
        $cfg = st_config();
        $cfg['remote_commands'] = $p('value') === '1';
        st_save_config($cfg);
        echo json_encode(array('ok' => true));
        break;
    case 'newkey':
    case 'newmapkey':
        $field = $a == 'newmapkey' ? 'map_key' : 'cmd_key';
        $cfg = st_config();
        $cfg[$field] = bin2hex(random_bytes(16));
        st_save_config($cfg);
        echo json_encode(array('ok' => true, 'key' => $cfg[$field]));
        break;
    case 'auth-url':
    case 'vehicles':
    case 'sms-request':
    case 'info':
        echo json_encode(st_cli($a, array('account' => $acc)));
        break;
    case 'logout':
        echo json_encode(st_cli('logout', array('account' => $acc)));
        st_daemon('restart');
        break;
    case 'logo-catalog':
    case 'logo-svg':
    case 'logo-apply':
    case 'logo-reset':                 // plugin logo: brand colour, vehicle type, body colour, EV bolt
        $o = array('brand' => preg_replace('/[^a-z]/', '', $p('brand')), 'type' => preg_replace('/[^a-z]/', '', $p('type')),
                   'body' => preg_match('/^#[0-9a-fA-F]{6}$/', $p('body')) ? $p('body') : '#ffffff',
                   'bg' => preg_match('/^#[0-9a-fA-F]{6}$/', $p('bg')) ? $p('bg') : '', 'ev' => $p('ev') === '1');
        $args = ($a === 'logo-svg' || $a === 'logo-apply') && $p('type') !== '' ? array('param' => json_encode($o)) : array();
        echo json_encode(st_cli($a, $args));
        break;
    case 'rights':                     // subscription check (which remote services are covered)
        echo json_encode(st_cli('rights', array('account' => $acc, 'param' => $p('force') === '1' ? 'force' : '')));
        break;
    case 'otp-install':
    case 'otp-check':
        echo json_encode(st_cli($a));
        break;
    case 'app-login-link':             // iPhone app LoxActivity: link + QR code for the login sheet
        $host = isset($_SERVER['HTTP_HOST']) ? $_SERVER['HTTP_HOST'] : '';
        if (!preg_match('/^([A-Za-z0-9.\-]+|\[[0-9A-Fa-f:.]+\])(:\d{1,5})?$/', $host)) {
            echo json_encode(array('ok' => false, 'error' => 'unbekannte LoxBerry-Adresse'));
            break;
        }
        $path = rtrim(str_replace('\\', '/', dirname($_SERVER['SCRIPT_NAME'])), '/');
        if (!preg_match('#^[A-Za-z0-9/_.\-]+$#', $path)) $path = '/admin/plugins/stellantis';
        $https = !empty($_SERVER['HTTPS']) && $_SERVER['HTTPS'] !== 'off';
        $back = ($https ? 'https' : 'http') . '://' . $host . $path . '/index.php?tab=login&acc=' . rawurlencode($acc);
        echo json_encode(st_cli_secret('app-login-link', array('back' => $back), array('account' => $acc)));
        break;
    case 'login-helper':               // GET download, os=win|win-remove|mac|linux
        // One-time helper for the user's PC: registers the app schemes (mymopsdk:// ...), so the
        // browser hands the OAuth redirect with the code straight back to this page (no F12).
        // Schemes as in bin/brands.py.
        $schemes = array('mymap', 'mymacsdk', 'mymdssdk', 'mymopsdk', 'mymvxsdk');
        $host = isset($_SERVER['HTTP_HOST']) ? $_SERVER['HTTP_HOST'] : '';
        if (!preg_match('/^([A-Za-z0-9.\-]+|\[[0-9A-Fa-f:.]+\])(:\d{1,5})?$/', $host)) {
            header('Content-Type: text/plain; charset=utf-8');
            http_response_code(400);
            echo 'Fehler: unbekannte LoxBerry-Adresse';
            break;
        }
        $path = rtrim(str_replace('\\', '/', dirname($_SERVER['SCRIPT_NAME'])), '/');
        if (!preg_match('#^[A-Za-z0-9/_.\-]+$#', $path)) $path = '/admin/plugins/stellantis';
        $https = !empty($_SERVER['HTTPS']) && $_SERVER['HTTPS'] !== 'off';
        $prefix = ($https ? 'https' : 'http') . '://' . $host . $path . '/index.php?tab=login&stlogin=';
        $os = isset($_GET['os']) ? $_GET['os'] : '';
        if ($os === 'win' || $os === 'win-remove') {
            $L = array('Windows Registry Editor Version 5.00', '');
            foreach ($schemes as $s) {
                if ($os === 'win-remove') { $L[] = '[-HKEY_CURRENT_USER\\Software\\Classes\\' . $s . ']'; $L[] = ''; continue; }
                $L[] = '[HKEY_CURRENT_USER\\Software\\Classes\\' . $s . ']';
                $L[] = '@="URL:Stellantis-Anmeldung (LoxBerry)"';
                $L[] = '"URL Protocol"=""';
                $L[] = '';
                $L[] = '[HKEY_CURRENT_USER\\Software\\Classes\\' . $s . '\\shell\\open\\command]';
                // rundll32 url.dll,FileProtocolHandler opens the URL in the default browser (no shell, so '&' is harmless)
                $L[] = '@="rundll32.exe url.dll,FileProtocolHandler ' . $prefix . '%1"';
                $L[] = '';
            }
            $body = implode("\r\n", $L) . "\r\n";
            $name = $os === 'win' ? 'stellantis-login-helfer.reg' : 'stellantis-login-helfer-entfernen.reg';
        } elseif ($os === 'mac') {
            $plist = '';
            foreach ($schemes as $i => $s) $plist .= " -c 'Add :CFBundleURLTypes:0:CFBundleURLSchemes:$i string $s'";
            $body = "#!/bin/bash\n"
                . "# Stellantis Vehicles (LoxBerry): login helper - catches the app redirect after the login\n"
                . "# and opens it on the LoxBerry. Remove: delete ~/Applications/Stellantis-Anmeldung.app\n"
                . "set -e\n"
                . "APP=\"\$HOME/Applications/Stellantis-Anmeldung.app\"\n"
                . "mkdir -p \"\$HOME/Applications\"\n"
                . "rm -rf \"\$APP\"\n"
                . "SRC=\$(mktemp -t stellantis).applescript\n"
                . "cat > \"\$SRC\" <<'EOF'\n"
                . "on open location u\n"
                . "\tdo shell script \"open \" & quoted form of (\"" . $prefix . "\" & u)\n"
                . "end open location\n"
                . "EOF\n"
                . "osacompile -o \"\$APP\" \"\$SRC\"\n"
                . "rm -f \"\$SRC\"\n"
                . "P=\"\$APP/Contents/Info.plist\"\n"
                . "/usr/libexec/PlistBuddy -c 'Add :LSUIElement bool true' -c 'Add :CFBundleURLTypes array' -c 'Add :CFBundleURLTypes:0 dict'"
                . " -c 'Add :CFBundleURLTypes:0:CFBundleURLName string Stellantis-Anmeldung' -c 'Add :CFBundleURLTypes:0:CFBundleURLSchemes array'" . $plist . " \"\$P\"\n"
                . "/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f \"\$APP\"\n"
                . "echo 'Login-Helfer eingerichtet. Dieses Fenster kann geschlossen werden.'\n";
            $name = 'stellantis-login-helfer.command';
        } elseif ($os === 'linux') {
            $mime = '';
            foreach ($schemes as $s) $mime .= 'x-scheme-handler/' . $s . ';';
            $body = "#!/bin/sh\n"
                . "# Stellantis Vehicles (LoxBerry): login helper - catches the app redirect after the login\n"
                . "# and opens it on the LoxBerry. Remove: sh stellantis-login-helfer.sh --remove\n"
                . "set -e\n"
                . "B=\"\$HOME/.local/bin/stellantis-login\"; D=\"\$HOME/.local/share/applications/stellantis-login.desktop\"\n"
                . "if [ \"\$1\" = \"--remove\" ]; then rm -f \"\$B\" \"\$D\"; echo 'Login-Helfer entfernt.'; exit 0; fi\n"
                . "mkdir -p \"\$HOME/.local/bin\" \"\$HOME/.local/share/applications\"\n"
                . "printf '%s\\n' '#!/bin/sh' 'exec xdg-open \"" . $prefix . "\$1\"' > \"\$B\"\n"
                . "chmod +x \"\$B\"\n"
                . "printf '%s\\n' '[Desktop Entry]' 'Type=Application' 'Name=Stellantis-Anmeldung (LoxBerry)' 'NoDisplay=true' \"Exec=\$B %u\" 'MimeType=" . $mime . "' > \"\$D\"\n"
                . "for s in " . implode(' ', $schemes) . "; do xdg-mime default stellantis-login.desktop x-scheme-handler/\$s; done\n"
                . "update-desktop-database \"\$HOME/.local/share/applications\" 2>/dev/null || true\n"
                . "echo 'Login-Helfer eingerichtet.'\n";
            $name = 'stellantis-login-helfer.sh';
        } else {
            header('Content-Type: text/plain; charset=utf-8');
            http_response_code(400);
            echo 'Fehler: os=win|win-remove|mac|linux';
            break;
        }
        header('Content-Type: application/octet-stream');
        header('Content-Disposition: attachment; filename="' . $name . '"');
        header('Content-Length: ' . strlen($body));
        echo $body;
        break;
    case 'exchange':
        echo json_encode(st_cli('exchange', array('code' => $p('code'), 'account' => $acc)));
        st_daemon('restart');
        break;
    case 'cloud-login':                // Uconnect / Leapmotor: e-mail + password (+ PIN), checked by a real login
        // password and PIN untrimmed and only via stdin (never on the command line)
        $pw = isset($_POST['password']) ? (string)$_POST['password'] : '';
        $r = st_cli_secret('cloud-login', array('email' => $p('email'), 'password' => $pw, 'pin' => $p('pin')),
                           array('account' => $acc));
        echo json_encode($r);
        if (!empty($r['ok'])) st_daemon('restart');
        break;
    case 'cloud-pin':
        echo json_encode(st_cli_secret('cloud-pin', array('pin' => $p('pin')), array('account' => $acc)));
        st_daemon('restart');
        break;
    case 'otp-activate':
        echo json_encode(st_cli_secret('otp-activate', array('sms' => $p('sms'), 'pin' => $p('pin')),
                                       array('account' => $acc)));
        st_daemon('restart');
        break;
    case 'ha-sync':
        $r = st_cli('ha-sync', array('param' => $p('force') === '1' ? 'force' : ''));
        echo json_encode($r);
        if (!empty($r['changes'])) st_daemon('restart');
        break;
    case 'ha-sync-settings':
        $cfg = st_config();
        $cfg['ha_sync'] = $p('enabled') === '1';
        $cfg['ha_sync_channel'] = $p('channel') === 'beta' ? 'beta' : 'stable';
        st_save_config($cfg);
        echo json_encode(array('ok' => true));
        break;
    case 'ha-sync-status':
    case 'places':
    case 'places-reset':
        echo json_encode(st_cli($a));
        break;
    case 'geocode-search':
        $q = function_exists('mb_substr') ? mb_substr($p('q'), 0, 200) : substr($p('q'), 0, 200);
        $cc = preg_replace('/[^a-z,]/', '', strtolower($p('countrycodes')));
        echo json_encode(st_cli_secret('geocode-search', array('q' => $q, 'countrycodes' => $cc)));
        break;
    case 'places-save':
        $list = json_decode(isset($_POST['places']) ? $_POST['places'] : '[]', true);
        $types = array('home', 'work', 'charging', 'shopping', 'family', 'other');
        $clean = array();
        if (is_array($list)) {
            foreach ($list as $pl) {
                if (!is_array($pl)) continue;
                $lat = isset($pl['lat']) ? floatval($pl['lat']) : 0;
                $lon = isset($pl['lon']) ? floatval($pl['lon']) : 0;
                if ($lat < -90 || $lat > 90 || $lon < -180 || $lon > 180 || ($lat == 0 && $lon == 0)) continue;
                $name = trim(preg_replace('/[\x00-\x1f<>"\\\\]/u', '', isset($pl['name']) ? $pl['name'] : ''));
                $clean[] = array(
                    'id' => preg_match('/^[a-z0-9]{4,16}$/', isset($pl['id']) ? $pl['id'] : '') ? $pl['id'] : substr(bin2hex(random_bytes(6)), 0, 8),
                    'name' => $name !== '' ? $substr40($name) : 'Ort',
                    'type' => in_array(isset($pl['type']) ? $pl['type'] : '', $types) ? $pl['type'] : 'other',
                    'lat' => round($lat, 6),
                    'lon' => round($lon, 6),
                    'radius' => max(20, min(5000, intval(isset($pl['radius']) ? $pl['radius'] : 100))),
                    // map symbol: "" = automatic by type; optional own colour and own image URL
                    'icon' => (isset($pl['icon']) && preg_match('/^[a-z_]{1,20}$/', $pl['icon'])) ? $pl['icon'] : '',
                    'color' => (isset($pl['color']) && preg_match('/^#[0-9a-fA-F]{6}$/', $pl['color'])) ? $pl['color'] : '',
                    'icon_url' => (isset($pl['icon_url']) && preg_match('#^(https?://|/)[^"\'<>\s]*$#i', trim($pl['icon_url']))) ? substr(trim($pl['icon_url']), 0, 300) : '',
                );
            }
        }
        $cfg = st_config();
        $cfg['places'] = $clean;
        if (isset($_POST['learning'])) $cfg['places_learning'] = $p('learning') === '1';
        st_save_config($cfg);
        echo json_encode(array('ok' => true, 'count' => count($clean)));
        break;
    case 'geocode-test':
        echo json_encode(st_cli('geocode-test', array('vin' => $p('vin'))));
        break;
    case 'command':
        echo json_encode(st_cli('command', array('vin' => $p('vin'), 'cmd' => $p('cmd'), 'param' => $p('param'))));
        break;
    case 'state':
        echo json_encode(array('ok' => true, 'state' => st_state(), 'daemon' => st_daemon('status')));
        break;
    case 'daemon':
        $w = in_array($p('what'), array('start', 'stop', 'restart')) ? $p('what') : 'status';
        echo json_encode(array('ok' => true, 'result' => st_daemon($w)));
        break;
    case 'log':
        $lines = @file(ST_LOG);
        echo json_encode(array('ok' => true, 'log' => $lines ? implode('', array_slice($lines, -300)) : '(leer)'));
        break;
    default:
        echo json_encode(array('ok' => false, 'error' => 'unknown action'));
}
