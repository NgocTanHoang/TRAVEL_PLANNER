"""Consolidated spatial clustering (KNN/K-Means) and 2-opt TSP route optimization service."""
from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional, Sequence

from agents.utils.spatial_routing import (
    Coordinate,
    estimate_transport_profile,
    extract_coordinates,
    haversine_km,
    kmeans_cluster_points,
    open_route_distance_km,
)

# Max distance (km) to allow moving an outlier stop from an over-full cluster to an under-filled one.
# Keeps distinct cities (e.g., Hanoi vs Can Tho) separated while balancing intra-city days.
_LOCAL_REBALANCE_MAX_KM = 45.0


@dataclass(slots=True)
class DayRouteOptimizationResult:
    ordered_pois: list[Any]
    distance_before_km: float
    distance_after_km: float
    distance_saved_km: float
    distance_saved_pct: float
    optimization_ms: float


@dataclass(slots=True)
class ItineraryOptimizationResult:
    days: list[DayRouteOptimizationResult]
    distance_before_km: float
    distance_after_km: float
    distance_saved_km: float
    distance_saved_pct: float
    optimization_ms: float


def _is_inactive_poi(poi: Any) -> bool:
    if isinstance(poi, dict):
        status = poi.get("trangThai") or poi.get("status")
        return isinstance(status, str) and status.strip().lower() == "inactive"
    status = getattr(poi, "trangThai", None)
    return isinstance(status, str) and status.strip().lower() == "inactive"


def _route_distance_with_start(
    items: Sequence[Any],
    coord_getter: Callable[[Any], Optional[Coordinate]],
    start_coord: Optional[Coordinate] = None,
) -> float:
    if not items:
        return 0.0
    total = open_route_distance_km(items, coord_getter)
    if start_coord is not None:
        first_coord = coord_getter(items[0])
        if first_coord is not None:
            total += haversine_km(start_coord, first_coord)
    return total


class RouteOptimizationService:
    """Deterministic KNN/K-Means day clustering and 2-opt TSP route optimizer."""

    def cluster_pois_by_days(
        self,
        pois: Sequence[Any],
        num_days: int,
        anchor_coord: Optional[Coordinate] = None,
        coord_getter: Optional[Callable[[Any], Optional[Coordinate]]] = None,
    ) -> list[list[Any]]:
        """Group candidate POIs into `num_days` geographically compact, balanced daily clusters."""
        target_days = max(1, int(num_days or 1))
        items = list(pois)
        if not items:
            return [[] for _ in range(target_days)]
        if target_days == 1:
            return [items]

        resolve = coord_getter or extract_coordinates
        located: list[tuple[Any, Coordinate]] = []
        unlocated: list[Any] = []
        for poi in items:
            if _is_inactive_poi(poi):
                continue
            coord = resolve(poi)
            if coord is not None:
                located.append((poi, coord))
            else:
                unlocated.append(poi)

        buckets: list[list[tuple[Any, Coordinate]]] = [[] for _ in range(target_days)]
        if located:
            points = [coord for _, coord in located]
            labels = kmeans_cluster_points(points, k=target_days)
            for (poi, coord), label in zip(located, labels):
                buckets[label].append((poi, coord))

            # Gentle intra-city load balancing if any cluster is skewed
            ideal_max = math.ceil(len(located) / target_days) + 1
            for _ in range(len(located)):
                sizes = [len(b) for b in buckets]
                max_idx = max(range(target_days), key=lambda idx: sizes[idx])
                min_idx = min(range(target_days), key=lambda idx: sizes[idx])
                if sizes[max_idx] <= ideal_max or sizes[min_idx] >= sizes[max_idx] - 1:
                    break
                if not buckets[max_idx]:
                    break
                if buckets[min_idx]:
                    target_center = (
                        sum(c[0] for _, c in buckets[min_idx]) / len(buckets[min_idx]),
                        sum(c[1] for _, c in buckets[min_idx]) / len(buckets[min_idx]),
                    )
                    best_pos = min(
                        range(len(buckets[max_idx])),
                        key=lambda i: haversine_km(buckets[max_idx][i][1], target_center),
                    )
                    transfer_dist = haversine_km(buckets[max_idx][best_pos][1], target_center)
                    if transfer_dist > _LOCAL_REBALANCE_MAX_KM:
                        break
                    moved = buckets[max_idx].pop(best_pos)
                else:
                    moved = buckets[max_idx].pop()
                buckets[min_idx].append(moved)

        # Deterministic ordering of day clusters
        def _cluster_sort_key(bucket: list[tuple[Any, Coordinate]]) -> tuple[int, float, float]:
            if not bucket:
                return (1, 0.0, 0.0)
            c_lat = sum(c[0] for _, c in bucket) / len(bucket)
            c_lng = sum(c[1] for _, c in bucket) / len(bucket)
            if anchor_coord is not None:
                return (0, haversine_km(anchor_coord, (c_lat, c_lng)), c_lat)
            return (0, c_lat, c_lng)

        buckets.sort(key=_cluster_sort_key)
        day_lists: list[list[Any]] = [[poi for poi, _ in b] for b in buckets]

        # Append unlocated POIs round-robin to the smallest day buckets
        for poi in unlocated:
            smallest_idx = min(range(target_days), key=lambda idx: len(day_lists[idx]))
            day_lists[smallest_idx].append(poi)

        return day_lists

    def optimize_day_route_2opt(
        self,
        day_pois: Sequence[Any],
        start_coord: Optional[Coordinate] = None,
        coord_getter: Optional[Callable[[Any], Optional[Coordinate]]] = None,
        max_passes: int = 64,
    ) -> DayRouteOptimizationResult:
        """Minimize open-path Haversine travel distance for a day's POIs via 2-opt TSP."""
        t0 = time.perf_counter()
        resolve = coord_getter or extract_coordinates

        located: list[Any] = []
        unlocated: list[Any] = []
        for poi in day_pois:
            if _is_inactive_poi(poi):
                continue
            if resolve(poi) is not None:
                located.append(poi)
            else:
                unlocated.append(poi)

        dist_before = _route_distance_with_start(located, resolve, start_coord)
        if len(located) < 3 or dist_before <= 0.0:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return DayRouteOptimizationResult(
                ordered_pois=located + unlocated,
                distance_before_km=round(dist_before, 3),
                distance_after_km=round(dist_before, 3),
                distance_saved_km=0.0,
                distance_saved_pct=0.0,
                optimization_ms=round(elapsed_ms, 3),
            )

        route = list(located)
        best_dist = dist_before
        n = len(route)

        for _ in range(max_passes):
            improved = False
            for start in range(0, n - 1):
                for end in range(start + 1, n):
                    candidate = route[:start] + list(reversed(route[start : end + 1])) + route[end + 1 :]
                    cand_dist = _route_distance_with_start(candidate, resolve, start_coord)
                    if cand_dist + 1e-6 < best_dist:
                        route = candidate
                        best_dist = cand_dist
                        improved = True
            if not improved:
                break

        saved_km = max(0.0, dist_before - best_dist)
        saved_pct = (100.0 * saved_km / dist_before) if dist_before > 0 else 0.0
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        return DayRouteOptimizationResult(
            ordered_pois=route + unlocated,
            distance_before_km=round(dist_before, 3),
            distance_after_km=round(best_dist, 3),
            distance_saved_km=round(saved_km, 3),
            distance_saved_pct=round(saved_pct, 2),
            optimization_ms=round(elapsed_ms, 3),
        )

    def optimize_multi_day_itinerary(
        self,
        pois: Sequence[Any],
        num_days: int,
        anchor_coord: Optional[Coordinate] = None,
        coord_getter: Optional[Callable[[Any], Optional[Coordinate]]] = None,
    ) -> ItineraryOptimizationResult:
        """Compare unoptimized sequential split vs KNN clustering + 2-opt TSP across days."""
        t0 = time.perf_counter()
        target_days = max(1, int(num_days or 1))
        resolve = coord_getter or extract_coordinates
        items = list(pois)

        # Unoptimized baseline: naive sequential chunking across days
        chunk_size = max(1, math.ceil(len(items) / target_days)) if items else 1
        naive_days = [items[i * chunk_size : (i + 1) * chunk_size] for i in range(target_days)]
        dist_before_total = sum(
            _route_distance_with_start(
                [p for p in day if resolve(p) is not None],
                resolve,
                anchor_coord,
            )
            for day in naive_days
        )

        clustered_days = self.cluster_pois_by_days(
            items,
            num_days=target_days,
            anchor_coord=anchor_coord,
            coord_getter=resolve,
        )
        day_results = [
            self.optimize_day_route_2opt(day, start_coord=anchor_coord, coord_getter=resolve)
            for day in clustered_days
        ]

        dist_after_total = sum(d.distance_after_km for d in day_results)
        saved_km = max(0.0, dist_before_total - dist_after_total)
        saved_pct = (100.0 * saved_km / dist_before_total) if dist_before_total > 0 else 0.0
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        return ItineraryOptimizationResult(
            days=day_results,
            distance_before_km=round(dist_before_total, 3),
            distance_after_km=round(dist_after_total, 3),
            distance_saved_km=round(saved_km, 3),
            distance_saved_pct=round(saved_pct, 2),
            optimization_ms=round(elapsed_ms, 3),
        )


_opt_lock = threading.Lock()
_opt_singleton: Optional[RouteOptimizationService] = None


def get_route_optimization_service() -> RouteOptimizationService:
    """Return process-wide Singleton RouteOptimizationService."""
    global _opt_singleton
    if _opt_singleton is None:
        with _opt_lock:
            if _opt_singleton is None:
                _opt_singleton = RouteOptimizationService()
    return _opt_singleton
