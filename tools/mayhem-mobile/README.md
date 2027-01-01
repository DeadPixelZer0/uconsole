# Mayhem Mobile for the ClockworkPi uConsole CM4

An unofficial Linux installer and audio adaptation for **[Mayhem Mobile](https://github.com/RocketGod-git/mayhem-mobile) by [RocketGod](https://github.com/RocketGod-git)**. The original application, interface and decoders are RocketGod's work with the [upstream contributors](https://github.com/RocketGod-git/mayhem-mobile#credits). The in-app credits are preserved.

RocketGod also offers [the original browser app](https://rocketgod.dev/mayhem-mobile/) for Linux and other platforms. This adaptation adds a local receiver for the CM4, a compact layout, offline startup, scan controls and a receiver position dialog in the same window.

![Mayhem Mobile Audio running on the uConsole with a live HackRF spectrum](screenshots/audio.png)

## Install

Tested on a 4 GB CM4 running ARM64 Kali Linux, Xfce, a 1280×720 display and a HackRF One in HackRF mode. Use a desktop session with systemd user services. Installation needs internet access. The installer uses sudo for missing Debian packages and runs the application as your own user.

For a new checkout, run

```sh
sudo apt-get install git
git clone https://github.com/DeadPixelZer0/uconsole.git
cd uconsole/tools/mayhem-mobile
./install.sh
```

If you already have this repository, run `git pull --ff-only` in its root, then `cd tools/mayhem-mobile` and `./install.sh`. Close the application before reinstalling. The script downloads 52 pinned upstream files, verifies their SHA-256 checksums, applies the local changes, builds the C filter and tests the five demodulators. An existing installation gets backed up under `~/tools/.mayhem-backup.*/previous`.

1. Put the PortaPack in **HackRF mode** and connect the radio with a USB data cable. Close any other program using it.
2. Open **Mayhem Mobile SDR** from the desktop or applications menu. You can also run `~/.local/bin/mayhem-mobile`. The first launch can take several seconds.
3. In **Audio**, choose WFM, turn the volume down and tune a known local FM station. Check for a moving waterfall and the 48 kHz indicator.
4. If Chromium requests device access when you switch tabs, select your radio and click **Connect**. The native receiver releases USB when leaving Audio.

## Scan

![Scan menu with seek, favorites and range search](screenshots/scan.png)

- **Seek up** looks for a stronger signal above the dial, up to 200 steps per run. Choose a channel spacing in kHz. Press **Stop** to interrupt. Seek uses the visible spectrum to skip quiet channels and can miss weak signals.
- **Favorites** cycles through saved frequencies. Use the star to save at least two first.
- **Range search** opens the upstream Search tool. It uses WebUSB.

## Location and Flights

![Receiver location dialog with GPS, browser and manual entry](screenshots/location.png)

Use **Location** to set the receiver position. Enter decimal degrees and press **Save** for offline use. South and west are negative. The selection is stored in this application's local Chromium profile. **GPS** requests a fix from local gpsd on port 2947. Auto detection checks gpsd periodically, respects a saved manual pin, and can use an already permitted browser fix. Choose **Auto detect** to replace a manual pin or **Clear** to remove the saved position and cached estimate. **Browser** depends on location permission and a working location provider. Neither button creates a GPS fix without a position source.

The optional **Area ≈** fallback contacts ipwho.is, which sees the public IP address. It caches a rounded map center locally for offline use. VPNs and mobile providers can put this estimate far from the receiver. It is never sent to the aircraft decoder as a GPS fix. No GPS feed was exposed by our H4M over USB in HackRF mode.

**Flights** listens at 1090 MHz. Check for **RX live** to confirm samples are arriving. The **Decoder live** indicator means the worker is processing samples. The frame count and aircraft list indicate actual decoding. With no receiver fix, the map can center on the first aircraft that reports a position. A position helps with single-frame position decoding. With no fix the decoder can use paired position messages. If counts stay at zero, check antenna suitability, reception and USB access. The test setup verified live samples and decoded a reference aircraft in an isolated software test. Live aircraft reception was unconfirmed.

## Offline use and limits

The launcher starts a local server at `127.0.0.1:18764`. The interface and local radio reception work without internet after installation. New map tiles, live online data, chat and updates still need a connection. Online map requests may disclose the area viewed.

Native Audio is receive-only, with 48 kHz mono output, a 1.8 MHz visible span and WFM, NFM, AM, USB and LSB modes. **Use WebUSB** restores the original receiver for upstream features such as RDS, other radio types or wider spans. Other tabs use the original web implementation. Feature coverage varies by radio. Heavy CPU load can still interrupt playback. Close other browser windows if the buffer gap counter climbs.

## Checks and troubleshooting

From this directory, run

```sh
gcc -O3 -ffast-math -fPIC -shared channel.c -lm -o channel.so
python3 test_dsp.py
python3 test_receiver.py
systemctl --user status mayhem-mobile.service
journalctl --user -u mayhem-mobile.service -n 30
```

The optional `test_ui.py` and `test_adsb.py` use `python3-selenium`, `chromium-driver` and the running local service. Close the live radio window first to reduce load. The tests use disposable browser profiles. The ADS-B test feeds reference frames to a separate worker entirely in memory. No transmitter is involved.

Check `hackrf_info` with the application closed if the radio is missing. After a new install, unplug and reconnect the radio to pick up USB permissions. Receiver diagnostics are in `~/.cache/mayhem-mobile-rx.log`. The installer uses Chromium, Python 3, NumPy, SciPy, sounddevice, HackRF tools, GCC, curl and XDG desktop utilities.

## Remove

Close the window, run `systemctl --user stop mayhem-mobile.service`, then remove the following installation files. Keep any changes or recordings you need first.

```sh
rm -f ~/.config/systemd/user/mayhem-mobile.service ~/.local/bin/mayhem-mobile
rm -f ~/.local/share/applications/mayhem-mobile.desktop
rm -f "$(xdg-user-dir DESKTOP)/mayhem-mobile.desktop"
systemctl --user daemon-reload
```

Move `~/tools/mayhem-mobile` to the trash. The dedicated profile at `~/.local/share/mayhem-mobile-browser` holds saved settings, favorites and location. Remove it separately if you also want to erase that data.

## Source and license

[GPL-3.0](LICENSE). Adaptation for DeadPixelZer0's uConsole collection, modified 2027-01-01. [Original source at 539b175](https://github.com/RocketGod-git/mayhem-mobile/tree/539b1759b4e8ff6a239a5924849c59c7d28ab591) and [upstream deployment at e0b88c8](https://github.com/RocketGod-git/mayhem-mobile/tree/e0b88c870d8561d2e4c3dfd3bfa8cae08d5d587b) correspond to Mayhem Mobile 0.9.113. This directory contains the adaptation source and installation scripts. It does not redistribute the APK or compiled upstream bundle. Later upstream releases require a new manifest and compatibility check.
