#!/usr/bin/env bash
#
# Installer for "Caffeine" (Arch / Arch-based, e.g. CachyOS).
#
# - installs runtime dependencies (pyside6, python-evdev)
# - installs a udev rule + adds you to the 'input' group so /dev/uinput works
#   without root and survives reboots
# - installs a launcher to ~/.local/bin and a desktop + autostart entry
#
set -euo pipefail

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DST="$HOME/.local/share/caffeine"
BIN_DST="$HOME/.local/bin"
DESKTOP_DST="$HOME/.local/share/applications"
AUTOSTART_DST="$HOME/.config/autostart"

echo ">> Installing system dependencies (needs sudo)…"
if command -v pacman >/dev/null 2>&1; then
    sudo pacman -S --needed --noconfirm pyside6 python-evdev
else
    echo "!! pacman not found. Install 'pyside6' and 'python-evdev' manually." >&2
fi

echo ">> Installing udev rule for /dev/uinput…"
sudo install -m 0644 "$SRC_DIR/99-caffeine-uinput.rules" \
    /etc/udev/rules.d/99-caffeine-uinput.rules
sudo udevadm control --reload-rules
sudo udevadm trigger /dev/uinput || true
# uinput is a module on most kernels; make sure it's loaded now and at boot.
sudo modprobe uinput || true
echo "uinput" | sudo tee /etc/modules-load.d/uinput.conf >/dev/null

if ! id -nG "$USER" | grep -qw input; then
    echo ">> Adding $USER to the 'input' group…"
    sudo usermod -aG input "$USER"
    NEED_RELOGIN=1
fi

echo ">> Installing application files…"
mkdir -p "$APP_DST" "$BIN_DST" "$DESKTOP_DST" "$AUTOSTART_DST"
install -m 0644 "$SRC_DIR/caffeine.py" "$APP_DST/caffeine.py"

cat > "$BIN_DST/caffeine" <<EOF
#!/usr/bin/env bash
exec python3 "$APP_DST/caffeine.py" "\$@"
EOF
chmod +x "$BIN_DST/caffeine"

DESKTOP_CONTENT="[Desktop Entry]
Type=Application
Name=Caffeine
Comment=Keep your session awake so chat apps stay green
Exec=$BIN_DST/caffeine
Icon=user-available
Terminal=false
Categories=Utility;
X-GNOME-Autostart-enabled=true"

echo "$DESKTOP_CONTENT" > "$DESKTOP_DST/caffeine.desktop"
echo "$DESKTOP_CONTENT" > "$AUTOSTART_DST/caffeine.desktop"

echo ""
echo ">> Done."
echo "   Run it now with:  caffeine"
echo "   (it will also start automatically on login)"
if [[ "${NEED_RELOGIN:-0}" == "1" ]]; then
    echo ""
    echo "!! You were added to the 'input' group. Log out and back in"
    echo "   (or reboot) before the app can inject input."
fi
if [[ ":$PATH:" != *":$BIN_DST:"* ]]; then
    echo ""
    echo "!! $BIN_DST is not on your PATH. Add it to use the 'caffeine' command."
fi
