"""Export existing province/area POI names and incomplete POIs for chatbot enrichment."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Dict, List

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "vivu_core.settings")

import django

django.setup()

from django.db import connection
from django.db.models import Q
from django.db.models.functions import Length

from apps.places.models import DiaDiem, TinhThanh


def slugify_vi(value: str) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.replace("đ", "d").replace("Đ", "D").lower()
    text = re.sub(r"[^a-z0-9]+", "_", text).strip("_")
    return text or "export"


def resolve_province(name: str) -> TinhThanh:
    prov = TinhThanh.objects.filter(tenTinhThanh__iexact=name.strip()).first()
    if prov is None:
        prov = TinhThanh.objects.filter(tenTinhThanh__icontains=name.strip()).first()
    if prov is None:
        raise RuntimeError(f"Could not find TinhThanh matching '{name}'")
    return prov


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
        prov_name = poi.maTinhThanh.tenTinhThanh if poi.maTinhThanh else ""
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
            "source": "chatbot_enrichment",
        })
        ids.append(f"place_{poi.maDiaDiem}")

    vdb.collection.upsert(documents=docs, metadatas=metas, ids=ids)
    return len(ids)


def export_gaps(province_name: str, keyword: str, limit: int) -> int:
    province = resolve_province(province_name)
    qs = DiaDiem.objects.filter(maTinhThanh=province, trangThai="active")
    if keyword:
        kw = keyword.strip()
        qs = qs.filter(Q(tenDiaDiem__icontains=kw) | Q(diaChi__icontains=kw))

    slug = slugify_vi(keyword or province.tenTinhThanh)
    staging_dir = BACKEND_DIR / "data_staging"
    staging_dir.mkdir(parents=True, exist_ok=True)

    seen_names = set()
    unique_names: List[str] = []
    for name in qs.order_by("tenDiaDiem").values_list("tenDiaDiem", flat=True):
        clean = str(name or "").strip()
        if clean and clean not in seen_names:
            seen_names.add(clean)
            unique_names.append(clean)

    names_path = staging_dir / f"existing_names_{slug}.txt"
    names_path.write_text(", ".join(unique_names), encoding="utf-8")

    incomplete_qs = (
        qs.filter(viDo__isnull=False, kinhDo__isnull=False)
        .annotate(mota_len=Length("moTa"))
        .filter(
            Q(moTa__isnull=True)
            | Q(mota_len__lt=30)
            | Q(gioMoCua="")
            | Q(gioMoCua__isnull=True)
            | Q(website="")
            | Q(website__isnull=True)
        )
        .order_by("mota_len", "-soLuotDanhGia", "-soLuotXem", "maDiaDiem")[:limit]
    )

    batch: List[Dict[str, Any]] = []
    for poi in incomplete_qs:
        batch.append({
            "maDiaDiem": poi.maDiaDiem,
            "tenDiaDiem": poi.tenDiaDiem,
            "diaChi": poi.diaChi or "",
            "loaiDiaDiem": poi.loaiDiaDiem,
            "moTa": poi.moTa or "",
            "giaVe": poi.giaVe,
            "gioMoCua": poi.gioMoCua or "",
            "gioDongCua": poi.gioDongCua or "",
            "dienThoai": poi.dienThoai or "",
            "website": poi.website or "",
        })

    batch_path = staging_dir / f"enrich_batch_{slug}.json"
    batch_path.write_text(json.dumps(batch, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Province: {province.tenTinhThanh} (ID={province.maTinhThanh}) | Keyword: '{keyword or '-'}'")
    print(f"Exported {len(unique_names)} unique active names -> {names_path}")
    print(f"Exported {len(batch)} incomplete POIs -> {batch_path}")
    return 0


def apply_enrichment(json_path: str, dry_run: bool, skip_vector: bool) -> int:
    path = Path(json_path)
    items: List[Dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
    updated_pois: List[DiaDiem] = []
    skipped = 0
    not_found = 0

    for item in items:
        poi_id = item.get("maDiaDiem")
        if not poi_id:
            skipped += 1
            continue
        poi = DiaDiem.objects.select_related("maTinhThanh").filter(pk=poi_id).first()
        if poi is None:
            not_found += 1
            continue

        changed_fields: List[str] = []
        for field in ("gioMoCua", "gioDongCua", "dienThoai", "website"):
            incoming = str(item.get(field) or "").strip()
            current = str(getattr(poi, field, "") or "").strip()
            if incoming and not current:
                setattr(poi, field, incoming)
                changed_fields.append(field)

        incoming_fee = item.get("giaVe")
        if incoming_fee is not None and float(incoming_fee) > 0 and (poi.giaVe is None or float(poi.giaVe) == 0):
            poi.giaVe = float(incoming_fee)
            changed_fields.append("giaVe")

        incoming_desc = str(item.get("moTa") or "").strip()
        current_desc = str(poi.moTa or "").strip()
        if incoming_desc and len(current_desc) < 30 and len(incoming_desc) > len(current_desc):
            poi.moTa = incoming_desc
            changed_fields.append("moTa")

        if changed_fields:
            if not dry_run:
                poi.save(update_fields=changed_fields + ["lanCapNhatCuoi"])
            updated_pois.append(poi)
            print(f"  + DB#{poi.maDiaDiem} '{poi.tenDiaDiem}': updated={changed_fields}")
        else:
            skipped += 1

    vector_count = 0
    if not dry_run and not skip_vector and updated_pois:
        vector_count = sync_chroma(updated_pois)

    print("\n=== ENRICHMENT APPLY SUMMARY ===")
    print(f"Input items: {len(items)} | Dry-run: {dry_run}")
    print(f"Updated POIs: {len(updated_pois)} | Unchanged/Skipped: {skipped} | Not found: {not_found}")
    print(f"ChromaDB embeddings upserted: {vector_count}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Export POI gaps and apply chatbot enrichment by maDiaDiem.")
    parser.add_argument("--province", default="Thành phố Hồ Chí Minh", help="Province name in TINHTHANH.")
    parser.add_argument("--keyword", default="", help="Optional area/district keyword filter.")
    parser.add_argument("--limit", type=int, default=40, help="Max incomplete POIs to export (default: 40).")
    parser.add_argument("--apply-enrichment", default="", help="Path to enriched JSON file to apply by maDiaDiem.")
    parser.add_argument("--dry-run", action="store_true", help="Preview apply-enrichment without writing DB.")
    parser.add_argument("--skip-vector", action="store_true", help="Skip ChromaDB sync during apply-enrichment.")
    args = parser.parse_args()

    if connection.vendor == "sqlite":
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA busy_timeout = 15000;")

    if args.apply_enrichment:
        return apply_enrichment(args.apply_enrichment, dry_run=args.dry_run, skip_vector=args.skip_vector)
    return export_gaps(args.province, args.keyword, max(1, args.limit))


if __name__ == "__main__":
    raise SystemExit(main())
