"""Phase 2: Repair out-of-Vietnam POI coordinates via Photon API (resumable & polite)."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "vivu_core.settings")

import django

django.setup()

from django.db.models import Q

from apps.places.models import DiaDiem

VN_LAT_MIN, VN_LAT_MAX = 8.0, 24.0
VN_LNG_MIN, VN_LNG_MAX = 102.0, 110.5
PHOTON_URL = "https://photon.komoot.io/api/"
USER_AGENT = "ViVuTravelPlanner/1.0 (open-data coordinate repair)"
DEFAULT_CHECKPOINT = Path(__file__).resolve().parent / ".repair_coords_checkpoint.json"


def in_vietnam_bounds(lat: float, lng: float) -> bool:
    return VN_LAT_MIN <= lat <= VN_LAT_MAX and VN_LNG_MIN <= lng <= VN_LNG_MAX


def query_photon(query_text: str, timeout: float = 12.0) -> tuple[float, float] | None:
    params = urllib.parse.urlencode({"q": query_text, "limit": 1})
    url = f"{PHOTON_URL}?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            payload = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        return None

    features = payload.get("features") or []
    if not features:
        return None
    coords = (features[0].get("geometry") or {}).get("coordinates") or []
    if len(coords) < 2:
        return None
    # GeoJSON order is [lon, lat]
    try:
        lng = float(coords[0])
        lat = float(coords[1])
    except (TypeError, ValueError):
        return None
    if in_vietnam_bounds(lat, lng):
        return (round(lat, 6), round(lng, 6))
    return None


def _load_checkpoint(path: Path) -> dict[str, Any]:
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("processed"), dict):
                return data
        except (OSError, json.JSONDecodeError):
            pass
    return {"processed": {}}


def _save_checkpoint(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _get_chroma_collection():
    import chromadb
    from chromadb.config import Settings as ChromaSettings

    persist_dir = os.getenv("CHROMA_PERSIST_DIRECTORY", str(BASE_DIR / "vector_db"))
    client = chromadb.PersistentClient(
        path=str(persist_dir),
        settings=ChromaSettings(anonymized_telemetry=False),
    )
    return client.get_collection("vietnam_places")


def _sync_chroma(repaired_ids: list[int], deactivated_ids: list[int]) -> tuple[int, int]:
    collection = _get_chroma_collection()
    deleted = 0
    for pid in deactivated_ids:
        try:
            collection.delete(where={"place_id": int(pid)})
            deleted += 1
        except Exception:
            pass
        try:
            collection.delete(ids=[str(pid), f"place_{pid}"])
        except Exception:
            pass

    upserted = 0
    if repaired_ids:
        pois = (
            DiaDiem.objects.filter(maDiaDiem__in=repaired_ids, trangThai="active")
            .select_related("maTinhThanh")
        )
        batch_ids: list[str] = []
        batch_docs: list[str] = []
        batch_metas: list[dict[str, Any]] = []
        for poi in pois:
            pid = int(poi.maDiaDiem)
            province_name = poi.maTinhThanh.tenTinhThanh if poi.maTinhThanh else ""
            doc = f"{poi.tenDiaDiem} - {province_name}. {(poi.moTa or '').strip()}"
            meta = {
                "place_id": pid,
                "name": poi.tenDiaDiem,
                "province": province_name,
                "category": poi.loaiDiaDiem or "",
                "latitude": float(poi.viDo),
                "longitude": float(poi.kinhDo),
                "rating": float(poi.danhGiaTrungBinh or 0.0),
                "price": float(poi.giaVe or 0.0),
            }
            existing_id = None
            try:
                found = collection.get(where={"place_id": pid}, include=[])
                if found and found.get("ids"):
                    existing_id = found["ids"][0]
            except Exception:
                existing_id = None
            batch_ids.append(existing_id or f"place_{pid}")
            batch_docs.append(doc)
            batch_metas.append(meta)

        for i in range(0, len(batch_ids), 50):
            collection.upsert(
                ids=batch_ids[i : i + 50],
                documents=batch_docs[i : i + 50],
                metadatas=batch_metas[i : i + 50],
            )
            upserted += len(batch_ids[i : i + 50])

    return upserted, deleted


def main() -> None:
    parser = argparse.ArgumentParser(description="Repair invalid POI coordinates via Photon API")
    parser.add_argument("--limit", type=int, default=0, help="Max POIs to process (0 = all)")
    parser.add_argument("--delay", type=float, default=0.5, help="Delay between API calls (seconds)")
    parser.add_argument("--checkpoint", type=Path, default=DEFAULT_CHECKPOINT)
    parser.add_argument("--no-deactivate", action="store_true", help="Do not mark unresolved POIs inactive")
    parser.add_argument("--no-sync-chroma", dest="sync_chroma", action="store_false", default=True)
    args = parser.parse_args()

    invalid_qs = (
        DiaDiem.objects.filter(trangThai="active")
        .filter(
            Q(viDo__isnull=True)
            | Q(kinhDo__isnull=True)
            | Q(viDo__lt=VN_LAT_MIN)
            | Q(viDo__gt=VN_LAT_MAX)
            | Q(kinhDo__lt=VN_LNG_MIN)
            | Q(kinhDo__gt=VN_LNG_MAX)
        )
        .select_related("maTinhThanh")
        .order_by("maDiaDiem")
    )

    checkpoint = _load_checkpoint(args.checkpoint)
    processed_map: dict[str, Any] = checkpoint["processed"]

    candidates = [poi for poi in invalid_qs if str(poi.maDiaDiem) not in processed_map]
    if args.limit and args.limit > 0:
        candidates = candidates[: args.limit]

    total_to_process = len(candidates)
    print(f"Found {total_to_process} invalid-coordinate active POIs to process (already checkpointed: {len(processed_map)}).")

    repaired_ids: list[int] = []
    deactivated_ids: list[int] = []

    for idx, poi in enumerate(candidates, start=1):
        pid = int(poi.maDiaDiem)
        province_name = poi.maTinhThanh.tenTinhThanh if poi.maTinhThanh else ""
        query_text = f"{poi.tenDiaDiem} {province_name} Vietnam".strip()
        coord = query_photon(query_text)

        if coord is not None:
            lat, lng = coord
            poi.viDo = lat
            poi.kinhDo = lng
            poi.save(update_fields=["viDo", "kinhDo"])
            repaired_ids.append(pid)
            processed_map[str(pid)] = {"status": "repaired", "lat": lat, "lng": lng}
        else:
            if not args.no_deactivate:
                poi.trangThai = "inactive"
                poi.save(update_fields=["trangThai"])
                deactivated_ids.append(pid)
                processed_map[str(pid)] = {"status": "deactivated", "lat": None, "lng": None}
            else:
                processed_map[str(pid)] = {"status": "unresolved", "lat": None, "lng": None}

        if idx % 25 == 0:
            _save_checkpoint(args.checkpoint, checkpoint)
        if idx % 50 == 0 or idx == total_to_process:
            print(
                f"[{idx}/{total_to_process}] repaired={len(repaired_ids)} deactivated={len(deactivated_ids)}",
                flush=True,
            )

        if args.delay > 0 and idx < total_to_process:
            time.sleep(args.delay)

    _save_checkpoint(args.checkpoint, checkpoint)

    # Collect all repaired/deactivated from this checkpoint for Chroma sync
    all_repaired = [int(k) for k, v in processed_map.items() if v.get("status") == "repaired"]
    all_deactivated = [int(k) for k, v in processed_map.items() if v.get("status") == "deactivated"]

    chroma_upserted, chroma_deleted = 0, 0
    if args.sync_chroma and (all_repaired or all_deactivated):
        chroma_upserted, chroma_deleted = _sync_chroma(all_repaired, all_deactivated)

    remaining_invalid = (
        DiaDiem.objects.filter(trangThai="active")
        .filter(
            Q(viDo__isnull=True)
            | Q(kinhDo__isnull=True)
            | Q(viDo__lt=VN_LAT_MIN)
            | Q(viDo__gt=VN_LAT_MAX)
            | Q(kinhDo__lt=VN_LNG_MIN)
            | Q(kinhDo__gt=VN_LNG_MAX)
        )
        .count()
    )

    print("=== PHASE 2 COORDINATE REPAIR SUMMARY ===")
    print(f"Processed this run: {total_to_process} | Repaired: {len(repaired_ids)} | Deactivated: {len(deactivated_ids)}")
    print(f"Total in checkpoint -> Repaired: {len(all_repaired)} | Deactivated: {len(all_deactivated)}")
    print(f"Remaining active POIs with invalid coords: {remaining_invalid}")
    print(f"Chroma sync -> Upserted: {chroma_upserted} | Deleted inactive: {chroma_deleted}")


if __name__ == "__main__":
    main()
