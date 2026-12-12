#!/usr/bin/env bash
# Syncs:
#   - whenever the keyboard is plugged in with the USB cable (and at boot)
#   - once a day while it's connected (catches drift and daylight saving changes)
#
# Install:    sudo bash install_aula_autosync.sh
# Uninstall:  sudo bash install_aula_autosync.sh --uninstall
#
# Put aula_time_sync.py in the same folder as this script before installing.
set -euo pipefail

BIN=/usr/local/bin/aula_time_sync.py
SERVICE=/etc/systemd/system/aula-time-sync.service
TIMER=/etc/systemd/system/aula-time-sync.timer
RULE=/etc/udev/rules.d/99-aula-time-sync.rules

if [[ $EUID -ne 0 ]]; then
    echo "Please run with sudo: sudo bash $0 $*"
    exit 1
fi

if [[ "${1:-}" == "--uninstall" ]]; then
    systemctl disable --now aula-time-sync.timer 2>/dev/null || true
    rm -f "$BIN" "$SERVICE" "$TIMER" "$RULE"
    systemctl daemon-reload
    udevadm control --reload-rules
    echo "Removed. The keyboard clock will no longer sync automatically."
    exit 0
fi

SRC="$(cd "$(dirname "$0")" && pwd)/aula_time_sync.py"
if [[ ! -f "$SRC" ]]; then
    echo "Can't find aula_time_sync.py next to this script ($SRC)."
    exit 1
fi

install -m 0755 "$SRC" "$BIN"

cat > "$SERVICE" <<EOF
[Unit]
Description=Sync Aula keyboard screen clock to system time

[Service]
Type=oneshot
# Give the keyboard a moment to finish connecting after plug-in.
ExecStartPre=/bin/sleep 2
ExecStart=/usr/bin/python3 $BIN
# Exit code 1 just means the keyboard isn't plugged in; don't treat that as a failure.
SuccessExitStatus=1
EOF

cat > "$TIMER" <<EOF
[Unit]
Description=Daily Aula keyboard clock sync

[Timer]
OnCalendar=*-*-* 03:30:00
Persistent=true
RandomizedDelaySec=5min

[Install]
WantedBy=timers.target
EOF

# Fire only for the keyboard's settings interface (interface 3), so it runs once per plug-in.
cat > "$RULE" <<'EOF'
ACTION=="add", SUBSYSTEM=="hidraw", ATTRS{idVendor}=="0c45", ATTRS{idProduct}=="800a", ATTRS{bInterfaceNumber}=="03", TAG+="systemd", ENV{SYSTEMD_WANTS}+="aula-time-sync.service"
EOF

systemctl daemon-reload
systemctl enable --now aula-time-sync.timer
udevadm control --reload-rules

echo "Installed. Syncing now..."
systemctl start aula-time-sync.service || true
journalctl -u aula-time-sync.service -n 5 --no-pager -o cat || true
echo
echo "From now on the clock syncs on plug-in and daily at about 3:30 AM."
echo "To check what happened later:  journalctl -u aula-time-sync.service"
