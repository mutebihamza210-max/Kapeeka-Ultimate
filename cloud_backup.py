import os
import zipfile
import hashlib
import shutil
from datetime import datetime
import sqlite3

ROOT = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(ROOT, "kapeeka.db")
PHOTOS = os.path.join(ROOT, "shared_photos")
LOCAL_DIR = os.path.join(ROOT, "backups")
CLOUD_DIR = os.environ.get("CLOUD_BACKUP_DIR", "")

os.makedirs(LOCAL_DIR, exist_ok=True)
ts = datetime.now().strftime("%Y%m%d_%H%M%S")
zip_name = f"kapeeka_backup_{ts}.zip"
local_path = os.path.join(LOCAL_DIR, zip_name)

with zipfile.ZipFile(local_path, "w", zipfile.ZIP_DEFLATED) as zf:
    zf.write(DB, arcname="kapeeka.db")
    if os.path.isdir(PHOTOS):
        for root, _, files in os.walk(PHOTOS):
            for f in files:
                full = os.path.join(root, f)
                zf.write(full, arcname=os.path.relpath(full, ROOT))

with open(local_path, "rb") as f:
    data = f.read()
sha = hashlib.sha256(data).hexdigest()

dest = "Local"
if CLOUD_DIR and os.path.isdir(CLOUD_DIR):
    shutil.copy2(local_path, os.path.join(CLOUD_DIR, zip_name))
    dest = f"Local + Cloud ({CLOUD_DIR})"

conn = sqlite3.connect(DB)
conn.execute("""
    INSERT INTO backup_logs (backup_file, size_bytes, sha256, destination, created_by)
    VALUES (?, ?, ?, ?, 'Scheduled Task')
""", (zip_name, len(data), sha, dest))
conn.commit()
conn.close()

print(f"Backup complete: {zip_name} -> {dest} (SHA256: {sha[:12]}...)")