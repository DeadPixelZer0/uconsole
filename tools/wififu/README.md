# wififu (uConsole / Kali)

Small Textual TUI for Wi-Fi recon on the uConsole (works well with the Alfa `wlan1`).

## What it does
- Scans nearby APs (nmcli / iw) and shows a live signal bar graph + table
- Select a target AP and run authorized recon/offensive actions:
  - Deauth burst (`aireplay-ng --deauth 5`) (monitor mode)
  - Targeted capture (`airodump-ng` pcap/csv, 30s) (monitor mode)
  - WPS scan (`wash`) (monitor mode)
  - Airodump target view
- Monitor mode toggle via `airmon-ng`

## Install & run
```sh
cd /home/kali/tools/wififu
./install.sh
./wififu
```

Arasaka corporate-ops styling: red/black/gold signal matrix, target dossier, offensive protocol buttons, and comms log.

`install.sh` checks for and installs missing packages (`aircrack-ng`, `reaver` for `wash`, `iw`, `iproute2`, `python3-venv`/`python3-pip`), optionally installs `hcxdumptool`/`hcxtools`/`mdk4`, and sets up the Python venv (`textual`). It prompts for your sudo password only if needed. No sudoers file is shipped.

Keys: `r` rescan, `m` toggle monitor mode, `i` cycle interface, `1/2/3` actions, `q` quit. `Esc` aborts an action confirmation.

## Notes
- **Authorized testing only.** Deauth/capture actions are disruptive.
- Actions that transmit/capture raw 802.11 require monitor mode (`m`).
- Commands use `sudo -n` (passwordless sudo) so the TUI doesn't hang; `./install.sh` can configure the scoped sudoers rule, or run the app as root.
- Captures/logs: `~/captures/wififu/` and `~/.local/share/wififu/logs/`.
- For the Alfa USB adapter use `wlan1` (driver must be loaded; see the wardrive tool notes).
