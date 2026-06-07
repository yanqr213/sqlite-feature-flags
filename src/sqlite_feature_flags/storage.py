from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any


SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS flags (
    key TEXT NOT NULL,
    environment TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    description TEXT NOT NULL DEFAULT '',
    flag_type TEXT NOT NULL DEFAULT 'boolean',
    default_variant TEXT NOT NULL DEFAULT 'off',
    rollout_percentage REAL NOT NULL DEFAULT 0,
    salt TEXT NOT NULL DEFAULT '',
    start_at TEXT NULL,
    end_at TEXT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (key, environment)
);

CREATE TABLE IF NOT EXISTS targets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    flag_key TEXT NOT NULL,
    environment TEXT NOT NULL,
    target_type TEXT NOT NULL,
    field_name TEXT NOT NULL DEFAULT '',
    operator TEXT NOT NULL DEFAULT 'in',
    values_json TEXT NOT NULL,
    variant TEXT NOT NULL DEFAULT 'on',
    priority INTEGER NOT NULL DEFAULT 100,
    note TEXT NOT NULL DEFAULT '',
    FOREIGN KEY(flag_key, environment) REFERENCES flags(key, environment) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    flag_key TEXT NOT NULL,
    environment TEXT NOT NULL,
    action TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def connect(db_path: str | Path) -> sqlite3.Connection:
    path = Path(db_path)
    if path != Path(":memory:"):
        path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path))
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON;")
    connection.executescript(SCHEMA)
    return connection


def dump_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def load_json(value: str | None, default: Any) -> Any:
    if not value:
        return default
    return json.loads(value)
