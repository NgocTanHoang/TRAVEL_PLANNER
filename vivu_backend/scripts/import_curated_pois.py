"""Idempotent 3-tier deduplicating POI importer, geocoder, and vector/image syncer."""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "vivu_core.settings")

import django

django.setup()

from django.db import OperationalError, connection
from django.db.models import Q

from apps.places.management.commands.enrich_place_images import resolve_wikimedia_image_for_poi
from apps.places.models import DiaDiem, HinhAnhDiaDiem, TinhThanh

USER_AGENT = "ViVuTravelPlanner/1.0 (+https://vivu.vn; curated POI importer)"
VUNG_TAU_LAT_MIN = 10.30
VUNG_TAU_LAT_MAX = 10.55
VUNG_TAU_LON_MIN = 107.04
VUNG_TAU_LON_MAX = 107.25

GENERIC_TOKENS = {
    "bai", "bien", "cong", "vien", "khach", "san", "hotel", "resort", "spa",
    "coffee", "cafe", "caf", "nha", "hang", "homestay", "quan", "phuong", "duong",
    "khu", "du", "lich", "vung", "tau", "tp", "hcm", "the", "and", "villas",
    "restaurant", "lounge", "garden", "hill", "sea", "park", "mart",
}


def normalize_text(value: str) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.replace("đ", "d").replace("Đ", "D").lower()
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def normalize_poi_name(name: str) -> str:
    norm = normalize_text(name)
    for suffix in ("ba ria vung tau", "thanh pho ho chi minh", "vung tau", "tp hcm", "tphcm"):
        norm = re.sub(rf"\b{re.escape(suffix)}\b", " ", norm)
    return re.sub(r"\s+", " ", norm).strip()


def meaningful_tokens(name: str) -> set[str]:
    return {t for t in normalize_poi_name(name).split() if len(t) >= 2 and t not in GENERIC_TOKENS}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * r * math.asin(min(1.0, math.sqrt(a)))


def in_vung_tau_bounds(lat: Optional[float], lon: Optional[float]) -> bool:
    if lat is None or lon is None:
        return False
    return VUNG_TAU_LAT_MIN <= float(lat) <= VUNG_TAU_LAT_MAX and VUNG_TAU_LON_MIN <= float(lon) <= VUNG_TAU_LON_MAX


def _nominatim_search(query: str, timeout: float = 8.0) -> Optional[Tuple[float, float, str]]:
    params = urllib.parse.urlencode({
        "q": query,
        "format": "jsonv2",
        "limit": 5,
        "countrycodes": "vn",
        "accept-language": "vi",
    })
    url = f"https://nominatim.openstreetmap.org/search?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            rows = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError):
        return None
    for row in rows or []:
        try:
            lat = float(row.get("lat"))
            lon = float(row.get("lon"))
        except (TypeError, ValueError):
            continue
        if in_vung_tau_bounds(lat, lon):
            return lat, lon, str(row.get("display_name") or "")
    return None


def _build_geocode_queries(name: str, address: str) -> List[str]:
    queries: List[str] = []
    clean_name = str(name or "").strip()
    clean_addr = str(address or "").strip()
    if clean_name:
        queries.append(f"{clean_name}, Vũng Tàu, Việt Nam")
    first_seg = clean_addr.split(",")[0].strip() if clean_addr else ""
    if first_seg:
        queries.append(f"{first_seg}, Vũng Tàu, Việt Nam")
        street_only = re.sub(r"^\d+[A-Za-z0-9/\-]*\s+", "", first_seg).strip()
        if street_only and street_only != first_seg:
            queries.append(f"{street_only}, Vũng Tàu, Việt Nam")
    if clean_addr:
        queries.append(clean_addr)
    seen = set()
    unique: List[str] = []
    for q in queries:
        if q and q not in seen:
            seen.add(q)
            unique.append(q)
    return unique


def resolve_coordinates(
    item: Dict[str, Any],
    cache: Dict[str, Dict[str, Any]],
    last_req_ts: List[float],
) -> Tuple[Optional[float], Optional[float], str]:
    lat = item.get("viDo")
    lon = item.get("kinhDo")
    if lat is not None and lon is not None:
        try:
            f_lat, f_lon = float(lat), float(lon)
            if in_vung_tau_bounds(f_lat, f_lon):
                return f_lat, f_lon, "input"
        except (TypeError, ValueError):
            pass

    key = f"{item.get('tenDiaDiem', '').strip()}||{item.get('diaChi', '').strip()}"
    if key in cache:
        cached = cache[key]
        c_lat, c_lon = cached.get("lat"), cached.get("lon")
        if in_vung_tau_bounds(c_lat, c_lon):
            return float(c_lat), float(c_lon), f"cache:{cached.get('query', '')}"
        return None, None, "cache:unresolved"

    for query in _build_geocode_queries(item.get("tenDiaDiem", ""), item.get("diaChi", "")):
        elapsed = time.monotonic() - last_req_ts[0]
        if elapsed < 1.05:
            time.sleep(1.05 - elapsed)
        last_req_ts[0] = time.monotonic()
        res = _nominatim_search(query)
        if res is not None:
            r_lat, r_lon, display = res
            cache[key] = {"lat": r_lat, "lon": r_lon, "query": query, "display": display}
            return r_lat, r_lon, f"nominatim:{query}"

    cache[key] = {"lat": None, "lon": None, "query": ""}
    return None, None, "unresolved"


def find_duplicate(
    name: str,
    category: str,
    lat: float,
    lon: float,
    candidates: List[DiaDiem],
) -> Tuple[Optional[DiaDiem], str]:
    norm_in = normalize_poi_name(name)
    tokens_in = sorted(norm_in.split())
    meaningful_in = meaningful_tokens(name)

    # Tier 1: Exact normalized name
    for cand in candidates:
        if normalize_poi_name(cand.tenDiaDiem) == norm_in and norm_in:
            return cand, "tier1_exact_name"

    # Tier 2: Fuzzy name similarity >= 0.90 with shared meaningful token or < 1km proximity
    best_fuzzy: Optional[Tuple[float, DiaDiem]] = None
    for cand in candidates:
        norm_db = normalize_poi_name(cand.tenDiaDiem)
        if not norm_in or not norm_db:
            continue
        ratio = SequenceMatcher(None, norm_in, norm_db).ratio()
        if len(tokens_in) >= 2 and len(norm_db.split()) >= 2:
            sorted_ratio = SequenceMatcher(None, " ".join(tokens_in), " ".join(sorted(norm_db.split()))).ratio()
            ratio = max(ratio, sorted_ratio)
        if ratio < 0.90:
            continue
        cand_meaningful = meaningful_tokens(cand.tenDiaDiem)
        near_same = (
            cand.viDo is not None
            and cand.kinhDo is not None
            and haversine_km(lat, lon, float(cand.viDo), float(cand.kinhDo)) < 1.0
        )
        if meaningful_in and cand_meaningful and not (meaningful_in & cand_meaningful) and not near_same:
            continue
        if best_fuzzy is None or ratio > best_fuzzy[0]:
            best_fuzzy = (ratio, cand)
    if best_fuzzy is not None:
        return best_fuzzy[1], f"tier2_fuzzy({best_fuzzy[0]:.2f})"

    # Tier 3: Spatial proximity < 75m + same category + overlapping name token
    best_spatial: Optional[Tuple[float, DiaDiem]] = None
    for cand in candidates:
        if cand.viDo is None or cand.kinhDo is None or cand.loaiDiaDiem != category:
            continue
        dist_m = haversine_km(lat, lon, float(cand.viDo), float(cand.kinhDo)) * 1000.0
        if dist_m >= 75.0:
            continue
        cand_tokens = meaningful_tokens(cand.tenDiaDiem)
        if meaningful_in & cand_tokens:
            if best_spatial is None or dist_m < best_spatial[0]:
                best_spatial = (dist_m, cand)
    if best_spatial is not None:
        return best_spatial[1], f"tier3_spatial({best_spatial[0]:.1f}m)"

    return None, "new"


def merge_place(existing: DiaDiem, item: Dict[str, Any], lat: float, lon: float, dry_run: bool) -> List[str]:
    updated_fields: List[str] = []
    for field in ("gioMoCua", "gioDongCua", "dienThoai", "website"):
        incoming = str(item.get(field) or "").strip()
        current = str(getattr(existing, field, "") or "").strip()
        if incoming and not current:
            setattr(existing, field, incoming)
            updated_fields.append(field)

    incoming_fee = item.get("giaVe")
    if incoming_fee is not None and float(incoming_fee) > 0 and (existing.giaVe is None or float(existing.giaVe) == 0):
        existing.giaVe = float(incoming_fee)
        updated_fields.append("giaVe")

    if existing.viDo is None or existing.kinhDo is None:
        existing.viDo = lat
        existing.kinhDo = lon
        updated_fields.extend(["viDo", "kinhDo"])

    incoming_desc = str(item.get("moTa") or "").strip()
    current_desc = str(existing.moTa or "").strip()
    if incoming_desc and len(incoming_desc) > len(current_desc) + 20:
        existing.moTa = incoming_desc
        updated_fields.append("moTa")

    if updated_fields and not dry_run:
        existing.save(update_fields=updated_fields + ["lanCapNhatCuoi"])
    return updated_fields


def sync_chroma(pois: List[DiaDiem]) -> int:
    if not pois:
        return 0
    from agents.travel_agents.vector_db import VectorDatabaseAgent

    vdb = VectorDatabaseAgent()
    if not vdb.collection:
        return 0

    loai_map = dict(DiaDiem.LOAI_DIA_DIEM_CHOICES)
    docs, metas, ids = [], [], []
    for poi in pois:
        prov_name = poi.maTinhThanh.tenTinhThanh if poi.maTinhThanh else "Thành phố Hồ Chí Minh"
        loai_label = loai_map.get(poi.loaiDiaDiem, poi.loaiDiaDiem)
        parts = [f"Tên: {poi.tenDiaDiem}", f"Tỉnh thành: {prov_name}", f"Loại: {loai_label}"]
        if poi.diaChi:
            parts.append(f"Địa chỉ: {poi.diaChi}")
        if poi.moTa:
            parts.append(f"Mô tả: {poi.moTa}")
        docs.append(". ".join(parts))
        metas.append({
            "name": poi.tenDiaDiem[:200],
            "city": prov_name,
            "province": prov_name[:100],
            "category": poi.loaiDiaDiem,
            "place_id": int(poi.maDiaDiem),
            "rating": float(poi.danhGiaTrungBinh or 0.0),
            "price": float(poi.giaVe or 0.0),
            "latitude": float(poi.viDo) if poi.viDo is not None else 0.0,
            "longitude": float(poi.kinhDo) if poi.kinhDo is not None else 0.0,
            "description": (poi.moTa or "")[:500],
            "source": "curated_vung_tau",
        })
        ids.append(f"place_{poi.maDiaDiem}")

    vdb.collection.upsert(documents=docs, metadatas=metas, ids=ids)
    return len(ids)


def main() -> int:
    parser = argparse.ArgumentParser(description="Deduplicate, geocode, and import curated POIs.")
    parser.add_argument("--input", default="vivu_backend/data_staging/vung_tau_poi.json")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--skip-vector", action="store_true")
    parser.add_argument("--skip-images", action="store_true")
    args = parser.parse_args()

    if connection.vendor == "sqlite":
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA busy_timeout = 15000;")

    input_path = Path(args.input)
    items: List[Dict[str, Any]] = json.loads(input_path.read_text(encoding="utf-8"))
    province = TinhThanh.objects.filter(tenTinhThanh="Thành phố Hồ Chí Minh").first()
    if province is None:
        raise RuntimeError("Could not find TinhThanh 'Thành phố Hồ Chí Minh'")

    if not args.dry_run:
        db_path = BACKEND_DIR / "vivudb.sqlite3"
        backup_path = BACKEND_DIR / "data_staging" / "vivudb_pre_vungtau_import.sqlite3"
        if db_path.exists() and not backup_path.exists():
            shutil.copy2(db_path, backup_path)

    cache_path = BACKEND_DIR / "data_staging" / "vung_tau_geocode_cache.json"
    cache: Dict[str, Dict[str, Any]] = {}
    if cache_path.exists():
        cache = json.loads(cache_path.read_text(encoding="utf-8"))

    candidates = list(
        DiaDiem.objects.filter(
            Q(
                viDo__gte=10.28,
                viDo__lte=10.58,
                kinhDo__gte=107.00,
                kinhDo__lte=107.28,
            )
            | Q(maTinhThanh=province, diaChi__icontains="Vũng Tàu")
            | Q(maTinhThanh=province, tenDiaDiem__icontains="Vũng Tàu")
        ).select_related("maTinhThanh")
    )

    last_req_ts = [0.0]
    matched_rows: List[Tuple[str, str, int, str, List[str]]] = []
    inserted_rows: List[DiaDiem] = []
    enriched_pois: List[DiaDiem] = []
    skipped_rows: List[str] = []

    for item in items:
        name = str(item.get("tenDiaDiem") or "").strip()
        category = str(item.get("loaiDiaDiem") or "khac").strip()
        lat, lon, geo_source = resolve_coordinates(item, cache, last_req_ts)
        if lat is None or lon is None:
            skipped_rows.append(f"{name} ({geo_source})")
            continue

        dup, tier = find_duplicate(name, category, lat, lon, candidates)
        if dup is not None:
            changed = merge_place(dup, item, lat, lon, dry_run=args.dry_run)
            matched_rows.append((name, dup.tenDiaDiem, dup.maDiaDiem, tier, changed))
            if changed:
                enriched_pois.append(dup)
            continue

        if args.dry_run:
            print(f"[DRY-RUN NEW] {name} ({category}) @ {lat:.5f}, {lon:.5f} [{geo_source}]")
            continue

        created = DiaDiem.objects.create(
            tenDiaDiem=name,
            moTa=str(item.get("moTa") or "").strip(),
            diaChi=str(item.get("diaChi") or "").strip(),
            maTinhThanh=province,
            loaiDiaDiem=category,
            viDo=lat,
            kinhDo=lon,
            giaVe=float(item.get("giaVe") or 0.0),
            gioMoCua=str(item.get("gioMoCua") or "").strip(),
            gioDongCua=str(item.get("gioDongCua") or "").strip(),
            dienThoai=str(item.get("dienThoai") or "").strip(),
            website=str(item.get("website") or "").strip(),
            danhGiaTrungBinh=float(item.get("danhGiaTrungBinh") or 0.0),
            soLuotDanhGia=int(item.get("soLuotDanhGia") or 0),
            trangThai=str(item.get("trangThai") or "active").strip() or "active",
        )
        candidates.append(created)
        inserted_rows.append(created)

    cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")

    touched_pois = inserted_rows + enriched_pois
    vector_count = 0
    if not args.dry_run and not args.skip_vector and touched_pois:
        vector_count = sync_chroma(touched_pois)

    images_added = 0
    if not args.dry_run and not args.skip_images and touched_pois:
        for poi in touched_pois:
            if HinhAnhDiaDiem.objects.filter(maDiaDiem=poi).exists():
                continue
            res = resolve_wikimedia_image_for_poi(poi, timeout=5.0)
            if res:
                img_url, wiki_title = res
                for attempt in range(3):
                    try:
                        HinhAnhDiaDiem.objects.create(
                            maDiaDiem=poi,
                            urlHinhAnh=img_url[:500],
                            moTa=f"Ảnh {poi.tenDiaDiem} ({wiki_title})"[:500],
                            laChinh=True,
                        )
                        images_added += 1
                        break
                    except OperationalError:
                        time.sleep(0.4)
            time.sleep(0.15)

    print("\n=== AUDIT SUMMARY ===")
    print(f"Total input items: {len(items)}")
    print(f"Matched & deduplicated: {len(matched_rows)} (enriched: {len(enriched_pois)})")
    print(f"Newly inserted POIs: {len(inserted_rows)}")
    print(f"Skipped (unresolved coords): {len(skipped_rows)}")
    print(f"ChromaDB embeddings upserted: {vector_count}")
    print(f"Wikimedia images added: {images_added}")

    if matched_rows:
        print("\n--- Matched Duplicates ---")
        for in_name, db_name, db_id, tier, changed in matched_rows:
            print(f"  [{tier}] '{in_name}' -> DB#{db_id} '{db_name}' | updated={changed}")
    if inserted_rows:
        print("\n--- Newly Inserted ---")
        for poi in inserted_rows:
            print(f"  + DB#{poi.maDiaDiem} '{poi.tenDiaDiem}' ({poi.loaiDiaDiem}) @ {poi.viDo:.5f}, {poi.kinhDo:.5f}")
    if skipped_rows:
        print("\n--- Skipped ---")
        for s in skipped_rows:
            print(f"  ! {s}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
