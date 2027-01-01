#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3 -m venv --system-site-packages .venv || { echo "Install python3-venv first."; exit 1; }
.venv/bin/pip install -q 'textual==3.7.1' requests pyserial
chmod +x wardrive
echo "Ready. Run ./wardrive (needs passwordless sudo for Kismet capture)."
