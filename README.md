# uConsole tools

Independent utilities for the ClockworkPi uConsole. Each tool lives under
[`tools/`](tools/) with its own setup instructions, dependencies and tests.
Install only the tools you want.

## Catalog

| Tool | Purpose | Requirements |
| --- | --- | --- |
| [GEOFRONT](tools/geofront/) | Keyboard-driven terminal dashboard for WiFi, system readings, SSH, file transfers and field notes | Linux, Python 3.9+, 60×18 terminal |
| [darksecklabz](tools/darksecklabz/) | Animated ASCII skull and crossbones with red digital rain at startup | uConsole CM4, Kali Linux, Plymouth script plugin |
| [Mayhem Mobile for uConsole](tools/mayhem-mobile/) | Offline launcher and native audio for RocketGod’s Mayhem Mobile SDR | CM4, ARM64 Kali Linux, HackRF, Chromium |
| [DARKMESH](tools/darkmesh/) | Cyberdeck PyQt6 Meshtastic LoRa, GNSS, offline-cached Map, Wiretap, Wi-Fi & MQTT desktop console with custom icon | uConsole CM4, Debian/Kali, PyQt6, USB LoRa (`meshtasticd` or serial) / Wi-Fi |

## Getting started

Clone the collection once, then follow the README in the tool's directory.

```sh
git clone https://github.com/DeadPixelZer0/uconsole.git
cd uconsole/tools/geofront
```

If you already have the original GEOFRONT checkout, run these commands from
its root to switch to the new layout.

```sh
git pull --ff-only
cd tools/geofront
./install.sh
./geofront
```

Existing notes and reference files stay in `~/.local/share/geofront/`.

## Adding a tool

1. Create `tools/<name>/` using a short lowercase name with hyphens if needed.
2. Keep the source, launcher, installer, assets and tests together in that directory.
3. Include a README covering hardware, dependencies, setup, usage and a quick test.
4. Ignore generated files locally and store user data outside the checkout.
5. Add a row to the catalog linking to the tool's directory.

Reserve the repository root for collection-wide documentation and configuration.
