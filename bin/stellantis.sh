#!/bin/bash
# Control script for the Stellantis daemon: start | stop | restart | status
# The daemon writes its own PID file and holds an exclusive lock, so parallel starts
# (boot script, watchdog, web UI) can never create a second instance.
BINDIR="$(cd "$(dirname "$0")" && pwd)"
FOLDER="$(basename "$BINDIR")"
LBHOMEDIR=${LBHOMEDIR:-$(cd "$BINDIR/../../.." && pwd)}
LOGDIR="$LBHOMEDIR/log/plugins/$FOLDER"
DATADIR="$LBHOMEDIR/data/plugins/$FOLDER"
PIDFILE="$DATADIR/daemon.pid"
PATTERN="$BINDIR/stellantis.py daemon"
export LBHOMEDIR

daemon_pids() {
    pgrep -f "$PATTERN" 2>/dev/null
}

is_running() {
    [ -n "$(daemon_pids)" ]
}

start() {
    if is_running; then echo "running"; return 0; fi
    mkdir -p "$LOGDIR" "$DATADIR"
    # keep the stdout/stderr log small (it lives on the RAM disk)
    if [ -f "$LOGDIR/daemon_stdout.log" ] && [ "$(stat -c %s "$LOGDIR/daemon_stdout.log" 2>/dev/null || echo 0)" -gt 1048576 ]; then
        tail -c 262144 "$LOGDIR/daemon_stdout.log" > "$LOGDIR/daemon_stdout.log.tmp" && \
            mv "$LOGDIR/daemon_stdout.log.tmp" "$LOGDIR/daemon_stdout.log"
    fi
    setsid nohup python3 "$BINDIR/stellantis.py" daemon >>"$LOGDIR/daemon_stdout.log" 2>&1 < /dev/null &
    for i in 1 2 3 4 5; do
        sleep 1
        is_running && { echo "started"; return 0; }
    done
    echo "failed"
    return 1
}

stop() {
    local pids
    pids="$(daemon_pids)"
    if [ -n "$pids" ]; then
        kill $pids 2>/dev/null
        for i in $(seq 1 15); do is_running || break; sleep 1; done
        pids="$(daemon_pids)"
        [ -n "$pids" ] && kill -9 $pids 2>/dev/null
    fi
    rm -f "$PIDFILE"
    echo "stopped"
}

# Watchdog (cron, every minute): start if not running; restart if the daemon hangs
# (heartbeat file not touched for 15 minutes, e.g. a hanging DNS lookup or network call)
check() {
    if ! is_running; then start; return; fi
    local hb="$LOGDIR/heartbeat" now age
    [ -f "$hb" ] || return 0
    now=$(date +%s)
    age=$(( now - $(stat -c %Y "$hb" 2>/dev/null || echo "$now") ))
    if [ "$age" -gt 900 ]; then
        echo "$(date '+%Y-%m-%d %H:%M:%S') WARNING Watchdog: Daemon reagiert seit ${age}s nicht - Neustart" >> "$LOGDIR/stellantis.log"
        stop; start
    fi
}

case "$1" in
    start) start ;;
    stop) stop ;;
    restart) stop; start ;;
    check) check ;;
    status) is_running && echo "running" || echo "stopped" ;;
    *) echo "Usage: $0 start|stop|restart|status|check"; exit 1 ;;
esac
