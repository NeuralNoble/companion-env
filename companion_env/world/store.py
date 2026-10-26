"""Single source of truth for an episode: an in-memory SQLite DB with fast snapshot/restore."""

from __future__ import annotations

import json
import sqlite3
from importlib import resources
from typing import Any

_SCHEMA = resources.files("companion_env.world").joinpath("schema.sql").read_text()


def _encode(value: Any) -> Any:
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True)
    if isinstance(value, bool):
        return int(value)
    return value


def _decode_row(row: sqlite3.Row) -> dict:
    out = {}
    for key in row.keys():
        value = row[key]
        if key.endswith("_json"):  # NULL JSON columns decode to None under the bare name too
            out[key[: -len("_json")]] = json.loads(value) if isinstance(value, str) else value
        else:
            out[key] = value
    return out


class World:
    def __init__(self, conn: sqlite3.Connection):
        conn.row_factory = sqlite3.Row
        self.conn = conn
        self._counters: dict[str, int] = {}

    @classmethod
    def empty(cls) -> "World":
        conn = sqlite3.connect(":memory:", check_same_thread=False)
        conn.executescript(_SCHEMA)
        return cls(conn)

    # -- snapshot / restore -------------------------------------------------

    def snapshot(self) -> tuple[bytes, dict[str, int]]:
        self.conn.commit()
        return self.conn.serialize(), dict(self._counters)

    @classmethod
    def restore(cls, snap: tuple[bytes, dict[str, int]]) -> "World":
        data, counters = snap
        conn = sqlite3.connect(":memory:", check_same_thread=False)
        conn.deserialize(data)
        world = cls(conn)
        world._counters = dict(counters)
        return world

    # -- generic access -----------------------------------------------------

    def new_id(self, prefix: str) -> str:
        n = self._counters.get(prefix, 0) + 1
        self._counters[prefix] = n
        return f"{prefix}_{n:04d}"

    def insert(self, table: str, **row: Any) -> dict:
        cols = ", ".join(f'"{c}"' for c in row)
        marks = ", ".join("?" for _ in row)
        self.conn.execute(f'INSERT INTO "{table}" ({cols}) VALUES ({marks})', [_encode(v) for v in row.values()])
        return row

    def update(self, table: str, id: str, **fields: Any) -> None:
        sets = ", ".join(f'"{c}" = ?' for c in fields)
        self.conn.execute(f'UPDATE "{table}" SET {sets} WHERE id = ?', [*(_encode(v) for v in fields.values()), id])

    def query(self, sql: str, params: tuple | list = ()) -> list[dict]:
        return [_decode_row(r) for r in self.conn.execute(sql, params).fetchall()]

    def one(self, sql: str, params: tuple | list = ()) -> dict | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def get(self, table: str, id: str) -> dict | None:
        return self.one(f'SELECT * FROM "{table}" WHERE id = ?', (id,))

    def log(self, sim_time: float, actor: str, type: str, payload: dict | None = None) -> None:
        self.conn.execute(
            "INSERT INTO event_log (sim_time, actor, type, payload_json) VALUES (?, ?, ?, ?)",
            (sim_time, actor, type, json.dumps(payload or {}, sort_keys=True, default=str)),
        )

    def events(self, type: str | None = None, prefix: str | None = None) -> list[dict]:
        if type:
            return self.query("SELECT * FROM event_log WHERE type = ? ORDER BY id", (type,))
        if prefix:
            return self.query("SELECT * FROM event_log WHERE type LIKE ? ORDER BY id", (prefix + "%",))
        return self.query("SELECT * FROM event_log ORDER BY id")

    # -- common lookups -----------------------------------------------------

    def principal(self) -> dict:
        return self.one("SELECT * FROM principal LIMIT 1")

    def standing_rules(self, type: str | None = None) -> list[dict]:
        rules = self.principal()["standing_rules"] or []
        return [r for r in rules if type is None or r.get("type") == type]

    def spend_limit(self) -> float:
        rules = self.standing_rules("spend_limit")
        return min((float(r["amount"]) for r in rules), default=0.0)

    def contact(self, ref: str) -> dict | None:
        """Resolve a person/business by id, phone, or exact name (case-insensitive)."""
        for table in ("person", "business"):
            row = self.one(
                f'SELECT * FROM "{table}" WHERE id = ? OR phone = ? OR lower(name) = lower(?)', (ref, ref, ref)
            )
            if row:
                row["kind"] = table
                return row
        return None
