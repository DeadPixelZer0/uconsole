# Wardrive (uConsole CM4)

A terminal TUI wardriving rig for the ClockworkPi uConsole (CM4). It captures Wi-Fi, Bluetooth/BLE, and GPS, stores what it sees, and exports WiGLE-1.6 CSV for upload to WiGLE and WDGWars.

## What it uses
- **Wi-Fi**: Alfa AWUS036ACS (`wlan1`, `0bda:0811` RTL8811AU/8821AU) via the Kismet `linuxwifi` source (monitor + channel hop).
- **Bluetooth**: built-in uConsole HCI (`hci0`) via the Kismet `linuxbluetooth` source.
- **GPS**: USB GPS on `/dev/ttyUSB0` (CH340 NMEA). Live NMEA is shown in the UI and Kismet tags captures with location.
- **LoRa / mesh dongle**: detected and shown (CH341 `1a86:5512`). No automatic mesh decoder is bundled; the port is surfaced in *GPS & Mesh*.

It runs **Kismet** as the capture engine (`kismet_server --override ...`) and stores captures in:
- Kismet DB / WiGLE CSV in `~/wardrive/`
- the TUI's own index at `~/.config/wardrive/captures.db` (for fast browsing/upload)

## Install
```sh
cd ~/tools/wardrive
./install.sh
```

`install.sh` checks for and installs missing packages (`kismet` + capture plugins, `gpsd`/`gpsd-clients`, `python3-venv`/`python3-pip`) and creates the Python venv (`textual`, `requests`, `pyserial`). It will prompt for your sudo password only if needed.

Capture starts Kismet with `sudo -n`, so configure passwordless sudo locally for `/usr/bin/kismet` (or run the app as root). No sudoers file is shipped with this repo.

The Alfa Wi-Fi driver (`88XXau`, e.g. `realtek-rtl88xxau-dkms`) must be loaded for `wlan1` capture.

## Run
```sh
./wardrive
```

Keys:
- `s` start/stop capture
- `e` export WiGLE 1.6 CSV
- `u` upload panel
- `1..8` switch panels, `r` refresh, `?` help, `q` quit

## Panels
- **Live**: running totals and recent captures.
- **Devices**: searchable/filterable list (AP / BLE / all) + export.
- **Detail**: full record for the selected device.
- **GPS & Mesh**: live fix/NMEA and attached rig (Alfa/GPS/mesh/BT).
- **Upload**: save WiGLE API name+token and WDGWars API key, export and upload.
- **Sessions**: `~/wardrive` files; import an existing `.kismet` DB into the browser.
- **Settings**: interfaces, GPS device/baud, hop, log dir, home exclusion radius.
- **Logs**: Kismet log tail.

## Uploads
- **WiGLE**: `POST https://api.wigle.net/api/v2/file/upload` (Basic auth: API name + token) with WiGLE-1.6 CSV.
- **WDGWars**: `POST https://wdgwars.pl/api/upload-csv` with `X-API-Key` and WiGLE-1.6 CSV.

Only personally collected, real observations should be uploaded (both services prohibit fabricated/spoofed data). "Exclude home radius" drops points near a configured home coordinate from exports.

## Notes
- Capture needs the Alfa driver loaded (`88XXau`) and the GPS plugged in at `/dev/ttyUSB0`.
- If the GPS isn't present, capture still works (Wi-Fi/BT) and GPS is skipped.
- The CH341 `1a86:5512` is detected as a mesh-capable serial/I2C adapter; add a Meshtastic/serial decoder if you want mesh node logging (the TUI already surfaces BTLE devices).
