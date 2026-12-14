"""Shared POI image resolution and category placeholder helpers."""
from __future__ import annotations

from typing import Dict, Iterable

from apps.places.models import HinhAnhDiaDiem

CATEGORY_PLACEHOLDERS: Dict[str, str] = {
    'dia_danh': '/static/img/vivu-halong.jpg',
    'giai_tri': '/static/img/vivu-hoian.jpg',
    'khach_san': '/static/img/vivu-sapa.jpg',
    'nha_hang': '/static/img/placeholders/nha_hang.svg',
    'mua_sam': '/static/img/placeholders/mua_sam.svg',
    'khac': '/static/img/vivu-hoian.jpg',
}

_LABEL_TO_CODE: Dict[str, str] = {
    'địa danh': 'dia_danh',
    'danh lam thắng cảnh': 'dia_danh',
    'giải trí': 'giai_tri',
    'khu vui chơi': 'giai_tri',
    'khách sạn': 'khach_san',
    'nhà hàng': 'nha_hang',
    'mua sắm': 'mua_sam',
    'khác': 'khac',
}


def is_valid_image_url(url: object) -> bool:
    """Return True when url is a usable http(s) or local static image path."""
    if not isinstance(url, str):
        return False
    cleaned = url.strip()
    return cleaned.startswith(('https://', 'http://', '/static/'))


def get_category_placeholder(category_code_or_label: str = '') -> str:
    """Resolve a deterministic local placeholder image for a POI category."""
    raw = str(category_code_or_label or '').strip()
    if raw in CATEGORY_PLACEHOLDERS:
        return CATEGORY_PLACEHOLDERS[raw]
    mapped = _LABEL_TO_CODE.get(raw.lower(), 'khac')
    return CATEGORY_PLACEHOLDERS.get(mapped, CATEGORY_PLACEHOLDERS['khac'])


def get_place_image_map(place_ids: Iterable[int]) -> Dict[int, str]:
    """Batch-load the primary/newest valid image URL per DiaDiem ID."""
    ids = [int(pid) for pid in place_ids if pid is not None]
    if not ids:
        return {}
    rows = (
        HinhAnhDiaDiem.objects
        .filter(maDiaDiem_id__in=ids)
        .order_by('maDiaDiem_id', '-laChinh', '-ngayTao')
        .values_list('maDiaDiem_id', 'urlHinhAnh')
    )
    resolved: Dict[int, str] = {}
    for place_id, url in rows:
        if place_id not in resolved and is_valid_image_url(url):
            resolved[place_id] = url.strip()
    return resolved
