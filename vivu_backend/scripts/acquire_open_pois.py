#!/usr/bin/env python3
"""
Vi Vu Open-Data POI Acquisition, Cross-Source Deduplication & Quality Tiering.
Supports read-only feasibility audit (staging) and controlled SQLite + selective Chroma ingestion.

Usage:
  # 1. Read-only feasibility audit (no changes to vivudb.sqlite3 or vector_db)
  python vivu_backend/scripts/acquire_open_pois.py --mode audit --limit 10000

  # 2. Controlled ingestion into SQLite + selective Tier 1/2 Chroma indexing
  python vivu_backend/scripts/acquire_open_pois.py --mode ingest --limit 10000 --sync-chroma
"""
from __future__ import annotations

import argparse
import difflib
import json
import math
import os
import sqlite3
import sys
import unicodedata
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import duckdb
except ImportError:
    print("ERROR: Missing duckdb. Install via: pip install duckdb", file=sys.stderr)
    sys.exit(1)

BASE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = BASE_DIR / "vivudb.sqlite3"
DEFAULT_STAGING_DIR = BASE_DIR / "data_staging"
DEFAULT_CHROMA_DIR = BASE_DIR / "vector_db"

# Vietnam bounding box
VN_LAT_MIN, VN_LAT_MAX = 8.0, 24.0
VN_LON_MIN, VN_LON_MAX = 102.0, 110.5

# Overture STAC & default endpoints
OVERTURE_STAC_URL = "https://stac.overturemaps.org/catalog.json"
FALLBACK_OVERTURE_RELEASE = "2026-11-18.0"
DEFAULT_FSQ_URL = "s3://fsq-os-places-us-east-1/release/dt=2024-11-19/places/parquet/*"

GRID_CELL_DEG = 0.002  # ~220m cell size for 3x3 spatial grid lookup

TOURISM_KEYWORDS = (
    "hotel", "hostel", "resort", "homestay", "lodging", "guest_house",
    "restaurant", "cafe", "coffee", "food", "bakery", "bistro", "eatery",
    "museum", "temple", "pagoda", "monument", "historic", "landmark",
    "beach", "waterfall", "mountain", "national_park", "scenic", "palace",
    "park", "amusement", "theme_park", "zoo", "aquarium", "theater", "spa",
    "market", "mall", "souvenir", "tourist", "attraction",
    "khách sạn", "nhà nghỉ", "nhà hàng", "cà phê", "chùa", "đền", "bảo tàng",
    "công viên", "bãi biển", "thác", "khu du lịch", "chợ",
)


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(max(0.0, a)), math.sqrt(max(0.0, 1.0 - a)))


def normalize_text(value: Optional[str]) -> str:
    if not value:
        return ""
    s = " ".join(str(value).strip().lower().split())
    s = s.replace("đ", "d")
    s = "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))
    return " ".join(s.split())


def is_tourism_relevant(raw_cat: Optional[str], name: str) -> bool:
    haystack = f"{normalize_text(raw_cat)} {normalize_text(name)}"
    return any(k in haystack for k in TOURISM_KEYWORDS)


def map_category(raw_cat: Optional[str]) -> str:
    c = normalize_text(raw_cat)
    if any(k in c for k in ("hotel", "hostel", "resort", "motel", "lodging", "homestay", "guest_house")):
        return "khach_san"
    if any(k in c for k in ("restaurant", "cafe", "coffee", "food", "bakery", "bistro", "bar", "eatery")):
        return "nha_hang"
    if any(k in c for k in (
        "museum", "temple", "pagoda", "monument", "historic", "landmark",
        "beach", "waterfall", "mountain", "national_park", "scenic", "palace", "attraction",
    )):
        return "dia_danh"
    if any(k in c for k in ("park", "amusement", "theme_park", "zoo", "aquarium", "cinema", "theater", "entertainment", "spa")):
        return "giai_tri"
    if any(k in c for k in ("mall", "market", "shop", "store", "boutique", "souvenir")):
        return "mua_sam"
    return "khac"


def compute_quality_score(item: Dict[str, Any]) -> int:
    """Compute Vi Vu Data Quality Score Q (0-100) from verified field completeness."""
    score = 20  # Base score for valid name + Vietnam coordinates
    if item.get("address"):
        score += 20
    cat = item.get("category") or map_category(item.get("raw_category"))
    if cat and cat != "khac":
        score += 15
    if item.get("website"):
        score += 20
    if item.get("phone"):
        score += 15
    if item.get("description"):
        score += 10
    return min(score, 100)


def assign_tier(quality_score: int, category: str) -> int:
    """
    Tier 1 (75-100): High completeness, website/description available -> RAG & Top Recommendations.
    Tier 2 (50-74): Valid tourism category + address -> Itinerary Planner.
    Tier 3 (<50): Basic map search POI -> Explore Map.
    """
    if quality_score >= 75 and category in ("dia_danh", "nha_hang", "khach_san", "giai_tri"):
        return 1
    if quality_score >= 50 and category != "khac":
        return 2
    return 3


def resolve_latest_overture_url() -> Tuple[str, str]:
    release = FALLBACK_OVERTURE_RELEASE
    try:
        req = urllib.request.Request(OVERTURE_STAC_URL, headers={"User-Agent": "ViVuDataResearch/1.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict) and data.get("latest"):
                release = str(data["latest"]).strip()
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        pass
    return (
        f"s3://overturemaps-us-west-2/release/{release}/theme=places/type=place/*",
        release,
    )


def _configure_httpfs(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("INSTALL httpfs; LOAD httpfs;")
    con.execute("SET http_proxy = '';")
    try:
        import certifi
        ca_path = certifi.where().replace("\\", "/")
        con.execute(f"SET ca_cert_file = '{ca_path}';")
    except Exception:
        pass


def _list_overture_https_parts(release: str) -> List[str]:
    import xml.etree.ElementTree as ET

    url = (
        "https://overturemaps-us-west-2.s3.us-west-2.amazonaws.com/"
        f"?list-type=2&prefix=release/{release}/theme=places/type=place/"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "ViVuDataResearch/1.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        root = ET.fromstring(resp.read().decode("utf-8", "ignore"))
    keys = [
        el.text
        for el in root.iter()
        if el.tag.endswith("Key") and el.text and el.text.endswith(".parquet")
    ]
    # Use http:// for DuckDB httpfs on Windows to bypass S3 libcurl peer-cert issues on public read-only buckets
    return [f"http://overturemaps-us-west-2.s3.us-west-2.amazonaws.com/{k}" for k in keys]


def fetch_fsq(parquet_url: str, limit: int) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    status: Dict[str, Any] = {"url": parquet_url, "ok": False, "error": None, "fetched": 0}
    try:
        con = duckdb.connect(":memory:")
        _configure_httpfs(con)
        con.execute("SET s3_region='us-east-1'; SET s3_access_key_id=''; SET s3_secret_access_key='';")
        sql = f"""
        SELECT
            fsq_place_id,
            name,
            fsq_category_labels[1] AS category,
            latitude,
            longitude,
            address,
            locality,
            region,
            website,
            tel,
            date_refreshed
        FROM read_parquet('{parquet_url}')
        WHERE country = 'VN'
          AND date_closed IS NULL
          AND latitude BETWEEN {VN_LAT_MIN} AND {VN_LAT_MAX}
          AND longitude BETWEEN {VN_LON_MIN} AND {VN_LON_MAX}
          AND name IS NOT NULL
        LIMIT {limit}
        """
        rows = con.execute(sql).fetchall()
    except Exception as exc:
        status["error"] = str(exc)[:300]
        return [], status

    out = []
    for r in rows:
        name = str(r[1]).strip()
        raw_cat = r[2] or ""
        if not is_tourism_relevant(raw_cat, name):
            continue
        addr = ", ".join(p for p in (r[5], r[6], r[7]) if p)
        out.append({
            "source": "foursquare_os",
            "source_id": f"fsq:{r[0]}",
            "upstream_dataset": "foursquare_os",
            "name": name,
            "raw_category": str(raw_cat),
            "lat": float(r[3]),
            "lon": float(r[4]),
            "address": addr,
            "region": str(r[7] or ""),
            "website": str(r[8]).strip() if r[8] else "",
            "phone": str(r[9]).strip() if r[9] else "",
            "description": "",
            "freshness": str(r[10]) if r[10] else "",
            "confidence": 0.90,
        })
    status["ok"] = True
    status["fetched"] = len(out)
    return out, status


def fetch_overture(parquet_url: str, min_conf: float, limit: int, release: str = FALLBACK_OVERTURE_RELEASE) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    status: Dict[str, Any] = {"url": parquet_url, "ok": False, "error": None, "fetched": 0}
    try:
        con = duckdb.connect(":memory:")
        _configure_httpfs(con)
        con.execute("SET s3_region='us-west-2'; SET s3_access_key_id=''; SET s3_secret_access_key='';")
        source_expr = f"'{parquet_url}'"
        if parquet_url.startswith("s3://overturemaps-us-west-2/") and release != "custom":
            try:
                part_urls = _list_overture_https_parts(release)
                if part_urls:
                    quoted = ", ".join(f"'{u}'" for u in part_urls)
                    source_expr = f"[{quoted}]"
                    status["parts_count"] = len(part_urls)
            except Exception:
                pass

        # Inspect schema dynamically to support both taxonomy.primary (newer) and categories.primary (older)
        desc_rows = con.execute(
            f"DESCRIBE SELECT * FROM read_parquet({source_expr}, hive_partitioning=1) LIMIT 0"
        ).fetchall()
        col_names = {row[0] for row in desc_rows}
        cat_expr = "categories.primary" if "categories" in col_names else (
            "taxonomy.primary" if "taxonomy" in col_names else "NULL"
        )
        src_expr = "sources[1].dataset" if "sources" in col_names else "'overture_maps'"

        sql = f"""
        SELECT
            id,
            names.primary AS name,
            {cat_expr} AS category,
            confidence,
            ((bbox.ymin + bbox.ymax) / 2.0) AS lat,
            ((bbox.xmin + bbox.xmax) / 2.0) AS lon,
            addresses[1].freeform AS street,
            addresses[1].locality AS locality,
            addresses[1].region AS region,
            websites[1] AS website,
            phones[1] AS phone,
            {src_expr} AS upstream_dataset
        FROM read_parquet({source_expr}, hive_partitioning=1)
        WHERE bbox.xmin >= {VN_LON_MIN} AND bbox.xmax <= {VN_LON_MAX}
          AND bbox.ymin >= {VN_LAT_MIN} AND bbox.ymax <= {VN_LAT_MAX}
          AND addresses[1].country = 'VN'
          AND confidence >= {min_conf}
          AND names.primary IS NOT NULL
        LIMIT {limit}
        """
        rows = con.execute(sql).fetchall()
    except Exception as exc:
        status["error"] = str(exc)[:300]
        return [], status

    out = []
    for r in rows:
        name = str(r[1]).strip()
        raw_cat = r[2] or ""
        if not is_tourism_relevant(raw_cat, name):
            continue
        addr = ", ".join(p for p in (r[6], r[7], r[8]) if p)
        upstream = str(r[11] or "overture_maps")
        out.append({
            "source": "overture_maps",
            "source_id": f"overture:{r[0]}",
            "upstream_dataset": upstream,
            "name": name,
            "raw_category": str(raw_cat),
            "lat": float(r[4]),
            "lon": float(r[5]),
            "address": addr,
            "region": str(r[8] or ""),
            "website": str(r[9]).strip() if r[9] else "",
            "phone": str(r[10]).strip() if r[10] else "",
            "description": "",
            "freshness": datetime.now(timezone.utc).strftime("%Y-%m"),
            "confidence": float(r[3]) if r[3] is not None else 0.75,
        })
    status["ok"] = True
    status["fetched"] = len(out)
    return out, status


class SpatialEntityIndex:
    """Fast 3x3 spatial grid + exact source_id index for 2-way entity resolution."""

    def __init__(self, items: Optional[List[Dict[str, Any]]] = None):
        self.grid: Dict[Tuple[int, int], List[Dict[str, Any]]] = defaultdict(list)
        self.by_source_id: Dict[str, Dict[str, Any]] = {}
        if items:
            for item in items:
                self.add(item)

    @staticmethod
    def _cell(lat: float, lon: float) -> Tuple[int, int]:
        return (int(math.floor(lat / GRID_CELL_DEG)), int(math.floor(lon / GRID_CELL_DEG)))

    def add(self, item: Dict[str, Any]) -> None:
        if "norm_name" not in item:
            item["norm_name"] = normalize_text(item.get("name"))
        sid = item.get("source_id")
        if sid:
            self.by_source_id[str(sid)] = item
        lat = item.get("lat")
        lon = item.get("lon")
        if lat is not None and lon is not None:
            self.grid[self._cell(float(lat), float(lon))].append(item)

    def match(self, cand: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        sid = cand.get("source_id")
        if sid and str(sid) in self.by_source_id:
            return self.by_source_id[str(sid)], "exact_source_id"

        cand_norm = cand.get("norm_name") or normalize_text(cand.get("name"))
        if not cand_norm:
            return None, None
        clat, clon = float(cand["lat"]), float(cand["lon"])
        cx, cy = self._cell(clat, clon)

        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for item in self.grid.get((cx + dx, cy + dy), ()):
                    if abs(item["lat"] - clat) > 0.001 or abs(item["lon"] - clon) > 0.001:
                        continue
                    if haversine_m(clat, clon, item["lat"], item["lon"]) <= 60.0:
                        inorm = item["norm_name"]
                        if not inorm:
                            continue
                        ratio = difflib.SequenceMatcher(None, cand_norm, inorm).ratio()
                        if ratio >= 0.80 or (len(cand_norm) >= 4 and (cand_norm in inorm or inorm in cand_norm)):
                            kind = "exact_name_geo" if ratio >= 0.96 else "probable_geo_fuzzy"
                            return item, kind
        return None, None


def _load_dac_diem_dict(raw: Optional[str]) -> Dict[str, Any]:
    if not raw or not str(raw).strip():
        return {}
    text = str(raw).strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
        return {"legacy_notes": text}
    except (json.JSONDecodeError, TypeError, ValueError):
        return {"legacy_notes": text}


def _sync_chroma_selective(db_path: Path, inserted_ids: List[int], updated_ids: List[int], chroma_dir: Path) -> Dict[str, int]:
    """Index ONLY Tier 1 and rich Tier 2 POIs into ChromaDB; keep basic Tier 3 POIs in SQLite only."""
    try:
        import chromadb
        from chromadb.config import Settings as ChromaSettings
    except Exception as exc:
        return {"upserted": 0, "skipped_tier3": 0, "error": str(exc)}

    client = chromadb.PersistentClient(
        path=str(chroma_dir),
        settings=ChromaSettings(anonymized_telemetry=False),
    )
    collection = client.get_collection("vietnam_places")
    target_ids = sorted(set(inserted_ids) | set(updated_ids))
    if not target_ids:
        return {"upserted": 0, "skipped_tier3": 0, "chroma_total": collection.count()}

    conn = sqlite3.connect(str(db_path))
    placeholders = ",".join("?" for _ in target_ids)
    rows = conn.execute(
        f"""
        SELECT d.maDiaDiem, d.tenDiaDiem, t.tenTinhThanh, d.loaiDiaDiem,
               d.viDo, d.kinhDo, d.danhGiaTrungBinh, d.giaVe, d.moTa, d.website, d.dacDiem
        FROM DIADIEM d
        LEFT JOIN TINHTHANH t ON d.maTinhThanh = t.maTinhThanh
        WHERE d.maDiaDiem IN ({placeholders}) AND d.trangThai = 'active'
        """,
        target_ids,
    ).fetchall()
    conn.close()

    batch_ids: List[str] = []
    batch_docs: List[str] = []
    batch_metas: List[Dict[str, Any]] = []
    skipped_tier3 = 0

    for row in rows:
        pid, name, prov, cat, lat, lng, rating, price, desc, website, dac_diem = row
        meta_json = _load_dac_diem_dict(dac_diem)
        tier = int(meta_json.get("data_tier") or 2)
        is_rich_tier2 = tier == 2 and bool((website or "").strip() or (desc or "").strip())
        if tier != 1 and not is_rich_tier2:
            skipped_tier3 += 1
            continue

        doc = f"{name} - {prov or ''}. {(desc or '').strip()}"
        meta = {
            "place_id": int(pid),
            "name": name or "",
            "province": prov or "",
            "category": cat or "",
            "latitude": float(lat or 0.0),
            "longitude": float(lng or 0.0),
            "rating": float(rating or 0.0),
            "price": float(price or 0.0),
            "data_tier": tier,
        }
        existing_id = None
        try:
            found = collection.get(where={"place_id": int(pid)}, include=[])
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

    return {
        "upserted": len(batch_ids),
        "skipped_tier3": skipped_tier3,
        "chroma_total": collection.count(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Vi Vu Open POI Audit & Ingestion")
    parser.add_argument("--mode", choices=["audit", "ingest"], default="audit")
    parser.add_argument("--limit", type=int, default=10000)
    parser.add_argument("--confidence", type=float, default=0.75)
    parser.add_argument("--fsq-url", default=DEFAULT_FSQ_URL)
    parser.add_argument("--overture-url", default="")
    parser.add_argument("--db-path", default=str(DEFAULT_DB_PATH))
    parser.add_argument("--staging-dir", default=str(DEFAULT_STAGING_DIR))
    parser.add_argument("--chroma-dir", default=str(DEFAULT_CHROMA_DIR))
    parser.add_argument("--sync-chroma", action="store_true", help="In ingest mode, sync Tier 1 & rich Tier 2 POIs to ChromaDB")
    args = parser.parse_args()

    staging_dir = Path(args.staging_dir)
    staging_dir.mkdir(parents=True, exist_ok=True)
    db_path = Path(args.db_path)

    overture_url = args.overture_url.strip()
    overture_release = "custom"
    if not overture_url:
        overture_url, overture_release = resolve_latest_overture_url()

    print(f"[1/4] Fetching Foursquare OS & Overture Maps ({overture_release}) Vietnam POIs (limit={args.limit}/source)...")
    fsq_rows, fsq_status = fetch_fsq(args.fsq_url, args.limit)
    overture_rows, overture_status = fetch_overture(
        overture_url, args.confidence, args.limit, release=overture_release
    )
    print(f"      Tourism-filtered rows -> FSQ: {len(fsq_rows)} (ok={fsq_status['ok']}), Overture: {len(overture_rows)} (ok={overture_status['ok']})")

    # 2-way Cross-source deduplication (FSQ prioritized for contact/freshness, merged with Overture)
    merged_candidates: List[Dict[str, Any]] = []
    cand_index = SpatialEntityIndex()
    cross_source_dups = 0
    cross_source_breakdown = {"exact_source_id": 0, "exact_name_geo": 0, "probable_geo_fuzzy": 0}

    for row in fsq_rows + overture_rows:
        row["norm_name"] = normalize_text(row["name"])
        existing_cand, match_kind = cand_index.match(row)
        if existing_cand is not None:
            cross_source_dups += 1
            if match_kind in cross_source_breakdown:
                cross_source_breakdown[match_kind] += 1
            existing_cand["website"] = existing_cand["website"] or row["website"]
            existing_cand["phone"] = existing_cand["phone"] or row["phone"]
            existing_cand["address"] = existing_cand["address"] or row["address"]
        else:
            cand_index.add(row)
            merged_candidates.append(row)

    # Read-only connection in audit mode (URI mode=ro prevents accidental writes)
    if args.mode == "audit":
        conn = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True)
    else:
        conn = sqlite3.connect(str(db_path))

    provinces = [
        {"id": r[0], "name": r[1], "norm": normalize_text(r[1]), "lat": r[2], "lon": r[3]}
        for r in conn.execute("SELECT maTinhThanh, tenTinhThanh, viDo, kinhDo FROM TINHTHANH").fetchall()
    ]
    db_pois = [
        {
            "id": r[0],
            "name": r[1] or "",
            "norm_name": normalize_text(r[1]),
            "lat": float(r[2]),
            "lon": float(r[3]),
            "address": r[4] or "",
            "phone": r[5] or "",
            "website": r[6] or "",
            "source_id": r[7] or "",
            "dac_diem": r[8] or "",
        }
        for r in conn.execute(
            "SELECT maDiaDiem, tenDiaDiem, viDo, kinhDo, diaChi, dienThoai, website, osm_source_id, dacDiem "
            "FROM DIADIEM WHERE viDo IS NOT NULL AND kinhDo IS NOT NULL"
        ).fetchall()
    ]
    db_index = SpatialEntityIndex(db_pois)

    stats: Dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "mode": args.mode,
        "sources": {
            "foursquare_os": fsq_status,
            "overture_maps": {**overture_status, "release": overture_release},
        },
        "fsq_fetched": len(fsq_rows),
        "overture_fetched": len(overture_rows),
        "unique_candidates_after_cross_dedup": len(merged_candidates),
        "cross_source_duplicates_merged": cross_source_dups,
        "cross_source_match_breakdown": cross_source_breakdown,
        "db_existing_pois_scanned": len(db_pois),
        "existing_db_matches_total": 0,
        "existing_db_match_breakdown": {"exact_source_id": 0, "exact_name_geo": 0, "probable_geo_fuzzy": 0},
        "existing_db_matches_enrichable": 0,
        "genuinely_new_pois": 0,
        "unmapped_province_skipped": 0,
        "tier_breakdown": {"tier_1": 0, "tier_2": 0, "tier_3": 0},
        "category_breakdown": {},
        "website_coverage_new": 0,
        "phone_coverage_new": 0,
        "avg_quality_score_new": 0.0,
    }

    novel_records: List[Dict[str, Any]] = []
    updated_db_ids: List[int] = []
    inserted_db_ids: List[int] = []
    quality_sum = 0

    for cand in merged_candidates:
        db_match, match_kind = db_index.match(cand)
        if db_match is not None:
            stats["existing_db_matches_total"] += 1
            if match_kind in stats["existing_db_match_breakdown"]:
                stats["existing_db_match_breakdown"][match_kind] += 1

            new_phone = db_match["phone"] or cand["phone"]
            new_web = db_match["website"] or cand["website"]
            new_addr = db_match["address"] or cand["address"]
            if (new_phone != db_match["phone"]) or (new_web != db_match["website"]) or (new_addr != db_match["address"]):
                stats["existing_db_matches_enrichable"] += 1
                if args.mode == "ingest":
                    meta_existing = _load_dac_diem_dict(db_match["dac_diem"])
                    sources_list = meta_existing.get("open_data_sources") or []
                    if cand["source"] not in sources_list:
                        sources_list.append(cand["source"])
                    meta_existing["open_data_sources"] = sources_list
                    meta_existing["last_verified_at"] = cand["freshness"]
                    conn.execute(
                        "UPDATE DIADIEM SET dienThoai = ?, website = ?, diaChi = ?, dacDiem = ? WHERE maDiaDiem = ?",
                        (new_phone, new_web, new_addr, json.dumps(meta_existing, ensure_ascii=False), db_match["id"]),
                    )
                    updated_db_ids.append(int(db_match["id"]))
            continue

        # Resolve province
        haystack = f"{normalize_text(cand['address'])} {normalize_text(cand['region'])}"
        prov_id = None
        for p in provinces:
            short = p["norm"].replace("tinh ", "").replace("thanh pho ", "").strip()
            if short and short in haystack:
                prov_id = p["id"]
                break
        if prov_id is None:
            best_d = float("inf")
            for p in provinces:
                if p["lat"] is not None and p["lon"] is not None:
                    d = haversine_m(cand["lat"], cand["lon"], float(p["lat"]), float(p["lon"]))
                    if d < best_d and d <= 120_000:
                        best_d = d
                        prov_id = p["id"]
        if prov_id is None:
            stats["unmapped_province_skipped"] += 1
            continue

        cat = map_category(cand["raw_category"])
        cand["category"] = cat
        q_score = compute_quality_score(cand)
        tier = assign_tier(q_score, cat)

        stats["genuinely_new_pois"] += 1
        stats["tier_breakdown"][f"tier_{tier}"] += 1
        stats["category_breakdown"][cat] = stats["category_breakdown"].get(cat, 0) + 1
        quality_sum += q_score
        if cand["website"]:
            stats["website_coverage_new"] += 1
        if cand["phone"]:
            stats["phone_coverage_new"] += 1

        meta = {
            "open_data_source": cand["source"],
            "upstream_dataset": cand.get("upstream_dataset", ""),
            "raw_category": cand["raw_category"],
            "quality_score": q_score,
            "data_tier": tier,
            "last_verified_at": cand["freshness"],
        }
        novel_records.append({**cand, "province_id": prov_id, "quality_score": q_score, "tier": tier})

        if args.mode == "ingest":
            now_ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
            meta["open_data_id"] = cand["source_id"]
            short_source_id = (
                f"ov:{cand['source_id'][9:].replace('-', '')[:29]}"
                if cand["source_id"].startswith("overture:")
                else cand["source_id"][:32]
            )
            cur = conn.execute(
                """
                INSERT INTO DIADIEM (
                    tenDiaDiem, moTa, diaChi, loaiDiaDiem, viDo, kinhDo,
                    giaVe, gioMoCua, gioDongCua, dienThoai, website,
                    danhGiaTrungBinh, soLuotDanhGia, soLuotXem,
                    ngayTao, lanCapNhatCuoi, trangThai, dacDiem, tienNghi,
                    maTinhThanh, osm_source_id
                ) VALUES (?, '', ?, ?, ?, ?, 0, '', '', ?, ?, 0, 0, 0, ?, ?, 'active', ?, '', ?, ?)
                """,
                (
                    cand["name"][:255],
                    cand["address"][:500],
                    cat,
                    cand["lat"],
                    cand["lon"],
                    cand["phone"][:20],
                    cand["website"][:200],
                    now_ts,
                    now_ts,
                    json.dumps(meta, ensure_ascii=False),
                    prov_id,
                    short_source_id,
                ),
            )
            inserted_db_ids.append(int(cur.lastrowid))

    if stats["genuinely_new_pois"] > 0:
        stats["avg_quality_score_new"] = round(quality_sum / stats["genuinely_new_pois"], 2)

    if args.mode == "ingest":
        conn.commit()
    conn.close()

    if args.mode == "ingest" and args.sync_chroma:
        stats["chroma_sync"] = _sync_chroma_selective(
            db_path, inserted_db_ids, updated_db_ids, Path(args.chroma_dir)
        )

    report_path = staging_dir / "open_poi_audit_report.json"
    staging_json_path = staging_dir / "novel_pois_staging.json"
    staging_parquet_path = staging_dir / "novel_pois_staging.parquet"

    report_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    staging_json_path.write_text(
        json.dumps(novel_records[:500], ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # Export full novel staging dataset to Parquet via DuckDB
    if novel_records:
        pq_con = duckdb.connect(":memory:")
        pq_con.execute(
            f"CREATE TABLE novel AS SELECT * FROM read_json_auto('{staging_json_path.as_posix()}')"
        )
        # Write full novel_records using a temporary ndjson buffer if >500 rows
        if len(novel_records) > 500:
            full_ndjson = staging_dir / ".novel_tmp.ndjson"
            full_ndjson.write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in novel_records),
                encoding="utf-8",
            )
            pq_con.execute(
                f"COPY (SELECT * FROM read_json_auto('{full_ndjson.as_posix()}')) TO '{staging_parquet_path.as_posix()}' (FORMAT PARQUET)"
            )
            full_ndjson.unlink(missing_ok=True)
        else:
            pq_con.execute(f"COPY novel TO '{staging_parquet_path.as_posix()}' (FORMAT PARQUET)")
        pq_con.close()

    print(f"[4/4] Finished [{args.mode.upper()}]. Report saved to {report_path}")
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
