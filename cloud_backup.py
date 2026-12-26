import hashlib
import os
import shutil
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

import psycopg

from postgres_dump import dump_database


ROOT = Path(__file__).resolve().parent
PHOTOS = ROOT / "shared_photos"
LOCAL_DIR = ROOT / "backups"
CLOUD_DIR = os.environ.get("CLOUD_BACKUP_DIR", "")

LOCAL_DIR.mkdir(parents=True, exist_ok=True)
timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
zip_name = f"kapeeka_backup_{timestamp}.zip"
local_path = LOCAL_DIR / zip_name

with tempfile.TemporaryDirectory() as temp_dir:
    dump_path = Path(temp_dir) / "postgres.dump"
    dump_database(dump_path)

    with zipfile.ZipFile(local_path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.write(dump_path, arcname="postgres.dump")
        if PHOTOS.is_dir():
            for photo in PHOTOS.rglob("*"):
                if photo.is_file():
                    archive.write(photo, arcname=photo.relative_to(ROOT))

with local_path.open("rb") as backup_file:
    data = backup_file.read()
checksum = hashlib.sha256(data).hexdigest()

destination = "Local"
if CLOUD_DIR and Path(CLOUD_DIR).is_dir():
    shutil.copy2(local_path, Path(CLOUD_DIR) / zip_name)
    destination = f"Local + Cloud ({CLOUD_DIR})"

database_url = os.environ.get("DATABASE_URL")
if not database_url:
    raise RuntimeError("Set DATABASE_URL to your PostgreSQL connection URL.")

with psycopg.connect(database_url) as conn:
    conn.execute(
        """
        INSERT INTO backup_logs
            (backup_file, size_bytes, sha256, destination, created_by)
        VALUES (%s, %s, %s, %s, 'Scheduled Task')
        """,
        (zip_name, len(data), checksum, destination),
    )

print(f"Backup complete: {zip_name} -> {destination} (SHA256: {checksum[:12]}...)")
