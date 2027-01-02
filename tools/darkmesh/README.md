# DARKMESH

Cyberdeck-styled PyQt6 **Meshtastic LoRa + USB GNSS + Wi-Fi** desktop console built specifically for the **ClockworkPi uConsole (1280×720)**.

## Hardware

- **ClockworkPi uConsole** (CM4 / ARM64 Kali Linux, Raspberry Pi OS, or Debian)
- **Meshtastic Radio** (any of the following):
  - **CH341 SX1262 USB LoRa dongle (`1a86:5512`)** (MeshStick 1262 / MeshToad / etc.) via Linux-native `meshtasticd` — with automatic USB hotplug & FIFO reset
  - **Serial Meshtastic boards** (ESP32-S3, CP210x, RAK4631/nRF52, CH9102)
  - **Wi-Fi / LAN Meshtastic nodes** discovered automatically via Avahi mDNS (`_meshtastic._tcp`)
- **USB GPS Dongle** (optional — e.g. Quectel LC86L / u-blox / NMEA via `gpsd`). When unplugged or indoors without a satellite fix, DARKMESH automatically falls back to **uConsole Wi-Fi / Network geolocation** or a saved **Fixed Pin**.

## Features

- **Left Cyber-Rail Navigation & 4 Live Hacker Themes** (`DARKSEC CRIMSON`, `MATRIX EMERALD`, `AMBER CRT`, `CYBER VIOLET`)
- **Operator Profiles & Full Persistence** (`~/.local/share/darkmesh/profiles.json`): remembers identity, LoRa region/preset/TX power, MQTT bridge settings, Wi-Fi/hardware links, location fallback/pin, map layer/center/zoom, radar range, and theme across restarts
- **`COMMS` (`Ctrl+1`)**: Encrypted Channel & Direct Message chat, ACK tracking, `+LOC` coordinate insert, SQLite history (`~/.local/share/darkmesh/darkmesh.db`)
- **`NODES` (`Ctrl+2`)**: Mesh KPI strip, signal quality bars (`▂▄▆█`), distance/bearing, RF sparkline, 1-click Traceroute / Request Position / Request Telemetry
- **`MAP` (`Ctrl+3`)**: Interactive offline-cached Web Mercator maps (**Dark Map**, **Street**, **Satellite**), **HOLO 3D** wireframe holographic globe with live ballistic signal arcs, **SKY-MESH** live ADS-B aircraft & ISS fusion (`✈ SKY`), plus 1-click toggle to the animated **Polar Radar Scope**
- **`GNSS` (`Ctrl+4`)**: Multi-constellation satellite skyplot, C/N0 SNR bar chart, Maidenhead grid square, live `gpsd`/NMEA stream, automatic Wi-Fi location fallback, and Fixed Pin override
- **`TAP` (`Ctrl+5`)**: Real-time LoRa packet sniffer with portnum filtering, classic Hex + ASCII payload dump, decoded Protobuf JSON inspector, and JSON export
- **`CORE` (`Ctrl+6`)**: **Spectral Core** living RF oscilloscope + Matrix hex rain + packet shockwaves + uConsole CM4 temp/battery HUD, plus **`SHADOW AI`** offline Ollama LLM mesh responder (`@ai` / `!ai`)
- **`WIFI` (`Ctrl+7`)**: Built-in `nmcli` Wi-Fi scanner/connector, mDNS LAN Meshtastic node discovery, and **Meshtastic MQTT-over-Wi-Fi Bridge** configuration
- **`CFG` (`Ctrl+8`)**: Profile switcher, live theme picker, LoRa region switcher (defaults to `US`, switchable to any Meshtastic region), Long/Short Name + Role editor (also accessible from the top bar callsign badge), AES-256 channel manager with 256-bit key generator, and 1-click **USB Dongle Auto-Detect**
- **Top HUD Controls**: 1-click **`RF ONLY` ↔ `RF + WIFI`** off-grid toggle, **`⟳ DETECT`** USB dongle auto-detect, **`⊕ TX POS`**, tactical **Quick-Macro Bar** with watchword alerts, procedural **Node Cyber-Sigils**, and synthesized cyberdeck **Sound FX** (`♪ SFX`)

## Installation

Clone the repository and run the installer as your normal desktop user:

```sh
git clone https://github.com/DeadPixelZer0/uconsole.git
cd uconsole/tools/darkmesh
./install.sh
```

`install.sh` automatically:
1. Checks and installs missing system & Python dependencies (`PyQt6`, `pyserial`, `python3-meshtastic`, `gpsd`, `avahi-daemon`, `network-manager`, `fonts-firacode`).
2. Installs and configures `meshtasticd` with CH341 SX1262 USB hotplug udev rules, FIFO reset helper, and `gpsd` integration.
3. Installs **DARKMESH** to `~/tools/darkmesh`, CLI launcher to `~/.local/bin/darkmesh`, the **Applications Menu** entry, and a trusted **Desktop shortcut** (`DARKMESH.desktop`) with the custom glowing icon.
4. Runs `test_darkmesh.py` to verify the installation.

## Usage

Launch **DARKMESH** from your **Desktop icon**, **Applications Menu → Network / Utility**, or run `darkmesh` in a terminal.

- `Ctrl+1`–`Ctrl+7`: Switch views
- `Ctrl+G`: Broadcast active position to the mesh
- `F11` (or `▣ FULL`): Toggle fullscreen
- Click your callsign badge (top bar) anytime to change your **Long Name** and **Short Name**

## Quick Test

```sh
python3 test_darkmesh.py
```
