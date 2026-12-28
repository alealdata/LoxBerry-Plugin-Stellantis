<?php
// Vehicle filter of the public pages (?vin=...): accepts the VIN, the topic id (VIN or the id built
// from the friendly name, e.g. "e-208") and the friendly name itself - like the commands do.
function st_vehicle_query($raw) {
    return substr(preg_replace('/[^\p{L}\p{N} _\-]/u', '', trim((string)$raw)), 0, 40);
}
function st_vehicle_matches($v, $q) {
    if ($q === '') return true;
    $q = function_exists('mb_strtolower') ? mb_strtolower($q, 'UTF-8') : strtolower($q);
    foreach (array('vin', 'id', 'name') as $f) {
        if (!isset($v[$f]) || $v[$f] === '') continue;
        $x = function_exists('mb_strtolower') ? mb_strtolower((string)$v[$f], 'UTF-8') : strtolower((string)$v[$f]);
        if ($x === $q) return true;
    }
    return false;
}

// Shared labels for all vehicle values (used by values.php and the Loxone tab).
// group => [key => [label, unit, type]]   type: num | bool | text | loxtime | unixtime
function st_value_groups() {
    return array(
        'Akku & Laden' => array(
            'battery' => array('Akkustand', '%', 'num'),
            'autonomy' => array('Reichweite', 'km', 'num'),
            'charging' => array('Lädt', '', 'bool'),
            'plugged' => array('Kabel gesteckt', '', 'bool'),
            'charging_status' => array('Ladestatus', '', 'text'),
            'charging_status_code' => array('Ladestatus-Code (0 getrennt, 1 lädt, 2 gestoppt, 3 fertig, 4 Fehler)', '', 'num'),
            'charging_rate' => array('Laderate', 'km/h', 'num'),
            'charging_mode' => array('Lademodus', '', 'text'),
            'charging_remaining_min' => array('Restladezeit', 'min', 'num'),
            'charging_end' => array('Ladeende', '', 'unixtime'),
            'charging_end_lox' => array('Ladeende (Loxone-Zeit)', 's', 'loxtime'),
            'charging_limit' => array('Teilladung aktiv', '', 'bool'),
            'charge_limit_setting' => array('Ladelimit-Einstellung (Plugin)', '%', 'num'),
            'charging_next_delayed' => array('Verzögerte Ladezeit', '', 'text'),
            'charge_schedule' => array('Ladeplan im Fahrzeug ein', '', 'bool'),
            'battery_preheating' => array('Akku wird vorgeheizt', '', 'bool'),
            'last_charge_kwh' => array('Letzte Ladung: Energie im Akku', 'kWh', 'num'),
            'last_charge_percent' => array('Letzte Ladung: geladen', '%', 'num'),
            'last_charge_min' => array('Letzte Ladung: Dauer', 'min', 'num'),
            'last_charge_kw' => array('Letzte Ladung: Ø Leistung', 'kW', 'num'),
            'last_charge_km' => array('Letzte Ladung: Reichweite dazu', 'km', 'num'),
            'last_charge_end_lox' => array('Letzte Ladung: Ende (Loxone-Zeit)', 's', 'loxtime'),
            'battery_capacity' => array('Batteriekapazität', 'kWh', 'num'),
            'battery_residual' => array('Restenergie', 'kWh', 'num'),
            'battery_health_capacity' => array('SoH Kapazität', '%', 'num'),
            'battery_health_resistance' => array('SoH Widerstand', '%', 'num'),
        ),
        'Kraftstoff' => array(
            'fuel' => array('Tankfüllung', '%', 'num'),
            'fuel_autonomy' => array('Reichweite Kraftstoff', 'km', 'num'),
            'fuel_consumption_total' => array('Verbrauch gesamt', 'L', 'num'),
            'fuel_consumption_instant' => array('Verbrauch aktuell', 'L/100km', 'num'),
        ),
        'Fahrzeug' => array(
            'mileage' => array('Kilometerstand', 'km', 'num'),
            'speed' => array('Geschwindigkeit', 'km/h', 'num'),
            'moving' => array('In Bewegung', '', 'bool'),
            'engine' => array('Zündung an', '', 'bool'),
            'ignition' => array('Zündung (Text)', '', 'text'),
            'driving_behavior' => array('Fahrmodus', '', 'text'),
            'temperature' => array('Außentemperatur', '°C', 'num'),
            'coolant_temperature' => array('Kühlmittel', '°C', 'num'),
            'oil_temperature' => array('Öl', '°C', 'num'),
            'service_battery_voltage' => array('12V-Batterie', '', 'num'),
            'daylight' => array('Tageslicht', '', 'bool'),
        ),
        'Türen & Sicherheit' => array(
            'doors_locked' => array('Verriegelt', '', 'bool'),
            'door_driver' => array('Fahrertür offen', '', 'bool'),
            'door_passenger' => array('Beifahrertür offen', '', 'bool'),
            'door_rear_left' => array('Tür hinten links offen', '', 'bool'),
            'door_rear_right' => array('Tür hinten rechts offen', '', 'bool'),
            'door_trunk' => array('Kofferraum offen', '', 'bool'),
            'belt_driver' => array('Gurt Fahrer nicht angelegt', '', 'bool'),
            'belt_passenger' => array('Gurt Beifahrer nicht angelegt', '', 'bool'),
            'alarm' => array('Alarm aktiv', '', 'bool'),
            'privacy' => array('Privatmodus', '', 'bool'),
        ),
        'Klimatisierung' => array(
            'preconditioning' => array('Klimatisierung aktiv', '', 'bool'),
        ),
        'Orte' => array(
            'place' => array('Aktueller Ort', '', 'text'),
            'place_type' => array('Art des Ortes', '', 'text'),
            'place_code' => array('Ort Nr. (0 = unterwegs/unbekannt)', '', 'num'),
            'at_home' => array('Zuhause', '', 'bool'),
            'at_work' => array('Bei der Arbeit', '', 'bool'),
            'at_charging' => array('Am Ladestandort', '', 'bool'),
            'distance_home_km' => array('Entfernung nach Hause', 'km', 'num'),
            'place_since' => array('Am Ort / unterwegs seit', '', 'unixtime'),
            'place_since_lox' => array('Am Ort seit (Loxone-Zeit)', 's', 'loxtime'),
        ),
        'Fahrtenbuch' => array(
            'trip_active' => array('Fahrt läuft', '', 'bool'),
            'last_trip_km' => array('Letzte Fahrt', 'km', 'num'),
            'last_trip_min' => array('Letzte Fahrt Dauer', 'min', 'num'),
            'last_trip_end_lox' => array('Letzte Fahrt Ende (Loxone-Zeit)', 's', 'loxtime'),
        ),
        'Position & Adresse' => array(
            'address' => array('Adresse (PLZ Ort, Straße Hausnummer)', '', 'text'),
            'address_postcode' => array('PLZ', '', 'text'),
            'address_city' => array('Ort', '', 'text'),
            'address_street' => array('Straße', '', 'text'),
            'address_housenumber' => array('Hausnummer', '', 'text'),
            'address_district' => array('Ortsteil', '', 'text'),
            'address_country' => array('Land', '', 'text'),
            'latitude' => array('Breitengrad', '°', 'num'),
            'longitude' => array('Längengrad', '°', 'num'),
            'altitude' => array('Höhe', 'm', 'num'),
            'position_updated' => array('Position vom', '', 'unixtime'),
        ),
        'Wartung' => array(
            'mileage_before_maintenance' => array('Kilometer bis Wartung', 'km', 'num'),
            'days_before_maintenance' => array('Tage bis Wartung', 'Tage', 'num'),
        ),
        'Status' => array(
            'name' => array('Fahrzeugname', '', 'text'),
            'account' => array('Konto', '', 'text'),
            'online' => array('Daten aktuell', '', 'bool'),
            'data_age_min' => array('Alter der Daten (0 = aktuell)', 'min', 'num'),
            'updated' => array('Letzte Aktualisierung', '', 'unixtime'),
            'updated_lox' => array('Letzte Aktualisierung (Loxone-Zeit)', 's', 'loxtime'),
            'command_status' => array('Ergebnis letzter Befehl', '', 'text'),
            'command_code' => array('Rückgabecode letzter Befehl', '', 'num'),
        ),
    );
}

// groups incl. the outputs of the saved places (state.json "place_outputs", written by the daemon)
function st_value_groups_all($placeOutputs = null) {
    $g = st_value_groups();
    if (is_array($placeOutputs) && $placeOutputs) {
        $items = array();
        foreach ($placeOutputs as $po) {
            if (!isset($po['key'])) continue;
            $items[$po['key']] = array(isset($po['label']) ? $po['label'] : $po['key'],
                                       (isset($po['type']) && $po['type'] === 'km') ? 'km' : '',
                                       (isset($po['type']) && $po['type'] === 'bool') ? 'bool' : 'num');
        }
        $g['Gespeicherte Orte (je Ort)'] = $items;
    }
    return $g;
}

// flat key => label list (for the Loxone documentation table)
function st_value_labels($placeOutputs = null) {
    $out = array();
    foreach (st_value_groups_all($placeOutputs) as $items) {
        foreach ($items as $k => $d) {
            $label = $d[0];
            if ($d[1] !== '' && $d[2] !== 'loxtime') $label .= ' ' . $d[1];
            if ($d[2] == 'bool') $label .= ' (0/1)';
            if ($d[2] == 'text') $label .= ' (Text)';
            $out[$k] = $label;
        }
    }
    return $out;
}
