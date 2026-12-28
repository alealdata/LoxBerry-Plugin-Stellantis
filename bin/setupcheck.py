# -*- coding: utf-8 -*-
"""Setup check for the web page: what works, what is missing and where to fix it.
Reads local files only (exception: the UDP check may read the Loxone project from the Miniserver)."""
import os
import time

import clouds
import stellantis_core as core

MAIL_JSON = os.path.join(core.LBHOME, "config", "system", "mail.json")


def _on(v):
    return str(v).strip().lower() in ("1", "true", "yes", "on", "enabled", "enable")


def check(cfg, udp=None):
    items = []

    def add(state, title, text, link="", label=""):
        """state: ok | err (must be fixed) | warn (should be looked at) | info (optional)"""
        items.append({"state": state, "title": title, "text": text, "link": link, "label": label})

    now = time.time()
    state = core.read_json(core.STATE_FILE, {}) or {}
    accs = core.accounts(cfg)
    many = len(accs) > 1
    try:
        beat = now - os.path.getmtime(os.path.join(core.LOGDIR, "heartbeat"))
    except OSError:
        beat = None
    if beat is not None and beat < 180:
        add("ok", "Dienst", "läuft")
    else:
        add("err", "Dienst", "Der Hintergrunddienst läuft nicht. Bitte in den Einstellungen neu starten.",
            "index.php?tab=settings", "Einstellungen")

    ms = core.miniservers()
    if any(m.get("ip") for m in ms.values()):
        add("ok", "Miniserver", "im LoxBerry eingetragen")
    else:
        add("err", "Miniserver", "Im LoxBerry ist kein Miniserver eingetragen.", "/admin/system/miniserver.cgi", "LoxBerry öffnen")

    by_id = {a.get("id"): a for a in state.get("accounts") or []}
    any_login = False
    for acc in accs:
        aid, sfx = acc["id"], " – %s" % (acc.get("name") or acc["id"]) if many else ""
        link = "index.php?tab=login&acc=%s" % aid
        cloud = clouds.is_cloud_account(acc)
        tok = {} if cloud else core.load_tokens(aid)
        expired = clouds.login_rejected(aid) if cloud else core.oauth_expired(tok)
        ok = clouds.has_login(aid) if cloud else core.logged_in(tok)
        if expired:
            add("err", "Anmeldung" + sfx, "ist abgelaufen oder wurde abgelehnt.", link, "Neu anmelden")
            continue
        if not ok:
            add("err", "Anmeldung" + sfx, "fehlt noch.", link, "Jetzt anmelden")
            continue
        any_login = True
        add("ok", "Anmeldung" + sfx, "gültig")
        sa = by_id.get(aid) or {}
        bad = [v for k, v in (sa.get("servers") or {}).items() if k != "remote" and v.get("state") == "offline"]
        if bad:
            add("warn", "Stellantis-Server" + sfx, "%s. Das Plugin macht von selbst weiter, bitte nicht neu anmelden."
                % ", ".join("%s offline%s" % (v.get("name"), " (HTTP %s)" % v["code"] if str(v.get("code")).isdigit() else "") for v in bad))
        elif sa.get("servers"):
            add("ok", "Stellantis-Server" + sfx, "erreichbar")
        cars = [v for v in state.get("vehicles") or [] if v.get("account", core.MAIN_ACCOUNT) == aid]
        if cars:
            ages = [((state.get("values") or {}).get(v["vin"]) or {}).get("data_age_min") for v in cars]
            old = max([a for a in ages if a is not None] or [0])
            if old:
                add("warn", "Fahrzeug" + sfx, "%d gefunden, die Daten sind aber %d Minuten alt." % (len(cars), old))
            else:
                add("ok", "Fahrzeug" + sfx, "%d gefunden" % len(cars))
        elif bad:
            add("info", "Fahrzeug" + sfx, "wird gesucht, sobald Stellantis wieder erreichbar ist.")
        else:
            add("err", "Fahrzeug" + sfx, "Zu diesem Konto wurde kein Fahrzeug gefunden. Gehört es zur richtigen Marken-App?",
                link, "Konto prüfen")
        remote = "index.php?tab=remote&acc=%s" % aid
        active = clouds.has_pin(aid) if cloud else os.path.exists(core.otp_file(aid))
        if not active or not cfg.get("remote_commands"):
            add("info", "Remote-Befehle" + sfx, "nicht eingerichtet (nur nötig zum Verriegeln, Laden, Klimatisieren …).",
                remote, "Einrichten")
        elif cloud or sa.get("remote_connected"):
            add("ok", "Remote-Befehle" + sfx, "bereit")
        elif bad:
            add("warn", "Remote-Befehle" + sfx, "warten auf den Stellantis-Server.")
        else:
            add("warn", "Remote-Befehle" + sfx, "nicht verbunden: %s" % (sa.get("remote_status") or "Verbindung wird aufgebaut"),
                remote, "Ansehen")

    mqtt, use_udp = bool(cfg.get("mqtt_enabled", True)), bool(cfg.get("udp_enabled"))
    if not mqtt and not use_udp:
        add("err", "Übertragung zu Loxone", "MQTT und UDP sind beide ausgeschaltet, es kommt nichts im Miniserver an.",
            "index.php?tab=settings", "Einstellungen")
    if mqtt:
        level = "info" if use_udp else "err"          # with UDP the values arrive anyway
        if not state.get("local_mqtt"):
            add(level, "MQTT", "Keine Verbindung zum MQTT-Broker des LoxBerry.", core.GATEWAY_UI_URL, "MQTT Gateway öffnen")
        else:
            gw = core.mqtt_gateway_info(cfg.get("topic"))
            if gw["subscribed"] is False:
                add(level, "MQTT", "Im MQTT Gateway fehlt das Abonnement „%s“, deshalb kommen per MQTT keine Werte im Miniserver an.%s"
                    % (gw["subscription"], " Du nutzt UDP, dann ist es nur für Texte nötig." if use_udp else ""), "index.php?tab=loxone", "Anleitung")
            else:
                add("ok", "MQTT", "verbunden" + ("" if not gw["subscribed"] else ", einzelne Topics abonniert (%d)" % len(gw["entries"])
                                                 if gw["partial"] else ", Abonnement vorhanden"))
    if use_udp:
        link = "index.php?tab=settings#udp"
        try:
            if udp is None:
                import udpports
                udp = udpports.check(cfg)
            if udp["conflicts"]:
                add("err", "UDP", "Port %s wird schon benutzt: %s." % (udp["port"], udp["conflicts"][0]["what"]), link, "Port ändern")
            elif not udp["ip"]:
                add("err", "UDP", "Die Adresse des Miniservers ist unbekannt.", link, "Einstellungen")
            elif udp["own_inputs"] and udp["port"] in udp["own_inputs"]:
                add("ok", "UDP", "Eingang in Loxone auf Port %s vorhanden" % udp["port"])
            elif any(p.get("file") for p in udp["projects"]):
                add("err", "UDP", "Im Loxone-Projekt gibt es auf Port %s keinen Eingang für dieses Plugin. Bitte die Vorlage einlesen."
                    % udp["port"], link, "Vorlage")
            else:
                add("info", "UDP", "Versand an Port %s ist an. Ob der Eingang in Loxone existiert, ließ sich nicht prüfen."
                    % udp["port"], link, "Prüfen")
        except Exception as e:  # noqa: BLE001
            add("info", "UDP", "konnte nicht geprüft werden (%s)." % str(e)[:80], link, "Prüfen")

    mail = core.read_json(MAIL_JSON, {}) or {}
    wants = any(cfg.get(k, True) for k in ("notify_login", "notify_server_down", "notify_server_up"))
    if _on((mail.get("SMTP") or {}).get("ACTIVATE_MAIL")):
        n = mail.get("NOTIFICATION") or {}
        if wants and not (_on(n.get("MAIL_PLUGIN_ERRORS")) and _on(n.get("MAIL_PLUGIN_INFOS"))):
            add("info", "E-Mail", "Der Mailserver ist eingerichtet, aber E-Mails für Plugin-Fehler oder Plugin-Infos sind im LoxBerry aus.",
                "/admin/system/mailserver.cgi", "LoxBerry öffnen")
        else:
            add("ok", "E-Mail", "Mailserver eingerichtet")
    else:
        add("info", "E-Mail", "Kein Mailserver im LoxBerry. Meldungen erscheinen nur in der LoxBerry-Oberfläche.",
            "/admin/system/mailserver.cgi", "Einrichten")
    count = {k: sum(1 for i in items if i["state"] == k) for k in ("ok", "err", "warn", "info")}
    return {"ok": True, "items": items, "count": count, "logged_in": any_login, "ts": int(now)}
