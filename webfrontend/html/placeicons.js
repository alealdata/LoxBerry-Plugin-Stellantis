/* Symbols for saved places on the maps (own drawings, free to use).
   Each symbol is SVG content for a 64x64 viewBox, drawn in white on a coloured round badge
   (same style as the vehicle symbols in icons.js). */
(function () {
  var W = '#fff', S = 'rgba(0,0,0,.28)';
  function st(d, w) { return '<path fill="none" stroke="' + W + '" stroke-width="' + (w || 4) + '" stroke-linecap="round" stroke-linejoin="round" d="' + d + '"/>'; }
  function txt(t, size) {
    return '<text x="32" y="' + (32 + size * 0.36) + '" text-anchor="middle" font-family="Arial,Helvetica,sans-serif" font-size="' + size +
           '" font-weight="bold" fill="' + W + '">' + t + '</text>';
  }
  var ICONS = {
    home: { label: 'Zuhause', color: '#1f3a5f', svg:
      '<path fill="' + W + '" d="M32 8 57 29H50V54H14V29H7Z"/><path fill="' + S + '" d="M26 38H38V54H26Z"/>' },
    work: { label: 'Arbeit / Büro', color: '#8e24aa', svg:
      '<path fill="' + W + '" d="M25 13H39Q43 13 43 17V21H39V17H25V21H21V17Q21 13 25 13Z"/>' +
      '<rect x="8" y="21" width="48" height="31" rx="4" fill="' + W + '"/><rect x="8" y="33" width="48" height="3" fill="' + S + '"/>' +
      '<rect x="28" y="30" width="8" height="9" rx="1.5" fill="' + S + '"/>' },
    office: { label: 'Firmengebäude', color: '#5e35b1', svg:
      '<path fill="' + W + '" d="M14 56V10H40V22H52V56Z"/>' +
      '<path fill="' + S + '" d="M19 15H24V20H19ZM29 15H34V20H29ZM19 25H24V30H19ZM29 25H34V30H29ZM19 35H24V40H19ZM29 35H34V40H29ZM44 28H48V33H44ZM44 37H48V42H44ZM24 46H31V56H24Z"/>' },
    factory: { label: 'Werk / Betrieb', color: '#6d4c41', svg:
      '<path fill="' + W + '" d="M6 54V30L18 22V30L30 22V30L42 22V10H50V54Z"/>' +
      '<path fill="' + S + '" d="M12 38H18V44H12ZM24 38H30V44H24ZM36 38H42V44H36Z"/>' },
    energy: { label: 'Energie / Strom', color: '#f9a825', svg:
      '<path fill="' + W + '" d="M37 4 13 36H29L24 60 51 26H35Z"/>' },
    grid: { label: 'Stromnetz / Umspannwerk', color: '#ef6c00', svg:
      st('M32 6 21 58M32 6 43 58M15 18H49M11 30H53M25 18 39 30M39 18 25 30M24 42H40M26 30 38 42M38 30 26 42', 3) +
      st('M15 18V23M49 18V23M11 30V35M53 30V35', 3) },
    hospital: { label: 'Krankenhaus', color: '#d32f2f', svg:
      '<path fill="' + W + '" d="M26 9H38V26H55V38H38V55H26V38H9V26H26Z"/>' },
    clinic: { label: 'Arzt / Ambulanz (H)', color: '#c62828', svg: txt('H', 42) },
    pharmacy: { label: 'Apotheke', color: '#2e7d32', svg:
      '<rect x="10" y="10" width="44" height="44" rx="10" fill="none" stroke="' + W + '" stroke-width="4"/>' +
      '<path fill="' + W + '" d="M28 18H36V28H46V36H36V46H28V36H18V28H28Z"/>' },
    charging: { label: 'Ladestation', color: '#3f8f1f', svg:
      '<path fill="' + W + '" d="M15 9H35Q38 9 38 12V54H12V12Q12 9 15 9Z"/><rect x="16" y="14" width="18" height="11" rx="1.5" fill="' + S + '"/>' +
      '<path fill="' + S + '" d="M27 29 19 41H24.5L22 50 31 38H25.5L28 29Z"/>' + st('M38 26H43Q46 26 46 29V45Q46 49 49.5 49Q53 49 53 45V24L49 18', 3.5) },
    fuel: { label: 'Tankstelle', color: '#455a64', svg:
      '<path fill="' + W + '" d="M15 9H33Q37 9 37 13V55H11V13Q11 9 15 9Z"/><rect x="15" y="14" width="18" height="12" rx="1.5" fill="' + S + '"/>' +
      st('M37 30H41Q44 30 44 33V45Q44 49 47.5 49Q51 49 51 45V24L46 17', 3.5) },
    shopping: { label: 'Einkaufen', color: '#d9731a', svg:
      '<path fill="' + W + '" d="M17 21H54L48 40H22Z"/>' + st('M5 13H13L21 42H48', 4) +
      '<circle cx="24" cy="50" r="4.5" fill="' + W + '"/><circle cx="45" cy="50" r="4.5" fill="' + W + '"/>' },
    grocery: { label: 'Lebensmittel', color: '#7cb342', svg:
      '<path fill="' + W + '" d="M32 22Q24 16 17 20Q9 25 11 37Q13 50 22 55Q26 57 32 54Q38 57 42 55Q51 50 53 37Q55 25 47 20Q40 16 32 22Z"/>' +
      '<path fill="' + W + '" d="M31 21Q30 12 38 7Q40 15 31 21Z"/>' },
    bag: { label: 'Geschäft', color: '#ad1457', svg:
      '<path fill="' + W + '" d="M13 24H51L48 56H16Z"/>' + st('M24 28V20Q24 11 32 11Q40 11 40 20V28', 3.5) },
    restaurant: { label: 'Restaurant / Café', color: '#e64a19', svg:
      '<path fill="' + W + '" d="M17 7H20V22H22V7H25V22H27V7H30V24Q30 29 26 30V57H21V30Q17 29 17 24ZM41 7Q49 9 49 26V33H45V57H40V7Z"/>' },
    school: { label: 'Schule / Kindergarten', color: '#3949ab', svg:
      '<path fill="' + W + '" d="M32 11 3 26 32 40 55 29V43H59V26Z"/><path fill="' + W + '" d="M15 34V45Q15 52 32 52Q49 52 49 45V34L32 43Z"/>' },
    family: { label: 'Familie / Freunde', color: '#c2185b', svg:
      '<circle cx="23" cy="17" r="8" fill="' + W + '"/><circle cx="44" cy="22" r="6.5" fill="' + W + '"/>' +
      '<path fill="' + W + '" d="M8 54Q8 30 23 30Q38 30 38 54ZM33 54Q34 34 44 34Q56 34 56 54Z"/>' },
    heart: { label: 'Herz / Favorit', color: '#e91e63', svg:
      '<path fill="' + W + '" d="M32 55 10 33Q2 24 8 15Q14 8 22 10Q28 12 32 19Q36 12 42 10Q50 8 56 15Q62 24 54 33Z"/>' },
    parking: { label: 'Parkplatz', color: '#1565c0', svg: txt('P', 44) },
    workshop: { label: 'Werkstatt', color: '#546e7a', svg:
      '<path fill="' + W + '" d="M45 6Q36 6 33 14Q31 19 33 24L9 48Q7 51 9.5 54Q12 57 15 55L39 31Q44 33 49 31Q57 27 57 18L49 26 42 24 40 17 48 9Q47 7 45 6Z"/>' },
    train: { label: 'Bahnhof', color: '#00838f', svg:
      '<rect x="16" y="7" width="32" height="39" rx="8" fill="' + W + '"/><rect x="21" y="13" width="22" height="12" rx="2" fill="' + S + '"/>' +
      '<circle cx="24" cy="36" r="3" fill="' + S + '"/><circle cx="40" cy="36" r="3" fill="' + S + '"/>' +
      '<path fill="' + W + '" d="M21 46H27L21 57H15ZM37 46H43L49 57H43Z"/>' },
    sport: { label: 'Sport / Freizeit', color: '#00897b', svg:
      '<path fill="' + W + '" d="M4 26H10V38H4ZM12 19H20V45H12ZM44 19H52V45H44ZM54 26H60V38H54ZM20 29H44V35H20Z"/>' },
    star: { label: 'Stern', color: '#fbc02d', svg:
      '<path fill="' + W + '" d="M32 5 40 23 59 25 45 38 49 57 32 47 15 57 19 38 5 25 24 23Z"/>' },
    pin: { label: 'Standortnadel', color: '#546e7a', svg:
      '<path fill="' + W + '" d="M32 5Q47 5 47 20Q47 32 32 56Q17 32 17 20Q17 5 32 5Z"/><circle cx="32" cy="20" r="6.5" fill="' + S + '"/>' },
    letter: { label: 'Anfangsbuchstabe des Namens', color: '#37474f', svg: null }
  };
  // default symbol per place type (until a symbol is chosen)
  var BY_TYPE = { home: 'home', work: 'work', charging: 'charging', shopping: 'shopping', family: 'family', other: 'pin' };

  function letterSvg(name) {
    var c = String(name || '?').trim().charAt(0).toUpperCase() || '?';
    return txt(c.replace(/[&<>"']/g, ''), 34);
  }
  function iconKey(p) { return (p && p.icon && ICONS[p.icon]) ? p.icon : (BY_TYPE[p && p.type] || 'pin'); }
  function iconColor(p) {
    return (p && /^#[0-9a-fA-F]{6}$/.test(p.color || '')) ? p.color : ICONS[iconKey(p)].color;
  }
  /* SVG badge for a place {icon, color, type, name}; size in px */
  function badge(p, size) {
    var key = iconKey(p), inner = key === 'letter' ? letterSvg(p && p.name) : ICONS[key].svg;
    size = size || 32;
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="' + size + '" height="' + size + '" style="display:block">' +
           '<circle cx="32" cy="32" r="30" fill="' + iconColor(p) + '" stroke="#fff" stroke-width="4"/>' +
           '<g transform="translate(9.6 9.6) scale(0.7)">' + inner + '</g></svg>';
  }
  /* HTML for a Leaflet divIcon: own image (icon_url) or the drawn badge */
  function markerHtml(p, size) {
    size = size || 32;
    if (p && p.icon_url) {
      var u = String(p.icon_url).replace(/["<>]/g, '');
      return '<div style="width:' + size + 'px;height:' + size + 'px;border-radius:50%;border:3px solid ' + iconColor(p) +
             ';background:#fff;overflow:hidden;box-shadow:0 1px 5px rgba(0,0,0,.45);display:flex;align-items:center;justify-content:center;box-sizing:border-box">' +
             '<img src="' + u + '" alt="" style="max-width:' + (size - 8) + 'px;max-height:' + (size - 8) + 'px"></div>';
    }
    return '<div style="filter:drop-shadow(0 1px 3px rgba(0,0,0,.45))">' + badge(p, size) + '</div>';
  }

  window.ST_PLACE_ICONS = ICONS;
  window.ST_PLACE_ICON_BY_TYPE = BY_TYPE;
  window.stPlaceIconKey = iconKey;
  window.stPlaceColor = iconColor;
  window.stPlaceBadge = badge;
  window.stPlaceMarkerHtml = markerHtml;
})();
