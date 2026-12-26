import argparse
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path

import psycopg
from psycopg import sql

from init_pg_schema import POSTGRES_SCHEMA, initialize_schema


ROOT_DIR = Path(__file__).resolve().parent
DEFAULT_SQLITE_PATH = ROOT_DIR / "kapeeka.db"
POSTGRES_TABLES = tuple(
    re.findall(r"CREATE TABLE IF NOT EXISTS\s+([a-z_]+)", POSTGRES_SCHEMA, re.IGNORECASE)
)


def quote_sqlite_identifier(identifier):
    return '"' + identifier.replace('"', '""') + '"'


def open_sqlite_readonly(path):
    uri = path.resolve().as_uri() + "?mode=ro"
    return sqlite3.connect(uri, uri=True)


def inspect_sqlite_database(path):
    if not path.is_file():
        raise FileNotFoundError(f"SQLite database not found: {path}")

    conn = open_sqlite_readonly(path)
    try:
        violations = conn.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise RuntimeError(
                f"SQLite database contains {len(violations)} foreign-key violation(s); "
                "fix them before migrating."
            )

        tables = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        missing_tables = sorted(set(tables) - set(POSTGRES_TABLES))
        if missing_tables:
            raise RuntimeError(
                "PostgreSQL schema has no destination for SQLite table(s): "
                + ", ".join(missing_tables)
            )

        counts = {}
        columns = {}
        dependencies = {table: set() for table in tables}
        for table in tables:
            quoted_table = quote_sqlite_identifier(table)
            columns[table] = [
                row[1] for row in conn.execute(f"PRAGMA table_info({quoted_table})")
            ]
            counts[table] = conn.execute(
                f"SELECT COUNT(*) FROM {quoted_table}"
            ).fetchone()[0]
            for foreign_key in conn.execute(
                f"PRAGMA foreign_key_list({quoted_table})"
            ):
                parent_table = foreign_key[2]
                if parent_table in dependencies and parent_table != table:
                    dependencies[table].add(parent_table)

        return counts, columns, dependency_order(tables, dependencies)
    finally:
        conn.close()


def dependency_order(tables, dependencies):
    remaining = {table: set(dependencies[table]) for table in tables}
    ordered = []

    while remaining:
        ready = sorted(table for table, parents in remaining.items() if not parents)
        if not ready:
            cycle = ", ".join(sorted(remaining))
            raise RuntimeError(
                "SQLite foreign keys contain a dependency cycle that this migration "
                f"cannot safely order: {cycle}"
            )

        ordered.extend(ready)
        for table in ready:
            del remaining[table]
        for parents in remaining.values():
            parents.difference_update(ready)

    return ordered


def migrate(path, database_url):
    counts, source_columns, tables = inspect_sqlite_database(path)
    total_rows = sum(counts.values())

    with closing(open_sqlite_readonly(path)) as sqlite_conn:
        with psycopg.connect(database_url) as pg_conn:
            initialize_schema(pg_conn)

            target_tables = set(POSTGRES_TABLES)
            rows = pg_conn.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = current_schema()
                  AND table_type = 'BASE TABLE'
                """
            ).fetchall()
            available_tables = {row[0] for row in rows}
            absent_tables = sorted(target_tables - available_tables)
            if absent_tables:
                raise RuntimeError(
                    "PostgreSQL schema is missing table(s): " + ", ".join(absent_tables)
                )

            column_rows = pg_conn.execute(
                """
                SELECT table_name, column_name
                FROM information_schema.columns
                WHERE table_schema = current_schema()
                """
            ).fetchall()
            target_columns = {}
            for table, column in column_rows:
                target_columns.setdefault(table, set()).add(column)

            for table, columns in source_columns.items():
                missing_columns = sorted(set(columns) - target_columns.get(table, set()))
                if missing_columns:
                    raise RuntimeError(
                        f"PostgreSQL table {table} is missing column(s): "
                        + ", ".join(missing_columns)
                    )

            populated_tables = []
            for table in POSTGRES_TABLES:
                exists = pg_conn.execute(
                    sql.SQL("SELECT EXISTS (SELECT 1 FROM {} LIMIT 1)").format(
                        sql.Identifier(table)
                    )
                ).fetchone()[0]
                if exists:
                    populated_tables.append(table)
            if populated_tables:
                raise RuntimeError(
                    "Refusing to merge into a non-empty PostgreSQL database. "
                    "Use a fresh, dedicated database or clear the application tables "
                    "after taking a backup. Populated table(s): "
                    + ", ".join(populated_tables)
                )

            for table in tables:
                if not counts[table]:
                    continue

                columns = source_columns[table]
                quoted_columns = sql.SQL(", ").join(
                    sql.Identifier(column) for column in columns
                )
                insert = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
                    sql.Identifier(table),
                    quoted_columns,
                    sql.SQL(", ").join(sql.Placeholder() for _ in columns),
                )
                select = (
                    f"SELECT {', '.join(quote_sqlite_identifier(column) for column in columns)} "
                    f"FROM {quote_sqlite_identifier(table)}"
                )

                cursor = sqlite_conn.execute(select)
                while True:
                    batch = cursor.fetchmany(500)
                    if not batch:
                        break
                    pg_conn.cursor().executemany(insert, batch)

            for table, columns in source_columns.items():
                if "id" not in columns:
                    continue
                sequence = pg_conn.execute(
                    "SELECT pg_get_serial_sequence(%s, 'id')", (table,)
                ).fetchone()[0]
                if sequence:
                    pg_conn.execute(
                        sql.SQL(
                            "SELECT setval(%s::regclass, "
                            "GREATEST(COALESCE(MAX({}), 1), 1), "
                            "MAX({}) IS NOT NULL) FROM {}"
                        ).format(
                            sql.Identifier("id"),
                            sql.Identifier("id"),
                            sql.Identifier(table),
                        ),
                        (sequence,),
                    )

            for table in tables:
                migrated_count = pg_conn.execute(
                    sql.SQL("SELECT COUNT(*) FROM {}").format(sql.Identifier(table))
                ).fetchone()[0]
                if migrated_count != counts[table]:
                    raise RuntimeError(
                        f"Row-count verification failed for {table}: "
                        f"SQLite={counts[table]}, PostgreSQL={migrated_count}"
                    )

            pg_conn.commit()

    print(
        f"Migration complete: {len(tables)} tables and {total_rows} rows copied. "
        "The SQLite database was left unchanged."
    )


def main():
    parser = argparse.ArgumentParser(
        description="Copy the Kapeeka SQLite database into an empty PostgreSQL database."
    )
    parser.add_argument(
        "--sqlite",
        type=Path,
        default=DEFAULT_SQLITE_PATH,
        help=f"Source SQLite database (default: {DEFAULT_SQLITE_PATH})",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Create the PostgreSQL schema and copy data; requires DATABASE_URL.",
    )
    args = parser.parse_args()

    counts, _, _ = inspect_sqlite_database(args.sqlite)
    total_rows = sum(counts.values())
    print(f"SQLite source: {args.sqlite}")
    print(f"Preflight passed: {len(counts)} tables, {total_rows} rows.")
    if not args.apply:
        print("No PostgreSQL changes made. Set DATABASE_URL and rerun with --apply.")
        return 0

    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        parser.error("--apply requires DATABASE_URL to be set.")

    migrate(args.sqlite, database_url)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
