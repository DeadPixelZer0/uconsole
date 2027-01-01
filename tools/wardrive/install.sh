#!/bin/sh
# Dependency installer for Wardrive (wigle alias) on Kali / Debian.
# Checks required packages, installs anything missing, and sets up the Python venv.
set -eu
cd "$(dirname "$0")"

APT="sudo apt-get"
if [ "$(id -u)" = 0 ]; then
    APT="apt-get"
elif ! sudo -n true 2>/dev/null; then
    echo "Dependency installation needs root. You'll be prompted for your sudo password."
fi

# Packages: Kismet (with linuxwifi + linuxbluetooth capture plugins), gpsd clients, python venv
PKGS="kismet gpsd gpsd-clients python3-venv python3-pip"
MISSING=""
for pkg in $PKGS; do
    dpkg -s "$pkg" >/dev/null 2>&1 || MISSING="$MISSING $pkg"
done

if [ -n "$MISSING" ]; then
    echo "Installing missing packages:$MISSING"
    # shellcheck disable=SC2086
    $APT update -qq
    # shellcheck disable=SC2086
    DEBIAN_FRONTEND=noninteractive $APT install -y $MISSING
else
    echo "System packages already present (kismet, gpsd, python3-venv)."
fi

# Python venv + requirements
if [ ! -x .venv/bin/python ] || ! .venv/bin/python -m pip --version >/dev/null 2>&1; then
    rm -rf .venv
    python3 -m venv --system-site-packages .venv
fi
.venv/bin/python -m pip install -q -r requirements.txt
chmod +x wardrive

echo
echo "Ready. Run ./wardrive (or 'wigle' alias). Press 's' to start capture."
echo "Note: capture runs Kismet with sudo -n; configure passwordless sudo locally or run as root."
