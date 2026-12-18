<?php
// Shared helpers for the Stellantis plugin web frontend
require_once "loxberry_system.php";

define('ST_CFG', LBPCONFIGDIR . '/stellantis.json');
define('ST_STATE', LBPLOGDIR . '/state.json');   // RAM disk
define('ST_PY', LBPBINDIR . '/stellantis.py');
define('ST_SH', LBPBINDIR . '/stellantis.sh');
define('ST_LOG', LBPLOGDIR . '/stellantis.log');

function st_config() {
    // retry while the daemon replaces the file
    for ($i = 0; $i < 10; $i++) {
        $raw = @file_get_contents(ST_CFG);
        $cfg = json_decode((string)$raw, true);
        if (is_array($cfg)) return $cfg;
        if ($raw === false && !file_exists(ST_CFG)) return array();
        usleep(200000);
    }
    return array();
}

function st_save_config($cfg) {
    // never write an (almost) empty config over existing settings
    if (!is_array($cfg) || (count($cfg) < 3 && file_exists(ST_CFG))) return false;
    $json = json_encode($cfg, JSON_PRETTY_PRINT | JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
    if ($json === false) return false;
    // atomic: write a temp file, then rename (the daemon never sees a half-written file)
    $tmp = ST_CFG . '.' . getmypid() . '.tmp';
    if (file_put_contents($tmp, $json, LOCK_EX) === false) return false;
    return rename($tmp, ST_CFG);
}

function st_state() {
    $s = json_decode(@file_get_contents(ST_STATE), true);
    return is_array($s) ? $s : array();
}

// Run the Python CLI and return the decoded JSON answer
function st_cli($action, $args = array()) {
    $cmd = 'LBHOMEDIR=' . escapeshellarg(LBHOMEDIR) . ' python3 ' . escapeshellarg(ST_PY) . ' ' . escapeshellarg($action);
    foreach ($args as $k => $v) {
        if ($v === null || $v === '') continue;
        $cmd .= ' --' . $k . ' ' . escapeshellarg($v);
    }
    $out = shell_exec($cmd . ' 2>&1');
    $lines = array_filter(explode("\n", trim((string)$out)));
    $res = json_decode((string)end($lines), true);
    if (!is_array($res)) {
        $res = array('ok' => false, 'error' => 'Ungültige Antwort: ' . substr((string)$out, 0, 500));
    }
    return $res;
}

// Several read-only CLI actions in ONE Python start (each start costs about 1-3 s on a Raspberry Pi).
// st_preload() fetches them, st_r() returns a preloaded answer or falls back to a single call.
$GLOBALS['ST_PRE'] = array();
function st_preload($names, $account = '') {
    $r = st_cli('multi', array('param' => implode(',', $names), 'account' => $account));
    if (!empty($r['results']) && is_array($r['results'])) {
        foreach ($r['results'] as $k => $v) $GLOBALS['ST_PRE'][$k . '|' . $account] = $v;
    }
}
function st_r($action, $account = '') {
    $k = $action . '|' . $account;
    if (isset($GLOBALS['ST_PRE'][$k]) && is_array($GLOBALS['ST_PRE'][$k])) return $GLOBALS['ST_PRE'][$k];
    return st_cli($action, $account !== '' ? array('account' => $account) : array());
}

// Run the Python CLI and pass secrets (password, PIN) as JSON on stdin - never on the command line
function st_cli_secret($action, $secret, $args = array()) {
    $cmd = 'LBHOMEDIR=' . escapeshellarg(LBHOMEDIR) . ' python3 ' . escapeshellarg(ST_PY) . ' ' . escapeshellarg($action);
    foreach ($args as $k => $v) {
        if ($v === null || $v === '') continue;
        $cmd .= ' --' . $k . ' ' . escapeshellarg($v);
    }
    $cmd .= ' 2>&1';
    $proc = proc_open($cmd, array(0 => array('pipe', 'r'), 1 => array('pipe', 'w')), $pipes);
    if (!is_resource($proc)) return array('ok' => false, 'error' => 'Python konnte nicht gestartet werden');
    fwrite($pipes[0], json_encode($secret));
    fclose($pipes[0]);
    $out = stream_get_contents($pipes[1]);
    fclose($pipes[1]);
    proc_close($proc);
    $lines = array_filter(explode("\n", trim((string)$out)));
    $res = json_decode((string)end($lines), true);
    return is_array($res) ? $res : array('ok' => false, 'error' => 'Ungültige Antwort: ' . substr((string)$out, 0, 500));
}

function st_daemon($what) {
    return trim((string)shell_exec('LBHOMEDIR=' . escapeshellarg(LBHOMEDIR) . ' bash ' . escapeshellarg(ST_SH) . ' ' . escapeshellarg($what) . ' 2>&1'));
}

// accounts of the config; older configs (single brand/country) become account "main"
function st_accounts($cfg) {
    if (!empty($cfg['accounts']) && is_array($cfg['accounts'])) return $cfg['accounts'];
    return array(array('id' => 'main', 'brand' => isset($cfg['brand']) ? $cfg['brand'] : 'MyPeugeot',
                       'country' => isset($cfg['country']) ? $cfg['country'] : 'AT', 'name' => 'Konto 1'));
}

// validated account id from a request (falls back to the first account)
// Accounts whose login Stellantis rejected (invalid_grant). Read straight from the token files
// (no Python start), so every tab can show it. Same file names as stellantis_core._acc_file().
function st_expired_logins($accs) {
    $out = array();
    foreach ($accs as $a) {
        $id = isset($a['id']) ? (string)$a['id'] : '';
        $f = LBPDATADIR . '/' . (($id === '' || $id === 'main') ? 'tokens.json'
                                 : 'tokens_' . preg_replace('/[^a-z0-9]/', '', strtolower($id)) . '.json');
        $t = json_decode((string)@file_get_contents($f), true);
        if (is_array($t) && !empty($t['oauth']['expired'])) {
            $a['expired_at'] = (int)$t['oauth']['expired'];
            $out[] = $a;
        }
    }
    return $out;
}

function st_account_id($cfg, $id) {
    foreach (st_accounts($cfg) as $a) if ($a['id'] === $id) return $id;
    $all = st_accounts($cfg);
    return $all[0]['id'];
}

function h($s) {
    return htmlspecialchars((string)$s, ENT_QUOTES, 'UTF-8');
}
