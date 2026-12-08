#!/bin/bash
# Backup config + data (tokens, OTP state, Fahrtenbuch) before the old version gets removed.
# Stored on the data partition, not in /tmp: on DietPi and Debian 13 /tmp is a RAM disk (tmpfs).
PFOLDER=$3
LBHOME=${5:-$LBHOMEDIR}
SAVE="$LBHOME/data/plugins/.${PFOLDER}_upgrade"
echo "<INFO> Sichere Konfiguration und Daten"
LBHOMEDIR="$LBHOME" bash "$LBHOME/bin/plugins/$PFOLDER/stellantis.sh" stop 2>/dev/null
rm -rf "$SAVE" "/tmp/${PFOLDER}_upgrade"
mkdir -p "$SAVE/config" "$SAVE/data"
cp -a "$LBHOME/config/plugins/$PFOLDER/." "$SAVE/config/" 2>/dev/null
# temporary downloads are not needed after the upgrade
cp -a "$LBHOME/data/plugins/$PFOLDER/." "$SAVE/data/" 2>/dev/null
rm -f "$SAVE/data/backups"/download_* "$SAVE/data"/*.tmp 2>/dev/null
echo "<OK> Sicherung abgeschlossen ($(du -sh "$SAVE" 2>/dev/null | cut -f1))"
exit 0
