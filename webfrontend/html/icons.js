/* Vehicle symbols for the map (own drawings, free to use).
   Each symbol is SVG content for a 64x64 viewBox, drawn in white on a coloured round badge. */
(function () {
  var W = '#fff', S = 'rgba(0,0,0,.28)';
  function wheels(x1, x2, y, r) {
    return '<circle cx="' + x1 + '" cy="' + y + '" r="' + r + '" fill="' + W + '"/><circle cx="' + x1 + '" cy="' + y + '" r="' + (r * 0.45) + '" fill="' + S + '"/>' +
           '<circle cx="' + x2 + '" cy="' + y + '" r="' + r + '" fill="' + W + '"/><circle cx="' + x2 + '" cy="' + y + '" r="' + (r * 0.45) + '" fill="' + S + '"/>';
  }
  var ICONS = {
    car: { label: 'Kleinwagen', svg:
      '<path fill="' + W + '" d="M9 41 13 31Q15 27 20 27H37Q41 27 44 30L49 35 53 36Q57 37 57 41V44Q57 46 55 46H9Q7 46 7 44V43Q7 41 9 41Z"/>' +
      '<path fill="' + S + '" d="M17 34 20 30H29V35H17ZM32 30H37Q39 30 41 32L44 35H32Z"/>' + wheels(19, 45, 46, 6) },
    sedan: { label: 'Limousine', svg:
      '<path fill="' + W + '" d="M6 41Q6 38 10 37L18 35 24 29Q26 27 30 27H38Q42 27 45 30L50 35 56 36Q59 37 59 40V44Q59 46 57 46H8Q6 46 6 44Z"/>' +
      '<path fill="' + S + '" d="M22 35 27 30H33V35ZM36 30H38Q41 30 43 32L46 35H36Z"/>' + wheels(18, 47, 46, 6) },
    suv: { label: 'SUV', svg:
      '<path fill="' + W + '" d="M8 40 11 27Q12 23 17 23H40Q44 23 47 27L52 33 55 34Q58 35 58 39V44Q58 46 56 46H8Q6 46 6 44V42Q6 40 8 40Z"/>' +
      '<path fill="' + S + '" d="M14 33 16 27H27V33ZM30 27H40Q43 27 45 30L47 33H30Z"/>' + wheels(19, 46, 46, 7) },
    van: { label: 'Transporter', svg:
      '<path fill="' + W + '" d="M7 21Q7 17 11 17H41Q45 17 48 21L56 31Q58 33 58 37V44Q58 46 56 46H9Q7 46 7 44Z"/>' +
      '<path fill="' + S + '" d="M41 22H43Q45 22 46 24L51 31H41ZM12 22H22V31H12ZM25 22H36V31H25Z"/>' + wheels(18, 46, 46, 6) },
    cargo: { label: 'Hochdachkombi / Kastenwagen', svg:
      // compact high-roof van: tall box body, short sloped bonnet, sliding door, side protection strip
      '<path fill="' + W + '" d="M5 44V22Q5 17 10 17H35Q38.5 17 40.5 20L46.5 28.5 53.5 30.5Q58.5 32 58.5 37V44Q58.5 46.5 56 46.5H7.5Q5 46.5 5 44Z"/>' +
      '<path fill="' + S + '" d="M35.5 20.5H37.5Q39 20.5 40 22L44.5 28.5H35.5Z"/>' +                       // front side window
      '<path fill="' + S + '" d="M33 20.5H34.2V44H33ZM12 21.5H31V23H12Z"/>' +                             // sliding door gap, roof edge
      '<path fill="' + S + '" d="M7 36.5H56.5V39H7Z"/>' +                                                  // protection strip
      '<path fill="' + S + '" d="M52 32.5 57 34V35.5H52Z"/>' +                                             // headlight
      '<rect x="38.5" y="31" width="4" height="1.6" rx=".8" fill="' + S + '"/>' +                         // mirror / handle
      wheels(17, 47, 46.5, 6.2) },
    sport: { label: 'Sportwagen', svg:
      '<path fill="' + W + '" d="M5 42Q5 39 9 38L20 35Q25 30 31 30H38Q43 30 48 34L55 36Q59 37 59 41V44Q59 46 57 46H7Q5 46 5 44Z"/>' +
      '<path fill="' + S + '" d="M24 35Q27 32 31 32H34V35ZM37 32H38Q41 32 44 35H37Z"/>' + wheels(17, 48, 46, 6) },
    ev: { label: 'Elektroauto', svg:
      '<path fill="' + W + '" d="M9 43 13 34Q15 30 20 30H37Q41 30 44 33L49 37 53 38Q57 39 57 43V46Q57 48 55 48H9Q7 48 7 46V45Q7 43 9 43Z"/>' +
      '<path fill="' + S + '" d="M17 37 20 33H29V38H17ZM32 33H37Q39 33 41 35L44 38H32Z"/>' + wheels(19, 45, 48, 5.5) +
      '<path fill="#ffd54a" d="M34 6 24 21H31L27 30 39 15H32L36 6Z"/>' },
    plug: { label: 'Ladestecker', svg:
      '<path fill="' + W + '" d="M24 8H28V18H24ZM36 8H40V18H36ZM18 18H46V28Q46 38 35 39V46Q35 52 29 52H26V48H29Q31 48 31 46V39Q18 38 18 28Z"/>' },
    pin: { label: 'Standortnadel', svg:
      '<path fill="' + W + '" d="M32 6Q46 6 46 20Q46 31 32 52Q18 31 18 20Q18 6 32 6Z"/><circle cx="32" cy="20" r="6" fill="' + S + '"/>' },
    home: { label: 'Haus / Garage', svg:
      '<path fill="' + W + '" d="M32 9 56 29H50V52H14V29H8Z"/><path fill="' + S + '" d="M21 36H43V52H21Z"/>' +
      '<path fill="' + W + '" d="M23 39H41V41H23ZM23 43H41V45H23ZM23 47H41V49H23Z"/>' },
    letter: { label: 'Anfangsbuchstabe des Namens', svg: null }
  };
  var COLORS = { parked: '#1f3a5f', charging: '#3f8f1f', moving: '#d9731a' };

  function letterSvg(name) {
    var c = String(name || '?').trim().charAt(0).toUpperCase() || '?';
    c = c.replace(/[&<>"]/g, '');
    return '<text x="32" y="42" text-anchor="middle" font-family="Arial,Helvetica,sans-serif" font-size="30" font-weight="bold" fill="' + W + '">' + c + '</text>';
  }

  /* HTML for a round badge: key = symbol, state = parked|charging|moving, size in px */
  function badge(key, state, size, name, color) {
    var ic = ICONS[key] || ICONS.car;
    var inner = key === 'letter' ? letterSvg(name) : ic.svg;
    var bg = color || COLORS[state] || COLORS.parked;
    size = size || 40;
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="' + size + '" height="' + size + '" style="display:block">' +
           '<circle cx="32" cy="32" r="30" fill="' + bg + '" stroke="#fff" stroke-width="4"/>' +
           '<g transform="translate(6.4 6.4) scale(0.8)">' + inner + '</g></svg>';
  }

  window.ST_ICONS = ICONS;
  window.ST_ICON_COLORS = COLORS;
  window.stIconBadge = badge;
})();
