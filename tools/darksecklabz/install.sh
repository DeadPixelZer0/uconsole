#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3 check.py
sudo install -d /usr/share/plymouth/themes/darksecklabz
sudo install -m 644 theme/*.png theme/darksecklabz.script theme/darksecklabz.plymouth /usr/share/plymouth/themes/darksecklabz/
sudo plymouth-set-default-theme darksecklabz
echo "Theme selected. See README.md for firmware boot flags."
