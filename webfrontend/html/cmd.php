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
require_once __DIR__ . '/queue.inc.php';
$cmd = isset($_GET['cmd']) ? $_GET['cmd'] : '';
if (!in_array($cmd, st_commands(), true)) {
    http_response_code(400);
    echo "unknown cmd";
    exit;
}
// VIN or friendly vehicle name (resolved by the daemon)
$vin = isset($_GET['vin']) ? substr(preg_replace('/[^A-Za-z0-9_\-]/', '', $_GET['vin']), 0, 40) : '';
$param = isset($_GET['param']) ? substr(preg_replace('/[^0-9:.]/', '', $_GET['param']), 0, 8) : null;

if (!st_queue_command($vin, $cmd, $param, 'http')) {
    http_response_code(500);
    echo "queue not writable";
    exit;
}
echo "ok";
