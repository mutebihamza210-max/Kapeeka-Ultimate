import os

import psycopg
from psycopg.rows import dict_row


class PgRow(dict):
    def __init__(self, data):
        super().__init__(data)
        self._values = list(data.values())

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._values[key]
        return super().__getitem__(key)


def _row_factory(cursor):
    make_row = dict_row(cursor)
    return lambda values: PgRow(make_row(values))


def _convert_placeholders(query):
    converted = []
    quote = None
    line_comment = False
    block_comment = False
    index = 0

    while index < len(query):
        char = query[index]
        following = query[index + 1] if index + 1 < len(query) else ""

        if line_comment:
            converted.append(char)
            if char == "\n":
                line_comment = False
        elif block_comment:
            converted.append(char)
            if char == "*" and following == "/":
                converted.append(following)
                index += 1
                block_comment = False
        elif quote:
            converted.append(char)
            if char == quote:
                if following == quote:
                    converted.append(following)
                    index += 1
                else:
                    quote = None
        elif char == "-" and following == "-":
            converted.extend((char, following))
            index += 1
            line_comment = True
        elif char == "/" and following == "*":
            converted.extend((char, following))
            index += 1
            block_comment = True
        elif char in ("'", '"'):
            quote = char
            converted.append(char)
        elif char == "?":
            converted.append("%s")
        else:
            converted.append(char)

        index += 1

    return "".join(converted)


class PgCursor:
    def __init__(self, cursor, lastrowid=None, first_row=None):
        self._cursor = cursor
        self.lastrowid = lastrowid
        self._first_row = first_row
        self._has_first_row = first_row is not None

    def fetchone(self):
        if self._has_first_row:
            self._has_first_row = False
            return self._first_row
        return self._cursor.fetchone()

    def fetchall(self):
        rows = []
        if self._has_first_row:
            self._has_first_row = False
            rows.append(self._first_row)
        rows.extend(self._cursor.fetchall())
        return rows

    def __iter__(self):
        return iter(self.fetchall())


class PgConnection:
    def __init__(self):
        database_url = os.environ.get("DATABASE_URL")
        if not database_url:
            raise RuntimeError("Set DATABASE_URL to your PostgreSQL connection URL.")
        self._conn = psycopg.connect(database_url, row_factory=_row_factory)

    def execute(self, query, params=()):
        pg_query = _convert_placeholders(query)
        cursor = self._conn.cursor()
        cursor.execute(pg_query, params)

        first_row = None
        lastrowid = None
        if pg_query.lstrip().upper().startswith("INSERT") and "RETURNING" in pg_query.upper():
            first_row = cursor.fetchone()
            if first_row is not None and "id" in first_row:
                lastrowid = first_row["id"]

        return PgCursor(cursor, lastrowid, first_row)

    def commit(self):
        self._conn.commit()

    def close(self):
        self._conn.close()


IntegrityError = psycopg.IntegrityError


def get_db():
    return PgConnection()
