"""
Idempotent Vietnamese administrative data audit, dry-run, selective migration, and verification.

Usage:
  python manage.py normalize_administrative_data --audit
  python manage.py normalize_administrative_data --dry-run
  python manage.py normalize_administrative_data --apply
  python manage.py normalize_administrative_data --verify
"""
from __future__ import annotations

import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.analytics.models import YeuCauLoTrinh
from apps.itineraries.models import LichTrinh
from apps.places.models import DiaDiem, TinhThanh
from services.admin_normalization import (
    ADMIN_DATASET_VERSION,
    CANONICAL_ADMIN_UNITS,
    CLASSIFICATIONS,
    UNITS_BY_CODE,
    evaluate_poi_for_normalization,
    fold_vi,
    get_official_baseline_metadata,
    resolve_province_name,
)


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


def _get_chroma_collection():
    db_name = str(settings.DATABASES.get("default", {}).get("NAME", ""))
    if db_name == ":memory:" or "mode=memory" in db_name:
        return None
    persist_dir = os.getenv("CHROMA_PERSIST_DIRECTORY") or str(Path(settings.BASE_DIR) / "vector_db")
    if not Path(persist_dir).exists():
        return None
    try:
        import chromadb
        from chromadb.config import Settings as ChromaSettings

        client = chromadb.PersistentClient(
            path=str(persist_dir),
            settings=ChromaSettings(anonymized_telemetry=False),
        )
        return client.get_collection("vietnam_places")
    except Exception:
        return None


def _read_chroma_vectors_readonly(collection: Any) -> Dict[int, Tuple[str, Dict[str, Any]]]:
    """Read all ChromaDB vector IDs & metadata in batches without modifying anything."""
    if collection is None:
        return {}
    total = collection.count()
    by_pid: Dict[int, Tuple[str, Dict[str, Any]]] = {}
    batch_size = 1000
    for offset in range(0, total, batch_size):
        res = collection.get(limit=batch_size, offset=offset, include=["metadatas"])
        ids = res.get("ids") or []
        metas = res.get("metadatas") or []
        for vid, meta in zip(ids, metas):
            if not isinstance(meta, dict):
                continue
            pid = meta.get("place_id") or meta.get("maDiaDiem")
            if pid is None and str(vid).startswith("place_") and str(vid)[6:].isdigit():
                pid = int(str(vid)[6:])
            if pid is not None and str(pid).isdigit():
                by_pid[int(pid)] = (str(vid), meta)
    return by_pid


def _audit_tinhthanh() -> Dict[str, Any]:
    rows = list(TinhThanh.objects.all().order_by("pk"))
    canonical_by_code = {u.code: u for u in CANONICAL_ADMIN_UNITS}
    matched_codes: Dict[str, List[int]] = {}
    unchanged: List[Dict[str, Any]] = []
    admin_type_upgrades: List[Dict[str, Any]] = []
    centroid_backfills: List[Dict[str, Any]] = []
    obsolete_merged: List[Dict[str, Any]] = []

    for row in rows:
        res = resolve_province_name(row.tenTinhThanh)
        if res is None:
            obsolete_merged.append({"pk": row.pk, "tenTinhThanh": row.tenTinhThanh, "reason": "unrecognized"})
            continue
        unit, legacy = res
        if legacy is not None:
            obsolete_merged.append({
                "pk": row.pk,
                "tenTinhThanh": row.tenTinhThanh,
                "target_code": unit.code,
                "target_official_name": unit.official_name,
            })
        else:
            matched_codes.setdefault(unit.code, []).append(row.pk)
            needs_type = fold_vi(row.tenTinhThanh) != fold_vi(unit.official_name)
            needs_centroid = row.viDo is None or row.kinhDo is None
            if needs_type:
                admin_type_upgrades.append({
                    "pk": row.pk,
                    "old_name": row.tenTinhThanh,
                    "new_name": unit.official_name,
                    "code": unit.code,
                })
            if needs_centroid:
                centroid_backfills.append({
                    "pk": row.pk,
                    "tenTinhThanh": row.tenTinhThanh,
                    "centroid": unit.centroid,
                })
            if not needs_type and not needs_centroid:
                unchanged.append({"pk": row.pk, "tenTinhThanh": row.tenTinhThanh, "code": unit.code})

    missing_canonical = [
        {"code": code, "official_name": u.official_name, "administrative_type": u.administrative_type}
        for code, u in canonical_by_code.items()
        if code not in matched_codes
    ]

    return {
        "existing_rows": len(rows),
        "unchanged_canonical": unchanged,
        "admin_type_upgrades": admin_type_upgrades,
        "centroid_backfills": centroid_backfills,
        "obsolete_merged_rows": obsolete_merged,
        "missing_canonical_rows": missing_canonical,
    }


class Command(BaseCommand):
    help = "Audit, dry-run, selectively apply, and verify Vietnamese administrative normalization."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--audit", action="store_true", help="Read-only administrative audit (default)")
        parser.add_argument("--dry-run", action="store_true", help="Generate read-only field-level migration plan")
        parser.add_argument("--apply", action="store_true", help="Apply validated selective changes inside transaction")
        parser.add_argument("--verify", action="store_true", help="Verify zero pending deterministic corrections")
        parser.add_argument("--skip-chroma", action="store_true", help="Skip ChromaDB metadata inspection/sync")
        parser.add_argument(
            "--output-dir",
            default=str(Path(settings.BASE_DIR) / "data_staging" / "admin_audit"),
            help="Directory for audit and dry-run JSON/Markdown reports",
        )

    def handle(self, *args, **options) -> None:
        mode = "audit"
        if options["apply"]:
            mode = "apply"
        elif options["dry_run"]:
            mode = "dry-run"
        elif options["verify"]:
            mode = "verify"

        out_dir = Path(options["output_dir"])
        out_dir.mkdir(parents=True, exist_ok=True)
        skip_chroma = bool(options["skip_chroma"])

        baseline = get_official_baseline_metadata()
        tt_audit = _audit_tinhthanh()

        collection = None if skip_chroma else _get_chroma_collection()
        chroma_vectors = _read_chroma_vectors_readonly(collection) if collection is not None else {}
        chroma_total_before = collection.count() if collection is not None else 0

        cls_counts: Counter[str] = Counter({c: 0 for c in CLASSIFICATIONS})
        vector_counts: Counter[str] = Counter({
            "unchanged": 0,
            "metadata_only": 0,
            "re_embed": 0,
            "flag_invalid": 0,
            "not_in_chroma": 0,
        })
        evaluations: List[Dict[str, Any]] = []
        changelog_sample: List[Dict[str, Any]] = []

        qs = DiaDiem.objects.select_related("maTinhThanh").order_by("pk")
        active_ids: set[int] = set()
        for poi in qs.iterator(chunk_size=1000):
            if poi.trangThai == "active":
                active_ids.add(int(poi.pk))
            vec_entry = chroma_vectors.get(int(poi.pk))
            vec_meta = vec_entry[1] if vec_entry else None

            ev = evaluate_poi_for_normalization(
                {
                    "maDiaDiem": poi.pk,
                    "tenDiaDiem": poi.tenDiaDiem,
                    "diaChi": poi.diaChi,
                    "tenTinhThanh": poi.maTinhThanh.tenTinhThanh if poi.maTinhThanh else "",
                    "viDo": poi.viDo,
                    "kinhDo": poi.kinhDo,
                    "dacDiem": poi.dacDiem,
                    "trangThai": poi.trangThai,
                },
                vector_meta=vec_meta,
            )
            cls_name = ev["classification"]
            cls_counts[cls_name] += 1

            if vec_entry is None:
                vector_counts["not_in_chroma"] += 1
            elif ev["vector_action"] == "none":
                vector_counts["unchanged"] += 1
            else:
                vector_counts[ev["vector_action"]] += 1

            if cls_name != "VALID_UNCHANGED":
                evaluations.append(ev)
                if len(changelog_sample) < 500:
                    for ch in ev["changes"]:
                        changelog_sample.append({
                            "place_id": ev["place_id"],
                            "name": ev["name"],
                            "classification": cls_name,
                            "field": ch["field"],
                            "old": ch["old"],
                            "new": ch["new"],
                            "reason": ch["reason"],
                            "admin_version": ADMIN_DATASET_VERSION,
                        })

        orphaned_vectors = [pid for pid in chroma_vectors if pid not in active_ids]
        total_pois = sum(cls_counts.values())

        report: Dict[str, Any] = {
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "mode": mode,
            "administrative_baseline": baseline,
            "tinhthanh_audit": {
                "existing_rows": tt_audit["existing_rows"],
                "unchanged_canonical_count": len(tt_audit["unchanged_canonical"]),
                "admin_type_upgrades_count": len(tt_audit["admin_type_upgrades"]),
                "admin_type_upgrades": tt_audit["admin_type_upgrades"],
                "centroid_backfills_count": len(tt_audit["centroid_backfills"]),
                "centroid_backfills": tt_audit["centroid_backfills"],
                "obsolete_merged_count": len(tt_audit["obsolete_merged_rows"]),
                "obsolete_merged_rows": tt_audit["obsolete_merged_rows"],
                "missing_canonical_count": len(tt_audit["missing_canonical_rows"]),
                "missing_canonical_rows": tt_audit["missing_canonical_rows"],
            },
            "diadiem_classification_counts": {k: cls_counts[k] for k in CLASSIFICATIONS},
            "total_diadiem_evaluated": total_pois,
            "vector_sync_audit": {
                "chroma_total_vectors": chroma_total_before,
                "unchanged": vector_counts["unchanged"],
                "metadata_only_updates": vector_counts["metadata_only"],
                "re_embed_needed": vector_counts["re_embed"],
                "flag_invalid": vector_counts["flag_invalid"],
                "not_in_chroma": vector_counts["not_in_chroma"],
                "orphaned_or_inactive_vectors": len(orphaned_vectors),
            },
            "fk_integrity": {
                "yeucaulotrinh_refs": YeuCauLoTrinh.objects.count(),
                "lichtrinh_tinh_refs": LichTrinh.objects.filter(maTinhThanh__isnull=False).count(),
            },
        }

        if mode in ("audit", "verify"):
            (out_dir / "audit_report.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            self.stdout.write(json.dumps(report, ensure_ascii=False, indent=2))
            if mode == "verify":
                pending = (
                    cls_counts["PROVINCE_MAPPING_REQUIRED"]
                    + cls_counts["ADMIN_TYPE_UPDATE_REQUIRED"]
                    + cls_counts["ADDRESS_UPDATE_REQUIRED"]
                    + cls_counts["METADATA_SYNC_REQUIRED"]
                )
                self.stdout.write(f"VERIFY pending_deterministic_corrections={pending}")
            return

        if mode == "dry-run":
            (out_dir / "dry_run_report.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            (out_dir / "dry_run_changelog_sample.json").write_text(
                json.dumps(changelog_sample, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            md_lines = [
                "# Vi Vu Administrative Audit & Dry-Run Report",
                "",
                f"- **Dataset Version**: `{baseline['version']}` (effective `{baseline['effective_date']}`)",
                f"- **Official Units**: `{baseline['total_units']}` (`{baseline['municipality_count']}` municipalities + `{baseline['province_count']}` provinces)",
                f"- **Total `DIADIEM` Evaluated**: `{total_pois}`",
                "",
                "## `DIADIEM` Classification Counts (Dry-Run)",
                "",
                "| Classification | Count |",
                "| --- | ---: |",
            ]
            for k in CLASSIFICATIONS:
                md_lines.append(f"| `{k}` | {cls_counts[k]} |")
            md_lines.extend([
                "",
                "## `TINHTHANH` Audit",
                f"- Unchanged canonical rows: `{len(tt_audit['unchanged_canonical'])}`",
                f"- Admin type upgrades (province -> municipality): `{len(tt_audit['admin_type_upgrades'])}`",
                f"- Missing centroids to backfill: `{len(tt_audit['centroid_backfills'])}`",
                f"- Obsolete merged rows to consolidate: `{len(tt_audit['obsolete_merged_rows'])}`",
                f"- Missing canonical post-2025 rows to create: `{len(tt_audit['missing_canonical_rows'])}`",
                "",
                "## ChromaDB (`vietnam_places`) Vector Audit",
                f"- Total vectors: `{chroma_total_before}`",
                f"- Unchanged: `{vector_counts['unchanged']}` | Metadata-only updates: `{vector_counts['metadata_only']}` | Orphaned/inactive: `{len(orphaned_vectors)}`",
            ])
            (out_dir / "ADMIN_AUDIT_AND_DRY_RUN_REPORT.md").write_text(
                "\n".join(md_lines), encoding="utf-8"
            )
            self.stdout.write(json.dumps(report, ensure_ascii=False, indent=2))
            return

        # Explicit --apply mode (transactional selective update)
        applied_counts: Counter[str] = Counter()
        now_iso = datetime.now(timezone.utc).isoformat()
        with transaction.atomic():
            code_to_tt: Dict[str, TinhThanh] = {}
            for row in TinhThanh.objects.all().order_by("pk"):
                res = resolve_province_name(row.tenTinhThanh)
                if res and res[1] is None:
                    unit = res[0]
                    changed_tt = False
                    if fold_vi(row.tenTinhThanh) != fold_vi(unit.official_name):
                        row.tenTinhThanh = unit.official_name
                        changed_tt = True
                    if row.viDo is None or row.kinhDo is None:
                        row.viDo, row.kinhDo = unit.centroid
                        changed_tt = True
                    if changed_tt:
                        row.save(update_fields=["tenTinhThanh", "viDo", "kinhDo", "updated_at"])
                        applied_counts["tinhthanh_updated"] += 1
                    code_to_tt[unit.code] = row

            for u in CANONICAL_ADMIN_UNITS:
                if u.code not in code_to_tt:
                    tt_obj = TinhThanh.objects.create(
                        tenTinhThanh=u.official_name,
                        moTa=f"Đơn vị hành chính cấp tỉnh ({u.official_name}, mã NSO {u.code}).",
                        viDo=u.centroid[0],
                        kinhDo=u.centroid[1],
                    )
                    code_to_tt[u.code] = tt_obj
                    applied_counts["tinhthanh_created"] += 1

            # Selective DIADIEM updates (NEVER touch VALID_UNCHANGED)
            ev_by_pid = {ev["place_id"]: ev for ev in evaluations}
            poi_updates: List[DiaDiem] = []
            chroma_meta_updates: List[Tuple[str, Dict[str, Any]]] = []

            for poi in DiaDiem.objects.select_related("maTinhThanh").iterator(chunk_size=1000):
                ev = ev_by_pid.get(poi.pk)
                if ev is None:
                    continue
                cls_name = ev["classification"]
                if cls_name in ("PROVINCE_MAPPING_REQUIRED", "ADMIN_TYPE_UPDATE_REQUIRED", "ADDRESS_UPDATE_REQUIRED", "METADATA_SYNC_REQUIRED"):
                    target_tt = code_to_tt.get(ev["target_code"])
                    changed_fields = False
                    if target_tt and poi.maTinhThanh_id != target_tt.pk:
                        poi.maTinhThanh = target_tt
                        changed_fields = True
                    if ev["address_current"] != (poi.diaChi or "") and cls_name in ("PROVINCE_MAPPING_REQUIRED", "ADMIN_TYPE_UPDATE_REQUIRED", "ADDRESS_UPDATE_REQUIRED"):
                        poi.diaChi = ev["address_current"][:500]
                        changed_fields = True

                    meta = _load_dac_diem_dict(poi.dacDiem)
                    meta["admin_normalization"] = {
                        "official_province_code": ev["target_code"],
                        "administrative_type": ev["target_admin_type"],
                        "administrative_version": ADMIN_DATASET_VERSION,
                        "legacy_province": ev["legacy_province"],
                        "address_raw": ev["address_raw"],
                        "address_current": ev["address_current"],
                        "normalization_status": ev["normalization_status"],
                        "verified_at": now_iso,
                    }
                    poi.dacDiem = json.dumps(meta, ensure_ascii=False)
                    if changed_fields or cls_name in ("PROVINCE_MAPPING_REQUIRED", "ADMIN_TYPE_UPDATE_REQUIRED", "ADDRESS_UPDATE_REQUIRED"):
                        poi_updates.append(poi)
                        applied_counts[f"applied_{cls_name}"] += 1

                    if collection is not None and poi.pk in chroma_vectors:
                        vid, old_vmeta = chroma_vectors[poi.pk]
                        new_vmeta = dict(old_vmeta)
                        new_vmeta["province"] = ev["target_official_name"]
                        new_vmeta["official_province_code"] = ev["target_code"]
                        new_vmeta["administrative_type"] = ev["target_admin_type"]
                        if ev["legacy_province"]:
                            new_vmeta["legacy_province"] = ev["legacy_province"]
                        chroma_meta_updates.append((vid, new_vmeta))

            if poi_updates:
                DiaDiem.objects.bulk_update(poi_updates, ["maTinhThanh", "diaChi", "dacDiem"], batch_size=500)

            # Remap YeuCauLoTrinh / LichTrinh / remaining DiaDiem FKs from obsolete TINHTHANH rows
            obsolete_ids = [item["pk"] for item in tt_audit["obsolete_merged_rows"] if "target_code" in item]
            for item in tt_audit["obsolete_merged_rows"]:
                if "target_code" not in item:
                    continue
                target_tt = code_to_tt.get(item["target_code"])
                if not target_tt:
                    continue
                YeuCauLoTrinh.objects.filter(maTinhThanhDiemDi_id=item["pk"]).update(maTinhThanhDiemDi=target_tt)
                YeuCauLoTrinh.objects.filter(maTinhThanhDiemDen_id=item["pk"]).update(maTinhThanhDiemDen=target_tt)
                LichTrinh.objects.filter(maTinhThanh_id=item["pk"]).update(maTinhThanh=target_tt)

                # Remap any remaining DIADIEM (e.g. COORDINATE_CONFLICT / AMBIGUOUS_MAPPING / INVALID_SOURCE_DATA)
                # without touching their coordinates or diaChi
                remaining_qs = DiaDiem.objects.filter(maTinhThanh_id=item["pk"])
                remapped_batch: List[DiaDiem] = []
                for rem_poi in remaining_qs.iterator(chunk_size=500):
                    rem_meta = _load_dac_diem_dict(rem_poi.dacDiem)
                    rem_ev = ev_by_pid.get(rem_poi.pk)
                    rem_cls = rem_ev["classification"] if rem_ev else "CONFLICT_OR_REVIEW"
                    rem_meta["admin_normalization"] = {
                        "official_province_code": item["target_code"],
                        "administrative_type": UNITS_BY_CODE[item["target_code"]].administrative_type,
                        "administrative_version": ADMIN_DATASET_VERSION,
                        "legacy_province": item["tenTinhThanh"],
                        "address_raw": rem_poi.diaChi or "",
                        "normalization_status": f"{rem_cls.lower()}_fk_consolidated",
                        "verified_at": now_iso,
                    }
                    rem_poi.maTinhThanh = target_tt
                    rem_poi.dacDiem = json.dumps(rem_meta, ensure_ascii=False)
                    remapped_batch.append(rem_poi)
                    applied_counts["diadiem_obsolete_fk_consolidated"] += 1
                    if collection is not None and rem_poi.pk in chroma_vectors:
                        vid, old_vmeta = chroma_vectors[rem_poi.pk]
                        new_vmeta = dict(old_vmeta)
                        new_vmeta["province"] = target_tt.tenTinhThanh
                        new_vmeta["official_province_code"] = item["target_code"]
                        new_vmeta["administrative_type"] = UNITS_BY_CODE[item["target_code"]].administrative_type
                        new_vmeta["legacy_province"] = item["tenTinhThanh"]
                        chroma_meta_updates.append((vid, new_vmeta))
                if remapped_batch:
                    DiaDiem.objects.bulk_update(remapped_batch, ["maTinhThanh", "dacDiem"], batch_size=500)

            if obsolete_ids:
                deleted_tt, _ = TinhThanh.objects.filter(pk__in=obsolete_ids).delete()
                applied_counts["tinhthanh_obsolete_removed"] = deleted_tt

        if collection is not None and chroma_meta_updates:
            for i in range(0, len(chroma_meta_updates), 200):
                batch = chroma_meta_updates[i : i + 200]
                collection.update(ids=[b[0] for b in batch], metadatas=[b[1] for b in batch])
            applied_counts["chroma_metadata_updated"] = len(chroma_meta_updates)

        if collection is not None and orphaned_vectors:
            orphan_vids = [chroma_vectors[pid][0] for pid in orphaned_vectors if pid in chroma_vectors]
            if orphan_vids:
                collection.delete(ids=orphan_vids)
                applied_counts["chroma_orphans_deleted"] = len(orphan_vids)

        report["applied"] = dict(applied_counts)
        (out_dir / "apply_report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        self.stdout.write(json.dumps(report, ensure_ascii=False, indent=2))
