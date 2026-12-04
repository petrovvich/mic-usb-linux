#!/usr/bin/env bash
# Install mic-usb-linux for the current user.
#
#   ./install.sh               install or update
#   ./install.sh --no-tables   skip downloading the DSP tables
#   ./install.sh --uninstall   remove everything this script installed
#
# What it does:
#   1. udev rule that lets the logged-in user talk to the mic (the only step that uses sudo,
#      skipped when an identical rule is already installed)
#   2. a virtual environment in ~/.local/share/mic-usb-linux/venv with the package; it sees the
#      system PyGObject, so the GTK window works without building anything
#   3. the commands mic-usb-linux and mic-usb-linux-gui in ~/.local/bin
#   4. a menu entry for the window
#   5. the DSP encoder tables (downloaded once, see README)
set -euo pipefail

NAME=mic-usb-linux
SRC=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
DATA=${XDG_DATA_HOME:-$HOME/.local/share}
VENV=$DATA/$NAME/venv
BIN=$HOME/.local/bin
APPS=$DATA/applications
CACHE=${XDG_CACHE_HOME:-$HOME/.cache}/$NAME
RULE_NAME=70-rode-podmic-usb.rules
RULE=/etc/udev/rules.d/$RULE_NAME

say()  { printf '\033[1m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[33mwarning:\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[31merror:\033[0m %s\n' "$*" >&2; exit 1; }

TABLES=1
UNINSTALL=0
for arg in "$@"; do
    case $arg in
        --no-tables) TABLES=0 ;;
        --uninstall) UNINSTALL=1 ;;
        -h|--help) sed -n '2,7p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) die "unknown option: $arg (see --help)" ;;
    esac
done

[ "$(uname -s)" = Linux ] || die "Linux only"
[ "$(id -u)" -ne 0 ] || die "run as your normal user, not root: sudo is used only for the udev rule"

if [ "$UNINSTALL" = 1 ]; then
    say "Removing $NAME"
    rm -f "$BIN/$NAME" "$BIN/$NAME-gui" "$APPS/$NAME.desktop"
    rm -rf "$DATA/$NAME" "$CACHE"
    if [ -e "$RULE" ]; then
        sudo rm -f "$RULE"
        sudo udevadm control --reload
    fi
    say "Done. Settings stay in the microphone."
    exit 0
fi

# ---------- requirements ----------
command -v python3 >/dev/null || die "python3 not found"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 8))' || die "Python 3.8 or newer is required"
python3 -c 'import venv, ensurepip' 2>/dev/null \
    || die "Python venv support is missing (Debian/Ubuntu: sudo apt install python3-venv)"
command -v amixer >/dev/null || warn "amixer not found: input gain will not work (Debian/Ubuntu: sudo apt install alsa-utils)"
GUI=1
python3 -c 'import gi; gi.require_version("Gtk", "3.0"); from gi.repository import Gtk' 2>/dev/null || {
    GUI=0
    warn "GTK 3 for Python not found: the window will not start (Debian/Ubuntu: sudo apt install python3-gi gir1.2-gtk-3.0)"
}

# ---------- 1. udev rule ----------
if cmp -s "$SRC/udev/$RULE_NAME" "$RULE"; then
    say "udev rule already installed"
else
    say "Installing the udev rule (needs sudo)"
    sudo install -m 0644 "$SRC/udev/$RULE_NAME" "$RULE"
    sudo udevadm control --reload
    sudo udevadm trigger --subsystem-match=hidraw
fi

# ---------- 2. package ----------
say "Installing the package into $VENV"
[ -x "$VENV/bin/python" ] || python3 -m venv --system-site-packages "$VENV"
PIP=("$VENV/bin/python" -m pip install --quiet --disable-pip-version-check --upgrade)
# old pip with --system-site-packages builds with the system setuptools, which cannot read pyproject.toml
"${PIP[@]}" pip 'setuptools>=61'
"${PIP[@]}" "$SRC"
[ -x "$VENV/bin/$NAME" ] || die "package installation failed"

# ---------- 3. commands ----------
mkdir -p "$BIN"
ln -sf "$VENV/bin/$NAME" "$BIN/$NAME"
ln -sf "$VENV/bin/$NAME-gui" "$BIN/$NAME-gui"
case ":$PATH:" in
    *":$BIN:"*) ;;
    *) warn "$BIN is not in PATH: add it, or log out and back in (most distributions add it at login)" ;;
esac

# ---------- 4. menu entry ----------
mkdir -p "$APPS"
sed "s|^Exec=.*|Exec=$BIN/$NAME-gui|" "$SRC/packaging/$NAME.desktop" > "$APPS/$NAME.desktop"
command -v update-desktop-database >/dev/null && update-desktop-database -q "$APPS" || true

# ---------- 5. DSP tables ----------
if [ "$TABLES" = 1 ]; then
    say "Downloading the DSP tables"
    "$VENV/bin/$NAME" fetch-tables || warn "download failed: run '$NAME fetch-tables' later"
fi

say "Done"
echo "  $NAME status       read the microphone"
if [ "$GUI" = 1 ]; then
    echo "  $NAME-gui         open the window (also in the application menu)"
fi
if ! "$VENV/bin/$NAME" get mode >/dev/null 2>&1; then
    echo "  The mic could not be read yet: plug it in, or unplug and replug it once for the udev rule."
fi
