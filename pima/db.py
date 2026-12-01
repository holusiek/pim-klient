from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from flask import current_app, g


CHANNELS = [
    ("allegro", "Allegro", "Źródło główne", "disconnected", 0, "#ff5a00"),
    ("empik", "Empik", "Marketplace", "disconnected", 0, "#ef3340"),
    ("erli", "ERLI", "Marketplace", "disconnected", 0, "#5b46d8"),
    ("inpost", "InPost Von Halsky", "Marketplace", "disconnected", 0, "#ffcc00"),
    ("woocommerce", "WooCommerce", "Sklep", "disconnected", 0, "#96588a"),
    ("sellasist", "Sellasist", "System sprzedaży", "disconnected", 0, "#0f8b8d"),
    ("tiktok", "TikTok Shop", "Marketplace", "disconnected", 0, "#111111"),
]


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        database = Path(current_app.config["DATABASE"])
        database.parent.mkdir(parents=True, exist_ok=True)
        g.db = sqlite3.connect(database)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
        g.db.execute("PRAGMA busy_timeout = 15000")
        g.db.execute("PRAGMA journal_mode = WAL")
    return g.db


def close_db(_error=None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db() -> None:
    db = get_db()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS channels (
            slug TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            kind TEXT NOT NULL,
            state TEXT NOT NULL,
            coverage INTEGER NOT NULL,
            color TEXT NOT NULL,
            active INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            allegro_id TEXT UNIQUE NOT NULL,
            sku TEXT NOT NULL,
            ean TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL,
            category TEXT NOT NULL,
            price REAL NOT NULL,
            stock INTEGER NOT NULL,
            status TEXT NOT NULL,
            quality INTEGER NOT NULL,
            description TEXT NOT NULL,
            params_json TEXT NOT NULL,
            images_json TEXT NOT NULL,
            issues_json TEXT NOT NULL,
            source_hash TEXT NOT NULL,
            raw_source_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS product_channels (
            product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
            channel_slug TEXT NOT NULL REFERENCES channels(slug) ON DELETE CASCADE,
            status TEXT NOT NULL,
            remote_id TEXT,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (product_id, channel_slug)
        );
        CREATE TABLE IF NOT EXISTS activities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            action TEXT NOT NULL,
            channel_slug TEXT,
            product_id INTEGER,
            status TEXT NOT NULL,
            message TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY CHECK(id=1),
            username TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL,
            auth_version INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS login_attempts (
            address TEXT PRIMARY KEY,
            failures INTEGER NOT NULL,
            until REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS connections (
            slug TEXT PRIMARY KEY REFERENCES channels(slug),
            secret BLOB NOT NULL,
            state TEXT NOT NULL DEFAULT 'configured',
            message TEXT NOT NULL DEFAULT '',
            checked_at TEXT,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS mappings (
            slug TEXT NOT NULL,
            category TEXT NOT NULL,
            config_json TEXT NOT NULL,
            PRIMARY KEY(slug, category)
        );
        CREATE TABLE IF NOT EXISTS channel_settings (
            slug TEXT PRIMARY KEY REFERENCES channels(slug) ON DELETE CASCADE,
            match_key TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS offer_presence (
            product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
            channel_slug TEXT NOT NULL REFERENCES channels(slug) ON DELETE CASCADE,
            state TEXT NOT NULL,
            remote_id TEXT,
            message TEXT NOT NULL DEFAULT '',
            checked_at TEXT NOT NULL,
            PRIMARY KEY(product_id,channel_slug)
        );
        CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            state TEXT NOT NULL,
            result_json TEXT,
            created_at TEXT NOT NULL,
            finished_at TEXT
        );
        CREATE TABLE IF NOT EXISTS plans (
            id TEXT PRIMARY KEY,
            mode TEXT NOT NULL,
            operations_json TEXT NOT NULL,
            expires_at REAL NOT NULL,
            consumed INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_products_sku ON products(sku);
        CREATE INDEX IF NOT EXISTS idx_products_ean ON products(ean);
        CREATE INDEX IF NOT EXISTS idx_activities_created ON activities(created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_jobs_created ON jobs(created_at DESC);
        """
    )
    db.executemany(
        "INSERT OR IGNORE INTO channels (slug, name, kind, state, coverage, color) VALUES (?, ?, ?, ?, ?, ?)",
        CHANNELS,
    )
    db.executemany(
        "UPDATE channels SET name=?, kind=?, color=? WHERE slug=?",
        [(name, kind, color, slug) for slug, name, kind, _state, _coverage, color in CHANNELS],
    )
    db.executemany(
        "INSERT OR IGNORE INTO channel_settings(slug,match_key,updated_at) VALUES (?,?,?)",
        [(slug,key,now_iso()) for slug,key in (
            ('empik','sku'),('erli','allegro_id'),('inpost','sku'),
            ('woocommerce','sku'),('sellasist','sku'),('tiktok','sku'))],
    )
    user_columns={row['name'] for row in db.execute('PRAGMA table_info(users)')}
    if 'auth_version' not in user_columns:
        db.execute('ALTER TABLE users ADD COLUMN auth_version INTEGER NOT NULL DEFAULT 1')
    db.execute("UPDATE channels SET state='disconnected', coverage=0 WHERE slug NOT IN (SELECT slug FROM connections)")
    db.commit()
