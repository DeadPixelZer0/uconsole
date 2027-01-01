"""SQLite persistence for DARKMESH messages, packets, and settings."""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any


DATA_DIR = Path.home() / ".local" / "share" / "darkmesh"
DB_PATH = DATA_DIR / "darkmesh.db"


class MeshStorage:
    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        cur = self.conn.cursor()
        cur.executescript(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                chat_key TEXT NOT NULL,
                direction TEXT NOT NULL,
                sender_id TEXT NOT NULL,
                sender_name TEXT NOT NULL,
                to_id TEXT NOT NULL,
                channel INTEGER NOT NULL DEFAULT 0,
                text TEXT NOT NULL,
                rssi INTEGER,
                snr REAL,
                hops INTEGER,
                packet_id INTEGER,
                ack_status TEXT DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_messages_chat ON messages(chat_key, ts);

            CREATE TABLE IF NOT EXISTS packets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                packet_id INTEGER,
                from_id TEXT,
                to_id TEXT,
                channel INTEGER,
                portnum TEXT,
                hops INTEGER,
                rssi INTEGER,
                snr REAL,
                raw_hex TEXT,
                decoded_json TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_packets_ts ON packets(ts);

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )
        self.conn.commit()

    def save_message(
        self,
        chat_key: str,
        direction: str,
        sender_id: str,
        sender_name: str,
        to_id: str,
        channel: int,
        text: str,
        rssi: int | None = None,
        snr: float | None = None,
        hops: int | None = None,
        packet_id: int | None = None,
        ack_status: str = "",
        ts: float | None = None,
    ) -> int:
        cur = self.conn.cursor()
        cur.execute(
            """
            INSERT INTO messages
            (ts, chat_key, direction, sender_id, sender_name, to_id, channel, text, rssi, snr, hops, packet_id, ack_status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ts if ts is not None else time.time(),
                chat_key,
                direction,
                sender_id,
                sender_name,
                to_id,
                channel,
                text,
                rssi,
                snr,
                hops,
                packet_id,
                ack_status,
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def update_ack(self, packet_id: int, status: str) -> None:
        self.conn.execute(
            "UPDATE messages SET ack_status = ? WHERE packet_id = ?",
            (status, packet_id),
        )
        self.conn.commit()

    def get_messages(self, chat_key: str, limit: int = 200) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT * FROM (
                SELECT * FROM messages WHERE chat_key = ? ORDER BY ts DESC LIMIT ?
            ) ORDER BY ts ASC
            """,
            (chat_key, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_chat_keys(self) -> list[str]:
        rows = self.conn.execute(
            "SELECT chat_key, MAX(ts) AS last_ts FROM messages GROUP BY chat_key ORDER BY last_ts DESC"
        ).fetchall()
        return [r["chat_key"] for r in rows]

    def save_packet(self, pkt: dict[str, Any]) -> None:
        self.conn.execute(
            """
            INSERT INTO packets
            (ts, packet_id, from_id, to_id, channel, portnum, hops, rssi, snr, raw_hex, decoded_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                pkt.get("ts", time.time()),
                pkt.get("packet_id"),
                pkt.get("from_id", ""),
                pkt.get("to_id", ""),
                pkt.get("channel", 0),
                pkt.get("portnum", "UNKNOWN"),
                pkt.get("hops"),
                pkt.get("rssi"),
                pkt.get("snr"),
                pkt.get("raw_hex", ""),
                pkt.get("decoded_json", "{}"),
            ),
        )
        self.conn.commit()

    def get_recent_packets(self, limit: int = 250) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT * FROM (
                SELECT * FROM packets ORDER BY ts DESC LIMIT ?
            ) ORDER BY ts ASC
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def export_packets_json(self, out_path: Path, limit: int = 2000) -> int:
        rows = self.get_recent_packets(limit=limit)
        out_path.write_text(json.dumps(rows, indent=2), encoding="utf-8")
        return len(rows)

    def get_setting(self, key: str, default: str = "") -> str:
        row = self.conn.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
            (key, str(value)),
        )
        self.conn.commit()

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:
            pass
