#!/bin/sh
set -eu
cd "$(dirname "$0")"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
mkdir -p "$HOME/.local/bin" "$HOME/.config/systemd/user" "$HOME/.local/share/applications"
install -m 755 roborath-open "$HOME/.local/bin/roborath-open"
install -m 644 roborath-tunnel.service "$HOME/.config/systemd/user/"
app="$HOME/.local/share/applications/roborath.desktop"
sed "s|^Exec=.*|Exec=\"$HOME/.local/bin/roborath-open\"|" roborath.desktop > "$app"
desktop="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
if [ -d "$desktop" ]; then
    install -m 755 "$app" "$desktop/RoboRath.desktop"
    gio set "$desktop/RoboRath.desktop" metadata::trusted true || true
fi
systemctl --user daemon-reload
systemctl --user enable --now roborath-tunnel.service
