# -*- coding: utf-8 -*-
"""Brand / app configuration for the Stellantis connected-car API.

Values taken from the MIT licensed Home Assistant integration
"homeassistant-stellantis-vehicles" (configs.json) by andreadegiovine.
"""

BRANDS = {
    "MyPeugeot": {
        "label": "Peugeot",
        "oauth_url": "https://idpcvs.peugeot.com",
        "realm": "clientsB2CPeugeot",
        "scheme": "mymap",
        "clients": [
            ("1eebc2d5-5df3-459b-a624-20abfcf82530",
             "T5tP7iS0cO8sC0lA2iE2aR7gK6uE5rF3lJ8pC3nO1pR7tL8vU1",
             "AR AT AU BE BG CH CO CY CZ DE DK DZ EE ES FI FR GB GF GP GR HR HU IE IS IT JP KR LU MA MQ MT MX NL NO"),
            ("4166e1cd-f2c1-4a8b-af4a-889a43ed06bd",
             "bG5vK6vX5xK6gF2pF6mW0sY0xY5vF4kM6nL2eT4uI6bN0bF3tF",
             "BR CL LT LV MY NZ PE PH PL PT RE RO RU SE SG SI SK TH TN TR TW UA UY ZA"),
        ],
        "locale_overrides": {"CH": "fr-CH", "TW": "en-TW"},
    },
    "MyCitroen": {
        "label": "Citroën",
        "oauth_url": "https://idpcvs.citroen.com",
        "realm": "clientsB2CCitroen",
        "scheme": "mymacsdk",
        "clients": [
            ("5364defc-80e6-447b-bec6-4af8d1542cae",
             "iE0cD8bB0yJ0dS6rO3nN1hI2wU7uA5xR4gP7lD6vM0oH0nS8dN",
             "AR AT AU BE BG BN BR CH CL CO CR CY CZ DE DK DZ EC EE ES FI FR GB GF GP GR HR HU IE IN IR IS IT"),
            ("49799a4b-f335-4de2-bafb-e198a3f54ef9",
             "bQ8lW3eC8eG7wG0lN7uR6dE2cY4kW1yD8jJ4tT6aA3qJ5cM3dE",
             "JP KR LB LT LU LV MA MQ MT MY NC NL NO NZ PE PL PT PY RE RO RS RU SE SG SI SK TN TR TW UA UY ZA"),
        ],
        "locale_overrides": {"CH": "de-CH", "TW": "zh-TW"},
    },
    "MyDS": {
        "label": "DS Automobiles",
        "oauth_url": "https://idpcvs.driveds.com",
        "realm": "clientsB2CDS",
        "scheme": "mymdssdk",
        "clients": [
            ("cbf74ee7-a303-4c3d-aba3-29f5994e2dfa",
             "X6bE6yQ3tH1cG5oA6aW4fS6hK0cR0aK5yN2wE4hP8vL8oW5gU3",
             "AR AT BE BG BN CH CL CO CZ DE DK ES FI FR GB GF GP GR HR HU IE IT JP KR LU MA MQ MY NC NL NO PL PT"),
            ("ce43f260-dea6-4471-a473-96950d1ccf67",
             "wL5fV7sV5cP1lV2lJ2pR0qS7nL2uU8fI8wF3fE8dA7bX5fT3qU",
             "RE RO RU SE SG SI SK TN TR"),
        ],
        "locale_overrides": {"CH": "de-CH"},
    },
    "MyOpel": {
        "label": "Opel",
        "oauth_url": "https://idpcvs.opel.com",
        "realm": "clientsB2COpel",
        "scheme": "mymopsdk",
        "clients": [
            ("07364655-93cb-4194-8158-6b035ac2c24c",
             "F2kK7lC5kF5qN7tM0wT8kE3cW1dP0wC5pI6vC0sQ5iP5cN8cJ8",
             "AT BE BG CH CZ DE DK ES FI FR GF GP GR HR HU IE IS IT JP LU MQ NL NO PL PT RE RO RU SE SG SI SK TR"),
            ("a009239a-ed2a-49f9-9e6f-3f59703d469d",
             "M5yW4sE5qU6pO6jO4vH2qE0qS6gH6lR6cJ6kW1pE5cM6nM7sS0",
             "EE LT LV MT NZ TW"),
        ],
        "locale_overrides": {"CH": "fr-CH", "TW": "zh-TW"},
    },
    "MyVauxhall": {
        "label": "Vauxhall",
        "oauth_url": "https://idpcvs.vauxhall.co.uk",
        "realm": "clientsB2CVauxhall",
        "scheme": "mymvxsdk",
        "clients": [
            ("122f3511-4f74-4a0c-bcda-af2f3b2e3a65",
             "N1iY3jO4jI1sF2yS6yJ3rG7xQ4kL4kK1dO3xT5uX6dF3kW8gI6",
             "GB"),
        ],
        "locale_overrides": {},
    },
}

# Default locale per country (brand specific overrides above)
LOCALES = {
    "AR": "es-AR", "AT": "de-AT", "AU": "en-AU", "BE": "fr-BE", "BG": "bg-BG",
    "BN": "en-BN", "BR": "pt-BR", "CH": "de-CH", "CL": "es-CL", "CO": "es-CO",
    "CR": "es-CR", "CY": "en-CY", "CZ": "cs-CZ", "DE": "de-DE", "DK": "da-DK",
    "DZ": "fr-DZ", "EC": "es-EC", "EE": "et-EE", "ES": "es-ES", "FI": "fi-FI",
    "FR": "fr-FR", "GB": "en-GB", "GF": "fr-GF", "GP": "fr-GP", "GR": "el-GR",
    "HR": "hr-HR", "HU": "hu-HU", "IE": "en-IE", "IN": "en-IN", "IR": "fa-IR",
    "IS": "en-IS", "IT": "it-IT", "JP": "ja-JP", "KR": "ko-KR", "LB": "en-LB",
    "LT": "lt-LT", "LU": "fr-LU", "LV": "lv-LV", "MA": "fr-MA", "MQ": "fr-MQ",
    "MT": "en-MT", "MX": "es-MX", "MY": "en-MY", "NC": "fr-NC", "NL": "nl-NL",
    "NO": "nb-NO", "NZ": "en-NZ", "PE": "es-PE", "PH": "en-PH", "PL": "pl-PL",
    "PT": "pt-PT", "PY": "es-PY", "RE": "fr-RE", "RO": "ro-RO", "RS": "sr-RS",
    "RU": "ru-RU", "SE": "sv-SE", "SG": "en-SG", "SI": "sl-SI", "SK": "sk-SK",
    "TH": "en-TH", "TN": "fr-TN", "TR": "tr-TR", "TW": "en-TW", "UA": "uk-UA",
    "UY": "es-UY", "ZA": "en-ZA",
}


def synced():
    """configs.json taken over from the Home Assistant integration by ha_sync.py (or None)."""
    try:
        import json
        import os
        import stellantis_core as core
        with open(os.path.join(core.DATADIR, "ha_sync", "configs.json"), "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) and data else None
    except Exception:  # noqa: BLE001
        return None


def countries(brand):
    s = synced()
    if s and brand in s:
        return sorted(s[brand].get("configs", {}).keys())
    out = []
    for _cid, _sec, cc in BRANDS[brand]["clients"]:
        out.extend(cc.split())
    return sorted(set(out))


def app_config(brand, country):
    """Return the full OAuth configuration for a brand/country pair
    (HA configs.json from the sync if available, otherwise the built-in table)."""
    country = (country or "").upper()
    s = synced()
    if s and brand in s and country in (s[brand].get("configs") or {}):
        b, c = s[brand], s[brand]["configs"][country]
        return {
            "brand": brand, "country": country, "oauth_url": b["oauth_url"], "realm": b["realm"],
            "scheme": b["scheme"], "client_id": c["client_id"], "client_secret": c["client_secret"],
            "locale": c.get("locale") or LOCALES.get(country, "en-GB"), "culture": country.lower(),
            "source": "ha_sync",
        }
    if brand not in BRANDS:
        raise ValueError("Unbekannte Marke: %s" % brand)
    b = BRANDS[brand]
    for cid, secret, cc in b["clients"]:
        if country in cc.split():
            locale = b["locale_overrides"].get(country) or LOCALES.get(country, "en-GB")
            return {
                "brand": brand,
                "country": country,
                "oauth_url": b["oauth_url"],
                "realm": b["realm"],
                "scheme": b["scheme"],
                "client_id": cid,
                "client_secret": secret,
                "locale": locale,
                "culture": country.lower(),
            }
    raise ValueError("Land %s wird für %s nicht unterstützt" % (country, brand))


def catalog():
    out = {k: {"label": v["label"], "countries": countries(k)} for k, v in BRANDS.items()}
    for k in (synced() or {}):            # brands that only exist in a newer HA release
        if k not in out:
            out[k] = {"label": k.replace("My", ""), "countries": countries(k)}
    return out
