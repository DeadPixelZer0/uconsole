#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
if (( EUID == 0 )); then echo 'Run as your desktop user.' >&2; exit 1; fi
packages=(build-essential curl ca-certificates chromium hackrf python3 python3-numpy python3-scipy python3-sounddevice xdg-user-dirs libglib2.0-bin)
missing=()
for p in "${packages[@]}"; do
  if ! dpkg-query -W -f='${Status}' "$p" 2>/dev/null | grep -q 'ok installed'; then missing+=("$p"); fi
done
if (( ${#missing[@]} )); then
  sudo apt-get update
  sudo apt-get install --no-remove "${missing[@]}"
fi
runtime="$HOME/tools/mayhem-mobile"
mkdir -p "$HOME/tools" "$HOME/.local/bin" "$HOME/.local/share/applications" "$HOME/.config/systemd/user"
stage=$(mktemp -d "$HOME/tools/.mayhem-install.XXXXXX")
trap 'rm -rf -- "$stage"' EXIT
python3 prepare.py "$stage/www"
cp receiver.py gps.py server.py channel.c test_dsp.py "$stage/"
gcc -O3 -ffast-math -fPIC -shared channel.c -lm -o "$stage/channel.so"
OPENBLAS_NUM_THREADS=1 /usr/bin/python3 "$stage/test_dsp.py"
if [[ -e "$runtime" && ! -f "$runtime/server.py" ]]; then
  echo "Unrecognized folder at $runtime. Leaving it untouched." >&2
  exit 1
fi
systemctl --user stop mayhem-mobile.service 2>/dev/null || true
if [[ -e "$runtime" ]]; then
  backup=$(mktemp -d "$HOME/tools/.mayhem-backup.XXXXXX")
  mv "$runtime" "$backup/previous"
  echo "Previous version saved at $backup/previous"
fi
mv "$stage" "$runtime"
trap - EXIT
install -m755 launch.sh "$HOME/.local/bin/mayhem-mobile"
install -m644 mayhem-mobile.service "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
app="$HOME/.local/share/applications/mayhem-mobile.desktop"
cat > "$app" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Mayhem Mobile SDR
Comment=Mayhem Mobile by RocketGod with uConsole audio
Exec="$HOME/.local/bin/mayhem-mobile"
Icon=$runtime/www/icon.svg
Terminal=false
Categories=AudioVideo;Audio;
DESKTOP
desktop=$(xdg-user-dir DESKTOP)
if [[ -n "$desktop" && "$desktop" != "$HOME" ]]; then
  mkdir -p "$desktop"
  file="$desktop/mayhem-mobile.desktop"
  install -m755 "$app" "$file"
  gio set "$file" metadata::trusted true || true
  gio set "$file" metadata::xfce-exe-checksum "$(sha256sum "$file" | cut -d' ' -f1)" || true
fi
echo 'Installed. Open Mayhem Mobile SDR in your applications menu.'
