#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3 -m venv .venv || { echo "Install python3-venv first."; exit 1; }
.venv/bin/python -m pip install 'textual==3.7.1'
echo 'Ready. Run ./geofront'
