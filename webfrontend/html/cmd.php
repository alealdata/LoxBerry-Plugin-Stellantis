<?php
// Unauthenticated command endpoint for Loxone virtual outputs.
// http://<loxberry>/plugins/stellantis/cmd.php?key=<cmd_key>&vin=<vehicle: VIN, id or name>&cmd=<command>[&param=HH:MM]
// Protected by the secret key shown in the plugin settings.
require_once "loxberry_system.php";
header('Content-Type: text/plain; charset=utf-8');

$cfg = json_decode(@file_get_contents(LBPCONFIGDIR . '/stellantis.json'), true);
$key = isset($_GET['key']) ? $_GET['key'] : '';
if (!is_array($cfg) || empty($cfg['cmd_key']) || !hash_equals($cfg['cmd_key'], $key)) {
    http_response_code(403);
    echo "forbidden";
    exit;
}
$allowed = array('wakeup', 'lock', 'unlock', 'horn', 'lights', 'charge_start', 'charge_stop', 'charge_time',
                 'charge_limit_on', 'charge_limit_off', 'precond_start', 'precond_stop', 'set_charge_limit');
$cmd = isset($_GET['cmd']) ? $_GET['cmd'] : '';
if (!in_array($cmd, $allowed)) {
    http_response_code(400);
    echo "unknown cmd";
    exit;
}
// VIN or friendly vehicle name (resolved by the daemon)
$vin = isset($_GET['vin']) ? substr(preg_replace('/[^A-Za-z0-9_\-]/', '', $_GET['vin']), 0, 40) : '';
$param = isset($_GET['param']) ? substr(preg_replace('/[^0-9:.]/', '', $_GET['param']), 0, 8) : null;

$spool = LBPDATADIR . '/queue';
if (!is_dir($spool)) mkdir($spool, 0775, true);
$file = sprintf('%s/%d_%s.json', $spool, round(microtime(true) * 1000), bin2hex(random_bytes(3)));
// atomic: the daemon only picks up *.json, so write a temp file first and rename it
$tmp = $file . '.tmp';
file_put_contents($tmp, json_encode(array('vin' => $vin, 'cmd' => $cmd, 'param' => $param,
                                          'source' => 'http', 'ts' => time())), LOCK_EX);
rename($tmp, $file);
echo "ok";
