#!/bin/bash
# Restore config + data after upgrade
PFOLDER=$3
LBHOME=${5:-$LBHOMEDIR}
# preupgrade.sh saves to the data partition (older versions: /tmp)
for SAVE in "$LBHOME/data/plugins/.${PFOLDER}_upgrade" "/tmp/${PFOLDER}_upgrade"; do
    if [ -d "$SAVE" ]; then
        echo "<INFO> Stelle Konfiguration und Daten wieder her"
        cp -a "$SAVE/config/." "$LBHOME/config/plugins/$PFOLDER/" 2>/dev/null
        cp -a "$SAVE/data/." "$LBHOME/data/plugins/$PFOLDER/" 2>/dev/null
        rm -rf "$SAVE"
        echo "<OK> Wiederhergestellt"
        break
    fi
done
# The automatic login was removed: delete stored brand-app passwords of older versions
rm -f "$LBHOME/data/plugins/$PFOLDER"/credentials*.json 2>/dev/null && echo "<INFO> Gespeicherte Zugangsdaten älterer Versionen entfernt"
# Restored OTP copy may stem from an older plugin version -> check, rebuild or download again
BIN="$LBHOME/bin/plugins/$PFOLDER"
RES=$(LBHOMEDIR="$LBHOME" python3 "$BIN/stellantis.py" otp-check)
if echo "$RES" | grep -q '"ok": true'; then
    echo "<OK> OTP-Modul funktionsfähig"
else
    echo "<INFO> OTP-Modul wird neu geladen ($RES)"
    RES=$(LBHOMEDIR="$LBHOME" python3 "$BIN/stellantis.py" otp-install)
    if echo "$RES" | grep -q '"ok": true'; then
        echo "<OK> OTP-Modul installiert"
    else
        echo "<WARNING> OTP-Modul konnte nicht geladen werden: $RES"
    fi
fi
LBHOMEDIR="$LBHOME" bash "$LBHOME/bin/plugins/$PFOLDER/stellantis.sh" restart
exit 0
