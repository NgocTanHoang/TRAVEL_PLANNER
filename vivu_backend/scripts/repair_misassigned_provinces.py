#!/usr/bin/env python3
"""
Selective repair for DIADIEM records assigned to Đồng Nai whose explicit address
and coordinates unambiguously belong to Thành phố Hồ Chí Minh (e.g., maDiaDiem=31017).
"""
import argparse
import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "vivu_core.settings")
os.environ.setdefault("DATABASE_ENGINE", "django.db.backends.sqlite3")
os.environ.setdefault("SQLITE_DB_PATH", str(BASE_DIR / "vivudb.sqlite3"))

import django

django.setup()

from django.db import transaction
from apps.places.models import DiaDiem, TinhThanh
from services.admin_normalization import (
    UNITS_BY_CODE,
    coord_in_unit_bbox,
    extract_provinces_from_address,
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Apply province reassignments to SQLite.")
    args = parser.parse_args()

    hcmc_unit = UNITS_BY_CODE["79"]
    dn_provinces = list(TinhThanh.objects.filter(tenTinhThanh__icontains="Đồng Nai"))
    hcmc_province = TinhThanh.objects.filter(tenTinhThanh="Thành phố Hồ Chí Minh").first()
    if not hcmc_province or not dn_provinces:
        print("Missing canonical TinhThanh rows for HCMC or Đồng Nai.")
        return

    candidates = DiaDiem.objects.filter(
        maTinhThanh__in=dn_provinces,
        viDo__isnull=False,
        kinhDo__isnull=False,
    ).exclude(diaChi__isnull=True).exclude(diaChi="")

    to_fix = []
    for poi in candidates.iterator():
        addr_hits = extract_provinces_from_address(poi.diaChi)
        addr_codes = {code for _, code, _ in addr_hits}
        if addr_codes == {"79"} and coord_in_unit_bbox(float(poi.viDo), float(poi.kinhDo), hcmc_unit, tolerance=0.02):
            to_fix.append(poi.pk)

    print(f"Found {len(to_fix)} Đồng Nai -> Thành phố Hồ Chí Minh misassigned POIs (includes 31017: {31017 in to_fix})")
    if args.apply and to_fix:
        with transaction.atomic():
            updated = DiaDiem.objects.filter(pk__in=to_fix).update(maTinhThanh=hcmc_province)
        print(f"Updated {updated} POIs to {hcmc_province.tenTinhThanh}.")


if __name__ == "__main__":
    main()
