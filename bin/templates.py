# -*- coding: utf-8 -*-
"""Loxone Config template generator (virtual UDP inputs / virtual outputs).

Template types:
  udp        Virtual UDP input  - values sent directly by this plugin via UDP
  mqtt-udp   Virtual UDP input  - values forwarded by the LoxBerry MQTT Gateway in UDP mode
  mqtt-http  Text list of virtual (text) input names for the MQTT Gateway in HTTP mode
  cmd-http   Virtual output     - commands via HTTP (cmd.php)
  cmd-udp    Virtual output     - commands via UDP to this plugin
  cmd-mqtt   Virtual output     - commands via UDP to the MQTT Gateway ("publish <topic> 1")
  text       Text list of virtual text inputs (no verified importable XML format for text inputs)
"""

from xml.sax.saxutils import quoteattr

import stellantis_core as core

# key, title, digital
NUMERIC_VALUES = [
    ("battery", "Akku %", False),
    ("autonomy", "Reichweite km", False),
    ("charging", "Lädt", True),
    ("plugged", "Kabel gesteckt", True),
    ("charging_status_code", "Ladestatus (0 getrennt,1 lädt,2 gestoppt,3 fertig,4 Fehler)", False),
    ("charging_rate", "Laderate km/h", False),
    ("charging_remaining_min", "Restladezeit min", False),
    ("charging_end_lox", "Ladeende (Loxone-Zeit)", False),
    ("charging_limit", "Teilladung aktiv", True),
    ("charge_limit_setting", "Ladelimit-Einstellung %", False),
    ("battery_capacity", "Batteriekapazität kWh", False),
    ("battery_residual", "Restenergie kWh", False),
    ("battery_health_capacity", "SoH Kapazität %", False),
    ("battery_health_resistance", "SoH Widerstand %", False),
    ("fuel", "Tank %", False),
    ("fuel_autonomy", "Reichweite Kraftstoff km", False),
    ("fuel_consumption_total", "Verbrauch gesamt L", False),
    ("fuel_consumption_instant", "Verbrauch L/100km", False),
    ("mileage", "Kilometerstand", False),
    ("speed", "Geschwindigkeit km/h", False),
    ("moving", "In Bewegung", True),
    ("engine", "Zündung an", True),
    ("temperature", "Außentemperatur °C", False),
    ("coolant_temperature", "Kühlmittel °C", False),
    ("oil_temperature", "Öl °C", False),
    ("service_battery_voltage", "12V-Batterie", False),
    ("doors_locked", "Verriegelt", True),
    ("door_driver", "Fahrertür offen", True),
    ("door_passenger", "Beifahrertür offen", True),
    ("door_rear_left", "Tür hinten links offen", True),
    ("door_rear_right", "Tür hinten rechts offen", True),
    ("door_trunk", "Kofferraum offen", True),
    ("belt_driver", "Gurt Fahrer nicht angelegt", True),
    ("belt_passenger", "Gurt Beifahrer nicht angelegt", True),
    ("preconditioning", "Klimatisierung aktiv", True),
    ("alarm", "Alarm aktiv", True),
    ("privacy", "Privatmodus", True),
    ("daylight", "Tageslicht", True),
    ("latitude", "Breitengrad", False),
    ("longitude", "Längengrad", False),
    ("altitude", "Höhe m", False),
    ("place_code", "Ort Nr. (0 = unterwegs/unbekannt)", False),
    ("at_home", "Zuhause", True),
    ("at_work", "Bei der Arbeit", True),
    ("at_charging", "Am Ladestandort", True),
    ("distance_home_km", "Entfernung nach Hause km", False),
    ("place_since_lox", "Am Ort seit (Loxone-Zeit)", False),
    ("trip_active", "Fahrt läuft (Fahrtenbuch)", True),
    ("last_trip_km", "Letzte Fahrt km", False),
    ("last_trip_min", "Letzte Fahrt Minuten", False),
    ("last_trip_end_lox", "Letzte Fahrt Ende (Loxone-Zeit)", False),
    ("last_charge_kwh", "Letzte Ladung kWh", False),
    ("last_charge_percent", "Letzte Ladung %", False),
    ("last_charge_min", "Letzte Ladung Minuten", False),
    ("last_charge_kw", "Letzte Ladung Ø kW", False),
    ("last_charge_km", "Letzte Ladung km", False),
    ("last_charge_end_lox", "Letzte Ladung Ende (Loxone-Zeit)", False),
    ("charge_schedule", "Ladeplan im Fahrzeug ein", True),
    ("battery_preheating", "Akku wird vorgeheizt", True),
    ("mileage_before_maintenance", "km bis Wartung", False),
    ("days_before_maintenance", "Tage bis Wartung", False),
    ("updated_lox", "Letzte Aktualisierung (Loxone-Zeit)", False),
    ("online", "Daten aktuell", True),
    ("data_age_min", "Alter der Daten min (0 = aktuell)", False),
    ("command_code", "Rückgabecode letzter Befehl", False),
]

TEXT_VALUES = [
    ("name", "Fahrzeugname"),
    ("account", "Konto"),
    ("place", "Aktueller Ort (Name)"),
    ("place_type", "Art des Ortes"),
    ("address", "Adresse komplett (PLZ Ort, Straße Hausnummer)"),
    ("address_postcode", "PLZ"),
    ("address_city", "Ort"),
    ("address_street", "Straße"),
    ("address_housenumber", "Hausnummer"),
    ("address_district", "Ortsteil"),
    ("address_country", "Land"),
    ("charging_status", "Ladestatus (Text)"),
    ("charging_mode", "Lademodus"),
    ("charging_next_delayed", "Verzögerte Ladezeit"),
    ("driving_behavior", "Fahrmodus"),
    ("ignition", "Zündung (Text)"),
    ("command_status", "Ergebnis letzter Befehl"),
]

LEAPMOTOR_KEYS = ("charge_schedule", "battery_preheating")      # only offered with a Leapmotor account

NUMERIC_KEYS = {k for k, _t, _d in NUMERIC_VALUES}


def place_values(cfg):
    """Per saved place: 'Am Ort <name>' (0/1) and 'Entfernung zu <name> km' - same keys as the daemon sends."""
    out = []
    for o in core.place_outputs(cfg):
        out.append((o["key_at"], "Am Ort %s" % o["label"], True))
        out.append((o["key_dist"], "Entfernung zu %s km" % o["label"], False))
    return out
TEXT_KEYS = {k for k, _t in TEXT_VALUES}

# Virtual outputs: (title, command on switch-on, command on switch-off or None, analog, comment)
# Opposite commands are one switch (Ein / Aus); one-shot actions are push buttons (Taster: command only on
# the rising edge, no Aus command); the plugin charge limit is analog (<v>).
TEMPLATE_COMMANDS = [
    ("Verriegelt", "lock", "unlock", False, "Schalter: Ein = verriegeln, Aus = entriegeln"),
    ("Laden", "charge_start", "charge_stop", False, "Schalter: Ein = Laden starten, Aus = Laden stoppen"),
    ("Ladelimit Fahrzeug", "charge_limit_on", "charge_limit_off", False, "Schalter: Ein = Teilladung an, Aus = aus"),
    ("Klimatisierung", "precond_start", "precond_stop", False, "Schalter: Ein = Klimatisierung an, Aus = aus"),
    ("Aufwecken", "wakeup", None, False, "Taster: Fahrzeug aufwecken"),
    ("Hupe", "horn", None, False, "Taster: hupen"),
    ("Licht", "lights", None, False, "Taster: Licht blinken"),
    ("Ladelimit Plugin %", "set_charge_limit", None, True, "Analogwert 0-100 (0 = aus)"),
]
LEAPMOTOR_TEMPLATE_COMMANDS = [
    ("Ladeplan", "charge_schedule_on", "charge_schedule_off", False, "Schalter: Leapmotor-Ladeplan ein / aus"),
    ("Akku vorheizen", "battery_preheat_on", "battery_preheat_off", False, "Schalter: Leapmotor-Akku vorheizen"),
]


def _has_leapmotor(cfg):
    return any(a.get("brand") == "Leapmotor" for a in core.accounts(cfg))


def _a(value):
    return quoteattr(str(value))


def _short(vin):
    return vin[-6:] if vin else ""


def udp_line(topic, vin, key, value):
    """Payload of one UDP value datagram sent by the plugin."""
    return "%s/%s/%s=%s" % (topic, vin, key, value)


def udp_values(values):
    """{key: number} of all values that go out via UDP (texts and unknown values do not)."""
    res = {}
    for k, v in values.items():
        if v is None or isinstance(v, str) or (k not in NUMERIC_KEYS and not core.is_place_output(k)):
            continue
        res[k] = int(v) if isinstance(v, bool) else round(v, 6) if isinstance(v, float) else v
    return res


LOGIN_TITLE = "Stellantis Anmeldung abgelaufen"
SERVER_TITLE = "Stellantis Server online"
YESNO_UNIT = "<v>"   # display format of the yes/no (0/1) UDP inputs in Loxone Config


def _udp_input(title, port, checks):
    """No UDP input is a digital input ('Als Digitaleingang verwenden' off). The yes/no values
    (formerly digital) get the display format <v>; they can still drive digital block inputs."""
    lines = ['<?xml version="1.0" encoding="utf-8"?>',
             '<VirtualInUdp Title=%s Comment=%s Address="" Port=%s>' % (
                 _a(title), _a("LoxBerry Stellantis Plugin"), _a(port))]
    for name, check, yesno in checks:
        unit = ' Unit=%s' % _a(YESNO_UNIT) if yesno else ""
        lines.append(
            '\t<VirtualInUdpCmd Title=%s Comment=%s Address="" Check=%s Signed="true" Analog="true" '
            'SourceValLow="0" DestValLow="0" SourceValHigh="100" DestValHigh="100" DefVal="0" '
            'MinVal="-2147483648" MaxVal="2147483647"%s/>' % (
                _a(name), _a("0 = nein, 1 = ja" if yesno else ""), _a(check), unit))
    lines.append("</VirtualInUdp>")
    return "\r\n".join(lines) + "\r\n"


def _virtual_out(title, address, cmds):
    lines = ['<?xml version="1.0" encoding="utf-8"?>',
             '<VirtualOut Title=%s Comment=%s Address=%s CmdInit="" CloseAfterSend="true" CmdSep="">' % (
                 _a(title), _a("LoxBerry Stellantis Plugin"), _a(address))]
    for name, cmd_on, cmd_off, analog, comment in cmds:
        lines.append(
            '\t<VirtualOutCmd Title=%s Comment=%s CmdOnMethod="GET" CmdOn=%s CmdOnHTTP="" CmdOnPost="" '
            'CmdOffMethod="GET" CmdOff=%s CmdOffHTTP="" CmdOffPost="" Analog=%s Repeat="0" RepeatRate="0"/>' % (
                _a(name), _a(comment), _a(cmd_on), _a(cmd_off or ""), _a("true" if analog else "false")))
    lines.append("</VirtualOut>")
    return "\r\n".join(lines) + "\r\n"


def _title(vin, label, multi, names=None):
    name = (names or {}).get(vin) or _short(vin)
    return "%s %s" % (name, label) if multi else label


def build(kind, cfg, vins, lbhost="loxberry", lbip="", folder="stellantis", all_vins=None):
    """Return (filename, mimetype, content). Topics/inputs use the vehicle id (friendly name or VIN)."""
    topic = cfg.get("topic") or "stellantis"
    if not vins:
        raise core.StellantisError("Keine Fahrzeuge bekannt – erst anmelden und Daten abrufen lassen")
    ids = core.vehicle_ids(cfg, all_vins or vins)          # VIN -> id used in topics / UDP / input names
    names = {v: core.vehicle_name(cfg, v) for v in vins}   # VIN -> display name
    multi = len(vins) > 1
    suffix = core.slugify(names[vins[0]]) or vins[0] if len(vins) == 1 else "alle"

    leap = _has_leapmotor(cfg)
    numeric = [x for x in NUMERIC_VALUES if leap or x[0] not in LEAPMOTOR_KEYS] + place_values(cfg)   # + one pair per place

    def T(v, label):
        return _title(v, label, multi, names)

    def outputs(fmt):
        """Virtual output commands for all vehicles; fmt(vin, command, analog) -> command text."""
        cmds = []
        for v in vins:
            for title, on, off, analog, comment in TEMPLATE_COMMANDS + (LEAPMOTOR_TEMPLATE_COMMANDS if leap else []):
                cmds.append((T(v, title), fmt(v, on, analog), fmt(v, off, False) if off else "", analog, comment))
        return cmds

    if kind == "udp":
        checks = [(T(v, t), udp_line(topic, ids[v], k, "\\v"), d) for v in vins for k, t, d in numeric]
        checks.append((LOGIN_TITLE, udp_line(topic, "daemon", "login_expired", "\\v"), True))
        checks.append((SERVER_TITLE, udp_line(topic, "daemon", "server_online", "\\v"), True))
        return ("VIU_Stellantis_UDP_%s.xml" % suffix, "application/xml",
                _udp_input("Stellantis UDP", cfg.get("udp_port", 7050), checks))

    if kind == "mqtt-udp":
        checks = [(T(v, t), "MQTT:\\i%s/%s/%s=\\i\\v" % (topic, ids[v], k), d)
                  for v in vins for k, t, d in numeric]
        checks.append((LOGIN_TITLE, "MQTT:\\i%s/daemon/login_expired=\\i\\v" % topic, True))
        checks.append((SERVER_TITLE, "MQTT:\\i%s/daemon/server_online=\\i\\v" % topic, True))
        return ("VIU_Stellantis_MQTT_%s.xml" % suffix, "application/xml",
                _udp_input("Stellantis MQTT", cfg.get("mqtt_udp_port", 11883), checks))

    if kind == "mqtt-http":
        out = ["Virtuelle Eingänge für das LoxBerry MQTT Gateway (HTTP-Modus)",
               "In Loxone Config unter 'Virtuelle Eingänge' anlegen; Bezeichnung exakt übernehmen (Groß-/Kleinschreibung!).",
               "'Als Digitaleingang verwenden' NICHT anhaken. Dem LoxBerry-Benutzer Rechte auf die Eingänge geben.",
               ""]
        for v in vins:
            out.append("### Fahrzeug %s (%s)" % (names[v], v))
            out.append("# Virtueller Eingang (Zahl)")
            out += ["%s_%s_%s\t%s" % (topic, ids[v], k, t) for k, t, _d in numeric]
            out.append("# Virtueller Texteingang")
            out += ["%s_%s_%s\t%s" % (topic, ids[v], k, t) for k, t in TEXT_VALUES]
            out.append("")
        out.append("# Daemon (ohne VIN)")
        out += ["%s_daemon_online\tDaemon läuft" % topic, "%s_daemon_remote_connected\tRemote verbunden" % topic,
                "%s_daemon_login_expired\t%s (0/1)" % (topic, LOGIN_TITLE),
                "%s_daemon_server_online\t%s (0/1)" % (topic, SERVER_TITLE),
                "%s_daemon_commands_24h\tRemote-Befehle in 24 h" % topic,
                "%s_daemon_error\tFehlertext (Texteingang)" % topic,
                "%s_daemon_remote_status\tRemote-Status (Texteingang)" % topic]
        return ("Stellantis_MQTT_Virtuelle_Eingaenge_%s.txt" % suffix, "text/plain; charset=utf-8",
                "\r\n".join(out) + "\r\n")

    if kind == "cmd-http":
        key = cfg.get("cmd_key", "")
        cmds = outputs(lambda v, k, analog: "/plugins/%s/cmd.php?key=%s&vin=%s&cmd=%s%s" % (
            folder, key, ids[v], k, "&param=<v>" if analog else ""))
        return ("VO_Stellantis_HTTP_%s.xml" % suffix, "application/xml",
                _virtual_out("Stellantis Befehle HTTP", "http://%s" % lbhost, cmds))

    if kind == "cmd-mqtt":
        # Loxone -> UDP -> LoxBerry MQTT Gateway ("publish <topic> <value>") -> MQTT -> plugin
        if not lbip:
            raise core.StellantisError("IP-Adresse des LoxBerry unbekannt")
        cmds = outputs(lambda v, k, analog: "publish %s/%s/cmd/charge_limit <v>" % (topic, ids[v]) if analog
                       else "publish %s/%s/cmd/%s 1" % (topic, ids[v], k))
        return ("VO_Stellantis_MQTT_%s.xml" % suffix, "application/xml",
                _virtual_out("Stellantis Befehle MQTT", "/dev/udp/%s/%s" % (lbip, cfg.get("mqtt_gw_udp_port", 11884)),
                             cmds))

    if kind == "text":
        out = ["Virtuelle Texteingänge für Loxone Config",
               "Anlegen unter 'Virtuelle Eingänge' -> 'Virtueller Texteingang'. Bezeichnung exakt übernehmen",
               "(Groß-/Kleinschreibung!). Die Namen gelten für beide Wege:",
               " - Plugin-Einstellung 'Texte direkt an den Miniserver senden' (HTTP)",
               " - LoxBerry MQTT Gateway im HTTP-Modus",
               "Dem LoxBerry-Benutzer (Miniserver-Benutzer aus den LoxBerry-Einstellungen) Schreibrechte geben.",
               "",
               "Bezeichnung\tBeschreibung"]
        for v in vins:
            out.append("")
            out.append("### Fahrzeug %s (%s)" % (names[v], v))
            out += ["%s_%s_%s\t%s" % (topic, ids[v], k, t) for k, t in TEXT_VALUES]
        out.append("")
        out.append("### Daemon (nur über MQTT Gateway)")
        out += ["%s_daemon_error\tFehlertext" % topic, "%s_daemon_remote_status\tStatus Remote-Verbindung" % topic]
        return ("Stellantis_Virtuelle_Texteingaenge_%s.txt" % suffix, "text/plain; charset=utf-8",
                "\r\n".join(out) + "\r\n")

    if kind == "cmd-udp":
        if not lbip:
            raise core.StellantisError("IP-Adresse des LoxBerry unbekannt")
        cmds = outputs(lambda v, k, analog: "%s %s%s" % (ids[v], k, " <v>" if analog else ""))
        return ("VO_Stellantis_UDP_%s.xml" % suffix, "application/xml",
                _virtual_out("Stellantis Befehle UDP", "/dev/udp/%s/%s" % (lbip, cfg.get("udp_cmd_port", 7051)), cmds))

    raise core.StellantisError("Unbekannter Vorlagentyp: %s" % kind)
