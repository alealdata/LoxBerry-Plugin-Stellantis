#!/bin/bash
# Runs as user loxberry after the files have been copied
PNAME=$2
PFOLDER=$3
PVERSION=$4
LBHOME=${5:-$LBHOMEDIR}
BIN="$LBHOME/bin/plugins/$PFOLDER"

echo "<INFO> Installiere $PNAME $PVERSION"
chmod +x "$BIN/stellantis.sh" "$BIN/stellantis.py"
mkdir -p "$LBHOME/data/plugins/$PFOLDER/queue" "$LBHOME/log/plugins/$PFOLDER"

echo "<INFO> System: $(uname -m), $(python3 --version 2>&1)"
if python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 7) else 1)'; then
    echo "<OK> Python-Version passt"
else
    echo "<FAIL> Python 3.7 oder neuer erforderlich"
    exit 2
fi
echo "<INFO> Prüfe Python-Module"
for mod in requests paho.mqtt.client; do
    if python3 -c "import $mod" 2>/dev/null; then
        echo "<OK> Python-Modul $mod vorhanden"
    else
        echo "<WARNING> Python-Modul $mod fehlt"
    fi
done
# Debian ships pycryptodome as "Cryptodome", pip as "Crypto" - both are fine
if python3 -c "import Cryptodome.Cipher" 2>/dev/null || python3 -c "import Crypto.Cipher.PKCS1_OAEP" 2>/dev/null; then
    echo "<OK> pycryptodome vorhanden"
else
    echo "<WARNING> pycryptodome fehlt (python3-pycryptodome) - Remote-Befehle nicht möglich"
fi

# The inwebo OTP implementation (needed only for remote commands) is downloaded
# from the MIT licensed Home Assistant integration. On upgrade the existing copy
# is restored by postupgrade.sh and re-checked there.
RES=$(LBHOMEDIR="$LBHOME" python3 "$BIN/stellantis.py" otp-check)
if echo "$RES" | grep -q '"ok": true'; then
    echo "<OK> OTP-Modul bereits vorhanden"
else
    echo "<INFO> Lade OTP-Modul für Remote-Befehle"
    RES=$(LBHOMEDIR="$LBHOME" python3 "$BIN/stellantis.py" otp-install)
    if echo "$RES" | grep -q '"ok": true'; then
        echo "<OK> OTP-Modul installiert"
    else
        echo "<WARNING> OTP-Modul konnte nicht geladen werden: $RES"
        echo "<WARNING> Remote-Befehle können später in der Weboberfläche nachinstalliert werden."
    fi
fi

LBHOMEDIR="$LBHOME" bash "$BIN/stellantis.sh" restart
echo "<OK> Installation abgeschlossen"
exit 0
