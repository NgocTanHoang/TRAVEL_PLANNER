"""
Authoritative, versioned Vietnamese Administrative Division Normalization Service.
Supports the 63-to-34 restructuring (Resolution 202/2025/QH15), post-2025 municipality
upgrades (Resolutions 175/2024/QH15, 30/2026/QH16, 36/2026/QH16, 39/2026/QH16),
tourism-destination isolation, and selective non-destructive POI classification.
"""
from __future__ import annotations

import json
import math
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

ADMIN_DATASET_VERSION = "vn_admin_2026_09_v1"
ADMIN_EFFECTIVE_DATE = "2026-09-20"
ADMIN_RETRIEVED_DATE = "2026-12-08"

OFFICIAL_SOURCES: List[Dict[str, str]] = [
    {
        "id": "Resolution 175/2024/QH15",
        "effective_date": "2025-01-01",
        "summary": "Establish Thành phố Huế (centrally governed municipality) from Thừa Thiên Huế.",
    },
    {
        "id": "Resolution 202/2025/QH15",
        "effective_date": "2025-07-01",
        "summary": "Restructure 63 province-level units into 34 units (28 provinces + 6 municipalities at enactment).",
    },
    {
        "id": "Resolution 30/2026/QH16",
        "effective_date": "2026-04-30",
        "summary": "Establish Thành phố Đồng Nai (centrally governed municipality) on entire Đồng Nai area.",
    },
    {
        "id": "Resolution 36/2026/QH16",
        "effective_date": "2026-09-01",
        "summary": "Establish Thành phố Quảng Ninh (centrally governed municipality) on entire Quảng Ninh area.",
    },
    {
        "id": "Resolution 39/2026/QH16",
        "effective_date": "2026-09-20",
        "summary": "Establish Thành phố Bắc Ninh (centrally governed municipality) on entire Bắc Ninh area.",
    },
]

VERIFICATION_LIMITATIONS: List[str] = [
    "Granular 2025-2026 commune/ward/special-zone (xã/phường/đặc khu) merger tables were not bulk-scraped from danhmuchanhchinh.nso.gov.vn per repository guardrails.",
    "Lower-level district/commune address components that cannot be deterministically verified are preserved untouched in address_raw and flagged as partially_normalized.",
]

# Extended Vietnam geographic envelope (includes offshore islands such as Phú Quốc, Côn Đảo, Phú Quý, Lý Sơn, Cô Tô)
VN_EXT_LAT_MIN, VN_EXT_LAT_MAX = 6.5, 24.0
VN_EXT_LON_MIN, VN_EXT_LON_MAX = 101.8, 118.0
BBOX_BORDER_TOLERANCE_DEG = 0.35

CLASSIFICATIONS = (
    "VALID_UNCHANGED",
    "PROVINCE_MAPPING_REQUIRED",
    "ADMIN_TYPE_UPDATE_REQUIRED",
    "ADDRESS_UPDATE_REQUIRED",
    "METADATA_SYNC_REQUIRED",
    "MISSING_ADMIN_DATA",
    "COORDINATE_CONFLICT",
    "AMBIGUOUS_MAPPING",
    "INVALID_SOURCE_DATA",
)


def fold_vi(text: Optional[str]) -> str:
    if not text:
        return ""
    s = " ".join(str(text).strip().lower().split())
    s = s.replace("đ", "d")
    s = "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))
    return " ".join(s.split())


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(max(0.0, a)), math.sqrt(max(0.0, 1.0 - a)))


@dataclass(frozen=True)
class CanonicalAdminUnit:
    code: str  # 2-digit official NSO string code preserving leading zeros
    short_name: str
    official_name: str
    administrative_type: str  # "thanh_pho_trung_uong" | "tinh"
    centroid: Tuple[float, float]
    bbox: Tuple[float, float, float, float]  # (min_lat, max_lat, min_lon, max_lon)
    historical_provinces: Tuple[str, ...]
    aliases: Tuple[str, ...] = ()


# 34 Official Province-Level Administrative Units (9 Municipalities + 25 Provinces)
CANONICAL_ADMIN_UNITS: Tuple[CanonicalAdminUnit, ...] = (
    CanonicalAdminUnit("01", "Hà Nội", "Thành phố Hà Nội", "thanh_pho_trung_uong", (21.0285, 105.8542), (20.53, 21.40, 105.28, 106.05), ("Hà Nội",), ("Ha Noi", "Hanoi", "HN")),
    CanonicalAdminUnit("04", "Cao Bằng", "Tỉnh Cao Bằng", "tinh", (22.6687, 106.2460), (22.35, 23.15, 105.25, 106.85), ("Cao Bằng",), ("Cao Bang",)),
    CanonicalAdminUnit("08", "Tuyên Quang", "Tỉnh Tuyên Quang", "tinh", (22.1500, 105.1000), (21.50, 23.40, 104.30, 105.65), ("Tuyên Quang", "Hà Giang"), ("Tuyen Quang", "Ha Giang")),
    CanonicalAdminUnit("11", "Điện Biên", "Tỉnh Điện Biên", "tinh", (21.3869, 103.0211), (20.85, 22.55, 102.10, 103.65), ("Điện Biên",), ("Dien Bien",)),
    CanonicalAdminUnit("12", "Lai Châu", "Tỉnh Lai Châu", "tinh", (22.3964, 103.4582), (21.65, 22.85, 102.30, 103.98), ("Lai Châu",), ("Lai Chau",)),
    CanonicalAdminUnit("14", "Sơn La", "Tỉnh Sơn La", "tinh", (21.3256, 103.9188), (20.60, 22.05, 103.15, 105.05), ("Sơn La",), ("Son La",)),
    CanonicalAdminUnit("15", "Lào Cai", "Tỉnh Lào Cai", "tinh", (22.1500, 104.3500), (21.35, 22.85, 103.50, 105.15), ("Lào Cai", "Yên Bái"), ("Lao Cai", "Yen Bai")),
    CanonicalAdminUnit("19", "Thái Nguyên", "Tỉnh Thái Nguyên", "tinh", (21.8500, 105.8200), (21.30, 22.75, 105.40, 106.25), ("Thái Nguyên", "Bắc Kạn"), ("Thai Nguyen", "Bac Kan", "Bac Can")),
    CanonicalAdminUnit("20", "Lạng Sơn", "Tỉnh Lạng Sơn", "tinh", (21.8537, 106.7615), (21.30, 22.48, 106.05, 107.38), ("Lạng Sơn",), ("Lang Son",)),
    CanonicalAdminUnit("22", "Quảng Ninh", "Thành phố Quảng Ninh", "thanh_pho_trung_uong", (21.0064, 107.2925), (20.70, 21.70, 106.40, 108.15), ("Quảng Ninh",), ("Quang Ninh", "Tỉnh Quảng Ninh")),
    CanonicalAdminUnit("24", "Bắc Ninh", "Thành phố Bắc Ninh", "thanh_pho_trung_uong", (21.2200, 106.1500), (20.95, 21.65, 105.85, 107.05), ("Bắc Ninh", "Bắc Giang"), ("Bac Ninh", "Bac Giang", "Tỉnh Bắc Ninh")),
    CanonicalAdminUnit("25", "Phú Thọ", "Tỉnh Phú Thọ", "tinh", (21.2000, 105.3500), (20.30, 21.75, 104.80, 105.85), ("Phú Thọ", "Vĩnh Phúc", "Hòa Bình"), ("Phu Tho", "Vinh Phuc", "Hoa Binh")),
    CanonicalAdminUnit("31", "Hải Phòng", "Thành phố Hải Phòng", "thanh_pho_trung_uong", (20.8900, 106.5000), (20.55, 21.25, 106.10, 107.20), ("Hải Phòng", "Hải Dương"), ("Hai Phong", "Hai Duong")),
    CanonicalAdminUnit("33", "Hưng Yên", "Tỉnh Hưng Yên", "tinh", (20.5500, 106.2000), (20.25, 21.02, 105.88, 106.65), ("Hưng Yên", "Thái Bình"), ("Hung Yen", "Thai Binh")),
    CanonicalAdminUnit("37", "Ninh Bình", "Tỉnh Ninh Bình", "tinh", (20.3500, 106.0500), (19.95, 20.70, 105.55, 106.60), ("Ninh Bình", "Hà Nam", "Nam Định"), ("Ninh Binh", "Ha Nam", "Nam Dinh")),
    CanonicalAdminUnit("38", "Thanh Hóa", "Tỉnh Thanh Hóa", "tinh", (19.8067, 105.7852), (19.25, 20.68, 104.35, 106.15), ("Thanh Hóa",), ("Thanh Hoa",)),
    CanonicalAdminUnit("40", "Nghệ An", "Tỉnh Nghệ An", "tinh", (19.2342, 104.9200), (18.55, 20.00, 103.85, 105.82), ("Nghệ An",), ("Nghe An",)),
    CanonicalAdminUnit("42", "Hà Tĩnh", "Tỉnh Hà Tĩnh", "tinh", (18.3409, 105.9055), (17.90, 18.78, 105.10, 106.52), ("Hà Tĩnh",), ("Ha Tinh",)),
    CanonicalAdminUnit("44", "Quảng Trị", "Tỉnh Quảng Trị", "tinh", (17.1500, 106.8500), (16.30, 18.08, 105.60, 107.55), ("Quảng Trị", "Quảng Bình"), ("Quang Tri", "Quang Binh")),
    CanonicalAdminUnit("46", "Huế", "Thành phố Huế", "thanh_pho_trung_uong", (16.4637, 107.5909), (15.98, 16.76, 107.00, 108.22), ("Thừa Thiên Huế",), ("Hue", "Thua Thien Hue", "TT Hue", "Thừa Thiên - Huế")),
    CanonicalAdminUnit("48", "Đà Nẵng", "Thành phố Đà Nẵng", "thanh_pho_trung_uong", (15.8500, 108.1000), (14.95, 16.25, 107.20, 108.75), ("Đà Nẵng", "Quảng Nam"), ("Da Nang", "Quang Nam")),
    CanonicalAdminUnit("51", "Quảng Ngãi", "Tỉnh Quảng Ngãi", "tinh", (14.7500, 108.4000), (13.95, 15.45, 107.30, 109.20), ("Quảng Ngãi", "Kon Tum"), ("Quang Ngai", "Kon Tum")),
    CanonicalAdminUnit("52", "Gia Lai", "Tỉnh Gia Lai", "tinh", (13.9500, 108.5500), (12.98, 14.68, 107.30, 109.40), ("Gia Lai", "Bình Định"), ("Gia Lai", "Binh Dinh")),
    CanonicalAdminUnit("56", "Khánh Hòa", "Tỉnh Khánh Hòa", "tinh", (12.0000, 109.1000), (11.25, 12.90, 108.60, 109.50), ("Khánh Hòa", "Ninh Thuận"), ("Khanh Hoa", "Ninh Thuan")),
    CanonicalAdminUnit("66", "Đắk Lắk", "Tỉnh Đắk Lắk", "tinh", (12.8500, 108.5500), (12.15, 13.70, 107.45, 109.50), ("Đắk Lắk", "Phú Yên"), ("Dak Lak", "Dac Lac", "Phu Yen")),
    CanonicalAdminUnit("68", "Lâm Đồng", "Tỉnh Lâm Đồng", "tinh", (11.6500, 108.0500), (10.50, 12.80, 107.20, 109.05), ("Lâm Đồng", "Đắk Nông", "Bình Thuận"), ("Lam Dong", "Dak Nong", "Binh Thuan")),
    CanonicalAdminUnit("75", "Đồng Nai", "Thành phố Đồng Nai", "thanh_pho_trung_uong", (11.2500, 107.0500), (10.55, 12.30, 106.45, 107.60), ("Đồng Nai", "Bình Phước"), ("Dong Nai", "Binh Phuoc", "Tỉnh Đồng Nai")),
    CanonicalAdminUnit("79", "Hồ Chí Minh", "Thành phố Hồ Chí Minh", "thanh_pho_trung_uong", (10.7769, 106.7009), (8.60, 11.48, 106.30, 107.60), ("Hồ Chí Minh", "Bình Dương", "Bà Rịa - Vũng Tàu"), ("Ho Chi Minh", "TP.HCM", "TPHCM", "TP HCM", "Sai Gon", "Binh Duong", "Ba Ria - Vung Tau", "BR-VT")),
    CanonicalAdminUnit("80", "Tây Ninh", "Tỉnh Tây Ninh", "tinh", (10.9500, 106.2500), (10.40, 11.80, 105.50, 106.70), ("Tây Ninh", "Long An"), ("Tay Ninh", "Long An")),
    CanonicalAdminUnit("82", "Đồng Tháp", "Tỉnh Đồng Tháp", "tinh", (10.4500, 106.0000), (10.12, 10.98, 105.18, 106.82), ("Đồng Tháp", "Tiền Giang"), ("Dong Thap", "Tien Giang")),
    CanonicalAdminUnit("86", "Vĩnh Long", "Tỉnh Vĩnh Long", "tinh", (10.1000, 106.2000), (9.55, 10.40, 105.68, 106.85), ("Vĩnh Long", "Bến Tre", "Trà Vinh"), ("Vinh Long", "Ben Tre", "Tra Vinh")),
    CanonicalAdminUnit("91", "An Giang", "Tỉnh An Giang", "tinh", (10.2000, 105.2000), (9.30, 10.98, 103.80, 105.65), ("An Giang", "Kiên Giang"), ("An Giang", "Kien Giang")),
    CanonicalAdminUnit("92", "Cần Thơ", "Thành phố Cần Thơ", "thanh_pho_trung_uong", (9.8500, 105.7500), (9.22, 10.35, 105.22, 106.35), ("Cần Thơ", "Hậu Giang", "Sóc Trăng"), ("Can Tho", "Hau Giang", "Soc Trang")),
    CanonicalAdminUnit("96", "Cà Mau", "Tỉnh Cà Mau", "tinh", (9.2000, 105.4000), (8.52, 9.65, 104.70, 105.88), ("Cà Mau", "Bạc Liêu"), ("Ca Mau", "Bac Lieu")),
)

UNITS_BY_CODE: Dict[str, CanonicalAdminUnit] = {u.code: u for u in CANONICAL_ADMIN_UNITS}

# Build complete folded lookup from all 63 historical + 34 current names & common variants
HISTORICAL_TO_CANONICAL: Dict[str, Tuple[str, Optional[str]]] = {}
# Maps folded_key -> (canonical_code, historical_province_name_if_merged_or_legacy)

def _register_lookup() -> None:
    extra_variants = {
        "tp hcm": ("79", None),
        "tphcm": ("79", None),
        "tp.hcm": ("79", None),
        "ho chi minh city": ("79", None),
        "sai gon": ("79", None),
        "saigon": ("79", None),
        "ba ria vung tau": ("79", "Bà Rịa - Vũng Tàu"),
        "ba ria - vung tau": ("79", "Bà Rịa - Vũng Tàu"),
        "br-vt": ("79", "Bà Rịa - Vũng Tàu"),
        "vung tau": ("79", "Bà Rịa - Vũng Tàu"),
        "thua thien hue": ("46", "Thừa Thiên Huế"),
        "thua thien - hue": ("46", "Thừa Thiên Huế"),
        "tt hue": ("46", "Thừa Thiên Huế"),
        "dak lak": ("66", None),
        "dac lac": ("66", None),
        "dak nong": ("68", "Đắk Nông"),
        "bac can": ("19", "Bắc Kạn"),
    }
    for u in CANONICAL_ADMIN_UNITS:
        for key in (u.short_name, u.official_name, fold_vi(u.short_name), fold_vi(u.official_name)):
            HISTORICAL_TO_CANONICAL[fold_vi(key)] = (u.code, None)
        for hist in u.historical_provinces:
            f_hist = fold_vi(hist)
            is_merged = f_hist != fold_vi(u.short_name)
            legacy_val = hist if is_merged else None
            HISTORICAL_TO_CANONICAL[f_hist] = (u.code, legacy_val)
            HISTORICAL_TO_CANONICAL[f"tinh {f_hist}"] = (u.code, legacy_val)
            HISTORICAL_TO_CANONICAL[f"thanh pho {f_hist}"] = (u.code, legacy_val)
            HISTORICAL_TO_CANONICAL[f"tp {f_hist}"] = (u.code, legacy_val)
        for al in u.aliases:
            f_al = fold_vi(al)
            if f_al not in HISTORICAL_TO_CANONICAL:
                HISTORICAL_TO_CANONICAL[f_al] = (u.code, None)
    for k, v in extra_variants.items():
        HISTORICAL_TO_CANONICAL[k] = v


_register_lookup()


@dataclass(frozen=True)
class TourismDestination:
    key: str
    display_name: str
    historical_province: str
    current_province_code: str
    center: Tuple[float, float]
    radius_km: float
    aliases: Tuple[str, ...]


TOURISM_DESTINATIONS: Tuple[TourismDestination, ...] = (
    TourismDestination("da_lat", "Đà Lạt", "Lâm Đồng", "68", (11.9404, 108.4583), 25.0, ("Đà Lạt", "Da Lat", "Dalat")),
    TourismDestination("phan_thiet", "Phan Thiết", "Bình Thuận", "68", (10.9289, 108.1021), 22.0, ("Phan Thiết", "Phan Thiet")),
    TourismDestination("mui_ne", "Mũi Né", "Bình Thuận", "68", (10.9332, 108.2872), 18.0, ("Mũi Né", "Mui Ne")),
    TourismDestination("gia_nghia", "Gia Nghĩa", "Đắk Nông", "68", (12.0028, 107.6889), 22.0, ("Gia Nghĩa", "Gia Nghia")),
    TourismDestination("hoi_an", "Hội An", "Quảng Nam", "48", (15.8801, 108.3380), 15.0, ("Hội An", "Hoi An")),
    TourismDestination("vung_tau", "Vũng Tàu", "Bà Rịa - Vũng Tàu", "79", (10.3460, 107.0843), 22.0, ("Vũng Tàu", "Vung Tau")),
    TourismDestination("con_dao", "Côn Đảo", "Bà Rịa - Vũng Tàu", "79", (8.6833, 106.6000), 18.0, ("Côn Đảo", "Con Dao")),
    TourismDestination("binh_duong", "Bình Dương", "Bình Dương", "79", (10.9804, 106.6519), 28.0, ("Bình Dương", "Binh Duong", "Thủ Dầu Một")),
    TourismDestination("phu_quoc", "Phú Quốc", "Kiên Giang", "91", (10.2270, 103.9570), 32.0, ("Phú Quốc", "Phu Quoc")),
    TourismDestination("quy_nhon", "Quy Nhơn", "Bình Định", "52", (13.7829, 109.2196), 22.0, ("Quy Nhơn", "Quy Nhon")),
    TourismDestination("tuy_hoa", "Tuy Hòa", "Phú Yên", "66", (13.0956, 109.3208), 22.0, ("Tuy Hòa", "Tuy Hoa")),
    TourismDestination("nha_trang", "Nha Trang", "Khánh Hòa", "56", (12.2388, 109.1967), 22.0, ("Nha Trang",)),
    TourismDestination("ha_giang", "Hà Giang", "Hà Giang", "08", (22.8233, 104.9836), 45.0, ("Hà Giang", "Ha Giang", "Đồng Văn", "Mèo Vạc")),
    TourismDestination("dong_xoai", "Đồng Xoài", "Bình Phước", "75", (11.5364, 106.8833), 25.0, ("Đồng Xoài", "Dong Xoai")),
    TourismDestination("bien_hoa", "Biên Hòa", "Đồng Nai", "75", (10.9579, 106.8427), 22.0, ("Biên Hòa", "Bien Hoa")),
    TourismDestination("sa_pa", "Sa Pa", "Lào Cai", "15", (22.3364, 103.8438), 20.0, ("Sa Pa", "Sapa")),
    TourismDestination("ha_long", "Hạ Long", "Quảng Ninh", "22", (20.9599, 107.0425), 25.0, ("Hạ Long", "Ha Long", "Halong")),
    TourismDestination("cat_ba", "Cát Bà", "Hải Phòng", "31", (20.7278, 107.0482), 18.0, ("Cát Bà", "Cat Ba")),
    TourismDestination("mang_den", "Măng Đen", "Kon Tum", "51", (14.5967, 108.2889), 22.0, ("Măng Đen", "Mang Den")),
    TourismDestination("moc_chau", "Mộc Châu", "Sơn La", "14", (20.8428, 104.6401), 25.0, ("Mộc Châu", "Moc Chau")),
    TourismDestination("phong_nha", "Phong Nha", "Quảng Bình", "44", (17.5906, 106.2830), 25.0, ("Phong Nha", "Kẻ Bàng")),
    TourismDestination("mai_chau", "Mai Châu", "Hòa Bình", "25", (20.6606, 105.0750), 22.0, ("Mai Châu", "Mai Chau")),
    TourismDestination("ly_son", "Lý Sơn", "Quảng Ngãi", "51", (15.3806, 109.1188), 12.0, ("Lý Sơn", "Ly Son")),
    TourismDestination("co_to", "Cô Tô", "Quảng Ninh", "22", (20.9750, 107.7667), 15.0, ("Cô Tô", "Co To")),
)


def get_official_baseline_metadata() -> Dict[str, Any]:
    municipalities = [u for u in CANONICAL_ADMIN_UNITS if u.administrative_type == "thanh_pho_trung_uong"]
    provinces = [u for u in CANONICAL_ADMIN_UNITS if u.administrative_type == "tinh"]
    return {
        "version": ADMIN_DATASET_VERSION,
        "effective_date": ADMIN_EFFECTIVE_DATE,
        "retrieved_date": ADMIN_RETRIEVED_DATE,
        "total_units": len(CANONICAL_ADMIN_UNITS),
        "municipality_count": len(municipalities),
        "province_count": len(provinces),
        "historical_units_mapped": sum(len(u.historical_provinces) for u in CANONICAL_ADMIN_UNITS),
        "official_sources": OFFICIAL_SOURCES,
        "limitations": VERIFICATION_LIMITATIONS,
    }


def resolve_province_name(name: Optional[str]) -> Optional[Tuple[CanonicalAdminUnit, Optional[str]]]:
    """Resolve any current, historical, unaccented, or prefixed province name to (CanonicalAdminUnit, legacy_province)."""
    folded = fold_vi(name)
    if not folded:
        return None
    hit = HISTORICAL_TO_CANONICAL.get(folded)
    if hit:
        return UNITS_BY_CODE[hit[0]], hit[1]
    cleaned = re.sub(r"^(tinh|thanh pho|tp\.?)\s+", "", folded).strip()
    hit = HISTORICAL_TO_CANONICAL.get(cleaned)
    if hit:
        return UNITS_BY_CODE[hit[0]], hit[1]
    return None


def resolve_tourism_destination(text: Optional[str]) -> Optional[TourismDestination]:
    folded = fold_vi(text)
    if not folded:
        return None
    for dest in TOURISM_DESTINATIONS:
        for al in dest.aliases:
            if fold_vi(al) in folded:
                return dest
    return None


def extract_provinces_from_address(address: Optional[str]) -> List[Tuple[str, str, Optional[str]]]:
    """
    Scan comma-separated address segments (from right to left) for explicit province names.
    Returns list of (matched_segment, canonical_code, explicit_legacy_province).
    """
    if not address or not str(address).strip():
        return []
    segments = [seg.strip() for seg in str(address).split(",") if seg.strip()]
    found: List[Tuple[str, str, Optional[str]]] = []
    seen_codes: set[str] = set()
    for seg in reversed(segments):
        # Skip numeric postal codes or "Việt Nam"
        f_seg = fold_vi(seg)
        if not f_seg or f_seg in ("viet nam", "vietnam") or f_seg.isdigit():
            continue
        cleaned_seg = re.sub(r"\s+\d{5,6}$", "", seg).strip()
        res = resolve_province_name(cleaned_seg)
        if res is not None:
            unit, legacy = res
            if unit.code not in seen_codes:
                seen_codes.add(unit.code)
                found.append((seg, unit.code, legacy))
    return found


def coord_in_unit_bbox(lat: float, lon: float, unit: CanonicalAdminUnit, tolerance: float = BBOX_BORDER_TOLERANCE_DEG) -> bool:
    min_lat, max_lat, min_lon, max_lon = unit.bbox
    return (min_lat - tolerance) <= lat <= (max_lat + tolerance) and (min_lon - tolerance) <= lon <= (max_lon + tolerance)


def find_units_containing_coord(lat: float, lon: float, tolerance: float = 0.05) -> List[CanonicalAdminUnit]:
    hits = [u for u in CANONICAL_ADMIN_UNITS if coord_in_unit_bbox(lat, lon, u, tolerance=tolerance)]
    hits.sort(key=lambda u: haversine_km(lat, lon, u.centroid[0], u.centroid[1]))
    return hits


def resolve_display_province(
    province_name: Optional[str],
    address: Optional[str] = None,
    lat: Any = None,
    lng: Any = None,
) -> str:
    """
    Return coordinate-verified display province when address + (lat, lng) disagree
    with a stale stored province label; otherwise return province_name.
    """
    stored = (province_name or "").strip()
    valid, _ = validate_coordinates(lat, lng)
    if not valid or not address:
        return stored
    flat, flon = float(lat), float(lng)
    matches = extract_provinces_from_address(address)
    if not matches:
        return stored
    addr_unit = UNITS_BY_CODE.get(matches[0][1])
    if addr_unit is None or not coord_in_unit_bbox(flat, flon, addr_unit):
        return stored
    stored_res = resolve_province_name(stored) if stored else None
    if stored_res is not None:
        stored_unit = stored_res[0]
        if stored_unit.code == addr_unit.code or coord_in_unit_bbox(flat, flon, stored_unit):
            return stored
    return addr_unit.official_name


def validate_coordinates(lat: Any, lon: Any) -> Tuple[bool, Optional[str]]:
    if lat is None or lon is None:
        return False, "missing_coordinates"
    try:
        flat, flon = float(lat), float(lon)
    except (TypeError, ValueError):
        return False, "non_numeric_coordinates"
    if not (math.isfinite(flat) and math.isfinite(flon)):
        return False, "non_finite_coordinates"
    if abs(flat) < 1e-6 and abs(flon) < 1e-6:
        return False, "zero_coordinates"
    if 100.0 <= flat <= 115.0 and 6.0 <= flon <= 25.0:
        return False, "swapped_lat_lon"
    if not (VN_EXT_LAT_MIN <= flat <= VN_EXT_LAT_MAX and VN_EXT_LON_MIN <= flon <= VN_EXT_LON_MAX):
        return False, "outside_vietnam_envelope"
    return True, None


def normalize_address_province(address: str, target_unit: CanonicalAdminUnit) -> Tuple[str, bool, Optional[str]]:
    """
    Replace ONLY verified outdated province suffix/segment in address without touching lower-level
    commune/district names. Returns (normalized_address, changed, detected_legacy_province).
    """
    if not address or not address.strip():
        return address, False, None
    matches = extract_provinces_from_address(address)
    if not matches:
        return address, False, None

    seg, code, legacy = matches[0]
    if code != target_unit.code:
        return address, False, legacy

    if fold_vi(seg) == fold_vi(target_unit.official_name):
        return address, False, legacy

    # Replace the matched segment cleanly while preserving street/ward/district prefix
    parts = [p.strip() for p in address.split(",")]
    changed = False
    for idx in range(len(parts) - 1, -1, -1):
        if parts[idx].strip() == seg:
            parts[idx] = target_unit.official_name
            changed = True
            break
    return (", ".join(parts) if changed else address), changed, (legacy or seg if changed else legacy)


def evaluate_poi_for_normalization(
    poi: Dict[str, Any],
    *,
    vector_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Evaluate a single DIADIEM row (read-only) and return its selective classification + diff plan.
    Never invents missing data or mutates coordinates.
    """
    pid = int(poi["maDiaDiem"])
    name = (poi.get("tenDiaDiem") or "").strip()
    raw_addr = (poi.get("diaChi") or "").strip()
    fk_prov_name = (poi.get("tenTinhThanh") or "").strip()
    lat = poi.get("viDo")
    lon = poi.get("kinhDo")
    dac_diem_raw = poi.get("dacDiem") or ""

    if not name:
        return {
            "place_id": pid,
            "name": name,
            "classification": "INVALID_SOURCE_DATA",
            "reason": "empty_poi_name",
            "changes": [],
            "vector_action": "flag_invalid",
        }

    coords_ok, coord_err = validate_coordinates(lat, lon)
    if not coords_ok:
        return {
            "place_id": pid,
            "name": name,
            "classification": "INVALID_SOURCE_DATA",
            "reason": coord_err,
            "changes": [],
            "vector_action": "flag_invalid",
        }

    flat, flon = float(lat), float(lon)
    fk_res = resolve_province_name(fk_prov_name)
    addr_matches = extract_provinces_from_address(raw_addr)

    # Check if address explicitly mentions multiple conflicting canonical provinces
    distinct_addr_codes = {m[1] for m in addr_matches}
    if len(distinct_addr_codes) > 1:
        return {
            "place_id": pid,
            "name": name,
            "classification": "AMBIGUOUS_MAPPING",
            "reason": "multiple_provinces_in_address",
            "changes": [],
            "vector_action": "none",
        }

    addr_code = addr_matches[0][1] if addr_matches else None
    addr_legacy = addr_matches[0][2] if addr_matches else None

    fk_unit = fk_res[0] if fk_res else None
    fk_legacy = fk_res[1] if fk_res else None

    # Determine target canonical province
    if fk_unit is None:
        return {
            "place_id": pid,
            "name": name,
            "classification": "AMBIGUOUS_MAPPING",
            "reason": f"unrecognized_fk_province:{fk_prov_name}",
            "changes": [],
            "vector_action": "none",
        }

    target_unit = fk_unit
    fk_needs_remap = False
    is_obsolete_fk = fk_legacy is not None or fold_vi(fk_prov_name) != fold_vi(fk_unit.official_name)

    # Coordinate vs FK consistency check
    fk_coord_ok = coord_in_unit_bbox(flat, flon, fk_unit)
    addr_unit = UNITS_BY_CODE.get(addr_code) if addr_code else None
    addr_coord_ok = coord_in_unit_bbox(flat, flon, addr_unit) if addr_unit else False

    if addr_unit and addr_unit.code != fk_unit.code:
        if addr_coord_ok and not fk_coord_ok:
            # Both address and coordinates agree on another canonical province (e.g. Geoapify nearest-centroid fallback)
            target_unit = addr_unit
            fk_needs_remap = True
        elif fk_coord_ok and not addr_coord_ok:
            # FK and coords agree; address text disagrees -> ambiguous/conflict
            return {
                "place_id": pid,
                "name": name,
                "classification": "COORDINATE_CONFLICT",
                "reason": f"address_province({addr_unit.short_name})_conflicts_with_fk_and_coords({fk_unit.short_name})",
                "changes": [],
                "vector_action": "none",
            }
        else:
            return {
                "place_id": pid,
                "name": name,
                "classification": "COORDINATE_CONFLICT",
                "reason": f"fk({fk_unit.short_name})_conflicts_with_address({addr_unit.short_name})",
                "changes": [],
                "vector_action": "none",
            }
    elif not fk_coord_ok:
        # FK doesn't match coords and there's no overriding address agreement
        return {
            "place_id": pid,
            "name": name,
            "classification": "COORDINATE_CONFLICT",
            "reason": f"coords({flat:.4f},{flon:.4f})_outside_{fk_unit.short_name}_bbox",
            "changes": [],
            "vector_action": "none",
        }

    # Check if FK row in TINHTHANH is obsolete merged province or outdated admin-type name
    changes: List[Dict[str, Any]] = []
    if fk_needs_remap or fk_legacy is not None:
        changes.append({
            "field": "maTinhThanh",
            "old": fk_prov_name,
            "new": target_unit.official_name,
            "reason": "merged_or_remapped_province",
        })
    elif fold_vi(fk_prov_name) != fold_vi(target_unit.official_name):
        # Same canonical province, administrative type upgraded (e.g. Tỉnh Đồng Nai -> Thành phố Đồng Nai)
        changes.append({
            "field": "administrative_type",
            "old": fk_prov_name,
            "new": target_unit.official_name,
            "reason": "province_to_municipality_upgrade",
        })

    norm_addr, addr_changed, detected_legacy_from_addr = normalize_address_province(raw_addr, target_unit)
    if addr_changed:
        changes.append({
            "field": "diaChi",
            "old": raw_addr,
            "new": norm_addr,
            "reason": "outdated_province_in_address",
        })

    # Determine explicit historical province ONLY from verified source (never fabricated)
    legacy_province = fk_legacy or addr_legacy or (
        detected_legacy_from_addr if (detected_legacy_from_addr and fold_vi(detected_legacy_from_addr) != fold_vi(target_unit.official_name)) else None
    )

    # Check Chroma vector metadata sync
    vector_action = "none"
    if vector_meta is not None:
        vec_prov = str(vector_meta.get("province") or "").strip()
        if fold_vi(vec_prov) != fold_vi(target_unit.official_name) or str(vector_meta.get("official_province_code") or "") != target_unit.code:
            vector_action = "metadata_only"

    # Decide primary classification
    if fk_needs_remap or fk_legacy is not None:
        classification = "PROVINCE_MAPPING_REQUIRED"
    elif any(c["field"] == "administrative_type" for c in changes):
        classification = "ADMIN_TYPE_UPDATE_REQUIRED"
    elif addr_changed:
        classification = "ADDRESS_UPDATE_REQUIRED"
    elif vector_action == "metadata_only":
        classification = "METADATA_SYNC_REQUIRED"
    elif not raw_addr:
        classification = "MISSING_ADMIN_DATA"
    else:
        classification = "VALID_UNCHANGED"

    return {
        "place_id": pid,
        "name": name,
        "classification": classification,
        "target_code": target_unit.code,
        "target_official_name": target_unit.official_name,
        "target_admin_type": target_unit.administrative_type,
        "legacy_province": legacy_province,
        "address_raw": raw_addr,
        "address_current": norm_addr if addr_changed else raw_addr,
        "normalization_status": (
            "unchanged" if classification == "VALID_UNCHANGED" else (
                "partially_normalized" if raw_addr else "province_only"
            )
        ),
        "changes": changes,
        "vector_action": vector_action,
    }
