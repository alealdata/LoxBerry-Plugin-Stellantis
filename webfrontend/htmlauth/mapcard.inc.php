<?php
// Links (modern view, values page, map), included in the vehicles and Loxone tabs ($mapUrl from index.php)
$valuesUrl = str_replace('/map.php?', '/values.php?', $mapUrl);
$appUrl = preg_replace('#/plugins/[^/]+/map\.php\?.*$#', '/admin/plugins/' . basename(LBPHTMLDIR) . '/app.php', $mapUrl);
$stLink = function ($label, $url, $note, $cls = '') {
    return '<tr><td><b>' . $label . '</b><br><span class="st-muted">' . $note . '</span></td>' .
           '<td style="word-break:break-all"><a href="' . h($url) . '" target="_blank" data-ajax="false"' . ($cls ? ' class="' . $cls . '"' : '') . '>' . h($url) . '</a></td>' .
           '<td style="white-space:nowrap"><span class="st-btn" data-copy="' . h($url) . '" onclick="stCopy(this)">📋 Link kopieren</span></td></tr>';
};
?>
<table class="st-t">
<?=$stLink('Moderne Fahrzeug-Ansicht', $appUrl, 'Bedienung am PC – mit LoxBerry-Login')?>
<?=$stLink('Alle Werte &amp; Einstellungen', $valuesUrl, 'ohne Login, nur lesen (Lese-Schlüssel)')?>
<?=$stLink('Karte', $mapUrl, 'ohne Login, nur lesen (Lese-Schlüssel)', 'map-url')?>
</table>
<?php if (!empty($vehIds) && count($vehIds) > 1): ?>
<p>Nur ein Fahrzeug:
<?php foreach ($vehIds as $v_): $mu = $mapUrl . '&vin=' . rawurlencode($v_['id']); $vu = $valuesUrl . '&vin=' . rawurlencode($v_['id']); ?>
<a class="st-btn" href="<?=h($mu)?>" target="_blank">Karte <?=h($v_['name'])?></a><span class="st-btn" data-copy="<?=h($mu)?>" onclick="stCopy(this)" title="Link kopieren">📋</span>
<a class="st-btn" href="<?=h($vu)?>" target="_blank">Werte <?=h($v_['name'])?></a><span class="st-btn" data-copy="<?=h($vu)?>" onclick="stCopy(this)" title="Link kopieren">📋</span>
<?php endforeach; ?>
</p>
<?php endif; ?>
<p class="st-muted">Werteseite: <code>&amp;vin=&lt;Fahrzeug&gt;</code> (nur ein Fahrzeug – VIN, Kennung oder Name, z. B. <code>&amp;vin=<?=isset($vehEx) ? $vehEx : 'e-208'?></code>),
<code>&amp;refresh=30</code> (Sekunden, 0 = aus), <code>&amp;json=1</code> (alle Werte und Einstellungen als JSON).
Karte: <code>&amp;vin=&lt;Fahrzeug&gt;</code>, <code>&amp;zoom=16</code>, <code>&amp;refresh=30</code>, <code>&amp;follow=0</code>, <code>&amp;json=1</code>.<br>
Werteseite und Karte: Der Lese-Schlüssel ist getrennt vom Befehlsschlüssel – mit diesen Links kann niemand das Fahrzeug steuern oder Einstellungen ändern,
Schlüssel und Zugangsdaten werden nie angezeigt, aber jeder mit dem Link sieht Standort und Fahrzeugwerte.
Die moderne Ansicht fragt immer nach dem LoxBerry-Login.</p>
<button class="st-btn" onclick="if(confirm('Neuen Lese-Schlüssel erzeugen? Karten- und Werte-Link funktionieren dann nicht mehr.')) api('newmapkey',{},function(r){ if(r.ok) location.reload(); })">Neuen Lese-Schlüssel</button>
<script>
// copy a link; navigator.clipboard needs HTTPS - on http://loxberry the textarea fallback is used
function stCopy(el) {
    var url = el.getAttribute('data-copy');
    var done = function () {
        var old = el.innerHTML; el.innerHTML = '✔ kopiert';
        setTimeout(function () { el.innerHTML = old; }, 1500);
        if (window.showMsg) showMsg(true, 'Link kopiert: ' + url);
    };
    var fallback = function () {
        var t = document.createElement('textarea');
        t.value = url; t.setAttribute('readonly', ''); t.style.position = 'fixed'; t.style.left = '-9999px';
        document.body.appendChild(t); t.select();
        var ok = false;
        try { ok = document.execCommand('copy'); } catch (e) {}
        document.body.removeChild(t);
        if (ok) done(); else window.prompt('Link kopieren (Strg+C):', url);
    };
    if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(url).then(done, fallback);
    else fallback();
}
</script>
