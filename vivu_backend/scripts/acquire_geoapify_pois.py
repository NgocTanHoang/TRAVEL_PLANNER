#!/usr/bin/env python3
"""
Vi Vu Geoapify Places API v2 Acquisition, Cross-Deduplication & Quality Tiering.
Respects credit budgets (3,000 credits/day free tier; 1 credit per 20 results),
supports read-only audit + raw cache export, and 0-credit controlled SQLite/Chroma ingestion.

Usage:
  # 1. Read-only audit across all 34 provinces (spends credits once, caches raw features)
  python vivu_backend/scripts/acquire_geoapify_pois.py --mode audit --limit-per-call 100 --max-credits 400

  # 2. Controlled ingestion from cached audit output (0 extra credits) + selective Chroma sync
  python vivu_backend/scripts/acquire_geoapify_pois.py --mode ingest --from-cache vivu_backend/data_staging/geoapify_raw_cache.json --sync-chroma
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BASE_DIR.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from scripts.acquire_open_pois import (  # noqa: E402
    SpatialEntityIndex,
    VN_LAT_MAX,
    VN_LAT_MIN,
    VN_LON_MAX,
    VN_LON_MIN,
    _load_dac_diem_dict,
    _sync_chroma_selective,
    assign_tier,
    compute_quality_score,
    haversine_m,
    normalize_text,
)

GEOAPIFY_PLACES_URL = "https://api.geoapify.com/v2/places"
DEFAULT_DB_PATH = BASE_DIR / "vivudb.sqlite3"
DEFAULT_STAGING_DIR = BASE_DIR / "data_staging"
DEFAULT_CHROMA_DIR = BASE_DIR / "vector_db"
USER_AGENT = "ViVuDataResearch/1.0 (+https://vivu.vn; Geoapify open-data integration)"

CATEGORY_GROUPS: Tuple[Tuple[str, str], ...] = (
    (
        "sights",
        "tourism.sights,tourism.attraction,entertainment.museum,entertainment.theme_park,entertainment.culture,heritage,beach",
    ),
    (
        "hospitality",
        "accommodation.hotel,accommodation.hostel,accommodation.guest_house,catering.restaurant,catering.cafe",
    ),
)

DEEP_CATEGORY_GROUPS: Tuple[Tuple[str, str], ...] = (
    ("sights_heritage", "tourism.sights,tourism.attraction,heritage,religion.place_of_worship"),
    ("nature_beach", "natural.water,natural.mountain,natural.forest,beach,national_park,leisure.park"),
    ("culture_entertainment", "entertainment.museum,entertainment.culture,entertainment.theme_park,entertainment.zoo,entertainment.aquarium,entertainment.activity_park"),
    ("accommodation", "accommodation.hotel,accommodation.hostel,accommodation.guest_house,accommodation.motel,accommodation.chalet"),
    ("dining_shopping", "catering.restaurant,catering.cafe,commercial.marketplace,commercial.shopping_mall"),
)

PROVINCE_FALLBACK_COORDS: Dict[str, Tuple[float, float]] = {
    "tinh khanh hoa": (12.2388, 109.1967),
    "thanh pho ho chi minh": (10.7769, 106.7009),
}

TOURIST_SUB_HUBS: Tuple[Tuple[str, float, float], ...] = (
    ("Phú Quốc", 10.2270, 103.9570),
    ("Hội An", 15.8801, 108.3380),
    ("Sa Pa", 22.3364, 103.8438),
    ("Hạ Long", 20.9599, 107.0425),
    ("Đà Lạt", 11.9404, 108.4583),
    ("Mũi Né", 10.9332, 108.2872),
    ("Quy Nhơn", 13.7829, 109.2196),
    ("Vũng Tàu", 10.3460, 107.0843),
    ("Côn Đảo", 8.6833, 106.6000),
    ("Cát Bà", 20.7278, 107.0482),
    ("Mộc Châu", 20.8428, 104.6401),
    ("Phong Nha", 17.5906, 106.2830),
    ("Đồng Văn", 23.2770, 105.3627),
    ("Tràng An", 20.2506, 105.9154),
    ("Huế", 16.4637, 107.5909),
    ("Cần Thơ", 10.0452, 105.7469),
    ("Châu Đốc", 10.7077, 105.1180),
    ("Lý Sơn", 15.3806, 109.1188),
)

EXPAND_REGIONS: Tuple[Tuple[str, float, float, int], ...] = (
    # Thin provinces & highlands
    ("Hồ Ba Bể - Bắc Kạn", 22.4167, 105.6167, 30000),
    ("Thác Bản Giốc - Cao Bằng", 22.8556, 106.7228, 30000),
    ("Pác Bó - Cao Bằng", 22.9767, 106.0531, 30000),
    ("Măng Đen - Kon Tum", 14.5967, 108.2889, 30000),
    ("Ngọc Hồi - Kon Tum", 14.7000, 107.6900, 30000),
    ("Biển Hồ Pleiku - Gia Lai", 14.0519, 108.0017, 30000),
    ("An Khê - Gia Lai", 13.9533, 108.6514, 30000),
    ("Tà Đùng - Đắk Nông", 11.8744, 107.9897, 30000),
    ("Gia Nghĩa - Đắk Nông", 12.0028, 107.6889, 30000),
    ("Buôn Đôn - Đắk Lắk", 12.8833, 107.8000, 30000),
    ("Hồ Lắk - Đắk Lắk", 12.4167, 108.1667, 30000),
    ("Bù Gia Mập - Bình Phước", 12.1944, 107.1292, 30000),
    ("Phước Long - Bình Phước", 11.8403, 106.9936, 30000),
    ("Mai Châu - Hòa Bình", 20.6606, 105.0750, 30000),
    ("Thung Nai - Hòa Bình", 20.7333, 105.2333, 25000),
    ("Kim Bôi - Hòa Bình", 20.6731, 105.5419, 25000),
    ("Nhà Mát - Bạc Liêu", 9.2167, 105.7500, 25000),
    ("Phước Long - Bạc Liêu", 9.4333, 105.4500, 25000),
    ("Vị Thanh - Hậu Giang", 9.7847, 105.4706, 25000),
    ("Ngã Bảy - Hậu Giang", 9.8111, 105.8222, 25000),
    ("Thủ Dầu Một - Bình Dương", 10.9804, 106.6519, 20000),
    ("Dĩ An - Bình Dương", 10.9069, 106.7694, 15000),
    ("Dầu Tiếng - Bình Dương", 11.2819, 106.3647, 25000),
    # Metro sub-zones (smaller radius to bypass 1500 offset ceiling)
    ("TP.HCM Quận 1 & 3", 10.7757, 106.6980, 12000),
    ("TP.HCM Thủ Đức", 10.8494, 106.7537, 15000),
    ("TP.HCM Quận 7 & Nhà Bè", 10.7285, 106.7217, 15000),
    ("TP.HCM Bình Thạnh & Phú Nhuận", 10.8038, 106.6967, 12000),
    ("TP.HCM Củ Chi", 11.0067, 106.5133, 20000),
    ("TP.HCM Cần Giờ", 10.4114, 106.9547, 25000),
    ("Hà Nội Hoàn Kiếm & Tây Hồ", 21.0450, 105.8350, 12000),
    ("Hà Nội Cầu Giấy & Mỹ Đình", 21.0280, 105.7800, 12000),
    ("Hà Nội Long Biên & Gia Lâm", 21.0450, 105.9050, 15000),
    ("Hà Nội Ba Vì", 21.0819, 105.3672, 25000),
    ("Hà Nội Sóc Sơn", 21.2583, 105.8489, 20000),
    ("Hà Nội Sơn Tây", 21.1389, 105.5056, 20000),
    # Coasts, islands & cultural corridors
    ("Tam Đảo - Vĩnh Phúc", 21.4569, 105.6439, 25000),
    ("Sầm Sơn - Thanh Hóa", 19.7442, 105.9044, 25000),
    ("Cửa Lò - Nghệ An", 18.8017, 105.7131, 25000),
    ("Thiên Cầm - Hà Tĩnh", 18.2589, 106.1228, 25000),
    ("Đồng Hới - Quảng Bình", 17.4689, 106.6222, 25000),
    ("Khe Sanh - Quảng Trị", 16.6231, 106.7289, 25000),
    ("Lăng Cô & Bạch Mã - Huế", 16.2450, 108.0750, 25000),
    ("Cù Lao Chàm & Mỹ Sơn", 15.8500, 108.4200, 25000),
    ("Tuy Hòa & Ghềnh Đá Đĩa", 13.0956, 109.3208, 25000),
    ("Kỳ Co & Eo Gió - Bình Định", 13.8667, 109.2833, 25000),
    ("Phan Rang & Vĩnh Hy", 11.5644, 108.9886, 25000),
    ("Đảo Phú Quý - Bình Thuận", 10.5250, 108.9417, 20000),
    ("Kê Gà & La Gi - Bình Thuận", 10.6956, 107.9883, 25000),
    ("Hồ Tràm & Long Hải", 10.4667, 107.4000, 25000),
    ("Nam Cát Tiên - Đồng Nai", 11.4250, 107.4283, 25000),
    ("Tràm Chim & Sa Đéc", 10.5500, 105.6500, 25000),
    ("Đất Mũi & Rừng U Minh", 8.6167, 104.7333, 30000),
    ("Hà Tiên & Rạch Giá", 10.2200, 104.8500, 30000),
    ("Trà Sư & Núi Cấm - An Giang", 10.5500, 105.0500, 25000),
    ("Cồn Phụng & Cù Lao Minh", 10.2000, 106.3800, 25000),
)

EXPAND_WAVE3: Tuple[Tuple[str, float, float, int], ...] = (
    # Northern mountains & coast
    ("Y Tý & Bắc Hà - Lào Cai", 22.5333, 104.2833, 25000),
    ("Mù Cang Chải - Yên Bái", 21.8500, 104.0833, 25000),
    ("Mẫu Sơn - Lạng Sơn", 21.8417, 106.9667, 25000),
    ("Na Hang - Tuyên Quang", 22.3500, 105.4000, 25000),
    ("Hồ Núi Cốc - Thái Nguyên", 21.5833, 105.7000, 25000),
    ("Đền Hùng & Thanh Thủy - Phú Thọ", 21.3667, 105.3167, 25000),
    ("Cúc Phương & Bái Đính - Ninh Bình", 20.2833, 105.7333, 25000),
    ("Yên Tử & Uông Bí - Quảng Ninh", 21.1167, 106.7333, 25000),
    ("Vân Đồn & Quan Lạn - Quảng Ninh", 20.9667, 107.4833, 25000),
    ("Cô Tô - Quảng Ninh", 20.9750, 107.7667, 20000),
    ("Móng Cái & Trà Cổ - Quảng Ninh", 21.5250, 107.9667, 25000),
    ("Đồ Sơn - Hải Phòng", 20.7167, 106.7833, 20000),
    # Metro west/south zones
    ("TP.HCM Quận 5-6-10-11", 10.7550, 106.6600, 10000),
    ("TP.HCM Tân Bình & Tân Phú", 10.7980, 106.6450, 10000),
    ("TP.HCM Gò Vấp & Quận 12", 10.8400, 106.6600, 12000),
    ("TP.HCM Bình Chánh & Bình Tân", 10.7400, 106.5900, 15000),
    ("Hà Nội Hà Đông & Thanh Xuân", 20.9750, 105.7850, 10000),
    ("Hà Nội Hoàng Mai & Thanh Trì", 20.9650, 105.8550, 12000),
    ("Hà Nội Đống Đa & Ba Đình", 21.0200, 105.8250, 10000),
    ("Đà Nẵng Ngũ Hành Sơn & Hòa Vang", 15.9950, 108.2350, 15000),
    # Central highlands & coasts
    ("Pù Luông - Thanh Hóa", 20.4500, 105.1833, 25000),
    ("Vinh & Pù Mát - Nghệ An", 18.8500, 105.2500, 25000),
    ("Đông Hà & Cửa Tùng - Quảng Trị", 16.9000, 107.1500, 25000),
    ("Thuận An & A Lưới - Huế", 16.4500, 107.4000, 25000),
    ("Tam Kỳ & Bãi Rạng - Quảng Nam", 15.5667, 108.4833, 25000),
    ("Sa Huỳnh - Quảng Ngãi", 14.6667, 109.0500, 25000),
    ("Vũng Rô & Mũi Điện - Phú Yên", 12.8833, 109.4333, 25000),
    ("Cam Ranh & Bình Ba - Khánh Hòa", 11.8833, 109.2000, 25000),
    ("Đầm Môn & Điệp Sơn - Khánh Hòa", 12.6667, 109.3833, 25000),
    ("Bảo Lộc - Lâm Đồng", 11.5480, 107.8077, 25000),
    ("Mũi Dinh & Ninh Chữ - Ninh Thuận", 11.4833, 109.0000, 25000),
    # Southern & Mekong Delta
    ("Núi Bà Đen - Tây Ninh", 11.3725, 106.1744, 25000),
    ("Tân An - Long An", 10.5333, 106.4000, 25000),
    ("Mỹ Tho & Gò Công - Tiền Giang", 10.3500, 106.5000, 25000),
    ("Vĩnh Long & Cù Lao An Bình", 10.2500, 105.9667, 25000),
    ("Trà Vinh & Ba Động", 9.8000, 106.4500, 25000),
    ("Sóc Trăng & Mỹ Xuyên", 9.6000, 105.9833, 25000),
    ("Cần Thơ Ô Môn & Thốt Nốt", 10.1833, 105.5833, 25000),
    ("Rạch Giá & Hòn Sơn - Kiên Giang", 9.9000, 104.8833, 25000),
    ("Cà Mau Năm Căn", 8.7500, 105.0000, 25000),
    ("Phú Quốc An Thới (Nam Đảo)", 10.0167, 104.0167, 15000),
    ("Phú Quốc Gành Dầu (Bắc Đảo)", 10.3667, 103.8500, 15000),
)

_HOURS_RE = re.compile(r"(\d{1,2}:\d{2})\s*[-–]+\s*(\d{1,2}:\d{2})")


def map_geoapify_category(categories: List[str]) -> str:
    joined = " ".join(str(c).lower() for c in (categories or []))
    if "accommodation" in joined:
        return "khach_san"
    if "catering" in joined:
        return "nha_hang"
    if any(k in joined for k in ("tourism", "heritage", "beach", "natural", "national_park", "religion", "entertainment.museum")):
        return "dia_danh"
    if any(k in joined for k in ("entertainment", "leisure")):
        return "giai_tri"
    if "commercial" in joined:
        return "mua_sam"
    return "khac"


def extract_open_close_hours(opening_hours: Optional[str]) -> Tuple[str, str]:
    if not opening_hours:
        return "", ""
    m = _HOURS_RE.search(str(opening_hours))
    if not m:
        return "", ""
    return m.group(1)[:5], m.group(2)[:5]


def parse_geoapify_feature(
    feature: Dict[str, Any],
    *,
    province_id_hint: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    props = feature.get("properties") or {}
    name = str(props.get("name") or "").strip()
    if len(name) < 3:
        return None

    lat = props.get("lat")
    lon = props.get("lon")
    if lat is None or lon is None:
        coords = (feature.get("geometry") or {}).get("coordinates") or []
        if len(coords) >= 2:
            lon, lat = coords[0], coords[1]
    try:
        flat, flon = float(lat), float(lon)
    except (TypeError, ValueError):
        return None
    if not (VN_LAT_MIN <= flat <= VN_LAT_MAX and VN_LON_MIN <= flon <= VN_LON_MAX):
        return None

    cats = [str(c) for c in (props.get("categories") or []) if c]
    raw_ds = (props.get("datasource") or {}).get("raw") or {}
    contact = props.get("contact") or {}
    wiki_media = props.get("wiki_and_media") or {}
    facilities = props.get("facilities") or {}

    website = str(props.get("website") or raw_ds.get("website") or "").strip()
    phone = str(
        (contact.get("phone") if isinstance(contact, dict) else "")
        or raw_ds.get("phone")
        or raw_ds.get("contact:phone")
        or ""
    ).strip()
    opening_hours = str(props.get("opening_hours") or raw_ds.get("opening_hours") or "").strip()
    wiki_tag = str(
        (wiki_media.get("wikipedia") if isinstance(wiki_media, dict) else "")
        or raw_ds.get("wikipedia")
        or ""
    ).strip()
    wikidata_tag = str(
        (wiki_media.get("wikidata") if isinstance(wiki_media, dict) else "")
        or raw_ds.get("wikidata")
        or ""
    ).strip()

    # Noise guard: skip tiny artwork/plaques with <= 2 words and no website/wiki/opening_hours
    cats_joined = " ".join(c.lower() for c in cats)
    if (
        any(k in cats_joined for k in ("tourism.attraction.artwork", "memorial.plaque"))
        and len(name.split()) <= 2
        and not (website or wiki_tag or opening_hours)
    ):
        return None

    address = str(props.get("formatted") or props.get("address_line2") or "").strip()
    region = str(props.get("city") or props.get("state") or props.get("district") or "").strip()
    opens, closes = extract_open_close_hours(opening_hours)

    osm_id = raw_ds.get("osm_id")
    osm_type = raw_ds.get("osm_type")
    place_id = str(props.get("place_id") or "")
    if osm_id and osm_type:
        source_id = f"osm:{osm_type}:{osm_id}"
    else:
        digest = hashlib.sha1(f"{place_id}|{name}|{flat:.5f}|{flon:.5f}".encode("utf-8")).hexdigest()[:24]
        source_id = f"geo:{digest}"

    mapped_cat = map_geoapify_category(cats)
    return {
        "source": "geoapify",
        "source_id": source_id[:32],
        "geoapify_place_id": place_id,
        "name": name,
        "raw_category": ", ".join(cats[:4]),
        "category": mapped_cat,
        "lat": round(flat, 6),
        "lon": round(flon, 6),
        "address": address,
        "region": region,
        "province_id_hint": province_id_hint,
        "website": website,
        "phone": phone,
        "opening_hours": opening_hours,
        "opens": opens,
        "closes": closes,
        "wikipedia": wiki_tag,
        "wikidata": wikidata_tag,
        "wheelchair": facilities.get("wheelchair") if isinstance(facilities, dict) else None,
        "cuisine": str(raw_ds.get("cuisine") or "").strip(),
        "description": "",
        "freshness": datetime.now(timezone.utc).strftime("%Y-%m"),
    }


def fetch_geoapify_circle(
    *,
    api_key: str,
    categories: str,
    lat: float,
    lon: float,
    radius_m: int,
    limit: int,
    offset: int = 0,
    timeout: float = 15.0,
) -> Tuple[List[Dict[str, Any]], int, Optional[str]]:
    query_dict: Dict[str, Any] = {
        "categories": categories,
        "conditions": "named",
        "filter": f"circle:{lon},{lat},{radius_m}",
        "limit": limit,
        "lang": "vi",
        "apiKey": api_key,
    }
    if offset > 0:
        query_dict["offset"] = offset
    params = urllib.parse.urlencode(query_dict)
    url = f"{GEOAPIFY_PLACES_URL}?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return [], 1, f"HTTP {resp.status}"
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", "ignore")[:200]
        except Exception:
            pass
        return [], 1, f"HTTP {exc.code}: {exc.reason} {body}".strip()
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        return [], 1, str(exc)[:200]

    features = data.get("features") or []
    # Geoapify billing: 1 credit per up to 20 results (minimum 1 credit per request)
    credits_spent = max(1, math.ceil(max(1, len(features)) / 20))
    return features, credits_spent, None


def _load_cached_candidates(cache_path: Path) -> List[Dict[str, Any]]:
    if cache_path.suffix.lower() == ".ndjson":
        rows: List[Dict[str, Any]] = []
        with cache_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
        return rows
    return json.loads(cache_path.read_text(encoding="utf-8"))


def main() -> None:
    load_dotenv(REPO_ROOT / ".env")

    parser = argparse.ArgumentParser(description="Geoapify Places API v2 Audit & Controlled Ingestion")
    parser.add_argument("--mode", choices=["audit", "ingest"], default="audit")
    parser.add_argument("--deep", action="store_true", help="Query all 34 provinces + 18 tourist sub-hubs with 5 category groups + pagination")
    parser.add_argument("--expand-regions", action="store_true", help="Query 55 outer districts, parks, islands & metro sub-zones")
    parser.add_argument("--expand-wave3", action="store_true", help="Query 42 Wave 3 non-overlapping sub-regions & metro west/south zones")
    parser.add_argument("--api-key-env", default="GEOAPIFY_API_KEY", help="Env var holding the Geoapify API key")
    parser.add_argument("--limit-per-call", type=int, default=100)
    parser.add_argument("--max-offset", type=int, default=0, help="Max pagination offset (e.g. 1000)")
    parser.add_argument("--radius", type=int, default=25000)
    parser.add_argument("--max-credits", type=int, default=500)
    parser.add_argument("--delay", type=float, default=0.35)
    parser.add_argument("--provinces", type=int, default=0, help="Max provinces to query (0=all)")
    parser.add_argument("--from-cache", default="", help="Reuse .json or .ndjson cache (0 API credits)")
    parser.add_argument("--db-path", default=str(DEFAULT_DB_PATH))
    parser.add_argument("--staging-dir", default=str(DEFAULT_STAGING_DIR))
    parser.add_argument("--chroma-dir", default=str(DEFAULT_CHROMA_DIR))
    parser.add_argument("--sync-chroma", action="store_true")
    args = parser.parse_args()

    staging_dir = Path(args.staging_dir)
    staging_dir.mkdir(parents=True, exist_ok=True)
    db_path = Path(args.db_path)

    # Read-only DB handle in audit mode
    if args.mode == "audit":
        conn = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True)
    else:
        conn = sqlite3.connect(str(db_path))

    # Load all 34 provinces (filling fallback centroids if NULL), ordered fewest active POIs first
    provinces: List[Dict[str, Any]] = []
    for r in conn.execute(
        """
        SELECT t.maTinhThanh, t.tenTinhThanh, t.viDo, t.kinhDo, COUNT(d.maDiaDiem) AS cnt
        FROM TINHTHANH t
        LEFT JOIN DIADIEM d ON t.maTinhThanh = d.maTinhThanh AND d.trangThai = 'active'
        GROUP BY t.maTinhThanh
        ORDER BY cnt ASC, t.maTinhThanh ASC
        """
    ).fetchall():
        norm = normalize_text(r[1])
        lat = float(r[2]) if r[2] is not None else PROVINCE_FALLBACK_COORDS.get(norm, (None, None))[0]
        lon = float(r[3]) if r[3] is not None else PROVINCE_FALLBACK_COORDS.get(norm, (None, None))[1]
        if lat is None or lon is None:
            continue
        provinces.append({
            "id": r[0],
            "name": r[1],
            "norm": norm,
            "lat": lat,
            "lon": lon,
            "active_count": int(r[4]),
        })

    raw_candidates: List[Dict[str, Any]] = []
    api_calls = 0
    credits_used = 0
    provinces_queried = 0
    quota_exhausted = False
    api_errors: List[str] = []

    if args.from_cache:
        cache_path = Path(args.from_cache)
        raw_candidates = _load_cached_candidates(cache_path)
        print(f"[1/4] Loaded {len(raw_candidates)} cached Geoapify candidates from {cache_path} (0 credits used).")
    else:
        api_key = (os.getenv(args.api_key_env) or "").strip()
        if not api_key:
            print(f"ERROR: {args.api_key_env} not found in environment or .env", file=sys.stderr)
            conn.close()
            sys.exit(1)

        if args.expand_regions or args.expand_wave3:
            region_list = EXPAND_WAVE3 if args.expand_wave3 else EXPAND_REGIONS
            targets = []
            for rname, rlat, rlon, rrad in region_list:
                nearest = min(provinces, key=lambda p: haversine_m(rlat, rlon, p["lat"], p["lon"]))
                targets.append({
                    "id": nearest["id"],
                    "name": rname,
                    "norm": normalize_text(rname),
                    "lat": rlat,
                    "lon": rlon,
                    "radius_m": rrad,
                })
        else:
            targets = list(provinces[: args.provinces] if args.provinces > 0 else provinces)
            if args.deep and args.provinces == 0:
                for hub_name, hlat, hlon in TOURIST_SUB_HUBS:
                    nearest = min(provinces, key=lambda p: haversine_m(hlat, hlon, p["lat"], p["lon"]))
                    targets.append({
                        "id": nearest["id"],
                        "name": f"{hub_name} ({nearest['name']})",
                        "norm": normalize_text(hub_name),
                        "lat": hlat,
                        "lon": hlon,
                    })

        use_deep_groups = args.deep or args.expand_regions or args.expand_wave3
        groups = DEEP_CATEGORY_GROUPS if use_deep_groups else CATEGORY_GROUPS
        offsets = list(range(0, max(0, args.max_offset) + 1, args.limit_per_call))
        est_call_cost = max(1, math.ceil(args.limit_per_call / 20))
        if args.expand_wave3:
            ndjson_path = staging_dir / "geoapify_wave3_cache.ndjson"
            progress_path = staging_dir / ".geoapify_wave3_progress.json"
        elif args.expand_regions:
            ndjson_path = staging_dir / "geoapify_expand_cache.ndjson"
            progress_path = staging_dir / ".geoapify_expand_progress.json"
        elif args.deep:
            ndjson_path = staging_dir / "geoapify_deep_cache.ndjson"
            progress_path = staging_dir / ".geoapify_deep_progress.json"
        else:
            ndjson_path = staging_dir / "geoapify_raw_cache.ndjson"
            progress_path = staging_dir / ".geoapify_raw_progress.json"

        completed_keys: set[str] = set()
        if use_deep_groups and progress_path.exists():
            try:
                prog_data = json.loads(progress_path.read_text(encoding="utf-8"))
                completed_keys = set(prog_data.get("completed", []))
            except Exception:
                completed_keys = set()
        elif not use_deep_groups and ndjson_path.exists():
            ndjson_path.unlink(missing_ok=True)

        print(
            f"[1/4] Querying Geoapify Places v2 across {len(targets)} targets "
            f"(groups={len(groups)}, limit={args.limit_per_call}, max_credits={args.max_credits})..."
        )

        stop_budget = False
        with ndjson_path.open("a", encoding="utf-8") as ndjson_fh:
            for idx, target in enumerate(targets, start=1):
                if stop_budget:
                    break
                provinces_queried += 1
                for grp_name, cat_str in groups:
                    if stop_budget:
                        break
                    for off in offsets:
                        step_key = f"{target['name']}|{grp_name}|{off}"
                        if step_key in completed_keys:
                            continue
                        if credits_used + est_call_cost > args.max_credits:
                            stop_budget = True
                            break

                        feats, cost, err = fetch_geoapify_circle(
                            api_key=api_key,
                            categories=cat_str,
                            lat=target["lat"],
                            lon=target["lon"],
                            radius_m=target.get("radius_m", args.radius),
                            limit=args.limit_per_call,
                            offset=off,
                        )
                        api_calls += 1
                        credits_used += cost

                        if err and "HTTP 429" in err:
                            time.sleep(3.0)
                            feats, retry_cost, err = fetch_geoapify_circle(
                                api_key=api_key,
                                categories=cat_str,
                                lat=target["lat"],
                                lon=target["lon"],
                                radius_m=target.get("radius_m", args.radius),
                                limit=args.limit_per_call,
                                offset=off,
                            )
                            api_calls += 1
                            credits_used += retry_cost
                            if err and "HTTP 429" in err:
                                quota_exhausted = True
                                api_errors.append(f"{target['name']} ({grp_name}@{off}): {err}")
                                stop_budget = True
                                break

                        if err:
                            api_errors.append(f"{target['name']} ({grp_name}@{off}): {err}")
                            if "HTTP 401" in err or "HTTP 403" in err:
                                stop_budget = True
                                break
                            break

                        for feat in feats:
                            parsed = parse_geoapify_feature(feat, province_id_hint=target["id"])
                            if parsed:
                                ndjson_fh.write(json.dumps(parsed, ensure_ascii=False) + "\n")
                        ndjson_fh.flush()
                        completed_keys.add(step_key)

                        if len(feats) < args.limit_per_call:
                            break
                        time.sleep(max(0.20, args.delay))

                if idx % 5 == 0 or idx == len(targets) or stop_budget:
                    if use_deep_groups:
                        progress_path.write_text(
                            json.dumps({"completed": sorted(completed_keys), "credits_used": credits_used}, ensure_ascii=False),
                            encoding="utf-8",
                        )
                    print(
                        f"      [{idx}/{len(targets)}] calls={api_calls} credits={credits_used} quota_exhausted={quota_exhausted}",
                        flush=True,
                    )

        raw_candidates = _load_cached_candidates(ndjson_path)
        if not use_deep_groups:
            (staging_dir / "geoapify_raw_cache.json").write_text(
                json.dumps(raw_candidates, ensure_ascii=False, indent=2), encoding="utf-8"
            )

    # Cross-dedup among fetched Geoapify candidates
    cand_index = SpatialEntityIndex()
    merged_candidates: List[Dict[str, Any]] = []
    internal_dups = 0
    for row in raw_candidates:
        row["norm_name"] = normalize_text(row["name"])
        existing, _ = cand_index.match(row)
        if existing is not None:
            internal_dups += 1
            for field in ("website", "phone", "address", "opening_hours", "opens", "closes", "wikipedia", "wikidata"):
                existing[field] = existing.get(field) or row.get(field)
        else:
            cand_index.add(row)
            merged_candidates.append(row)

    # Load existing SQLite POIs for 2-way deduplication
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
            "gio_mo": r[9] or "",
            "gio_dong": r[10] or "",
        }
        for r in conn.execute(
            "SELECT maDiaDiem, tenDiaDiem, viDo, kinhDo, diaChi, dienThoai, website, osm_source_id, dacDiem, gioMoCua, gioDongCua "
            "FROM DIADIEM WHERE viDo IS NOT NULL AND kinhDo IS NOT NULL"
        ).fetchall()
    ]
    db_index = SpatialEntityIndex(db_pois)

    stats: Dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "mode": args.mode,
        "api_calls": api_calls,
        "credits_used": credits_used,
        "quota_exhausted": quota_exhausted,
        "provinces_queried": provinces_queried,
        "api_errors_count": len(api_errors),
        "api_errors_sample": api_errors[:5],
        "raw_filtered_fetched": len(raw_candidates),
        "internal_duplicates_merged": internal_dups,
        "unique_candidates": len(merged_candidates),
        "db_existing_pois_scanned": len(db_pois),
        "existing_db_matches_total": 0,
        "existing_db_matches_enrichable": 0,
        "genuinely_new_pois": 0,
        "tier_breakdown": {"tier_1": 0, "tier_2": 0, "tier_3": 0},
        "category_breakdown": {},
        "new_with_website": 0,
        "new_with_phone": 0,
        "new_with_opening_hours": 0,
        "new_with_wikipedia": 0,
        "avg_quality_score_new": 0.0,
    }

    novel_records: List[Dict[str, Any]] = []
    updated_db_ids: List[int] = []
    inserted_db_ids: List[int] = []
    quality_sum = 0

    for cand in merged_candidates:
        db_match, _ = db_index.match(cand)
        if db_match is not None:
            stats["existing_db_matches_total"] += 1
            new_phone = db_match["phone"] or cand["phone"]
            new_web = db_match["website"] or cand["website"]
            new_addr = db_match["address"] or cand["address"]
            new_open = db_match["gio_mo"] or cand["opens"]
            new_close = db_match["gio_dong"] or cand["closes"]
            meta_existing = _load_dac_diem_dict(db_match["dac_diem"])
            needs_meta_oh = bool(cand["opening_hours"] and not meta_existing.get("opening_hours"))

            if (
                (new_phone != db_match["phone"])
                or (new_web != db_match["website"])
                or (new_addr != db_match["address"])
                or (new_open != db_match["gio_mo"])
                or (new_close != db_match["gio_dong"])
                or needs_meta_oh
            ):
                stats["existing_db_matches_enrichable"] += 1
                if args.mode == "ingest":
                    sources_list = meta_existing.get("open_data_sources") or []
                    if "geoapify" not in sources_list:
                        sources_list.append("geoapify")
                    meta_existing["open_data_sources"] = sources_list
                    meta_existing["last_verified_at"] = cand["freshness"]
                    if cand["opening_hours"]:
                        meta_existing["opening_hours"] = cand["opening_hours"]
                    if cand["wheelchair"] is not None:
                        meta_existing["wheelchair"] = cand["wheelchair"]
                    if cand["cuisine"]:
                        meta_existing["cuisine"] = cand["cuisine"]
                    conn.execute(
                        """
                        UPDATE DIADIEM
                        SET dienThoai = ?, website = ?, diaChi = ?, gioMoCua = ?, gioDongCua = ?, dacDiem = ?
                        WHERE maDiaDiem = ?
                        """,
                        (
                            new_phone[:20],
                            new_web[:200],
                            new_addr[:500],
                            new_open[:255],
                            new_close[:255],
                            json.dumps(meta_existing, ensure_ascii=False),
                            db_match["id"],
                        ),
                    )
                    updated_db_ids.append(int(db_match["id"]))
            continue

        # Resolve province
        prov_id = cand.get("province_id_hint")
        if prov_id is None:
            best_d = float("inf")
            for p in provinces:
                d = haversine_m(cand["lat"], cand["lon"], p["lat"], p["lon"])
                if d < best_d and d <= 120_000:
                    best_d = d
                    prov_id = p["id"]
        if prov_id is None:
            continue

        cat = cand["category"]
        q_score = compute_quality_score(cand)
        tier = assign_tier(q_score, cat)

        stats["genuinely_new_pois"] += 1
        stats["tier_breakdown"][f"tier_{tier}"] += 1
        stats["category_breakdown"][cat] = stats["category_breakdown"].get(cat, 0) + 1
        quality_sum += q_score
        if cand["website"]:
            stats["new_with_website"] += 1
        if cand["phone"]:
            stats["new_with_phone"] += 1
        if cand["opening_hours"]:
            stats["new_with_opening_hours"] += 1
        if cand["wikipedia"]:
            stats["new_with_wikipedia"] += 1

        meta: Dict[str, Any] = {
            "open_data_source": "geoapify",
            "geoapify_place_id": cand["geoapify_place_id"],
            "raw_category": cand["raw_category"],
            "quality_score": q_score,
            "data_tier": tier,
            "last_verified_at": cand["freshness"],
        }
        if cand["opening_hours"]:
            meta["opening_hours"] = cand["opening_hours"]
        if cand["wheelchair"] is not None:
            meta["wheelchair"] = cand["wheelchair"]
        if cand["cuisine"]:
            meta["cuisine"] = cand["cuisine"]
        if cand["wikipedia"]:
            meta["wikipedia_tag"] = cand["wikipedia"]
        if cand["wikidata"]:
            meta["wikidata_id"] = cand["wikidata"]

        novel_records.append({**cand, "province_id": prov_id, "quality_score": q_score, "tier": tier})

        if args.mode == "ingest":
            now_ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
            cur = conn.execute(
                """
                INSERT INTO DIADIEM (
                    tenDiaDiem, moTa, diaChi, loaiDiaDiem, viDo, kinhDo,
                    giaVe, gioMoCua, gioDongCua, dienThoai, website,
                    danhGiaTrungBinh, soLuotDanhGia, soLuotXem,
                    ngayTao, lanCapNhatCuoi, trangThai, dacDiem, tienNghi,
                    maTinhThanh, osm_source_id
                ) VALUES (?, '', ?, ?, ?, ?, 0, ?, ?, ?, ?, 0, 0, 0, ?, ?, 'active', ?, '', ?, ?)
                """,
                (
                    cand["name"][:255],
                    cand["address"][:500],
                    cat,
                    cand["lat"],
                    cand["lon"],
                    cand["opens"][:255],
                    cand["closes"][:255],
                    cand["phone"][:20],
                    cand["website"][:200],
                    now_ts,
                    now_ts,
                    json.dumps(meta, ensure_ascii=False),
                    prov_id,
                    cand["source_id"][:32],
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

    report_path = staging_dir / "geoapify_audit_report.json"
    staging_json_path = staging_dir / "geoapify_novel_staging.json"
    staging_parquet_path = staging_dir / "geoapify_novel_staging.parquet"
    report_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    staging_json_path.write_text(
        json.dumps(novel_records[:500], ensure_ascii=False, indent=2), encoding="utf-8"
    )

    if novel_records:
        import duckdb

        pq_con = duckdb.connect(":memory:")
        full_ndjson = staging_dir / ".geo_novel_tmp.ndjson"
        full_ndjson.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in novel_records),
            encoding="utf-8",
        )
        pq_con.execute(
            f"COPY (SELECT * FROM read_json_auto('{full_ndjson.as_posix()}')) TO '{staging_parquet_path.as_posix()}' (FORMAT PARQUET)"
        )
        full_ndjson.unlink(missing_ok=True)
        pq_con.close()

    print(f"[4/4] Finished [{args.mode.upper()}]. Report saved to {report_path}")
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
