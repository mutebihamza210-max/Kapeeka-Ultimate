"""Kapeeka Ultimate — Local SQLite Adapter (shared across all modules)."""
import os
import sqlite3

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.abspath(os.path.join(BASE_DIR, ".."))
DB_PATH = os.path.join(ROOT_DIR, "kapeeka.db")


class LocalRow(dict):
    """Mutable row supporting both column-name dict access and integer index access."""

    def __init__(self, row):
        self._keys = list(row.keys())
        self._values = [row[k] for k in self._keys]
        super().__init__(zip(self._keys, self._values))

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._values[key]
        return super().__getitem__(key)

    def __setitem__(self, key, value):
        if isinstance(key, int):
            col = self._keys[key]
            self._values[key] = value
            super().__setitem__(col, value)
            return
        super().__setitem__(key, value)
        if key in self._keys:
            self._values[self._keys.index(key)] = value
        else:
            self._keys.append(key)
            self._values.append(value)


def _wrap_row(row):
    if row is None or isinstance(row, LocalRow):
        return row
    if isinstance(row, sqlite3.Row):
        return LocalRow(row)
    return row


class LocalCursor:
    def __init__(self, cursor, first_row=None):
        self._cursor = cursor
        self._first_row = _wrap_row(first_row)
        self._has_first_row = first_row is not None
        self.lastrowid = cursor.lastrowid
        self.rowcount = cursor.rowcount

    def fetchone(self):
        if self._has_first_row:
            self._has_first_row = False
            return self._first_row
        return _wrap_row(self._cursor.fetchone())

    def fetchall(self):
        rows = []
        if self._has_first_row:
            self._has_first_row = False
            rows.append(self._first_row)
        rows.extend(_wrap_row(r) for r in self._cursor.fetchall())
        return rows

    def __iter__(self):
        return iter(self.fetchall())


class LocalConnection:
    def __init__(self):
        self._conn = sqlite3.connect(DB_PATH, timeout=30.0)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA busy_timeout = 30000")
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute("PRAGMA foreign_keys = ON")

    def execute(self, query, params=()):
        cur = self._conn.cursor()
        cur.execute(query, params)
        first_row = None
        if query.strip().upper().startswith("INSERT") and "RETURNING" in query.upper():
            try:
                first_row = _wrap_row(cur.fetchone())
                if first_row is not None:
                    cur.lastrowid = first_row["id"] if isinstance(first_row, LocalRow) else first_row[0]
            except Exception:
                first_row = None
        return LocalCursor(cur, first_row)

    def executescript(self, script):
        self._conn.executescript(script)
        self._conn.commit()

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type is not None:
            self.rollback()
        else:
            self.commit()
        self.close()
        return False


IntegrityError = sqlite3.IntegrityError


def get_db():
    return LocalConnection()
