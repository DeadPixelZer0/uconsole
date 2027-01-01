"""Ask a local gpsd for a new position. No remote lookup or GPS history file."""

import json
import socket
import time


def fix():
    try:
        with socket.create_connection(("127.0.0.1", 2947), timeout=1) as stream:
            stream.sendall(b'?WATCH={"enable":true,"json":true};\n')
            pending = b""
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                stream.settimeout(max(0.05, deadline - time.monotonic()))
                chunk = stream.recv(8192)
                if not chunk or len(pending) > 65536:
                    break
                pending += chunk
                while b"\n" in pending:
                    line, pending = pending.split(b"\n", 1)
                    data = json.loads(line)
                    if data.get("class") == "TPV" and data.get("mode", 0) >= 2:
                        lat, lon = float(data["lat"]), float(data["lon"])
                        if -90 <= lat <= 90 and -180 <= lon <= 180:
                            return dict(lat=lat, lon=lon)
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return dict(error="No GPS fix. Try Browser or enter coordinates.")
