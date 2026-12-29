"""Kapeeka Ultimate — Safe Local SQLite Backup (kapeeka.db + kapeeka_sms.db + shared_photos)."""
from datetime import datetime
from pathlib import Path
import os
import shutil
import sqlite3

ROOT = Path(__file__).resolve().parent
BACKUPS_DIR = ROOT / "backups"
TIMESTAMP = datetime.now().strftime("%Y%m%d_%H%M%S")
DEST = BACKUPS_DIR / f"backup_{TIMESTAMP}"


def backup_sqlite(src: Path, dst: Path):
    if not src.exists():
        return
    src_conn = sqlite3.connect(str(src), timeout=30.0)
    dst_conn = sqlite3.connect(str(dst))
    try:
        src_conn.backup(dst_conn)
        check = dst_conn.execute("PRAGMA integrity_check").fetchone()[0]
        if check != "ok":
            raise RuntimeError(f"Integrity check failed for {dst.name}: {check}")
    finally:
        dst_conn.close()
        src_conn.close()


def main():
    DEST.mkdir(parents=True, exist_ok=True)
    for db_name in ("kapeeka.db", "kapeeka_sms.db"):
        src = ROOT / db_name
        if src.exists():
            backup_sqlite(src, DEST / db_name)
            print(f"Backed up {db_name}")
    photos = ROOT / "shared_photos"
    if photos.exists():
        shutil.copytree(photos, DEST / "shared_photos", dirs_exist_ok=True)
        print("Backed up shared_photos")
    private_uploads = Path(os.environ.get("PRIVATE_UPLOAD_DIR", str(ROOT / "private_uploads")))
    if private_uploads.exists():
        target = DEST / "private_uploads"
        if private_uploads.resolve() != target.resolve():
            shutil.copytree(private_uploads, target, dirs_exist_ok=True)
        print(f"Backed up private uploads from {private_uploads}")
    student_imports = BACKUPS_DIR / "student_imports"
    if student_imports.exists():
        shutil.copytree(student_imports, DEST / "student_imports", dirs_exist_ok=True)
        print(f"Backed up uploaded student lists from {student_imports}")
    print(f"SQLite backup complete: {DEST}")


if __name__ == "__main__":
    main()
