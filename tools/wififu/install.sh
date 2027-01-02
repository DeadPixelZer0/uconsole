#!/bin/sh
# Dependency installer for wififu on Kali / Debian.
# Checks required packages, installs anything missing, and sets up the Python venv.
set -eu
cd "$(dirname "$0")"

APT="sudo apt-get"
if [ "$(id -u)" = 0 ]; then
    APT="apt-get"
elif ! sudo -n true 2>/dev/null; then
    echo "Dependency installation needs root. You'll be prompted for your sudo password."
fi

PKGS="aircrack-ng reaver iw iproute2 python3-venv python3-pip"
OPTIONAL="hcxdumptool hcxtools mdk4"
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
    echo "System packages already present (aircrack-ng, reaver/wash, iw, iproute2)."
fi

# Optional extra tooling (will be used if installed; not required for wififu)
if ! command -v hcxdumptool >/dev/null 2>&1; then
    printf 'Install optional extra Wi-Fi tools (%s)? [y/N] ' "$OPTIONAL"
    read -r ans || ans=N
    case "$ans" in
        [yY]*) # shellcheck disable=SC2086
               DEBIAN_FRONTEND=noninteractive $APT install -y $OPTIONAL ;;
        *) echo "Skipping optional tools." ;;
    esac
fi

# Python venv + requirements
if [ ! -x .venv/bin/python ] || ! .venv/bin/python -m pip --version >/dev/null 2>&1; then
    rm -rf .venv
    python3 -m venv --system-site-packages .venv
fi
.venv/bin/python -m pip install -q -r requirements.txt
chmod +x wififu wififu_app.py

echo
echo "Ready. Run ./wififu (or 'wififu' alias)."
echo "Note: actions run with sudo -n; configure passwordless sudo locally or run as root."
