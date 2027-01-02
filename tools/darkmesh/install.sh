#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if (( EUID == 0 )); then
  echo "Run ./install.sh as your normal desktop user (not root). sudo will be used where needed." >&2
  exit 1
fi

echo "==> [1/6] Checking system dependencies..."
base_pkgs=(
  python3
  python3-pyqt6
  python3-serial
  python3-protobuf
  python3-pubsub
  gpsd
  gpsd-clients
  avahi-daemon
  avahi-utils
  network-manager
  curl
  gnupg
  ca-certificates
  xdg-user-dirs
  libglib2.0-bin
  desktop-file-utils
)

optional_pkgs=(
  python3-meshtastic
  fonts-firacode
)

missing=()
for p in "${base_pkgs[@]}"; do
  if ! dpkg-query -W -f='${Status}' "$p" 2>/dev/null | grep -q 'ok installed'; then
    missing+=("$p")
  fi
done

for p in "${optional_pkgs[@]}"; do
  if ! dpkg-query -W -f='${Status}' "$p" 2>/dev/null | grep -q 'ok installed'; then
    if apt-cache show "$p" >/dev/null 2>&1; then
      missing+=("$p")
    fi
  fi
done

if (( ${#missing[@]} )); then
  echo "==> Installing missing APT packages: ${missing[*]}"
  sudo apt-get update
  sudo apt-get install -y --no-remove "${missing[@]}"
else
  echo "==> All base APT dependencies already installed."
fi

# Fallback to pip if python3-meshtastic wasn't available in distro APT
if ! python3 -c "import meshtastic" >/dev/null 2>&1; then
  echo "==> Installing Python meshtastic library via pip..."
  python3 -m pip install --user --break-system-packages meshtastic pypubsub pyserial 2>/dev/null \
    || python3 -m pip install --user meshtastic pypubsub pyserial
fi

echo "==> [2/6] Checking meshtasticd Linux native LoRa daemon..."
if ! command -v meshtasticd >/dev/null 2>&1; then
  echo "==> Adding official Meshtastic openSUSE Build Service repository..."
  obs_suite="Debian_13"
  if [[ -r /etc/os-release ]]; then
    # shellcheck disable=SC1091
    . /etc/os-release
    case "${VERSION_CODENAME:-}" in
      bookworm) obs_suite="Debian_12" ;;
      trixie|kali-rolling|forky|sid) obs_suite="Debian_13" ;;
    esac
  fi
  curl -fsSL "https://download.opensuse.org/repositories/network:Meshtastic:beta/${obs_suite}/Release.key" \
    | gpg --dearmor --yes \
    | sudo tee /etc/apt/trusted.gpg.d/network_Meshtastic_beta.gpg >/dev/null
  echo "deb http://download.opensuse.org/repositories/network:/Meshtastic:/beta/${obs_suite}/ /" \
    | sudo tee /etc/apt/sources.list.d/network_Meshtastic_beta.list >/dev/null
  sudo apt-get update
  if ! sudo apt-get install -y meshtasticd; then
    echo "WARN: meshtasticd package install failed for ${obs_suite}. You can still use Serial or Wi-Fi Meshtastic nodes." >&2
  fi
else
  echo "==> meshtasticd already installed."
fi

echo "==> [3/6] Configuring USB LoRa (CH341 SX1262), GPS (gpsd), and mDNS (avahi)..."
sudo tee /usr/local/sbin/reset-ch341-lora.py >/dev/null <<'PYEOF'
#!/usr/bin/env python3
import fcntl, glob, os
USBDEVFS_RESET = 21780
for dev in glob.glob("/sys/bus/usb/devices/*"):
    try:
        vid = open(os.path.join(dev, "idVendor")).read().strip().lower()
        pid = open(os.path.join(dev, "idProduct")).read().strip().lower()
        if vid == "1a86" and pid == "5512":
            bus = int(open(os.path.join(dev, "busnum")).read().strip())
            num = int(open(os.path.join(dev, "devnum")).read().strip())
            path = f"/dev/bus/usb/{bus:03d}/{num:03d}"
            with open(path, "wb") as f:
                fcntl.ioctl(f, USBDEVFS_RESET, 0)
            print(f"Reset CH341 USB device {path}")
    except Exception:
        pass
PYEOF
sudo chmod 755 /usr/local/sbin/reset-ch341-lora.py

sudo tee /usr/local/sbin/darkmesh-radio-helper >/dev/null <<'SHEOF'
#!/usr/bin/env bash
set -euo pipefail
/usr/local/sbin/reset-ch341-lora.py || true
sleep 0.4
systemctl restart meshtasticd.service
SHEOF
sudo chmod 755 /usr/local/sbin/darkmesh-radio-helper

# Allow current user passwordless 1-click USB LoRa dongle reset/detect inside DARKMESH
echo "${USER} ALL=(root) NOPASSWD: /usr/local/sbin/darkmesh-radio-helper" \
  | sudo tee /etc/sudoers.d/darkmesh-radio >/dev/null
sudo chmod 440 /etc/sudoers.d/darkmesh-radio
sudo visudo -cf /etc/sudoers.d/darkmesh-radio >/dev/null

# Hotplug udev rule for CH341 SX1262 USB LoRa stick (1a86:5512)
sudo tee /etc/udev/rules.d/99-ch341-meshtastic.rules >/dev/null <<'UDEV'
SUBSYSTEM=="usb", ATTR{idVendor}=="1a86", ATTR{idProduct}=="5512", MODE="0666", GROUP="plugdev", ACTION=="add", RUN+="/bin/systemctl restart --no-block meshtasticd.service"
UDEV
sudo udevadm control --reload-rules || true
sudo udevadm trigger --subsystem-match=usb || true

# Ensure user is in dialout/plugdev for serial GPS or serial Meshtastic dongles
sudo usermod -aG dialout,plugdev "$USER" 2>/dev/null || true

# Configure gpsd for hotplug USB GPS dongles
if [[ -f /etc/default/gpsd ]]; then
  if ! grep -q 'GPSD_OPTIONS="-n"' /etc/default/gpsd 2>/dev/null; then
    sudo tee /etc/default/gpsd >/dev/null <<'GPSDEOF'
START_DAEMON="true"
DEVICES=""
GPSD_OPTIONS="-n"
USBAUTO="true"
GPSDEOF
  fi
fi
sudo systemctl enable --now gpsd.socket gpsd.service 2>/dev/null || true
sudo systemctl enable --now avahi-daemon.service 2>/dev/null || true

# Configure meshtasticd if installed
if [[ -d /etc/meshtasticd ]]; then
  sudo mkdir -p /etc/meshtasticd/config.d /etc/systemd/system/meshtasticd.service.d
  if [[ ! -f /etc/meshtasticd/config.d/10-gpsd.yaml ]]; then
    sudo tee /etc/meshtasticd/config.d/10-gpsd.yaml >/dev/null <<'YAML'
GPS:
  GpsdHost: localhost
  GpsdPort: 2947
YAML
  fi
  if ! ls /etc/meshtasticd/config.d/*lora*.yaml >/dev/null 2>&1; then
    if [[ -f /etc/meshtasticd/available.d/lora-usb-meshstick-1262.yaml ]]; then
      sudo cp /etc/meshtasticd/available.d/lora-usb-meshstick-1262.yaml /etc/meshtasticd/config.d/20-lora-usb.yaml
    fi
  fi
  sudo tee /etc/systemd/system/meshtasticd.service.d/10-ch341-reset.conf >/dev/null <<'DROPIN'
[Service]
ExecStartPre=-/usr/local/sbin/reset-ch341-lora.py
ExecStartPre=/bin/sleep 0.5
Restart=always
RestartSec=3
DROPIN
  sudo systemctl daemon-reload
  sudo systemctl enable meshtasticd.service 2>/dev/null || true
  if lsusb 2>/dev/null | grep -qi "1a86:5512"; then
    sudo /usr/local/sbin/darkmesh-radio-helper || true
    sleep 2
    if command -v meshtastic >/dev/null 2>&1; then
      if meshtastic --host localhost --get lora.region 2>/dev/null | grep -q "UNSET"; then
        echo "==> Setting initial default LoRa region to US (changeable anytime in DARKMESH)..."
        meshtastic --host localhost --set lora.region US --set position.gps_mode ENABLED || true
      fi
    fi
  fi
fi

echo "==> [4/6] Installing DARKMESH application files..."
runtime="$HOME/tools/darkmesh"
mkdir -p "$runtime" "$HOME/.local/bin" "$HOME/.local/share/applications"

for f in ai_worker.py app.py config_store.py gps_worker.py holo_globe.py map_widget.py mesh_worker.py sky_worker.py sound_fx.py spectral_widget.py storage.py theme.py widgets.py wifi_worker.py darkmesh.png darkmesh.svg README.md; do
  install -m644 "$f" "$runtime/$f"
done
chmod 755 "$runtime/app.py"
install -m755 launch.sh "$HOME/.local/bin/darkmesh"

echo "==> [5/6] Installing Application Menu entry and Desktop shortcut with custom icon..."
app_desktop="$HOME/.local/share/applications/darkmesh.desktop"
cat > "$app_desktop" <<DESKTOP
[Desktop Entry]
Version=1.0
Type=Application
Name=DARKMESH
GenericName=Tactical Meshtastic & GNSS Console
Comment=DarkSec Meshtastic LoRa + USB GPS + Wi-Fi Desktop Console
Exec=$HOME/.local/bin/darkmesh
Icon=$runtime/darkmesh.png
Terminal=false
Categories=Network;Utility;HamRadio;
StartupNotify=true
StartupWMClass=DARKMESH
DESKTOP
chmod 755 "$app_desktop"
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true

desktop_dir=$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")
if [[ -n "$desktop_dir" && "$desktop_dir" != "$HOME" ]]; then
  mkdir -p "$desktop_dir"
  desk_file="$desktop_dir/DARKMESH.desktop"
  install -m755 "$app_desktop" "$desk_file"
  gio set "$desk_file" metadata::trusted true 2>/dev/null || true
  gio set "$desk_file" metadata::xfce-exe-checksum "$(sha256sum "$desk_file" | cut -d' ' -f1)" 2>/dev/null || true
fi

echo "==> [6/6] Running DARKMESH verification test..."
python3 test_darkmesh.py

echo ""
echo "DARKMESH installed successfully!"
echo "  - Desktop icon : ${desktop_dir}/DARKMESH.desktop"
echo "  - App menu     : Applications -> Network / Utility -> DARKMESH"
echo "  - Terminal     : darkmesh"
