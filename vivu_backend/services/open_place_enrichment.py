"""Free, zero-billing open-source on-demand place enrichment (Wikipedia, Wikidata, OSM Overpass)."""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from django.conf import settings
from django.core.cache import cache

from services.recommendation_score import is_rich_description

logger = logging.getLogger(__name__)

WIKI_SUMMARY_URL = "https://vi.wikipedia.org/api/rest_v1/page/summary/"
WIKIDATA_API_URL = "https://www.wikidata.org/w/api.php"
OVERPASS_API_URL = "https://overpass-api.de/api/interpreter"
USER_AGENT = "ViVuDataResearch/1.0 (+https://vivu.vn; open-data enrichment)"

ENRICHMENT_TTL_DAYS = 30
ENRICHMENT_TTL_SECONDS = ENRICHMENT_TTL_DAYS * 86400
_OVERPASS_MIN_INTERVAL_SEC = 2.0
_overpass_lock = threading.Lock()
_last_overpass_call = 0.0


def _is_in_memory_test_db() -> bool:
    db_name = str(settings.DATABASES.get("default", {}).get("NAME", ""))
    return db_name == ":memory:" or "mode=memory" in db_name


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


def _http_get_json(url: str, timeout: float = 10.0) -> Optional[Dict[str, Any]]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            data = json.loads(resp.read().decode("utf-8"))
            return data if isinstance(data, dict) else None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        return None


def fetch_wikipedia_summary(title: str, timeout: float = 8.0) -> Optional[Dict[str, Any]]:
    """Fetch verified summary, article URL, wikibase_item, and thumbnail from Vietnamese Wikipedia."""
    if not title or not title.strip():
        return None
    encoded = urllib.parse.quote(title.strip(), safe="")
    data = _http_get_json(f"{WIKI_SUMMARY_URL}{encoded}", timeout=timeout)
    if not data or data.get("type") == "disambiguation":
        return None
    extract = (data.get("extract") or "").strip()
    if len(extract) < 25:
        return None
    desktop_url = ((data.get("content_urls") or {}).get("desktop") or {}).get("page")
    thumb = ((data.get("thumbnail") or {}).get("source") or (data.get("originalimage") or {}).get("source"))
    return {
        "title": data.get("title") or title.strip(),
        "extract": extract,
        "url": desktop_url,
        "wikibase_item": data.get("wikibase_item"),
        "image_url": thumb,
    }


def fetch_wikidata_entity(qid: str, timeout: float = 8.0) -> Optional[Dict[str, Any]]:
    """Fetch official website (P856) and Wikimedia Commons image (P18) from Wikidata."""
    if not qid or not str(qid).strip().startswith("Q"):
        return None
    params = urllib.parse.urlencode({
        "action": "wbgetentities",
        "ids": str(qid).strip(),
        "props": "claims|descriptions",
        "languages": "vi|en",
        "format": "json",
    })
    data = _http_get_json(f"{WIKIDATA_API_URL}?{params}", timeout=timeout)
    if not data:
        return None
    entity = (data.get("entities") or {}).get(str(qid).strip())
    if not isinstance(entity, dict):
        return None

    claims = entity.get("claims") or {}
    website = None
    p856 = claims.get("P856") or []
    if p856 and isinstance(p856[0], dict):
        website = ((p856[0].get("mainsnak") or {}).get("datavalue") or {}).get("value")

    wikimedia_image = None
    p18 = claims.get("P18") or []
    if p18 and isinstance(p18[0], dict):
        filename = ((p18[0].get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if filename:
            wikimedia_image = (
                "https://commons.wikimedia.org/wiki/Special:FilePath/"
                + urllib.parse.quote(str(filename).replace(" ", "_"))
            )

    descriptions = entity.get("descriptions") or {}
    vi_desc = (descriptions.get("vi") or {}).get("value")
    return {
        "qid": str(qid).strip(),
        "website": str(website).strip() if website else None,
        "wikimedia_image": wikimedia_image,
        "description": vi_desc,
    }


def fetch_overpass_tags(lat: float, lng: float, name: str = "", timeout: float = 10.0) -> Optional[Dict[str, Any]]:
    """Query OpenStreetMap Overpass API within 80m for opening_hours, wheelchair, fee, cuisine."""
    global _last_overpass_call
    try:
        flat, flng = float(lat), float(lng)
    except (TypeError, ValueError):
        return None
    if not (8.0 <= flat <= 24.0 and 102.0 <= flng <= 110.5):
        return None

    query = (
        f"[out:json][timeout:10];"
        f"(node(around:80,{flat},{flng})[name];way(around:80,{flat},{flng})[name];);"
        f"out tags 5;"
    )
    with _overpass_lock:
        elapsed = time.monotonic() - _last_overpass_call
        if elapsed < _OVERPASS_MIN_INTERVAL_SEC:
            time.sleep(_OVERPASS_MIN_INTERVAL_SEC - elapsed)
        _last_overpass_call = time.monotonic()

        req = urllib.request.Request(
            OVERPASS_API_URL,
            data=urllib.parse.urlencode({"data": query}).encode("utf-8"),
            headers={"User-Agent": USER_AGENT},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status != 200:
                    return None
                payload = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
            return None

    elements = payload.get("elements") or []
    if not elements:
        return None

    target_l = (name or "").strip().lower()
    best_tags: Optional[Dict[str, Any]] = None
    for el in elements:
        tags = el.get("tags") or {}
        if not tags:
            continue
        el_name = str(tags.get("name") or "").strip().lower()
        if target_l and el_name and (target_l in el_name or el_name in target_l):
            best_tags = tags
            break
        if best_tags is None and any(k in tags for k in ("opening_hours", "wheelchair", "fee", "cuisine")):
            best_tags = tags

    if not best_tags:
        return None

    extracted = {
        k: str(best_tags[k]).strip()
        for k in ("opening_hours", "wheelchair", "fee", "cuisine")
        if best_tags.get(k)
    }
    return extracted or None


def _is_cache_fresh(open_enr: Any) -> bool:
    if not isinstance(open_enr, dict):
        return False
    ts_str = open_enr.get("enriched_at")
    if not ts_str:
        return False
    try:
        dt = datetime.fromisoformat(str(ts_str).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - dt) < timedelta(days=ENRICHMENT_TTL_DAYS)
    except (TypeError, ValueError):
        return False


def collect_provenance_sources(dac_diem_raw: Optional[str], osm_source_id: Optional[str] = None) -> List[str]:
    """Return human-readable provenance source labels for UI/API attribution."""
    sources: List[str] = []
    sid = (osm_source_id or "").strip().lower()
    if sid.startswith("overture:"):
        sources.append("Overture Maps")
    elif sid.startswith("fsq:"):
        sources.append("Foursquare OS")
    elif sid.startswith("geo:"):
        sources.append("Geoapify")
    elif sid:
        sources.append("OpenStreetMap")

    meta = _load_dac_diem_dict(dac_diem_raw)
    open_src = str(meta.get("open_data_source") or "").lower()
    if open_src == "overture_maps" and "Overture Maps" not in sources:
        sources.append("Overture Maps")
    elif open_src == "foursquare_os" and "Foursquare OS" not in sources:
        sources.append("Foursquare OS")
    elif open_src == "geoapify" and "Geoapify" not in sources:
        sources.append("Geoapify")

    if meta.get("wikipedia") or meta.get("description_source") == "wikipedia":
        if "Wikipedia" not in sources:
            sources.append("Wikipedia")
    if meta.get("osm") and "OpenStreetMap" not in sources:
        sources.append("OpenStreetMap")
    if meta.get("schema_org") and "Official Website (JSON-LD)" not in sources:
        sources.append("Official Website (JSON-LD)")

    open_enr = meta.get("open_enrichment")
    if isinstance(open_enr, dict):
        for s in open_enr.get("sources") or []:
            label_map = {
                "wikipedia": "Wikipedia",
                "wikidata": "Wikidata",
                "osm_overpass": "OpenStreetMap",
                "overture_maps": "Overture Maps",
                "foursquare_os": "Foursquare OS",
            }
            label = label_map.get(str(s), str(s))
            if label and label not in sources:
                sources.append(label)

    if not sources:
        sources.append("Vi Vu Database")
    return sources


def enrich_place_on_demand(
    place: Any,
    *,
    force: bool = False,
    allow_network: Optional[bool] = None,
    wiki_fetcher: Callable[[str], Optional[Dict[str, Any]]] = fetch_wikipedia_summary,
    wikidata_fetcher: Callable[[str], Optional[Dict[str, Any]]] = fetch_wikidata_entity,
    overpass_fetcher: Callable[[float, float, str], Optional[Dict[str, Any]]] = fetch_overpass_tags,
) -> Dict[str, Any]:
    """
    Enrich a DiaDiem instance on demand from free open sources (Wikipedia, Wikidata, Overpass),
    caching results for 30 days in Django cache + DiaDiem.dacDiem.
    """
    cache_key = f"open_place_enrich:{place.pk}"
    if not force:
        cached = cache.get(cache_key)
        if isinstance(cached, dict):
            return cached

    meta = _load_dac_diem_dict(getattr(place, "dacDiem", None))
    existing_enr = meta.get("open_enrichment")
    if not force and _is_cache_fresh(existing_enr):
        cache.set(cache_key, existing_enr, timeout=ENRICHMENT_TTL_SECONDS)
        return existing_enr

    if allow_network is None:
        allow_network = not _is_in_memory_test_db()
    if not allow_network:
        return existing_enr if isinstance(existing_enr, dict) else {}

    sources: List[str] = list(existing_enr.get("sources", [])) if isinstance(existing_enr, dict) else []
    enrichment: Dict[str, Any] = dict(existing_enr) if isinstance(existing_enr, dict) else {}
    update_fields: List[str] = []

    # 1. Vietnamese Wikipedia + Wikidata
    if not is_rich_description(getattr(place, "moTa", "")) or not meta.get("wikipedia"):
        wiki = wiki_fetcher(place.tenDiaDiem)
        if wiki:
            if "wikipedia" not in sources:
                sources.append("wikipedia")
            meta["wikipedia"] = {"title": wiki.get("title"), "url": wiki.get("url")}
            if wiki.get("image_url"):
                enrichment["wikimedia_image"] = wiki["image_url"]
            if not is_rich_description(getattr(place, "moTa", "")) and wiki.get("extract"):
                place.moTa = wiki["extract"]
                meta["description_source"] = "wikipedia"
                update_fields.append("moTa")
            qid = wiki.get("wikibase_item")
            if qid:
                wd = wikidata_fetcher(qid)
                if wd:
                    if "wikidata" not in sources:
                        sources.append("wikidata")
                    enrichment["wikidata_id"] = wd.get("qid")
                    if wd.get("wikimedia_image"):
                        enrichment["wikimedia_image"] = wd["wikimedia_image"]
                    if wd.get("website") and not getattr(place, "website", ""):
                        place.website = wd["website"]
                        update_fields.append("website")

    # 2. OSM Overpass for opening_hours, wheelchair, fee, cuisine
    lat = getattr(place, "viDo", None)
    lng = getattr(place, "kinhDo", None)
    if lat is not None and lng is not None and (
        not getattr(place, "gioMoCua", "") or "opening_hours" not in enrichment
    ):
        osm_tags = overpass_fetcher(float(lat), float(lng), getattr(place, "tenDiaDiem", ""))
        if osm_tags:
            if "osm_overpass" not in sources:
                sources.append("osm_overpass")
            enrichment.update(osm_tags)

    enrichment["sources"] = sources
    enrichment["enriched_at"] = datetime.now(timezone.utc).isoformat()
    meta["open_enrichment"] = enrichment
    place.dacDiem = json.dumps(meta, ensure_ascii=False)
    if "dacDiem" not in update_fields:
        update_fields.append("dacDiem")

    try:
        place.save(update_fields=update_fields)
    except Exception as exc:
        logger.warning("Failed to persist open_enrichment for place %s: %s", place.pk, exc)

    cache.set(cache_key, enrichment, timeout=ENRICHMENT_TTL_SECONDS)
    return enrichment
