from __future__ import annotations

import math
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple, TypeVar

Coordinate = Tuple[float, float]
T = TypeVar("T")

EARTH_RADIUS_KM = 6371.0
DEFAULT_WALKING_SPEED_KMH = 4.5
DEFAULT_CITY_SPEED_KMH = 24.0
WALKING_THRESHOLD_KM = 1.2


def extract_coordinates(payload: Any) -> Optional[Coordinate]:
    """Extract a latitude/longitude pair from a dict-like payload."""
    if not isinstance(payload, dict):
        return None

    for key in ("coords", "coordinates"):
        coords = payload.get(key)
        if isinstance(coords, (list, tuple)) and len(coords) >= 2:
            return _coerce_coordinate(coords[0], coords[1])

    candidate_pairs = (
        (payload.get("latitude"), payload.get("longitude")),
        (payload.get("lat"), payload.get("lng")),
        (payload.get("lat"), payload.get("lon")),
        (payload.get("viDo"), payload.get("kinhDo")),
    )
    for latitude, longitude in candidate_pairs:
        coordinate = _coerce_coordinate(latitude, longitude)
        if coordinate:
            return coordinate
    return None


def haversine_km(origin: Coordinate, destination: Coordinate) -> float:
    """Return the Haversine distance between two points in kilometers."""
    lat1, lon1 = origin
    lat2, lon2 = destination

    lat1_rad, lon1_rad = math.radians(lat1), math.radians(lon1)
    lat2_rad, lon2_rad = math.radians(lat2), math.radians(lon2)
    delta_lat = lat2_rad - lat1_rad
    delta_lon = lon2_rad - lon1_rad

    haversine_term = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat1_rad) * math.cos(lat2_rad) * math.sin(delta_lon / 2) ** 2
    )
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(max(haversine_term, 0.0)))


def open_route_distance_km(
    items: Sequence[T],
    coord_getter: Optional[Callable[[T], Optional[Coordinate]]] = None,
) -> float:
    """Return the total distance of an open route."""
    if len(items) < 2:
        return 0.0

    resolve = coord_getter or _default_coord_getter
    total_distance = 0.0
    for current, following in zip(items, items[1:]):
        current_coords = resolve(current)
        next_coords = resolve(following)
        if current_coords and next_coords:
            total_distance += haversine_km(current_coords, next_coords)
    return total_distance


def two_opt_route(
    items: Sequence[T],
    coord_getter: Optional[Callable[[T], Optional[Coordinate]]] = None,
    max_passes: int = 32,
) -> List[T]:
    """Optimize an open route using the 2-opt heuristic."""
    route = list(items)
    if len(route) < 4:
        return route

    resolve = coord_getter or _default_coord_getter
    best_distance = open_route_distance_km(route, resolve)
    if best_distance <= 0:
        return route

    pass_index = 0
    improved = True
    while improved and pass_index < max_passes:
        improved = False
        pass_index += 1
        for start in range(1, len(route) - 2):
            for end in range(start + 1, len(route) - 1):
                candidate = route[:start] + list(reversed(route[start : end + 1])) + route[end + 1 :]
                candidate_distance = open_route_distance_km(candidate, resolve)
                if candidate_distance + 1e-6 < best_distance:
                    route = candidate
                    best_distance = candidate_distance
                    improved = True
        if not improved:
            break

    return route


def kmeans_cluster_points(
    points: Sequence[Coordinate],
    k: int,
    max_iterations: int = 64,
) -> List[int]:
    """Cluster coordinates into k geographically coherent groups."""
    if not points:
        return []

    cluster_count = max(1, min(k, len(points)))
    centroids = _initialize_centroids(points, cluster_count)
    labels = [0 for _ in points]

    for _ in range(max_iterations):
        new_labels = [_nearest_centroid_index(point, centroids) for point in points]
        new_labels = _rebalance_empty_clusters(points, new_labels, centroids)
        new_centroids = _recompute_centroids(points, new_labels, centroids)
        if new_labels == labels and _centroids_stable(centroids, new_centroids):
            labels = new_labels
            break
        labels = new_labels
        centroids = new_centroids

    return labels


def cluster_items_by_coordinates(
    items: Sequence[T],
    k: int,
    coord_getter: Optional[Callable[[T], Optional[Coordinate]]] = None,
) -> List[List[T]]:
    """Cluster items by coordinates while preserving empty day buckets."""
    target_clusters = max(1, k)
    resolve = coord_getter or _default_coord_getter
    prepared: List[Tuple[T, Coordinate]] = []
    for item in items:
        coords = resolve(item)
        if coords:
            prepared.append((item, coords))

    if not prepared:
        return [[] for _ in range(target_clusters)]

    labels = kmeans_cluster_points([coords for _, coords in prepared], target_clusters)
    buckets = [[] for _ in range(target_clusters)]
    for (item, _coords), label in zip(prepared, labels):
        buckets[label].append(item)
    return buckets


def estimate_transport_profile(distance_km: float) -> Dict[str, Any]:
    """Estimate a lightweight transport profile from route distance."""
    if distance_km <= 0:
        return {
            "mode": "Di bo",
            "duration_mins": 0,
            "distance_km": 0.0,
        }

    if distance_km <= WALKING_THRESHOLD_KM:
        duration_minutes = max(1, round((distance_km / DEFAULT_WALKING_SPEED_KMH) * 60))
        return {
            "mode": "Di bo",
            "duration_mins": duration_minutes,
            "distance_km": round(distance_km, 2),
        }

    duration_minutes = max(5, round((distance_km / DEFAULT_CITY_SPEED_KMH) * 60))
    return {
        "mode": "Taxi/Grab",
        "duration_mins": duration_minutes,
        "distance_km": round(distance_km, 2),
    }


def _coerce_coordinate(latitude: Any, longitude: Any) -> Optional[Coordinate]:
    try:
        if latitude is None or longitude is None:
            return None
        lat = float(latitude)
        lng = float(longitude)
        if not (math.isfinite(lat) and math.isfinite(lng)):
            return None
        if abs(lat) < 1e-6 and abs(lng) < 1e-6:
            return None
        return (lat, lng)
    except (TypeError, ValueError):
        return None


def _default_coord_getter(item: T) -> Optional[Coordinate]:
    return extract_coordinates(item)


def _initialize_centroids(points: Sequence[Coordinate], k: int) -> List[Coordinate]:
    sorted_points = sorted(points)
    centroids = [sorted_points[0]]
    while len(centroids) < k:
        next_point = max(
            sorted_points,
            key=lambda point: min(haversine_km(point, centroid) for centroid in centroids),
        )
        if next_point in centroids:
            break
        centroids.append(next_point)

    while len(centroids) < k:
        centroids.append(sorted_points[len(centroids) % len(sorted_points)])
    return centroids


def _nearest_centroid_index(point: Coordinate, centroids: Sequence[Coordinate]) -> int:
    return min(
        range(len(centroids)),
        key=lambda centroid_index: haversine_km(point, centroids[centroid_index]),
    )


def _recompute_centroids(
    points: Sequence[Coordinate],
    labels: Sequence[int],
    previous_centroids: Sequence[Coordinate],
) -> List[Coordinate]:
    centroids: List[Coordinate] = []
    cluster_total = len(previous_centroids)
    for cluster_index in range(cluster_total):
        cluster_points = [point for point, label in zip(points, labels) if label == cluster_index]
        if not cluster_points:
            centroids.append(previous_centroids[cluster_index])
            continue
        mean_latitude = sum(point[0] for point in cluster_points) / len(cluster_points)
        mean_longitude = sum(point[1] for point in cluster_points) / len(cluster_points)
        centroids.append((mean_latitude, mean_longitude))
    return centroids


def _rebalance_empty_clusters(
    points: Sequence[Coordinate],
    labels: List[int],
    centroids: Sequence[Coordinate],
) -> List[int]:
    counts = _label_counts(labels, len(centroids))
    empty_clusters = [index for index, count in enumerate(counts) if count == 0]
    if not empty_clusters:
        return labels

    adjusted_labels = list(labels)
    for empty_cluster in empty_clusters:
        donor_cluster = max(range(len(counts)), key=lambda index: counts[index])
        if counts[donor_cluster] <= 1:
            continue

        donor_indices = [index for index, label in enumerate(adjusted_labels) if label == donor_cluster]
        furthest_index = max(
            donor_indices,
            key=lambda index: haversine_km(points[index], centroids[donor_cluster]),
        )
        adjusted_labels[furthest_index] = empty_cluster
        counts[donor_cluster] -= 1
        counts[empty_cluster] += 1

    return adjusted_labels


def _label_counts(labels: Iterable[int], cluster_total: int) -> List[int]:
    counts = [0 for _ in range(cluster_total)]
    for label in labels:
        counts[label] += 1
    return counts


def _centroids_stable(previous: Sequence[Coordinate], current: Sequence[Coordinate]) -> bool:
    return all(haversine_km(before, after) <= 0.01 for before, after in zip(previous, current))
