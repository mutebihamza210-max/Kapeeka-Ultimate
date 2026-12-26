import os
import shutil
import subprocess
from pathlib import Path

from psycopg.conninfo import conninfo_to_dict


def dump_database(destination):
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise RuntimeError("Set DATABASE_URL to your PostgreSQL connection URL.")

    executable = shutil.which("pg_dump")
    if not executable:
        raise RuntimeError(
            "pg_dump was not found. Install the PostgreSQL client tools and add them to PATH."
        )

    connection = conninfo_to_dict(database_url)
    environment = os.environ.copy()
    env_names = {
        "dbname": "PGDATABASE",
        "host": "PGHOST",
        "hostaddr": "PGHOSTADDR",
        "port": "PGPORT",
        "user": "PGUSER",
        "password": "PGPASSWORD",
        "sslmode": "PGSSLMODE",
        "sslcert": "PGSSLCERT",
        "sslkey": "PGSSLKEY",
        "sslrootcert": "PGSSLROOTCERT",
        "connect_timeout": "PGCONNECT_TIMEOUT",
        "application_name": "PGAPPNAME",
        "channel_binding": "PGCHANNELBINDING",
    }
    for key, env_name in env_names.items():
        value = connection.get(key)
        if value is not None:
            environment[env_name] = value

    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        result = subprocess.run(
            [
                executable,
                "--format=custom",
                "--no-owner",
                "--no-privileges",
                "--no-password",
                "--file",
                str(destination),
            ],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode:
            message = result.stderr.strip() or f"pg_dump exited with status {result.returncode}"
            raise RuntimeError(f"PostgreSQL backup failed: {message}")
    except Exception:
        if destination.exists():
            destination.unlink()
        raise
