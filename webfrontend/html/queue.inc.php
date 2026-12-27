<?php
// Command queue of the daemon, shared by cmd.php (Loxone) and ajax.php (web UI). No Python start needed.
function st_commands() {
    return array('wakeup', 'lock', 'unlock', 'horn', 'lights', 'charge_start', 'charge_stop', 'charge_time',
                 'charge_limit_on', 'charge_limit_off', 'precond_start', 'precond_stop', 'set_charge_limit',
                 'charge_schedule_on', 'charge_schedule_off', 'battery_preheat_on', 'battery_preheat_off');
}

function st_queue_command($vin, $cmd, $param, $source) {
    $spool = LBPDATADIR . '/queue';
    if (!is_dir($spool)) @mkdir($spool, 0775, true);
    $file = sprintf('%s/%d_%s.json', $spool, round(microtime(true) * 1000), bin2hex(random_bytes(3)));
    // atomic: the daemon only picks up *.json, so write a temp file first and rename it
    $tmp = $file . '.tmp';
    $json = json_encode(array('vin' => $vin, 'cmd' => $cmd, 'param' => $param, 'source' => $source, 'ts' => time()));
    if (@file_put_contents($tmp, $json, LOCK_EX) === false) return false;
    return @rename($tmp, $file);
}
