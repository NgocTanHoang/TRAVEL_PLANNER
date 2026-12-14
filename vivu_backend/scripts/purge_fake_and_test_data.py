"""Idempotent Phase 1 cleanup: purge fake POIs, test users/trips, DIADIEM_BACKUP, and VACUUM SQLite."""
from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "vivu_core.settings")

import django

django.setup()

from django.db import connections
from django.db.models import Q

from apps.itineraries.models import LichTrinh
from apps.places.models import DiaDiem
from apps.users.models import NguoiDung

TEST_USERNAMES = [
    "test_user",
    "test_agent_user",
    "persistence_smoke_user",
    "final_generation_e2e_user",
]


def _get_chroma_collection():
    import chromadb
    from chromadb.config import Settings as ChromaSettings

    persist_dir = os.getenv(
        "CHROMA_PERSIST_DIRECTORY",
        str(BASE_DIR / "vector_db"),
    )
    client = chromadb.PersistentClient(
        path=str(persist_dir),
        settings=ChromaSettings(anonymized_telemetry=False),
    )
    return client.get_collection("vietnam_places")


def main() -> None:
    db_path = Path(
        os.getenv("SQLITE_DB_PATH", str(BASE_DIR / "vivudb.sqlite3"))
    ).resolve()
    size_before = db_path.stat().st_size if db_path.exists() else 0

    total_pois_before = DiaDiem.objects.count()
    active_pois_before = DiaDiem.objects.filter(trangThai="active").count()
    users_before = NguoiDung.objects.count()
    trips_before = LichTrinh.objects.count()

    # 1. Purge fake/dummy/test_poi DiaDiem rows & Chroma embeddings
    fake_qs = DiaDiem.objects.filter(
        Q(tenDiaDiem__icontains="fake")
        | Q(tenDiaDiem__icontains="dummy")
        | Q(tenDiaDiem__icontains="test_poi")
    )
    fake_ids = list(fake_qs.values_list("maDiaDiem", flat=True))
    fake_names = list(fake_qs.values_list("tenDiaDiem", flat=True))
    deleted_pois_count, _ = fake_qs.delete()

    collection = _get_chroma_collection()
    chroma_count_before = collection.count()
    for pid in fake_ids:
        try:
            collection.delete(where={"place_id": int(pid)})
        except Exception as exc:
            print(f"[warn] chroma delete where place_id={pid}: {exc}")
        try:
            collection.delete(ids=[str(pid), f"place_{pid}"])
        except Exception as exc:
            print(f"[warn] chroma delete ids for {pid}: {exc}")
    chroma_count_after = collection.count()

    # 2. Purge automated test accounts & their itineraries (LichTrinh.maNguoiDung uses SET_NULL)
    test_users_qs = NguoiDung.objects.filter(username__in=TEST_USERNAMES)
    found_usernames = list(test_users_qs.values_list("username", flat=True))
    test_trips_qs = LichTrinh.objects.filter(maNguoiDung__in=test_users_qs)
    test_trips_count = test_trips_qs.count()
    if test_trips_count:
        test_trips_qs.delete()
    deleted_users_count, deleted_user_breakdown = test_users_qs.delete()

    preserved_users = list(
        NguoiDung.objects.filter(username__in=["admin", "ngoctan"])
        .values_list("id", "username")
        .order_by("id")
    )

    total_pois_after = DiaDiem.objects.count()
    active_pois_after = DiaDiem.objects.filter(trangThai="active").count()
    users_after = NguoiDung.objects.count()
    trips_after = LichTrinh.objects.count()

    # 3. Drop DIADIEM_BACKUP and VACUUM
    connections.close_all()
    conn = sqlite3.connect(str(db_path))
    try:
        cur = conn.cursor()
        backup_exists = cur.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='DIADIEM_BACKUP'"
        ).fetchone()[0]
        cur.execute("DROP TABLE IF EXISTS DIADIEM_BACKUP;")
        conn.commit()
        cur.execute("VACUUM;")
        conn.commit()
    finally:
        conn.close()

    size_after = db_path.stat().st_size if db_path.exists() else 0

    print("=== PHASE 1 PURGE SUMMARY ===")
    print(f"Fake POIs matched: {list(zip(fake_ids, fake_names))} (deleted objects: {deleted_pois_count})")
    print(f"Chroma embeddings: {chroma_count_before} -> {chroma_count_after}")
    print(f"Test users matched: {found_usernames} | Test trips: {test_trips_count}")
    print(f"User delete breakdown: {deleted_user_breakdown} (total objects: {deleted_users_count})")
    print(f"Preserved real users: {preserved_users}")
    print(f"DIADIEM_BACKUP existed: {bool(backup_exists)} -> dropped")
    print(f"POIs: {total_pois_before} (active {active_pois_before}) -> {total_pois_after} (active {active_pois_after})")
    print(f"Users: {users_before} -> {users_after} | Trips: {trips_before} -> {trips_after}")
    print(f"SQLite size: {size_before / (1024*1024):.2f} MB -> {size_after / (1024*1024):.2f} MB")


if __name__ == "__main__":
    main()
