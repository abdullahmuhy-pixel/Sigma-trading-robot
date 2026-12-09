"""Backup and restore of everything Sigma has stored: learned model, settings, paper trades, analyses,
journal, alerts, chat, bot and copy trades. Used to move Sigma to a new database.

Backup  -> one gzip-compressed JSON file you download and keep.
Restore -> uploads that file into whatever database Sigma is connected to now. It REPLACES what is
           there (a fresh database already has a few rows Sigma wrote on startup), all in one go while
           nothing else can write, then sets the id counters past the restored rows.
"""
from __future__ import annotations

import gzip
import json
import time

from . import db

TABLES = ["kv", "analyses", "trades", "alerts", "bot_trades", "copy_trades", "saved_analyses", "push_subs", "chat", "ideas", "idea_likes", "live_accounts", "live_trades"]
VERSION = 1
BATCH = 300


def columns(table: str) -> list[str]:
    if db.backend() == "postgres":
        rows = db.q("SELECT column_name FROM information_schema.columns WHERE table_schema = current_schema() "
                    "AND table_name = ? ORDER BY ordinal_position", (table,))
        return [r["column_name"] for r in rows]
    return [r["name"] for r in db.q(f"PRAGMA table_info({table})")]


def export() -> bytes:
    out = {"app": "sigma", "version": VERSION, "exported_at": time.time(), "backend": db.backend(), "tables": {}}
    for t in TABLES:
        try:
            out["tables"][t] = db.q(f"SELECT * FROM {t}" + (" ORDER BY id" if t != "kv" else ""))
        except Exception:
            out["tables"][t] = []          # a table this version doesn't have yet
    raw = json.dumps(out, default=str, separators=(",", ":")).encode()
    return gzip.compress(raw, compresslevel=6)


def summary(blob: bytes) -> dict:
    d = _load(blob)
    return {"exported_at": d["exported_at"], "rows": {t: len(r) for t, r in d["tables"].items()}}


def _load(blob: bytes) -> dict:
    try:
        raw = gzip.decompress(blob) if blob[:2] == b"\x1f\x8b" else blob
        d = json.loads(raw)
    except Exception:
        raise ValueError("That file isn't a PipsTribe backup.")
    if d.get("app") != "sigma" or "tables" not in d:
        raise ValueError("That file isn't a PipsTribe backup.")
    if int(d.get("version", 0)) > VERSION:
        raise ValueError("This backup is from a newer PipsTribe version - update first.")
    return d


def restore(blob: bytes) -> dict:
    d = _load(blob)
    counts = {}
    with db._lock:                         # nothing else writes while the database is being replaced
        for t in TABLES:
            rows = d["tables"].get(t)
            if rows is None:
                continue
            have = set(columns(t))
            if not have:
                continue
            db.execute(f"DELETE FROM {t}")
            n = 0
            for i in range(0, len(rows), BATCH):
                chunk = rows[i:i + BATCH]
                cols = [c for c in chunk[0] if c in have]
                if not cols:
                    continue
                one = "(" + ",".join("?" for _ in cols) + ")"
                params = [r.get(c) for r in chunk for c in cols]
                db.execute(f"INSERT INTO {t} ({','.join(cols)}) VALUES " + ",".join(one for _ in chunk), params)
                n += len(chunk)
            counts[t] = n
            if db.backend() == "postgres" and "id" in have:
                db.execute(f"SELECT setval(pg_get_serial_sequence('{t}', 'id'), "
                           f"GREATEST((SELECT COALESCE(MAX(id), 0) FROM {t}), 1))")
    try:
        from . import learning
        learning._model = None              # reload the restored model on next use
    except Exception:
        pass
    return {"restored": counts, "exported_at": d["exported_at"]}
