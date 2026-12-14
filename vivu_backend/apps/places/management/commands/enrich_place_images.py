"""Enrich HINHANHDIADIEM with verified Wikipedia / Wikimedia Commons photos."""
from __future__ import annotations

import json
import math
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from django.core.management.base import BaseCommand
from django.db import OperationalError, connection
from django.db.models import Exists, OuterRef, Q

from apps.places.models import DiaDiem, DiaDiemYeuThich, HinhAnhDiaDiem

USER_AGENT = "ViVuTravelPlanner/1.0 (+https://vivu.vn; POI image enrichment)"
BAD_IMAGE_SUBSTRINGS = (
    ".svg",
    "flag_of_",
    "map_of_",
    "locator_",
    "coat_of_arms",
    "emblem_",
    "logo",
    "icon",
    "symbol",
    "placeholder",
    "blank",
    "vietnam_location_map",
    "location_map",
)
GENERIC_STOPWORDS = {
    "chua", "den", "cong", "vien", "bao", "tang", "khu", "du", "lich", "pho",
    "di", "bo", "quang", "truong", "cau", "ho", "nui", "bien", "bai", "dong",
    "nha", "tho", "lang", "tinh", "thanh", "quan", "huyen", "phuong", "xa",
    "viet", "nam", "the", "of", "and", "in", "at", "park", "temple", "museum",
}


def _normalize_text(text: str) -> str:
    value = unicodedata.normalize("NFKD", str(text or ""))
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = value.replace("đ", "d").replace("Đ", "D").lower()
    value = re.sub(r"[^a-z0-9\s]", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def _is_good_image_url(url: str) -> bool:
    if not isinstance(url, str):
        return False
    cleaned = url.strip()
    if not cleaned.startswith("https://"):
        return False
    lowered = cleaned.lower()
    return not any(token in lowered for token in BAD_IMAGE_SUBSTRINGS)


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def _title_match_score(poi_name: str, wiki_title: str, province_name: str = "") -> float:
    norm_poi = _normalize_text(poi_name)
    norm_wiki = _normalize_text(wiki_title)
    norm_prov = _normalize_text(province_name)
    if not norm_poi or not norm_wiki:
        return 0.0
    if norm_wiki == norm_prov or norm_wiki in {"viet nam", "vietnam"}:
        return 0.0
    if norm_poi == norm_wiki:
        return 1.0
    if len(norm_wiki) >= 6 and (norm_wiki in norm_poi or norm_poi in norm_wiki):
        return 0.9

    poi_tokens = [t for t in norm_poi.split() if len(t) >= 2]
    wiki_tokens = [t for t in norm_wiki.split() if len(t) >= 2]
    if not poi_tokens or not wiki_tokens:
        return 0.0
    poi_set = set(poi_tokens)
    wiki_set = set(wiki_tokens)
    overlap = poi_set & wiki_set
    if not overlap:
        return 0.0

    specific_overlap = [t for t in overlap if t not in GENERIC_STOPWORDS]
    if not specific_overlap and len(overlap) < 2:
        return 0.0
    return len(overlap) / max(len(wiki_set), len(poi_set))


def _api_get_json(url: str, timeout: float = 5.0) -> Optional[Dict[str, Any]]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            data = json.loads(resp.read().decode("utf-8"))
            return data if isinstance(data, dict) else None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        return None


def _verify_image_url(url: str, timeout: float = 5.0) -> bool:
    if not _is_good_image_url(url):
        return False
    for method in ("HEAD", "GET"):
        headers = {"User-Agent": USER_AGENT}
        if method == "GET":
            headers["Range"] = "bytes=0-1023"
        req = urllib.request.Request(url, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status in (200, 206):
                    ctype = (resp.headers.get("Content-Type") or "").lower()
                    if ctype.startswith("image/") and "svg" not in ctype:
                        return True
        except (urllib.error.URLError, TimeoutError, OSError):
            continue
    return False


def _query_wikipedia_candidates(
    lang: str,
    params: Dict[str, Any],
    timeout: float = 5.0,
) -> List[Dict[str, Any]]:
    base = f"https://{lang}.wikipedia.org/w/api.php"
    query = urllib.parse.urlencode({**params, "format": "json"})
    data = _api_get_json(f"{base}?{query}", timeout=timeout)
    if not data:
        return []
    pages = (data.get("query") or {}).get("pages") or {}
    if isinstance(pages, dict):
        return [p for p in pages.values() if isinstance(p, dict)]
    if isinstance(pages, list):
        return [p for p in pages if isinstance(p, dict)]
    return []


def resolve_wikimedia_image_for_poi(
    poi: DiaDiem,
    timeout: float = 5.0,
) -> Optional[Tuple[str, str]]:
    """Return (image_url, wiki_title) from Wikipedia/Wikimedia or None."""
    province_name = poi.maTinhThanh.tenTinhThanh if poi.maTinhThanh_id else ""
    has_coords = poi.viDo is not None and poi.kinhDo is not None

    # Strategy A: Geo-search within 1500m on viwiki / enwiki
    if has_coords:
        for lang in ("vi", "en"):
            pages = _query_wikipedia_candidates(
                lang,
                {
                    "action": "query",
                    "generator": "geosearch",
                    "ggscoord": f"{poi.viDo}|{poi.kinhDo}",
                    "ggsradius": 1500,
                    "ggslimit": 10,
                    "prop": "pageimages|coordinates",
                    "piprop": "thumbnail",
                    "pithumbsize": 800,
                },
                timeout=timeout,
            )
            scored: List[Tuple[float, str, str]] = []
            for page in pages:
                thumb = (page.get("thumbnail") or {}).get("source")
                title = page.get("title") or ""
                if not thumb or not _is_good_image_url(thumb):
                    continue
                score = _title_match_score(poi.tenDiaDiem, title, province_name)
                if score >= 0.35:
                    scored.append((score, thumb, title))
            scored.sort(key=lambda item: item[0], reverse=True)
            for _, thumb, title in scored:
                if _verify_image_url(thumb, timeout=timeout):
                    return thumb, title

    # Strategy B: Title search + coordinate verification (<= 15km if coords exist)
    clean_name = re.sub(r"\([^)]*\)", "", poi.tenDiaDiem or "").strip()
    search_query = f"{clean_name} {province_name}".strip() if province_name else clean_name
    for lang in ("vi", "en"):
        for q in (clean_name, search_query):
            if not q:
                continue
            pages = _query_wikipedia_candidates(
                lang,
                {
                    "action": "query",
                    "generator": "search",
                    "gsrsearch": q,
                    "gsrlimit": 5,
                    "prop": "pageimages|coordinates",
                    "piprop": "thumbnail",
                    "pithumbsize": 800,
                },
                timeout=timeout,
            )
            scored = []
            for page in pages:
                thumb = (page.get("thumbnail") or {}).get("source")
                title = page.get("title") or ""
                if not thumb or not _is_good_image_url(thumb):
                    continue
                score = _title_match_score(poi.tenDiaDiem, title, province_name)
                if score < 0.45:
                    continue
                coords = (page.get("coordinates") or [{}])[0]
                if has_coords and coords.get("lat") is not None and coords.get("lon") is not None:
                    dist_km = _haversine_km(poi.viDo, poi.kinhDo, float(coords["lat"]), float(coords["lon"]))
                    if dist_km > 15.0:
                        continue
                scored.append((score, thumb, title))
            scored.sort(key=lambda item: item[0], reverse=True)
            for _, thumb, title in scored:
                if _verify_image_url(thumb, timeout=timeout):
                    return thumb, title
    return None


class Command(BaseCommand):
    help = "Enrich active POIs (favorites + top landmarks) with verified Wikipedia/Wikimedia images."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=300, help="Max non-favorite landmarks to process.")
        parser.add_argument("--favorites-only", action="store_true", help="Only enrich favorited POIs.")
        parser.add_argument("--dry-run", action="store_true", help="Resolve images without writing DB rows.")
        parser.add_argument("--sleep", type=float, default=0.15, help="Polite delay between requests (seconds).")
        parser.add_argument("--timeout", type=float, default=5.0, help="HTTP timeout per request (seconds).")

    def handle(self, *args, **options):
        limit = max(0, int(options["limit"]))
        favorites_only = bool(options["favorites_only"])
        dry_run = bool(options["dry_run"])
        delay = max(0.0, float(options["sleep"]))
        timeout = max(1.0, float(options["timeout"]))

        if connection.vendor == "sqlite":
            with connection.cursor() as cursor:
                cursor.execute("PRAGMA busy_timeout = 15000;")

        has_image = HinhAnhDiaDiem.objects.filter(maDiaDiem=OuterRef("pk"))
        fav_ids = list(
            DiaDiemYeuThich.objects.values_list("maDiaDiem_id", flat=True).distinct()
        )
        fav_pois = list(
            DiaDiem.objects
            .filter(pk__in=fav_ids, trangThai="active")
            .annotate(has_img=Exists(has_image))
            .filter(has_img=False)
            .select_related("maTinhThanh")
        )

        targets: List[DiaDiem] = list(fav_pois)
        seen_ids = {p.pk for p in targets}

        if not favorites_only and limit > 0:
            landmarks = (
                DiaDiem.objects
                .filter(
                    trangThai="active",
                    loaiDiaDiem__in=["dia_danh", "giai_tri"],
                    viDo__isnull=False,
                    kinhDo__isnull=False,
                )
                .exclude(pk__in=seen_ids)
                .annotate(has_img=Exists(has_image))
                .filter(has_img=False)
                .select_related("maTinhThanh")
                .order_by("-soLuotDanhGia", "-danhGiaTrungBinh", "-soLuotXem", "pk")[:limit]
            )
            targets.extend(landmarks)

        self.stdout.write(
            f"Targeting {len(targets)} POIs without images "
            f"(favorites={len(fav_pois)}, dry_run={dry_run})."
        )

        enriched = 0
        missed = 0
        for idx, poi in enumerate(targets, start=1):
            result = resolve_wikimedia_image_for_poi(poi, timeout=timeout)
            if result:
                image_url, wiki_title = result
                enriched += 1
                if not dry_run:
                    for attempt in range(4):
                        try:
                            HinhAnhDiaDiem.objects.create(
                                maDiaDiem=poi,
                                urlHinhAnh=image_url[:500],
                                moTa=f"Ảnh {poi.tenDiaDiem} ({wiki_title})"[:500],
                                laChinh=True,
                            )
                            break
                        except OperationalError:
                            if attempt == 3:
                                raise
                            time.sleep(0.5)
                self.stdout.write(f"[{idx}/{len(targets)}] + {poi.pk} {poi.tenDiaDiem} -> {wiki_title}")
            else:
                missed += 1
            if delay > 0 and idx < len(targets):
                time.sleep(delay)

        self.stdout.write(
            self.style.SUCCESS(
                f"Done enrich_place_images: enriched={enriched}, no_match={missed}, total={len(targets)}"
            )
        )
