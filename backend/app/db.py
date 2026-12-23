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
        # 评测打分由 Keel 内核负责，这里只缓存内核批次，Tiller 不另记一套账
        cols = {row[1] for row in c.execute("PRAGMA table_info(evals)").fetchall()}
        if "keel" not in cols:
            c.execute("ALTER TABLE evals ADD COLUMN keel TEXT")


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


def save_eval(eval_id: str, status: str, items: list[dict[str, Any]], keel: Optional[dict[str, Any]] = None) -> None:
    import time
    with _lock, _conn() as c:
        if keel is None:
            c.execute("INSERT INTO evals(id,status,items,created_at) VALUES(?,?,?,?) "
                      "ON CONFLICT(id) DO UPDATE SET status=excluded.status, items=excluded.items",
                      (eval_id, status, json.dumps(items, ensure_ascii=False), time.time()))
        else:
            c.execute("INSERT INTO evals(id,status,items,created_at,keel) VALUES(?,?,?,?,?) "
                      "ON CONFLICT(id) DO UPDATE SET status=excluded.status, items=excluded.items, keel=excluded.keel",
                      (eval_id, status, json.dumps(items, ensure_ascii=False), time.time(),
                       json.dumps(keel, ensure_ascii=False)))


def get_eval(eval_id: str) -> Optional[dict[str, Any]]:
    with _lock, _conn() as c:
        row = c.execute("SELECT status,items,created_at,keel FROM evals WHERE id=?", (eval_id,)).fetchone()
        votes = c.execute("SELECT task_id,vote,note FROM votes WHERE eval_id=?", (eval_id,)).fetchall()
    if not row:
        return None
    return {"id": eval_id, "status": row[0], "items": json.loads(row[1]), "createdAt": row[2],
            "keel": json.loads(row[3]) if row[3] else None,
            "votes": {v[0]: {"vote": v[1], "note": v[2]} for v in votes}}


def list_evals(limit: int = 20) -> list[dict[str, Any]]:
    """历史批次只回摘要，整包 items 由前端按 id 再取详情。"""
    size = max(1, min(int(limit or 20), 50))
    with _lock, _conn() as c:
        rows = c.execute(
            "SELECT id,status,items,keel,created_at FROM evals ORDER BY created_at DESC LIMIT ?", (size,)
        ).fetchall()
    out: list[dict[str, Any]] = []
    for eval_id, status, items, keel, created_at in rows:
        parsed = json.loads(items)
        core = json.loads(keel) if keel else None
        out.append({
            "id": eval_id,
            "status": status,
            "createdAt": created_at,
            "count": len(parsed),
            "provider": next((str(i.get("provider") or "") for i in parsed if i.get("provider")), ""),
            "keelBatchId": (core or {}).get("batchId"),
        })
    return out


def save_vote(eval_id: str, task_id: str, vote: str, note: str) -> None:
    with _lock, _conn() as c:
        c.execute("INSERT OR REPLACE INTO votes VALUES(?,?,?,?)", (eval_id, task_id, vote, note))
