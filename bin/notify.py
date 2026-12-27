# -*- coding: utf-8 -*-
"""LoxBerry notifications (bell in the LoxBerry menu, e-mail if the LoxBerry mail server is set up).

LoxBerry only offers Perl/PHP libraries; both use this local web handler, which needs no login
from localhost."""
import logging

import stellantis_core as core

LOG = logging.getLogger("stellantis")
HANDLER = "/admin/system/ajax/ajax-notification-handler.cgi"
NAME = "login"


def _post(fields):
    import requests
    port = ((core.read_json(core.GENERAL_JSON, {}) or {}).get("Webserver") or {}).get("Port") or 80
    s = requests.Session()
    s.trust_env = False                 # never send this through a proxy
    r = s.post("http://localhost:%s%s" % (port, HANDLER), data=fields, timeout=60)
    if r.status_code != 200:
        raise core.StellantisError("LoxBerry-Benachrichtigung: HTTP %s" % r.status_code)
    return r


def send(message, error=True, name=NAME):
    _post({"action": "notifyext", "PACKAGE": core.PLUGIN_FOLDER, "NAME": name, "MESSAGE": message,
           "SEVERITY": 3 if error else 6, "_ISPLUGIN": 1})


def clear(name=NAME):
    """Remove our own notifications of this name (after the new login)."""
    lst = _post({"action": "get_notifications", "package": core.PLUGIN_FOLDER, "name": name}).json()
    for n in lst if isinstance(lst, list) else []:
        key = n.get("KEY") if isinstance(n, dict) else None
        if key and n.get("PACKAGE") == core.PLUGIN_FOLDER and n.get("NAME") == name:
            _post({"action": "notify-deletekey", "value": key})
