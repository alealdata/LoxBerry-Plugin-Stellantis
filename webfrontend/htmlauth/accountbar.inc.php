<?php
// Account selector for the login and remote tabs ($accs, $acc, $tab, $brandLabel from index.php).
// $accState is always filled; the bar itself is skipped when $noAccBar is set (login tab shows the account table instead).
$accInfo = st_r('accounts', $acc);
$accState = array();
foreach ((isset($accInfo['accounts']) ? $accInfo['accounts'] : array()) as $ai) $accState[$ai['id']] = $ai;
if (empty($noAccBar)):
?>
<div class="st-card st-accbar">
<b>Konto:</b>
<?php foreach ($accs as $a_):
    $s_ = isset($accState[$a_['id']]) ? $accState[$a_['id']] : array();
    $badge = !empty($s_['logged_in']) ? '<span class="st-ok" title="angemeldet">●</span>'
           : (!empty($s_['login_expired']) ? '<span class="st-err" title="Anmeldung abgelaufen">● abgelaufen</span>'
                                           : '<span class="st-err" title="nicht angemeldet">●</span>');
?>
<a data-ajax="false" class="st-btn<?=$a_['id'] === $acc ? ' st-acc-cur' : ''?>" href="index.php?tab=<?=h($tab)?>&amp;acc=<?=h($a_['id'])?>">
<?=$badge?> <?=h(isset($a_['name']) ? $a_['name'] : $a_['id'])?> <span class="st-muted">(<?=h($brandLabel($a_['brand']))?> <?=h($a_['country'])?>)</span></a>
<?php endforeach; ?>
<?php if (count($accs) > 1): ?><span class="st-muted">– die Aktionen auf dieser Seite gelten für das ausgewählte Konto.</span><?php endif; ?>
</div>
<?php endif; ?>
<style>.st-acc-cur{background:#6dac20!important;color:#fff!important}.st-acc-cur .st-muted{color:#eee}</style>
