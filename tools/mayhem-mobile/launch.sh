#!/bin/sh
set -e
systemctl --user start mayhem-mobile.service
url=http://127.0.0.1:18764/
curl --retry 30 --retry-delay 1 --retry-connrefused -fs "${url}version.json" >/dev/null
exec /usr/bin/chromium --user-data-dir="$HOME/.local/share/mayhem-mobile-browser" --no-first-run --no-default-browser-check --disable-background-timer-throttling --disable-renderer-backgrounding --disable-gpu --start-maximized --window-size=1230,628 --app="${url}"
