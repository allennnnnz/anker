"""Small, local event store shared by agent hooks and the display daemon."""
from contextlib import contextmanager
import sqlite3
import time

from .config import state_dir


class EventStore:
    def __init__(self, path=None):
        self.path = path or state_dir() / "display" / "events.sqlite3"
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self._db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS events (
                id TEXT PRIMARY KEY, source TEXT NOT NULL, session TEXT NOT NULL,
                kind TEXT NOT NULL, title TEXT NOT NULL, created REAL NOT NULL,
                expires REAL, state TEXT NOT NULL, project TEXT NOT NULL DEFAULT '')""")
            if "project" not in {row[1] for row in db.execute("PRAGMA table_info(events)")}:
                db.execute("ALTER TABLE events ADD COLUMN project TEXT NOT NULL DEFAULT ''")

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=2)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def emit(self, event_id, source, session, kind, title, now=None, project=""):
        if kind not in ("needs_action", "completed", "notice"):
            raise ValueError("Unsupported display event")
        if not all(isinstance(x, str) and x for x in (event_id, source, session, title)):
            raise ValueError("Event identity and title are required")
        now = time.time() if now is None else now
        expires = None if kind == "needs_action" else now + 60
        with self._db() as db:
            db.execute("""INSERT INTO events
                (id, source, session, kind, title, created, expires, state, project)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?)
                ON CONFLICT(id) DO UPDATE SET title=excluded.title,
                created=excluded.created, expires=excluded.expires, state='active',
                project=excluded.project""",
                       (event_id, source, session, kind, title[:120], now, expires, project[:28]))

    def resolve(self, source, session):
        with self._db() as db:
            db.execute("DELETE FROM events WHERE source=? AND session=? AND kind='needs_action'",
                       (source, session))

    def clear_completed(self, source, session):
        with self._db() as db:
            db.execute("DELETE FROM events WHERE source=? AND session=? AND kind='completed'",
                       (source, session))

    def active(self, now=None):
        now = time.time() if now is None else now
        with self._db() as db:
            db.execute("DELETE FROM events WHERE expires IS NOT NULL AND expires <= ?", (now,))
            rows = db.execute("""SELECT id, source, session, kind, title, created, project
                FROM events WHERE state='active'
                ORDER BY CASE kind WHEN 'needs_action' THEN 0 WHEN 'notice' THEN 1 ELSE 2 END,
                created DESC""").fetchall()
        return [dict(row) for row in rows]
