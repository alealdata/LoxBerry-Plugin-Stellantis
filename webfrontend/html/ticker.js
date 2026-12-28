/* Ticker at the bottom of the page while a Stellantis server is offline (plugin tabs and app view).
   stTicker(state) with the content of state.json; it hides itself when everything works again. */
(function () {
    var bar = null, shown = '';
    function esc(t) { return String(t).replace(/[&<>"']/g, function (c) { return '&#' + c.charCodeAt(0) + ';'; }); }
    function when(ts) {
        var d = new Date(ts * 1000), p = function (n) { return ('0' + n).slice(-2); }, t = p(d.getHours()) + ':' + p(d.getMinutes()) + ' Uhr';
        return d.toDateString() === new Date().toDateString() ? t : p(d.getDate()) + '.' + p(d.getMonth() + 1) + '. ' + t;
    }
    function message(s) {
        if (!s || !s.ts || Date.now() / 1000 - s.ts > 1800) return '';          // old state: daemon not running
        var many = (s.accounts || []).length > 1, net = false, out = [];
        (s.accounts || []).forEach(function (a) {
            var sv = a.servers || {};
            ['login', 'api'].forEach(function (k) {
                var v = sv[k];
                if (!v || v.state !== 'offline') return;
                if (v.internet === false) { net = true; return; }
                out.push((many ? a.name + ': ' : '') + v.name + (v.code === '401' ? ' lehnt Zugänge ab' : ' nicht erreichbar') + ' seit ' + when(v.since) +
                         (/^\d+$/.test(v.code) ? ' (HTTP ' + v.code + ')' : ''));
            });
        });
        if (out.length) return 'Stellantis ist offline – ' + out.join(', ') +
            '   •   Fahrzeugdaten und Remote-Befehle können ausfallen   •   Bitte nicht neu anmelden, das Plugin macht von selbst weiter';
        return net ? 'Der LoxBerry hat keine Internetverbindung – Stellantis ist nicht erreichbar' : '';
    }
    window.stTicker = function (state) {
        var text = message(state);
        if (text === shown) return;
        shown = text;
        if (!text) { if (bar) { bar.remove(); bar = null; } document.body.style.paddingBottom = ''; return; }
        if (!bar) {
            var css = document.createElement('style');
            css.textContent = '#st-ticker{position:fixed;left:0;right:0;bottom:0;z-index:9000;height:36px;overflow:hidden;background:#b71c1c;color:#fff;' +
                'font:600 14px/36px sans-serif;text-shadow:none;box-shadow:0 -2px 8px rgba(0,0,0,.25)}' +
                '#st-ticker .run{display:inline-block;white-space:pre;animation:st-ticker linear infinite}' +
                '#st-ticker:hover .run{animation-play-state:paused}#st-ticker .run span{padding-right:90px}' +
                '@keyframes st-ticker{to{transform:translateX(-50%)}}' +
                '@media (prefers-reduced-motion:reduce){#st-ticker{height:auto;line-height:1.4;padding:8px 14px}' +
                '#st-ticker .run{animation:none;white-space:normal}#st-ticker .run span+span{display:none}}';
            if (!document.getElementById('st-ticker-css')) { css.id = 'st-ticker-css'; document.head.appendChild(css); }
            bar = document.createElement('div'); bar.id = 'st-ticker'; bar.setAttribute('role', 'status');
            document.body.appendChild(bar);
        }
        bar.innerHTML = '<div class="run"><span>' + esc(text) + '</span></div>';
        var run = bar.firstChild, one = run.firstChild.offsetWidth || 1000, n = Math.max(1, Math.ceil(window.screen.width / one)), h = '';
        for (var i = 0; i < 2 * n; i++) h += '<span' + (i ? ' aria-hidden="true"' : '') + '>' + esc(text) + '</span>';
        run.innerHTML = h;                                   // two equal halves: endless without a jump
        run.style.animationDuration = Math.round(one * n / 70) + 's';
        document.body.style.paddingBottom = '40px';
    };
})();
