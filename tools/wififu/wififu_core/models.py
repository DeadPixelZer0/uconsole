from __future__ import annotations

from dataclasses import dataclass, field
from time import time


@dataclass
class AccessPoint:
    bssid: str
    ssid: str = ""
    channel: str = ""
    freq: int = 0
    signal: int = -100  # dBm-ish / quality normalized
    security: str = ""
    vendor: str = ""
    last_seen: float = field(default_factory=time)

    @property
    def key(self) -> str:
        return self.bssid.upper()

    @property
    def label(self) -> str:
        return self.ssid or "<hidden>"

    def signal_bar(self, width: int = 20) -> str:
        # signal is usually -100..-20 dBm or 0..100 quality
        s = self.signal
        if s > 0:
            pct = min(100, s)
        else:
            pct = max(0, min(100, 2 * (s + 100)))
        filled = int(round((pct / 100) * width))
        return "█" * filled + "░" * (width - filled)
