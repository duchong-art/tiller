"""node:sqlite 的 Python 对应物：标准库 sqlite3，runs / events / eval / votes 四张表。"""
from __future__ import annotations

import json
import sqlite3
import threading
from typing import Any, Optional

from .config import DB_PATH, VAR_DIR

_lock = threading.Lock()


def _conn() -> sqlite3.Connection:
    VAR_DIR.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB_PATH, check_same_thread=False)
    c.execute("PRAGMA journal_mode=WAL")
    return c


def init_db() -> None:
    with _lock, _conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS runs(
          id TEXT PRIMARY KEY, task_id TEXT, profile TEXT, provider TEXT,
          status TEXT, metrics TEXT, created_at REAL
        );
        CREATE TABLE IF NOT EXISTS events(
          run_id TEXT, seq INTEGER, type TEXT, payload TEXT,
          PRIMARY KEY(run_id, seq)
        );
        CREATE TABLE IF NOT EXISTS evals(
          id TEXT PRIMARY KEY, status TEXT, items TEXT, created_at REAL
        );
        CREATE TABLE IF NOT EXISTS votes(
          eval_id TEXT, task_id TEXT, vote TEXT, note TEXT,
          PRIMARY KEY(eval_id, task_id)
        );
        """)


def record_run(run_id: str, task_id: str, profile: str, provider: str) -> None:
    import time
    with _lock, _conn() as c:
        c.execute("INSERT OR REPLACE INTO runs VALUES(?,?,?,?,?,NULL,?)",
                  (run_id, task_id, profile, provider, "running", time.time()))


def finish_run(run_id: str, metrics: dict[str, Any]) -> None:
    with _lock, _conn() as c:
        c.execute("UPDATE runs SET status=?, metrics=? WHERE id=?",
                  ("done" if metrics.get("success") else "failed", json.dumps(metrics, ensure_ascii=False), run_id))


def append_event(run_id: str, seq: int, type_: str, payload: dict[str, Any]) -> None:
    with _lock, _conn() as c:
        c.execute("INSERT OR REPLACE INTO events VALUES(?,?,?,?)",
                  (run_id, seq, type_, json.dumps(payload, ensure_ascii=False)))


def list_runs(limit: int = 30) -> list[dict[str, Any]]:
    with _lock, _conn() as c:
        rows = c.execute("SELECT id,task_id,profile,provider,status,metrics,created_at FROM runs "
                         "ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    return [{"id": r[0], "taskId": r[1], "profile": r[2], "provider": r[3], "status": r[4],
             "metrics": json.loads(r[5]) if r[5] else None, "createdAt": r[6]} for r in rows]


def get_run_events(run_id: str) -> Optional[list[dict[str, Any]]]:
    with _lock, _conn() as c:
        rows = c.execute("SELECT seq,type,payload FROM events WHERE run_id=? ORDER BY seq", (run_id,)).fetchall()
    if not rows:
        return None
    return [{"seq": r[0], "type": r[1], "payload": json.loads(r[2])} for r in rows]


def save_eval(eval_id: str, status: str, items: list[dict[str, Any]]) -> None:
    import time
    with _lock, _conn() as c:
        c.execute("INSERT OR REPLACE INTO evals VALUES(?,?,?,?)",
                  (eval_id, status, json.dumps(items, ensure_ascii=False), time.time()))


def get_eval(eval_id: str) -> Optional[dict[str, Any]]:
    with _lock, _conn() as c:
        row = c.execute("SELECT status,items,created_at FROM evals WHERE id=?", (eval_id,)).fetchone()
        votes = c.execute("SELECT task_id,vote,note FROM votes WHERE eval_id=?", (eval_id,)).fetchall()
    if not row:
        return None
    return {"id": eval_id, "status": row[0], "items": json.loads(row[1]), "createdAt": row[2],
            "votes": {v[0]: {"vote": v[1], "note": v[2]} for v in votes}}


def save_vote(eval_id: str, task_id: str, vote: str, note: str) -> None:
    with _lock, _conn() as c:
        c.execute("INSERT OR REPLACE INTO votes VALUES(?,?,?,?)", (eval_id, task_id, vote, note))
