import sqlite3
import os
import json

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "jarvis.db")


def _conn():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with _conn() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS memory (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id    INTEGER,
                timestamp  TEXT DEFAULT (datetime('now','localtime')),
                user_input TEXT NOT NULL,
                response   TEXT,
                tool_used  TEXT,
                tool_args  TEXT
            )
        """)
        # Migrate existing v7 databases without exposing old global history
        # to newly registered accounts.
        columns = {row["name"] for row in con.execute("PRAGMA table_info(memory)")}
        if "user_id" not in columns:
            con.execute("ALTER TABLE memory ADD COLUMN user_id INTEGER")
        con.execute("CREATE INDEX IF NOT EXISTS idx_memory_user_id_id ON memory(user_id, id)")
        con.commit()


def save_interaction(user_id: int, user_input: str, response: str,
                     tool_used: str = None, tool_args: dict = None):
    with _conn() as con:
        con.execute(
            "INSERT INTO memory (user_id, user_input, response, tool_used, tool_args) "
            "VALUES (?, ?, ?, ?, ?)",
            (user_id, user_input, response, tool_used,
             json.dumps(tool_args) if tool_args else None)
        )
        con.commit()


def get_history(user_id: int, limit: int = 20) -> list:
    limit = max(1, min(int(limit), 100))
    with _conn() as con:
        rows = con.execute(
            "SELECT id, timestamp, user_input, response, tool_used, tool_args "
            "FROM memory WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (user_id, limit)
        ).fetchall()
    return [
        {
            "id": r["id"], "time": r["timestamp"], "input": r["user_input"],
            "response": r["response"], "tool": r["tool_used"],
            "args": json.loads(r["tool_args"]) if r["tool_args"] else None
        }
        for r in rows
    ]


def get_conversation_context(user_id: int, turns: int = 10) -> list:
    with _conn() as con:
        rows = con.execute(
            "SELECT user_input, response FROM memory "
            "WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (user_id, turns)
        ).fetchall()
    messages = []
    for row in reversed(rows):
        messages.append({"role": "user", "content": row["user_input"]})
        messages.append({"role": "assistant", "content": row["response"] or ""})
    return messages


def get_stats(user_id: int) -> dict:
    with _conn() as con:
        total = con.execute(
            "SELECT COUNT(*) FROM memory WHERE user_id = ?", (user_id,)
        ).fetchone()[0]
        tools = con.execute(
            "SELECT tool_used, COUNT(*) FROM memory "
            "WHERE user_id = ? AND tool_used IS NOT NULL GROUP BY tool_used",
            (user_id,)
        ).fetchall()
    return {"total_interactions": total, "tool_usage": {r[0]: r[1] for r in tools}}


def clear_history(user_id: int):
    with _conn() as con:
        con.execute("DELETE FROM memory WHERE user_id = ?", (user_id,))
        con.commit()
    return "History cleared."
