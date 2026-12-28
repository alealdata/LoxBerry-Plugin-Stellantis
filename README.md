# LoxBerry-Plugin „Stellantis Vehicles“

Bindet Fahrzeuge der Stellantis-Apps **MyPeugeot, MyCitroën, MyDS, MyOpel und MyVauxhall**, der Uconnect-Marken
**Fiat, Jeep, Alfa Romeo, Maserati, Chrysler, Dodge, Ram** sowie von **Leapmotor** in LoxBerry/Loxone ein.
Funktionsumfang und API-Logik orientieren sich an der Home-Assistant-Integration
[homeassistant-stellantis-vehicles](https://github.com/andreadegiovine/homeassistant-stellantis-vehicles) (MIT).

## Funktionen

- Anmeldung wie in der HA-Integration, ausschließlich manuell und so einfach wie möglich: „Anmeldeseite öffnen“,
  im neuen Tab F12 → Reiter Netzwerk, anmelden, beim roten Eintrag `at?code=…` „URL kopieren“ und einfügen –
  die Anmeldung startet automatisch.
  Am einfachsten mit dem **iPhone** und der kostenlosen App **Scriptable**: einmalig das Skript „Stellantis Login“
  aus dem Plugin einfügen, dann im Tab Anmeldung Knopf bzw. QR-Code – das Skript fängt den Code ab und übergibt ihn
  ans Plugin (QR-Code benötigt `python3-qrcode`).
  Das Passwort sieht und speichert das Plugin nie
- Zyklische Abfrage der connectedcar-v4-API (Standard: 60 s): Akku, Reichweite, Ladestatus, Kabel, Laderate, Restladezeit,
  Kapazität/SoH, Tank, Verbrauch, km-Stand, Türen/Verriegelung, Gurte, Klimatisierung, Zündung, Alarm, Position, Wartung …
- Adresse aus der GPS-Position (Reverse-Geocoding über OpenStreetMap/Nominatim oder eigenen Server):
  `address_postcode`, `address_city`, `address_street`, `address_housenumber` (falls verfügbar) und `address`
  (komplett im Format „PLZ Ort, Straße Hausnummer“).
  Nur bei Bewegung ab 25 m, max. 1 Anfrage/s, abschaltbar
- Werteseite mit allen Fahrzeugwerten, Status, letzten Befehlen und Einstellungen (ohne Schlüssel/Zugangsdaten),
  per HTTP-Link ohne LoxBerry-Login: `http://<loxberry>/plugins/stellantis/values.php?key=<lese_schlüssel>` (auch als JSON)
- Orte (Tab „Orte“): Zuhause, Arbeit, Ladestandort, Einkauf … mit Radius auf der Karte anlegen. Ausgabe von `place`,
  `place_type`, `place_code`, `at_home`, `at_work`, `at_charging`, `distance_home_km`, `place_since_lox`.
  Wiederkehrende Parkplätze (ab 10 Min., mind. 3 Besuche) werden lokal gelernt und als Orte vorgeschlagen,
  der Typ aus Übernachtungen, Werktagsaufenthalten und Ladevorgängen
- Kartensymbol pro Fahrzeug wählbar (Kleinwagen, Limousine, SUV, Transporter, Hochdachkombi/Kastenwagen, Sportwagen, Elektroauto, Ladestecker,
  Standortnadel, Haus, Anfangsbuchstabe; eigene Zeichnungen) mit eigener Farbe, oder ein eigenes Bild per URL
- Karte mit dem Fahrzeugstandort (OpenStreetMap), per HTTP-Link ohne LoxBerry-Login abrufbar und durch einen
  eigenen Kartenschlüssel geschützt: `http://<loxberry>/plugins/stellantis/map.php?key=<map_key>`
  (Link steht im Plugin unter „Fahrzeuge“ und „Loxone“, z. B. für den Webpage-Baustein der Loxone-App)
- UDP: Zahlenwerte direkt an den Miniserver (`<topic>/<Fahrzeug>/<wert>=<zahl>`), Befehle per UDP empfangen
  (`<Fahrzeug> lock`, nur von erlaubten Absendern, Standard: Miniserver-IP)
- UDP-Portprüfung (Einstellungen → UDP): findet einen freien Port und warnt vor doppelt belegten – geprüft werden Miniserver,
  MQTT Gateway, die anderen installierten Plugins, offene Ports am LoxBerry und die UDP-Eingänge im Loxone-Projekt auf dem
  Miniserver (nur lesend, braucht einen Miniserver-Benutzer mit Vollzugriff); „Alle Werte jetzt senden“ zum Testen
- Serverstatus und Verbrauch: zeigt, ob die Stellantis-Server online sind (`stellantis/daemon/server_online`, MQTT und UDP),
  und zählt Remote-Befehle, Aufwecken, OTP-Codes und Abfragen mit. OTP-Codes werden bei Serverstörungen nicht mehr verbraucht;
  Sparmodus für weniger Abfragen beim Parken
- Meldung per LoxBerry-Benachrichtigung/E-Mail, wenn Stellantis offline und wieder verfügbar ist (einstellbar, ab 15 min Ausfall),
  dazu ein Lauftext unten in der Plugin-Oberfläche und ein Störungsverlauf mit Verfügbarkeit (Tab Log)
- Einrichtungs-Check (Tab Fahrzeuge): zeigt, was funktioniert und was noch fehlt, mit Link zur Lösung
- Alter der Daten (`data_age_min`, MQTT und UDP), damit Loxone bei einer Störung nicht mit alten Werten arbeitet
- Klimatisierungs- und Ladebefehle werden nach einer Störung nachgeholt (max. 30 min, einstellbar; nie Entriegeln, Hupe, Licht)
- Diagnosepaket ohne persönliche Daten (Tab Log)
- Friendly Name pro Fahrzeug (Einstellungen → Fahrzeuge); optional statt der VIN in MQTT-Topics, UDP und
  Loxone-Eingängen (`stellantis/e-208/battery`). Befehle akzeptieren VIN und Name; alte Topics werden beim Umstellen gelöscht
- Meldung bei abgelaufener Anmeldung: LoxBerry-Benachrichtigung (auch per E-Mail, wenn dort eingerichtet) und der Wert
  `stellantis/daemon/login_expired` (0/1) per MQTT und UDP, z. B. für eine Push-Nachricht aus Loxone
- MQTT abschaltbar (Einstellungen → „MQTT aktivieren“)
- Texte (Adresse, Ladestatus, Befehlsergebnis …) optional direkt per HTTP an virtuelle Texteingänge des Miniservers
- Loxone-Vorlagen zum Download (Tab „Loxone“): virtueller UDP-Eingang (Plugin-UDP und MQTT Gateway im UDP-Modus),
  Liste der virtuellen Eingänge für das MQTT Gateway im HTTP-Modus, Liste der virtuellen Texteingänge,
  virtuelle Ausgänge für Befehle per HTTP, UDP und MQTT (über das MQTT Gateway)
- Ausgabe aller Werte per MQTT (`stellantis/<Fahrzeug>/<wert>`, retained; `<Fahrzeug>` = VIN oder – mit „Namen statt VIN“ – die Kennung aus dem Fahrzeugnamen) an das LoxBerry MQTT Gateway → Loxone
- Remote-Befehle über den Stellantis-MQTT-Broker (Aktivierung per SMS-Code + App-PIN):
  aufwecken, ver-/entriegeln, Hupe, Licht, Laden start/stop, verzögerte Ladezeit, Ladelimit (Partial/Full), Klimatisierung an/aus
- Automatischer Ladestopp bei einstellbarem Akkustand (wie das Ladelimit der HA-Integration)
- Live-Events vom Stellantis-Broker (Ladestatus, Türen, Klimatisierung)
- Befehle aus Loxone über virtuellen HTTP-Ausgang (`cmd.php`, mit geheimem Schlüssel) oder über MQTT

## Fahrtenbuch

Tab „Fahrtenbuch“: Fahrten werden automatisch erkannt (Bewegung, Zündung, Geschwindigkeit, Positions- oder
km-Stand-Änderung) und nach einstellbarer Standzeit abgeschlossen. Während einer Fahrt wird der Standort im
einstellbaren Intervall (30–600 s) erfasst und als Strecke gespeichert. Pro Fahrt: Start/Ende, Adressen, Orte,
km-Stand, Strecke, Dauer, Ø-Geschwindigkeit, Akku/Tank, Zweck (Privat/Dienstlich/Arbeitsweg) und Notiz.
Anzeige auf der Karte, Filter nach Zeitraum und Fahrzeug, Download als Excel-Datei (.xlsx) für den gewählten Zeitraum.
Routenkarte mit eigenem Zeitraum (Datum + Uhrzeit, Schnellwahl heute/gestern/7 Tage/wie Tabelle): alle gefahrenen
Strecken farbig, laufende Fahrt live (rot, optional alle 30 s aktualisiert), Legende mit Zoom auf einzelne Routen.

**Ladungen:** Darunter steht jede Ladung mit Ort, Akkustand, kWh, Leistung und Dauer. Die kWh sind die Energie im Akku,
ohne Ladeverluste. Werte für Loxone: `last_charge_kwh`, `last_charge_percent`, `last_charge_min`, `last_charge_kw`,
`last_charge_km`, `last_charge_end_lox`.

Fahrten: Werte für Loxone: `trip_active`, `last_trip_km`, `last_trip_min`, `last_trip_end_lox`.

## Mehrere Konten / Marken

Unter „Anmeldung“ → Abschnitt „1. Konto (Marken-App) festlegen“ lassen sich bis zu 10 Konten anlegen (z. B. MyOpel AT und MyPeugeot DE).
Jedes Konto hat eigene Anmeldung, eigenes Remote-Gerät (SMS/PIN), eigene gespeicherte Zugangsdaten und eine eigene
Verbindung zum Stellantis-MQTT. Alle Fahrzeuge aller Konten erscheinen gemeinsam in Fahrzeug-Tab, MQTT, UDP, Karte,
Werteseite und Vorlagen; Befehle laufen automatisch über das Konto des Fahrzeugs. Fällt ein Konto aus, laufen die anderen weiter.
Bestehende Installationen werden automatisch zum ersten Konto – keine neue Anmeldung nötig.

## Fiat, Jeep, Alfa Romeo … und Leapmotor

Wie in der HA-Integration melden sich diese Konten mit **E-Mail, Passwort und optional der PIN der App** an
(Tab Anmeldung, nach Wahl von Marke und Region). Die Zugangsdaten werden auf dem LoxBerry gespeichert (Datei 0600, im Voll-Backup).
Uconnect wird alle 5 min, Leapmotor alle 2 min abgefragt; Remote-Befehle brauchen nur die PIN, keine SMS.
Leapmotor (außer T03): Ladelimit 15–100 %, Startzeit und Ladeplan ein/aus im Fahrzeug; alle Modelle: Akku vorheizen.
Leapmotor lädt bei der ersten Anmeldung das App-Zertifikat von `markoceri/leapmotor-certs` und braucht `python3-cryptography`.
Eine abgelehnte Anmeldung wird nicht wiederholt, bis neue Daten eingegeben werden.

## ABRP

Pro Fahrzeug unter Einstellungen → Fahrzeuge: ABRP anhaken und das Token (36 Zeichen) aus der ABRP-App eintragen.
Das Plugin sendet bei jeder Abfrage Ladestand, Laden/DC, Position, Tempo, Außentemperatur, km-Stand, Reichweite und SoH.

## Backup

Einstellungen → „Backup“: Download als ZIP – „Einstellungen“ (ohne Anmeldedaten) oder „Vollständig“ (inkl. Anmeldungen,
Remote-Geräte, gespeicherte Zugangsdaten, gelernte Orte). Wiederherstellen per Upload (alles oder nur Einstellungen).
Zusätzlich entsteht täglich automatisch ein Einstellungs-Backup im Plugin-Datenordner (die letzten 14 bleiben erhalten).

## Abgleich mit der Home-Assistant-Integration (HA-Sync)

Einmal täglich (oder per Knopf unter Einstellungen) prüft das Plugin das neueste Release von
`andreadegiovine/homeassistant-stellantis-vehicles` auf GitHub (wahlweise inkl. Beta) und übernimmt:

- `configs.json` – Marken, Länder, OAuth-URLs, Client-IDs/-Secrets (ersetzt die eingebaute Tabelle)
- das OTP-Modul für Remote-Befehle (bei Fehlern bleibt das alte aktiv)
- geänderte Konstanten aus `const.py`: API-Basis-URL, API-Pfade, MQTT-Server/-Port/-Benutzer/-Topics, Login-Dienst

Alles wird vor der Übernahme geprüft; danach startet der Daemon neu. Beide Dateilayouts der Integration
(bis 2026.10.x und ab 2026.11 mit `client/psa/`) werden unterstützt. Code-Änderungen der Integration
(neue Funktionen, geänderte Abläufe) können so nicht übernommen werden – dafür ist ein Plugin-Update nötig.

## Abfragebeschränkungen

Stellantis begrenzt Anfragen pro Tag und pro Sekunde (HTTP 429). Das Plugin hält mind. 1 s Abstand, ein Tagesbudget
pro Konto (Standard 3000, Intervall passt sich an), pausiert bei 429 gemäß Retry-After/Reset-Header (sonst 15 min bis 2 h),
begrenzt Token-Erneuerungen (6/30 min), Aufwecken (6/20 min) und OTP (6/Tag) und toleriert 3 leere Antworten.
An MQTT/UDP gehen nur geänderte Werte (vollständig alle 15 bzw. 5 min).

## Dokumentation

Im Plugin: Kurzhilfe über das **?** rechts oben (`templates/de/help.html`), ausführliche Dokumentation unter
`webfrontend/htmlauth/doku.html` (Link in der Kurzhilfe und unten auf jeder Plugin-Seite) – mit einer
Schritt-für-Schritt-Anleitung zur manuellen Anmeldung über die Browser-Entwicklertools (F12).

## Installation

1. ZIP aus `dist/` im LoxBerry unter *Plugin-Verwaltung* installieren (LoxBerry 3.x/4.x, MQTT Gateway muss installiert sein).
   Abhängigkeiten (`python3-requests`, `python3-paho-mqtt`, `python3-pycryptodome`) werden per apt installiert.
2. **Einstellungen**: Marke und Land wählen, speichern.
3. **Anmeldung**: „Anmeldeseite öffnen“ → im neuen Tab zuerst F12 → Reiter Netzwerk, dann anmelden →
   roten Eintrag `at?code=…` → Rechtsklick → Kopieren → URL kopieren → ins Plugin einfügen.
   Oder mit dem iPhone über Scriptable (siehe oben).
4. Optional **Remote-Befehle**: SMS anfordern, SMS-Code + App-PIN eingeben → aktivieren.
5. **MQTT Gateway V2** (Standard bei neu installiertem LoxBerry 4): dort in LoxBerry unter *MQTT Gateway → Abonnements*
   einmalig `stellantis/#` eintragen – V2 übernimmt Abonnements von Plugins nicht automatisch (V1 schon).
6. **Loxone**: Im MQTT Gateway erscheinen die Werte (z. B. `stellantis_<Fahrzeug>_battery`, die Kennungen zeigt der Tab Loxone) – als virtuelle Eingänge anlegen.
   Die Tab-Seite „Loxone“ im Plugin listet alle Werte und Befehle samt fertiger URL.

### Online-Update

Ab Version 0.10.6 sucht LoxBerry selbst nach neuen Versionen (Datei `release.cfg` in diesem Repo, sie zeigt auf das ZIP im
neuesten GitHub-Release). Einstellung: *System → Plugin-Verwaltung* → beim Plugin in der Spalte **Auto-Update**
„Benachrichtigen“ oder „Releases installieren“ wählen. Versionen vor 0.10.6 kennen die Update-Adresse noch nicht –
0.10.6 daher einmalig von Hand aus den [Releases](https://github.com/alealdata/LoxBerry-Plugin-Stellantis/releases) installieren.
Einstellungen, Anmeldung, Orte und Fahrtenbuch bleiben bei jedem Update erhalten.

## Hinweise

- Uconnect-Anbindung portiert nach [py-uconnect](https://github.com/hass-uconnect/py-uconnect) (Apache-2.0),
  Leapmotor nach [kerniger/leapmotor-ha](https://github.com/kerniger/leapmotor-ha) / [markoceri/leapmotor-api](https://github.com/markoceri/leapmotor-api) (MIT),
  jeweils über die HA-Integration. Lizenzen gelten für die übernommenen Teile.
- Inoffiziell, keine Verbindung zu Stellantis. API-Änderungen können das Plugin jederzeit unbrauchbar machen.
- Stellantis begrenzt SMS/OTP-Anfragen (ca. 6 pro Tag). Das MQTT-Token wird per Refresh-Token verlängert, OTP nur bei Bedarf.
- Das inwebo-OTP-Modul (für Remote-Befehle nötig) wird bei der Installation aus dem HA-Repository geladen
  (Tag `2026.10.3`, Fallback `master`/`develop`) und für den Betrieb ohne Home Assistant angepasst.
  Falls das fehlschlägt: im Plugin unter „Remote-Befehle“ → „Jetzt herunterladen“.
- Temperaturen werden für bestimmte Länder (inkl. GB) wie in der HA-Integration von °F nach °C umgerechnet.

## Aufbau

```
plugin.cfg                 Plugin-Metadaten
bin/stellantis.py          Daemon + CLI (wird von der Weboberfläche aufgerufen)
bin/stellantis_core.py     OAuth, REST-API, OTP/MQTT-Token, Statusmapping, Befehle
bin/brands.py              Marken/Länder/Client-IDs
bin/charges.py             Ladeliste, letzte Ladung
bin/notify.py              LoxBerry-Benachrichtigung
bin/clouds.py              Uconnect (Fiat, Jeep …) und Leapmotor, ABRP
bin/stellantis.sh          start|stop|restart|status
daemon/daemon              Start beim Booten
cron/cron.01min            Watchdog (startet den Daemon neu, falls er nicht läuft)
config/                    stellantis.json, mqtt_subscriptions.cfg
webfrontend/htmlauth/      Weboberfläche (PHP)
webfrontend/html/cmd.php   Befehlsendpunkt für Loxone (Schlüssel-geschützt)
build.ps1                  baut dist/loxberry-stellantis-<version>.zip
```
