"""Phase 3: Free open-data enrichment (Vietnamese Wikipedia + category cost estimates + Chroma sync)."""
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

from django.db.models import Case, IntegerField, Q, Value, When

from apps.places.models import DiaDiem

WIKI_SUMMARY_URL = "https://vi.wikipedia.org/api/rest_v1/page/summary/"
USER_AGENT = "ViVuTravelPlanner/1.0 (open-data enrichment)"
DEFAULT_CHECKPOINT = Path(__file__).resolve().parent / ".enrich_poi_checkpoint.json"
REPAIR_CHECKPOINT = Path(__file__).resolve().parent / ".repair_coords_checkpoint.json"

TEMPLATE_MARKERS = (
    "là địa danh nổi tiếng tại",
    "là nhà hàng tại",
    "là khách sạn tại",
)

FREE_LANDMARK_KEYWORDS = (
    "chùa",
    "đền",
    "miếu",
    "đình",
    "nhà thờ",
    "công viên",
    "bãi biển",
    "bãi tắm",
    "vườn hoa",
    "hồ ",
    "phố đi bộ",
    "quảng trường",
    "cầu ",
)

CAFE_KEYWORDS = (
    "cà phê",
    "cafe",
    "coffee",
    "trà sữa",
    "tea",
    "bánh",
    "bakery",
)


def _load_dac_diem_dict(raw: str | None) -> dict[str, Any]:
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


def _estimate_cost_vnd(loai_dia_diem: str, ten_dia_diem: str) -> int:
    name_l = (ten_dia_diem or "").lower()
    cat = (loai_dia_diem or "").strip().lower()
    if cat == "dia_danh":
        if any(kw in name_l for kw in FREE_LANDMARK_KEYWORDS):
            return 0
        return 40000
    if cat == "nha_hang":
        if any(kw in name_l for kw in CAFE_KEYWORDS):
            return 45000
        return 120000
    if cat == "giai_tri":
        return 250000
    if cat == "khach_san":
        return 600000
    return 0


def _fetch_wikipedia_summary(title: str, timeout: float = 12.0) -> dict[str, Any] | None:
    encoded = urllib.parse.quote(title.strip(), safe="")
    url = f"{WIKI_SUMMARY_URL}{encoded}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        return None

    if not isinstance(data, dict) or data.get("type") == "disambiguation":
        return None
    extract = (data.get("extract") or "").strip()
    if len(extract) < 40:
        return None
    desktop_url = ((data.get("content_urls") or {}).get("desktop") or {}).get("page")
    return {
        "title": data.get("title") or title.strip(),
        "extract": extract,
        "url": desktop_url,
    }


def _load_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (OSError, json.JSONDecodeError):
            pass
    return default


def _save_json(path: Path, data: dict[str, Any]) -> None:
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


def _sync_chroma(upsert_ids: set[int]) -> tuple[int, int]:
    collection = _get_chroma_collection()

    # Delete all inactive POIs from ChromaDB so SQLite & Chroma stay aligned
    inactive_ids = list(
        DiaDiem.objects.exclude(trangThai="active").values_list("maDiaDiem", flat=True)
    )
    deleted = 0
    for pid in inactive_ids:
        try:
            res = collection.get(where={"place_id": int(pid)}, include=[])
            if res and res.get("ids"):
                collection.delete(ids=res["ids"])
                deleted += len(res["ids"])
        except Exception:
            pass

    # Include any repaired coordinates from Phase 2 checkpoint if present
    repair_data = _load_json(REPAIR_CHECKPOINT, {"processed": {}})
    for k, v in (repair_data.get("processed") or {}).items():
        if isinstance(v, dict) and v.get("status") == "repaired" and str(k).isdigit():
            upsert_ids.add(int(k))

    upserted = 0
    if upsert_ids:
        pois = (
            DiaDiem.objects.filter(maDiaDiem__in=sorted(upsert_ids), trangThai="active")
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
                "latitude": float(poi.viDo or 0.0),
                "longitude": float(poi.kinhDo or 0.0),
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
    parser = argparse.ArgumentParser(description="Enrich POI descriptions & transparent cost estimates")
    parser.add_argument("--limit", type=int, default=50, help="Max template POIs to query on Wikipedia (0=skip)")
    parser.add_argument("--delay", type=float, default=1.0, help="Delay between Wikipedia calls (seconds)")
    parser.add_argument("--checkpoint", type=Path, default=DEFAULT_CHECKPOINT)
    parser.add_argument("--skip-cost-estimates", action="store_true")
    parser.add_argument("--skip-chroma", action="store_true")
    args = parser.parse_args()

    checkpoint = _load_json(args.checkpoint, {"wiki": {}})
    wiki_cache: dict[str, str] = checkpoint.setdefault("wiki", {})

    # Step 3A: Wikipedia moTa enrichment
    wiki_enriched_ids: set[int] = set()
    wiki_queried = 0
    if args.limit > 0:
        template_q = Q()
        for marker in TEMPLATE_MARKERS:
            template_q |= Q(moTa__icontains=marker)

        candidates_qs = (
            DiaDiem.objects.filter(trangThai="active")
            .filter(template_q)
            .annotate(
                priority=Case(
                    When(loaiDiaDiem="dia_danh", then=Value(0)),
                    default=Value(1),
                    output_field=IntegerField(),
                )
            )
            .order_by("priority", "maDiaDiem")
        )
        candidates = [p for p in candidates_qs if str(p.maDiaDiem) not in wiki_cache][: args.limit]
        for idx, poi in enumerate(candidates, start=1):
            wiki_queried += 1
            summary = _fetch_wikipedia_summary(poi.tenDiaDiem)
            if summary:
                meta = _load_dac_diem_dict(poi.dacDiem)
                meta["description_source"] = "wikipedia"
                meta["wikipedia"] = {"title": summary["title"], "url": summary["url"]}
                poi.moTa = summary["extract"]
                poi.dacDiem = json.dumps(meta, ensure_ascii=False)
                poi.save(update_fields=["moTa", "dacDiem"])
                wiki_enriched_ids.add(int(poi.maDiaDiem))
                wiki_cache[str(poi.maDiaDiem)] = "enriched"
            else:
                wiki_cache[str(poi.maDiaDiem)] = "not_found"

            if idx % 10 == 0 or idx == len(candidates):
                _save_json(args.checkpoint, checkpoint)
                print(
                    f"[Wiki {idx}/{len(candidates)}] enriched={len(wiki_enriched_ids)}",
                    flush=True,
                )
            if args.delay > 0 and idx < len(candidates):
                time.sleep(args.delay)

        _save_json(args.checkpoint, checkpoint)

    # Step 3B: Transparent category-based cost estimation
    cost_updated = 0
    if not args.skip_cost_estimates:
        to_update: list[DiaDiem] = []
        cost_qs = DiaDiem.objects.filter(trangThai="active").filter(Q(giaVe__isnull=True) | Q(giaVe=0))
        for poi in cost_qs.iterator(chunk_size=1000):
            est = _estimate_cost_vnd(poi.loaiDiaDiem, poi.tenDiaDiem)
            meta = _load_dac_diem_dict(poi.dacDiem)
            if meta.get("estimated_cost_vnd") == est and meta.get("is_estimated_price") is True:
                continue
            meta["estimated_cost_vnd"] = est
            meta["is_estimated_price"] = True
            poi.dacDiem = json.dumps(meta, ensure_ascii=False)
            to_update.append(poi)

        if to_update:
            DiaDiem.objects.bulk_update(to_update, ["dacDiem"], batch_size=500)
            cost_updated = len(to_update)

    # Step 3C: ChromaDB Sync
    chroma_upserted, chroma_deleted = 0, 0
    if not args.skip_chroma:
        chroma_upserted, chroma_deleted = _sync_chroma(set(wiki_enriched_ids))

    print("=== PHASE 3 ENRICHMENT SUMMARY ===")
    print(f"Wikipedia queried: {wiki_queried} | Enriched: {len(wiki_enriched_ids)}")
    print(f"Cost estimates populated/updated in dacDiem: {cost_updated}")
    print(f"Chroma sync -> Upserted: {chroma_upserted} | Deleted inactive: {chroma_deleted}")


if __name__ == "__main__":
    main()
