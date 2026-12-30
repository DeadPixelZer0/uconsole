# GEOFRONT

Run ./geofront in a Linux terminal. Use 60 columns by 18 rows or larger.
Navigate with arrows and Enter or use 1–9 and 0 for settings. Esc returns
home and Ctrl+Q exits. F1–F10 also work if your terminal forwards them.

## CM4 installation

On Raspberry Pi OS with Python 3.9+ run

    sudo apt install git python3-venv iproute2 openssh-client
    git clone https://github.com/DeadPixelZer0/uconsole.git
    cd uconsole/tools/geofront
    ./install.sh
    ./geofront

Installation needs internet. Packet Lab optionally uses capinfos from
wireshark-common for capture metadata. No capture privileges are needed.
Offline panels work without a network after installation. WiFi depends on
/proc/net/wireless. Battery requires a Linux power_supply capacity reading.
Eco mode reduces sensor polling from every two seconds to every ten.

Use absolute paths or ~/ for files. SSH uses your normal OpenSSH configuration.
Send File previews the destination on Enter. Press Enter again to send or Esc to cancel.
Example input is user@host "/home/pi/my report.txt". A same-name file can
be overwritten. Use only trusted destinations.

Notes are plain text in ~/.local/share/geofront/notes.txt. Avoid secrets.
Put text references in ~/.local/share/geofront/docs/ for offline search.
HAR summary reads local files up to 32 MiB and shows host and status counts.
Customize plugins.py with trusted Python functions. Run tests with
.venv/bin/python test_deck.py.

The dashboard shows WiFi receive and transmit rates from Linux interface
counters. F2 keeps the last 42 samples for the active interface. Missing
readings appear as dots and are excluded from min, average and max.
F10 changes the sampling interval. Compact mode activates below 24 rows.
Unsubmitted text stays in memory while switching panels, until exit.
