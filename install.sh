#!/usr/bin/env bash
set -euo pipefail

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_USER="${SUDO_USER:-$USER}"
TARGET_HOME="$(eval echo "~${TARGET_USER}")"

APP_DIR="${TARGET_HOME}/.local/share/niri-gamemode"
BIN_DIR="${TARGET_HOME}/.local/bin"
UNIT_DIR="${TARGET_HOME}/.config/systemd/user"
DESKTOP_DIR="${TARGET_HOME}/.local/share/applications"

if [[ "${1:-}" == "--with-helper" ]]; then
    if [[ $EUID -ne 0 ]]; then
        echo "Jalankan dengan sudo: sudo bash $0 --with-helper"
        exit 1
    fi
    install -o root -g root -m 0755 "${SRC_DIR}/helper.py" /usr/local/bin/niri-gameboost-helper
    cat > /etc/sudoers.d/niri-gameboost <<EOF
${TARGET_USER} ALL=(root) NOPASSWD: /usr/local/bin/niri-gameboost-helper
EOF
    chmod 0440 /etc/sudoers.d/niri-gameboost
    visudo -cf /etc/sudoers.d/niri-gameboost
    echo "Helper Deep Boost terpasang untuk user ${TARGET_USER}!"
    echo "Restart daemon: systemctl --user restart niri-gamemode.service"
    exit 0
fi

mkdir -p "${APP_DIR}" "${BIN_DIR}" "${UNIT_DIR}" "${DESKTOP_DIR}"
install -m 0755 "${SRC_DIR}/daemon.py" "${APP_DIR}/daemon.py"
install -m 0644 "${SRC_DIR}/gt_i18n.py" "${APP_DIR}/gt_i18n.py"
install -m 0755 "${SRC_DIR}/ui.py" "${APP_DIR}/ui.py"
install -m 0755 "${SRC_DIR}/gmctl" "${BIN_DIR}/gmctl"
ln -sf "${APP_DIR}/ui.py" "${BIN_DIR}/niri-gamemode-ui"

cat > "${UNIT_DIR}/niri-gamemode.service" <<EOF
[Unit]
Description=Niri GameMode Switcher Daemon
After=graphical-session.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 %h/.local/share/niri-gamemode/daemon.py
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
EOF

cat > "${DESKTOP_DIR}/niri-gamemode.desktop" <<EOF
[Desktop Entry]
Name=Niri GameMode Switcher
Comment=GameTools & Auto .exe Session Switcher for CachyOS Niri
Exec=${BIN_DIR}/niri-gamemode-ui
Icon=applications-games
Terminal=false
Type=Application
Categories=Game;System;Utility;
EOF

systemctl --user daemon-reload
systemctl --user enable --now niri-gamemode.service

echo ""
echo "Instalasi selesai!"
echo "Pastikan ~/.local/bin ada di PATH, lalu jalankan:"
echo "  niri-gamemode-ui"
echo "  gmctl status"
echo "(Opsional Deep Boost GPU/ZRAM/Renice): sudo bash ${SRC_DIR}/install.sh --with-helper"
