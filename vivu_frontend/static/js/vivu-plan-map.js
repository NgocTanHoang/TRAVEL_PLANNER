let resultMap;
window.vivuShowPlanRoute = async (container, itinerary) => {
    if (resultMap) { resultMap.remove(); resultMap = null; }
    const days = itinerary?.daily_itinerary || [];
    if (!container || !days.length || typeof L === 'undefined') return;
    const section = document.createElement('section');
    section.className = 'vivu-panel vivu-stack';
    const heading = document.createElement('h2');
    heading.textContent = 'Lộ trình theo ngày';
    const holder = document.createElement('div');
    holder.className = 'vivu-map';
    section.append(heading, holder);
    container.prepend(section);
    const map = L.map(holder).setView([16.1,107.8],5);
    resultMap = map;
    window.vivuTiles(map);
    const bounds = [];
    const colors = ['#2ea879','#668be3','#d99346','#c278cc'];
    const places = new Map();
    const resolvePoint = async stop => {
        const embedded = [stop.lat ?? stop.latitude ?? stop.viDo, stop.lng ?? stop.longitude ?? stop.kinhDo];
        if (embedded.every(value => value != null && Number.isFinite(Number(value)))) return embedded.map(Number);
        const id = String(stop.place_id || '');
        if (!/^\d+$/.test(id)) return null;
        if (!places.has(id)) places.set(id, fetch('/api/v1/places/' + id + '/')
            .then(response => response.ok ? response.json() : null)
            .then(place => place?.viDo != null && place?.kinhDo != null ? [place.viDo,place.kinhDo] : null)
            .catch(() => null));
        return places.get(id);
    };
    const indexed = await Promise.all(days.map(async day => Promise.all((day.timeline || []).map(resolvePoint))));
    if (resultMap !== map || !holder.isConnected) return;
    indexed.forEach((points, day) => {
        const color = colors[day % colors.length];
        points.forEach((point, index) => {
            if (!point) return;
            const stop = days[day].timeline[index];
            const hint = document.createElement('span');
            const travel = stop.transport_to_next || {};
            hint.textContent = 'Ngày ' + (day + 1) + ' · ' + (stop.activity_name || stop.name || '') +
                (travel.duration_mins ? ' · ' + travel.duration_mins + ' phút đến điểm tiếp theo' : '');
            L.marker(point, {icon:L.divIcon({className:'vivu-map-number',html:String(index+1),iconSize:[26,26]})})
                .bindTooltip(hint).addTo(map);
            bounds.push(point);
            if (index > 0 && points[index-1]) L.polyline([points[index-1],point], {color}).addTo(map);
        });
    });
    if (bounds.length) map.fitBounds(bounds,{padding:[30,30],maxZoom:13});
    else heading.textContent = 'Chưa có tọa độ cho lộ trình này';
};

const dayMaps = new Map();

window.vivuShowDayRoute = async (holder, dayPlan, dayIndex = 0) => {
    if (!holder || !dayPlan || typeof L === 'undefined') return;
    const prev = dayMaps.get(holder.id);
    if (prev) { prev.remove(); dayMaps.delete(holder.id); }

    const timeline = Array.isArray(dayPlan.timeline) ? dayPlan.timeline : [];
    const map = L.map(holder).setView([16.1, 107.8], 6);
    dayMaps.set(holder.id, map);
    window.vivuTiles?.(map);

    const resolveStop = async (stop) => {
        const embedded = [stop.lat ?? stop.latitude ?? stop.viDo, stop.lng ?? stop.longitude ?? stop.kinhDo];
        if (embedded.every(v => v != null && Number.isFinite(Number(v)))) return embedded.map(Number);
        const id = String(stop.place_id || '');
        if (!/^\d+$/.test(id)) return null;
        try {
            const resp = await fetch('/api/v1/places/' + id + '/');
            if (!resp.ok) return null;
            const place = await resp.json();
            return (place?.viDo != null && place?.kinhDo != null) ? [Number(place.viDo), Number(place.kinhDo)] : null;
        } catch {
            return null;
        }
    };

    const points = await Promise.all(timeline.map(resolveStop));
    if (dayMaps.get(holder.id) !== map || !holder.isConnected) return;

    const bounds = [];
    const colors = ['#249E96', '#3B82F6', '#D97706', '#8B5CF6'];
    const color = colors[dayIndex % colors.length];
    let markerNum = 0;

    points.forEach((pt, idx) => {
        if (!pt) return;
        markerNum += 1;
        const stop = timeline[idx];
        const travel = stop.transport_to_next || {};
        const label = (stop.activity_name || stop.name || 'Điểm dừng') +
            (travel.duration_mins ? ` · ${travel.duration_mins} phút tới điểm tiếp` : '');
        L.marker(pt, {
            icon: L.divIcon({
                className: 'vivu-map-number',
                html: String(markerNum),
                iconSize: [24, 24],
            }),
        }).bindTooltip(label).addTo(map);
        bounds.push(pt);
        if (idx > 0 && points[idx - 1]) {
            L.polyline([points[idx - 1], pt], { color, weight: 3, opacity: 0.85 }).addTo(map);
        }
    });

    if (bounds.length) {
        map.fitBounds(bounds, { padding: [24, 24], maxZoom: 14 });
    }
    requestAnimationFrame(() => map.invalidateSize());
};

window.vivuInvalidateDayMap = (dayId) => {
    const dayBody = document.getElementById(dayId);
    if (!dayBody) return;
    const holder = dayBody.querySelector('.vivu-day-map');
    if (!holder) return;
    const map = dayMaps.get(holder.id);
    if (map) {
        requestAnimationFrame(() => map.invalidateSize());
    }
};

let step4SyncMap = null;
let step4SyncHolder = null;
let step4SyncLayerGroup = null;
const step4PlaceCache = new Map();

function haversineKmJs(p1, p2) {
    const toRad = (deg) => (deg * Math.PI) / 180;
    const R = 6371;
    const dLat = toRad(p2[0] - p1[0]);
    const dLon = toRad(p2[1] - p1[1]);
    const a =
        Math.sin(dLat / 2) * Math.sin(dLat / 2) +
        Math.cos(toRad(p1[0])) * Math.cos(toRad(p2[0])) *
        Math.sin(dLon / 2) * Math.sin(dLon / 2);
    return R * (2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a)));
}

window.vivuSyncStep4DayMap = async (holder, dayPlan, dayIndex = 0, onMetrics = null) => {
    if (!holder || !dayPlan) return null;
    const timeline = Array.isArray(dayPlan.timeline) && dayPlan.timeline.length
        ? dayPlan.timeline
        : (Array.isArray(dayPlan.activities) ? dayPlan.activities : []);

    if (typeof L === 'undefined') {
        if (typeof onMetrics === 'function') {
            onMetrics({ stopCount: timeline.length, mappedCount: 0, totalDistanceKm: 0, totalTravelMins: 0 });
        }
        return null;
    }

    if (!step4SyncMap || step4SyncHolder !== holder || !holder.isConnected) {
        if (step4SyncMap) {
            try { step4SyncMap.remove(); } catch {}
        }
        step4SyncMap = L.map(holder).setView([16.1, 107.8], 6);
        step4SyncHolder = holder;
        window.vivuTiles?.(step4SyncMap);
        step4SyncLayerGroup = L.layerGroup().addTo(step4SyncMap);
    }

    step4SyncLayerGroup.clearLayers();

    const resolveStopPoint = async (stop) => {
        if (!stop || typeof stop !== 'object') return null;
        const embedded = [
            stop.lat ?? stop.latitude ?? stop.viDo,
            stop.lng ?? stop.longitude ?? stop.kinhDo,
        ];
        if (embedded.every((v) => v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v)))) {
            return [Number(embedded[0]), Number(embedded[1])];
        }
        const id = String(stop.place_id || stop.maDiaDiem || '');
        if (!/^\d+$/.test(id)) return null;
        if (!step4PlaceCache.has(id)) {
            step4PlaceCache.set(
                id,
                fetch('/api/v1/places/' + id + '/')
                    .then((resp) => (resp.ok ? resp.json() : null))
                    .then((place) => (
                        place?.viDo != null && place?.kinhDo != null
                            ? [Number(place.viDo), Number(place.kinhDo)]
                            : null
                    ))
                    .catch(() => null)
            );
        }
        return step4PlaceCache.get(id);
    };

    const points = await Promise.all(timeline.map(resolveStopPoint));
    if (!step4SyncMap || step4SyncHolder !== holder || !holder.isConnected) return null;

    step4SyncLayerGroup.clearLayers();
    const bounds = [];
    const mappedCoords = [];
    let markerNum = 0;
    let totalDistanceKm = 0;
    let totalTravelMins = 0;

    points.forEach((pt, idx) => {
        const stop = timeline[idx] || {};
        const travel = stop.transport_to_next || {};
        if (Number.isFinite(Number(travel.distance_km))) {
            totalDistanceKm += Math.max(0, Number(travel.distance_km));
        }
        if (Number.isFinite(Number(travel.duration_mins))) {
            totalTravelMins += Math.max(0, Number(travel.duration_mins));
        }
        if (!pt) return;
        markerNum += 1;
        const label = (stop.activity_name || stop.name || 'Điểm dừng') +
            (travel.duration_mins ? ` · ${travel.duration_mins} phút tới điểm tiếp` : '');
        L.marker(pt, {
            icon: L.divIcon({
                className: 'vivu-map-number',
                html: String(markerNum),
                iconSize: [26, 26],
            }),
        }).bindTooltip(label).addTo(step4SyncLayerGroup);
        bounds.push(pt);
        mappedCoords.push(pt);
    });

    if (mappedCoords.length > 1) {
        L.polyline(mappedCoords, { color: '#1B7F79', weight: 3, opacity: 0.9 }).addTo(step4SyncLayerGroup);
        if (totalDistanceKm === 0) {
            for (let i = 0; i < mappedCoords.length - 1; i += 1) {
                const segKm = haversineKmJs(mappedCoords[i], mappedCoords[i + 1]) * 1.3;
                totalDistanceKm += segKm;
                totalTravelMins += Math.max(5, Math.round((segKm / 28) * 60));
            }
        }
    }

    if (bounds.length) {
        step4SyncMap.fitBounds(bounds, { padding: [28, 28], maxZoom: 14 });
    } else {
        step4SyncMap.setView([16.1, 107.8], 6);
    }
    requestAnimationFrame(() => step4SyncMap?.invalidateSize());

    const metrics = {
        stopCount: timeline.length,
        mappedCount: mappedCoords.length,
        totalDistanceKm: Math.round(totalDistanceKm * 10) / 10,
        totalTravelMins: Math.round(totalTravelMins),
    };
    if (typeof onMetrics === 'function') {
        onMetrics(metrics);
    }
    return { points, metrics };
};

let tripDetailMap = null;
let tripDetailHolder = null;
let tripDetailLayerGroup = null;

window.vivuSyncTripDetailMap = async (holder, daysList, dayFilter = 'all', onMetrics = null) => {
    if (!holder || !Array.isArray(daysList)) return null;

    const selectedDays = dayFilter === 'all'
        ? daysList
        : daysList.filter((d, idx) => String(d?.index ?? idx) === String(dayFilter));

    const combinedStops = [];
    selectedDays.forEach((d, idx) => {
        const dayNum = d?.day || (idx + 1);
        const tl = Array.isArray(d?.timeline) ? d.timeline : [];
        tl.forEach((stop) => {
            combinedStops.push({ ...stop, _dayNum: dayNum });
        });
    });

    if (typeof L === 'undefined') {
        if (typeof onMetrics === 'function') {
            onMetrics({ stopCount: combinedStops.length, mappedCount: 0, totalDistanceKm: 0, totalTravelMins: 0 });
        }
        return null;
    }

    if (!tripDetailMap || tripDetailHolder !== holder || !holder.isConnected) {
        if (tripDetailMap) {
            try { tripDetailMap.remove(); } catch {}
        }
        tripDetailMap = L.map(holder).setView([16.1, 107.8], 6);
        tripDetailHolder = holder;
        window.vivuTiles?.(tripDetailMap);
        tripDetailLayerGroup = L.layerGroup().addTo(tripDetailMap);
    }

    tripDetailLayerGroup.clearLayers();
    const bounds = [];
    const byDayCoords = new Map();
    const dayColors = ['#1B7F79', '#3B82F6', '#D97706', '#8B5CF6'];
    let markerNum = 0;
    let totalDistanceKm = 0;
    let totalTravelMins = 0;

    combinedStops.forEach((stop) => {
        const lat = Number(stop.lat ?? stop.latitude ?? stop.viDo);
        const lng = Number(stop.lng ?? stop.longitude ?? stop.kinhDo);
        if (!Number.isFinite(lat) || !Number.isFinite(lng)) return;

        markerNum += 1;
        const pt = [lat, lng];
        const dayNum = stop._dayNum || 1;
        if (!byDayCoords.has(dayNum)) byDayCoords.set(dayNum, []);
        byDayCoords.get(dayNum).push(pt);
        bounds.push(pt);

        const travel = stop.transport_to_next || {};
        if (Number.isFinite(Number(travel.distance_km))) {
            totalDistanceKm += Math.max(0, Number(travel.distance_km));
        }
        if (Number.isFinite(Number(travel.duration_mins))) {
            totalTravelMins += Math.max(0, Number(travel.duration_mins));
        }

        const label = `Ngày ${dayNum} · ${stop.name || 'Điểm dừng'}` +
            (stop.time_window ? ` (${stop.time_window})` : '');
        L.marker(pt, {
            icon: L.divIcon({
                className: 'vivu-map-number',
                html: String(markerNum),
                iconSize: [26, 26],
            }),
        }).bindTooltip(label).addTo(tripDetailLayerGroup);
    });

    byDayCoords.forEach((pts, dayNum) => {
        if (pts.length < 2) return;
        const color = dayColors[(Number(dayNum) - 1) % dayColors.length];
        L.polyline(pts, { color, weight: 3, opacity: 0.88 }).addTo(tripDetailLayerGroup);
        if (totalDistanceKm === 0) {
            for (let i = 0; i < pts.length - 1; i += 1) {
                const segKm = haversineKmJs(pts[i], pts[i + 1]) * 1.3;
                totalDistanceKm += segKm;
                totalTravelMins += Math.max(5, Math.round((segKm / 28) * 60));
            }
        }
    });

    if (bounds.length) {
        tripDetailMap.fitBounds(bounds, { padding: [28, 28], maxZoom: 14 });
    } else {
        tripDetailMap.setView([16.1, 107.8], 6);
    }
    requestAnimationFrame(() => tripDetailMap?.invalidateSize());

    const metrics = {
        stopCount: combinedStops.length,
        mappedCount: markerNum,
        totalDistanceKm: Math.round(totalDistanceKm * 10) / 10,
        totalTravelMins: Math.round(totalTravelMins),
    };
    if (typeof onMetrics === 'function') {
        onMetrics(metrics);
    }
    return { metrics };
};
