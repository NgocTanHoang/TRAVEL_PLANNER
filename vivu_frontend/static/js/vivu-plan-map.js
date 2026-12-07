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
