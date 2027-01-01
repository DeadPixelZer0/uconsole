# darksecklabz

A Plymouth boot theme for the ClockworkPi uConsole CM4 running ARM64 Kali Linux. Red ASCII rain falls behind a skull and crossbones. The theme rotates the artwork clockwise on the native 720×1280 panel.

![Animated preview of the darksecklabz boot screen](preview.gif)

## Install

For systems that start Plymouth from the root filesystem. Requires Python 3, sudo, Plymouth and its script plugin (Debian packages `plymouth` and `plymouth-themes`). From this directory, record the current theme, then run the installer.

```sh
sudo plymouth-set-default-theme
./install.sh
```

The installer selects the theme without editing the kernel command line. If your system loads Plymouth from an initramfs, rebuild it using your distribution's procedure before rebooting.

On Raspberry Pi firmware setups using `/boot/firmware/cmdline.txt`, save a backup and edit the existing single line.

```sh
sudo cp -n /boot/firmware/cmdline.txt /boot/firmware/cmdline.txt.before-darksecklabz
sudoedit /boot/firmware/cmdline.txt
```

Append missing flags `quiet splash`. If a serial console is configured and you want the splash on the panel, also append `plymouth.ignore-serial-consoles`. Preserve all existing drive and console settings. Reboot when ready and check that rain moves toward the keyboard.

## Test and customize

Run `python3 check.py` here to parse the script using the ARM64 Plymouth plugin. This checks syntax only. The GIF is a simulated preview. To regenerate the artwork and preview, install `python3-pil` and `fonts-dejavu-core`, then run `python3 build.py` and rerun the installer.

## Undo

Select the previous theme with `sudo plymouth-set-default-theme kali` (replace `kali` with the name you recorded). Remove only the flags you added, using your backup for comparison. Rebuild the initramfs if required by your setup.
