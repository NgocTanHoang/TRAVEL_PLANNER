"""Benchmark for KNN day clustering + 2-opt TSP route optimization on real local POIs."""
from __future__ import annotations

import random
from typing import Any

from apps.places.models import DiaDiem
from evaluation.metrics import percentile_ms
from services.route_optimizer import get_route_optimization_service


def run_route_optimization_benchmark(
    *,
    num_itineraries: int = 20,
    seed: int = 42,
) -> dict[str, Any]:
    """Benchmark Unoptimized sequential order vs KNN Clustering + 2-opt TSP on 20 multi-day itineraries."""
    rng = random.Random(seed)
    optimizer = get_route_optimization_service()

    # Load active POIs with valid coordinates grouped by province
    by_province: dict[str, list[dict[str, Any]]] = {}
    qs = (
        DiaDiem.objects.filter(
            trangThai="active",
            viDo__isnull=False,
            kinhDo__isnull=False,
            viDo__gte=8.0,
            viDo__lte=24.0,
            kinhDo__gte=102.0,
            kinhDo__lte=110.5,
        )
        .select_related("maTinhThanh")
        .order_by("pk")
    )
    for poi in qs.iterator(chunk_size=1000):
        prov = poi.maTinhThanh.tenTinhThanh if poi.maTinhThanh else "Unknown"
        by_province.setdefault(prov, []).append({
            "place_id": int(poi.pk),
            "name": poi.tenDiaDiem,
            "lat": float(poi.viDo),
            "lng": float(poi.kinhDo),
        })

    # Keep provinces with at least 12 located POIs
    eligible = sorted(
        [(prov, items) for prov, items in by_province.items() if len(items) >= 12],
        key=lambda x: (-len(x[1]), x[0]),
    )
    if not eligible:
        return {
            "sample_itineraries": 0,
            "total_days_evaluated": 0,
            "unoptimized_avg_daily_distance_km": 0.0,
            "optimized_avg_daily_distance_km": 0.0,
            "total_distance_before_km": 0.0,
            "total_distance_after_km": 0.0,
            "distance_reduction_pct": 0.0,
            "avg_optimization_ms": 0.0,
            "p95_optimization_ms": 0.0,
            "samples": [],
        }

    total_before = 0.0
    total_after = 0.0
    total_days = 0
    latencies_ms: list[float] = []
    samples: list[dict[str, Any]] = []

    for idx in range(num_itineraries):
        prov_name, pool = eligible[idx % len(eligible)]
        num_days = 2 + (idx % 3)  # 2, 3, or 4 days
        pois_per_day = 4 + (idx % 3)  # 4, 5, or 6 POIs/day
        sample_size = min(len(pool), num_days * pois_per_day)

        chosen = rng.sample(pool, sample_size)
        rng.shuffle(chosen)

        res = optimizer.optimize_multi_day_itinerary(chosen, num_days=num_days)
        total_before += res.distance_before_km
        total_after += res.distance_after_km
        total_days += num_days
        latencies_ms.append(res.optimization_ms)

        if len(samples) < 5:
            samples.append({
                "province": prov_name,
                "days": num_days,
                "poi_count": len(chosen),
                "distance_before_km": res.distance_before_km,
                "distance_after_km": res.distance_after_km,
                "distance_saved_pct": res.distance_saved_pct,
                "optimization_ms": res.optimization_ms,
            })

    reduction_pct = (100.0 * (total_before - total_after) / total_before) if total_before > 0 else 0.0
    avg_before_day = (total_before / total_days) if total_days else 0.0
    avg_after_day = (total_after / total_days) if total_days else 0.0
    avg_ms = (sum(latencies_ms) / len(latencies_ms)) if latencies_ms else 0.0

    return {
        "sample_itineraries": num_itineraries,
        "total_days_evaluated": total_days,
        "unoptimized_avg_daily_distance_km": round(avg_before_day, 2),
        "optimized_avg_daily_distance_km": round(avg_after_day, 2),
        "total_distance_before_km": round(total_before, 2),
        "total_distance_after_km": round(total_after, 2),
        "distance_reduction_pct": round(reduction_pct, 2),
        "avg_optimization_ms": round(avg_ms, 2),
        "p95_optimization_ms": round(percentile_ms(latencies_ms, 95.0), 2),
        "samples": samples,
    }
