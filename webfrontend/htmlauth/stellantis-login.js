// Stellantis Login - für die iPhone-App „Scriptable“ (kostenlos im App Store)
// LoxBerry-Plugin „Stellantis Vehicles“ von AlexAn – Anmeldung ohne Entwicklertools.
//
// Einmalig: in Scriptable mit „+“ ein neues Skript anlegen, diesen Text einfügen und das Skript
// genau „Stellantis Login“ nennen. Gestartet wird es vom Plugin (Knopf oder QR-Code im Tab Anmeldung).
//
// Ablauf: zeigt die offizielle Anmeldeseite der Marke, fängt danach die Weiterleitung an die
// Marken-App (z. B. mymopsdk://oauth2redirect/at?code=…) ab und öffnet damit die Plugin-Seite
// in Safari, die die Anmeldung abschließt. Das Skript speichert nichts und sieht dein Passwort
// nicht. Den Code gibt es nur an einen LoxBerry im Heimnetz weiter.

const IDP_HOSTS = ["idpcvs.peugeot.com", "idpcvs.citroen.com", "idpcvs.driveds.com",
                   "idpcvs.opel.com", "idpcvs.vauxhall.co.uk"];
const SCHEMES = ["mymap", "mymacsdk", "mymdssdk", "mymopsdk", "mymvxsdk"];

function parse(u) {
  const m = /^([a-z][a-z0-9+.\-]*):\/\/(\[[0-9a-f:.]+\]|[^\/?#:]+)(:\d+)?([^?#]*)(\?[^#]*)?/i.exec(u || "");
  return m ? { scheme: m[1].toLowerCase(), host: m[2].toLowerCase(), path: m[4] || "", query: m[5] || "" } : null;
}

function isHomeNetwork(host) {
  const h = host.replace(/^\[|\]$/g, "");
  const p = h.split(".");
  if (p.length === 4 && p.every(x => /^\d{1,3}$/.test(x))) {
    const a = +p[0], b = +p[1];
    return a === 10 || a === 127 || (a === 192 && b === 168) || (a === 172 && b >= 16 && b <= 31) || (a === 169 && b === 254);
  }
  if (h.includes(":")) return /^(fe80|fd|fc)/.test(h) || h === "::1";
  if (!h.includes(".")) return true;                                       // "loxberry"
  return [".local", ".lan", ".home", ".home.arpa", ".fritz.box", ".internal", ".localdomain"].some(s => h.endsWith(s));
}

async function message(text) {
  const a = new Alert();
  a.title = "Stellantis-Anmeldung";
  a.message = text;
  a.addAction("OK");
  await a.presentAlert();
}

async function main() {
  const q = args.queryParameters || {};
  const auth = parse(q.auth), back = parse(q.back);
  if (!auth || !back) {
    return message("Dieses Skript wird vom LoxBerry-Plugin „Stellantis Vehicles“ gestartet: Tab Anmeldung → „Mit dem iPhone anmelden“.");
  }
  const redirect = decodeURIComponent((/[?&]redirect_uri=([^&]+)/.exec(auth.query) || [])[1] || "");
  const scheme = (redirect.split(":")[0] || "").toLowerCase();
  if (auth.scheme !== "https" || !IDP_HOSTS.includes(auth.host) || auth.path !== "/am/oauth2/authorize" || !SCHEMES.includes(scheme)) {
    return message("Das ist keine Anmeldeseite von Stellantis – abgebrochen.");
  }
  if (!/^https?$/.test(back.scheme) || !/\/index\.php$/.test(back.path) || !/[?&]tab=login(&|$)/.test(back.query) || /stlogin=/.test(back.query)) {
    return message("Ungültige Rücksprung-Adresse zum Plugin – abgebrochen.");
  }
  if (!isHomeNetwork(back.host)) {
    return message("Der Code würde an „" + back.host + "“ gehen – das ist keine Adresse im Heimnetz. Aus Sicherheitsgründen abgebrochen.");
  }

  let done = false;
  const wv = new WebView();
  wv.shouldAllowRequest = req => {
    const url = (req && req.url) || "";
    if (url.toLowerCase().startsWith(scheme + ":")) {      // the redirect to the brand app: carries the code
      if (!done && /[?&]code=/.test(url)) {
        done = true;
        Safari.open(q.back + "&stlogin=" + encodeURIComponent(url));
      }
      return false;
    }
    return true;
  };
  try {
    await wv.loadURL(q.auth);
  } catch (e) {
    // a blocked redirect may end the loading with an error - that is fine
  }
  if (!done) await wv.present(true);                    // the user logs in; closes the view when finished
  if (!done) await message("Keine Anmeldung erhalten. Bitte im Plugin erneut auf „Mit dem iPhone anmelden“ tippen.");
}

await main();
Script.complete();
