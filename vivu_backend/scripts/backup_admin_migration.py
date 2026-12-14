#!/usr/bin/env python3
"""
Create a verified online SQLite backup + ChromaDB vector_db snapshot before
administrative migration, with SHA-256 checksums and rollback instructions.

Usage:
  python vivu_backend/scripts/backup_admin_migration.py --dry-run
  python vivu_backend/scripts/backup_admin_migration.py
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

BASE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = BASE_DIR / "vivudb.sqlite3"
DEFAULT_CHROMA_DIR = BASE_DIR / "vector_db"
DEFAULT_BACKUP_ROOT = BASE_DIR / "data_staging" / "admin_audit" / "backups"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def create_backup(
    *,
    db_path: Path = DEFAULT_DB_PATH,
    chroma_dir: Path = DEFAULT_CHROMA_DIR,
    backup_root: Path = DEFAULT_BACKUP_ROOT,
    dry_run: bool = False,
) -> Dict[str, Any]:
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest_dir = backup_root / ts
    db_dest = dest_dir / db_path.name
    chroma_dest = dest_dir / chroma_dir.name

    src_size = db_path.stat().st_size if db_path.exists() else 0
    src_sha = sha256_file(db_path) if db_path.exists() else ""

    manifest: Dict[str, Any] = {
        "timestamp_utc": ts,
        "dry_run": dry_run,
        "source_db": str(db_path),
        "source_db_size_bytes": src_size,
        "source_db_sha256": src_sha,
        "backup_dir": str(dest_dir),
        "backup_db": str(db_dest),
        "backup_db_sha256": None,
        "sha256_verified": False,
        "chroma_backed_up": False,
        "rollback_commands_powershell": [
            f"Copy-Item -Force '{db_dest}' '{db_path}'",
            f"Remove-Item -Recurse -Force '{chroma_dir}'; Copy-Item -Recurse -Force '{chroma_dest}' '{chroma_dir}'",
        ],
    }

    if dry_run:
        return manifest

    dest_dir.mkdir(parents=True, exist_ok=True)
    src_conn = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True)
    dst_conn = sqlite3.connect(str(db_dest))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    dst_sha = sha256_file(db_dest)
    manifest["backup_db_sha256"] = dst_sha
    manifest["sha256_verified"] = (src_sha == dst_sha)

    if chroma_dir.exists():
        shutil.copytree(chroma_dir, chroma_dest, dirs_exist_ok=True)
        manifest["chroma_backed_up"] = True

    manifest_path = dest_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Safe backup for Vi Vu SQLite & ChromaDB")
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--chroma-dir", type=Path, default=DEFAULT_CHROMA_DIR)
    parser.add_argument("--backup-root", type=Path, default=DEFAULT_BACKUP_ROOT)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    res = create_backup(
        db_path=args.db_path,
        chroma_dir=args.chroma_dir,
        backup_root=args.backup_root,
        dry_run=args.dry_run,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
