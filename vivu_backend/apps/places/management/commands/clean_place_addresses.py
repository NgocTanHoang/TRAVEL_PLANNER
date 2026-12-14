"""Deterministic, idempotent address cleaner for DIADIEM.diaChi."""
from __future__ import annotations

import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Tuple

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import connection, transaction

from apps.places.models import DiaDiem

_EMPTY_ADMIN_TOKEN_RE = re.compile(
    r"^(phường|xã|quận|huyện|thị\s*trấn|thị\s*xã|tỉnh|thành\s*phố)$",
    re.IGNORECASE,
)
_INVERTED_STREET_RE = re.compile(
    r"^([A-Za-zÀ-Ỹà-ỹĐđ][A-Za-zÀ-Ỹà-ỹĐđ\s.\-']{2,60}?)\s*/\s*(\d+[A-Za-z0-9/.\-]*)(?:\s+([A-Za-z]))?$"
)
_STREET_ABBREV_RE = re.compile(r"(?<![\wÀ-Ỹà-ỹ])Đ\.\s*(?=[A-ZÀ-Ỹ0-9])")
_WARD_ABBREV_RE = re.compile(r"(?<![\wÀ-Ỹà-ỹ])P\.\s*(?!O\b|Box\b)(?=[A-ZÀ-Ỹ0-9])")


def clean_place_address_with_stats(name: str, address: str) -> Tuple[str, Dict[str, bool]]:
    """
    Normalize a raw POI address deterministically and idempotently.

    Returns `(cleaned_address, rule_flags)`.
    """
    flags: Dict[str, bool] = {
        "prefix_stripped": False,
        "inverted_fixed": False,
        "empty_admin_removed": False,
        "abbrev_normalized": False,
        "whitespace_punct_fixed": False,
    }
    raw = str(address or "")
    collapsed = re.sub(r"\s+", " ", raw).strip()
    if not collapsed:
        return "", flags

    working = collapsed
    clean_name = re.sub(r"\s+", " ", str(name or "")).strip()
    if clean_name:
        prefix_re = re.compile(r"^" + re.escape(clean_name) + r"\s*,\s*", flags=re.IGNORECASE)
        for _ in range(3):
            prefix_match = prefix_re.match(working)
            if not prefix_match:
                break
            candidate = working[prefix_match.end():].lstrip(" ,")
            if not candidate:
                break
            working = candidate
            flags["prefix_stripped"] = True

    cleaned_segments: List[str] = []
    for raw_seg in working.split(","):
        seg = re.sub(r"\s+", " ", raw_seg).strip()
        if not seg or seg in {"-", "."}:
            flags["whitespace_punct_fixed"] = True
            continue
        if _EMPTY_ADMIN_TOKEN_RE.match(seg):
            flags["empty_admin_removed"] = True
            continue

        inv_match = _INVERTED_STREET_RE.match(seg)
        if inv_match:
            street = inv_match.group(1).strip()
            house_num = inv_match.group(2).strip()
            suffix = (inv_match.group(3) or "").strip().upper()
            if street and not street[-1].isdigit():
                seg = f"{house_num}{suffix} {street}"
                flags["inverted_fixed"] = True

        seg_after_street = _STREET_ABBREV_RE.sub("Đường ", seg)
        seg_after_ward = _WARD_ABBREV_RE.sub("Phường ", seg_after_street)
        if seg_after_ward != seg:
            seg = seg_after_ward
            flags["abbrev_normalized"] = True

        seg = re.sub(r"\s+", " ", seg).strip()
        if seg:
            cleaned_segments.append(seg)

    result = ", ".join(cleaned_segments).strip(" ,")
    result = re.sub(r"\s+", " ", result).strip()[:500]
    if result != raw and not any(flags.values()):
        flags["whitespace_punct_fixed"] = True
    return result, flags


def clean_place_address(name: str, address: str) -> str:
    """Return the normalized address string."""
    cleaned, _ = clean_place_address_with_stats(name, address)
    return cleaned


class Command(BaseCommand):
    help = "Deterministically clean and normalize DIADIEM.diaChi in SQLite."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Preview address changes without modifying the database (default).",
        )
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Create a SQLite backup in vivu_backend/data_staging/ and apply updates.",
        )
        parser.add_argument(
            "--samples",
            type=int,
            default=15,
            help="Number of before/after examples to print.",
        )

    def _backup_sqlite_db(self) -> Path | None:
        if connection.vendor != "sqlite":
            return None
        db_name = str(settings.DATABASES.get("default", {}).get("NAME", ""))
        if not db_name or db_name == ":memory:" or "mode=memory" in db_name:
            return None
        src = Path(db_name)
        if not src.exists():
            return None
        staging_dir = Path(settings.BASE_DIR) / "data_staging"
        staging_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        dest = staging_dir / f"vivudb_before_clean_addresses_{stamp}.sqlite3"
        shutil.copy2(src, dest)
        return dest

    def handle(self, *args, **options):
        apply_changes = bool(options["apply"])
        sample_limit = max(0, int(options["samples"]))

        if connection.vendor == "sqlite":
            with connection.cursor() as cursor:
                cursor.execute("PRAGMA busy_timeout = 15000;")

        stats = {
            "total_scanned": 0,
            "total_changed": 0,
            "prefix_stripped": 0,
            "inverted_fixed": 0,
            "empty_admin_removed": 0,
            "abbrev_normalized": 0,
            "whitespace_punct_fixed": 0,
        }
        priority_samples: List[Tuple[int, str, str, str]] = []
        other_samples: List[Tuple[int, str, str, str]] = []
        to_update: List[DiaDiem] = []

        for poi in DiaDiem.objects.only("maDiaDiem", "tenDiaDiem", "diaChi").iterator(chunk_size=2000):
            stats["total_scanned"] += 1
            raw_addr = poi.diaChi or ""
            cleaned_addr, flags = clean_place_address_with_stats(poi.tenDiaDiem or "", raw_addr)
            if cleaned_addr != raw_addr:
                stats["total_changed"] += 1
                for key, hit in flags.items():
                    if hit:
                        stats[key] += 1
                poi.diaChi = cleaned_addr
                to_update.append(poi)

                name_lower = (poi.tenDiaDiem or "").lower()
                if "bánh kem hưng phát" in name_lower or "joki enkai" in name_lower:
                    priority_samples.append((poi.pk, poi.tenDiaDiem, raw_addr, cleaned_addr))
                elif len(other_samples) < sample_limit:
                    other_samples.append((poi.pk, poi.tenDiaDiem, raw_addr, cleaned_addr))

        combined_samples = (priority_samples + other_samples)[: max(sample_limit, len(priority_samples))]
        mode_label = "APPLY" if apply_changes else "DRY-RUN"
        self.stdout.write(f"[{mode_label}] Scanned {stats['total_scanned']} POIs; affected={stats['total_changed']}")
        self.stdout.write(
            "Rule hits: "
            f"prefix_stripped={stats['prefix_stripped']}, "
            f"inverted_fixed={stats['inverted_fixed']}, "
            f"empty_admin_removed={stats['empty_admin_removed']}, "
            f"abbrev_normalized={stats['abbrev_normalized']}, "
            f"whitespace_punct_fixed={stats['whitespace_punct_fixed']}"
        )

        if combined_samples:
            self.stdout.write("--- Before / After Samples ---")
            for pk, poi_name, before, after in combined_samples:
                self.stdout.write(f"[{pk}] {poi_name}")
                self.stdout.write(f"  BEFORE: {before}")
                self.stdout.write(f"  AFTER : {after}")

        if apply_changes and to_update:
            backup_path = self._backup_sqlite_db()
            if backup_path:
                self.stdout.write(f"SQLite backup created: {backup_path}")
            with transaction.atomic():
                DiaDiem.objects.bulk_update(to_update, ["diaChi"], batch_size=1000)
            self.stdout.write(self.style.SUCCESS(f"Updated {len(to_update)} DiaDiem rows."))
        elif apply_changes:
            self.stdout.write(self.style.SUCCESS("No rows needed updating."))
