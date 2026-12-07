(() => {
    const form = document.querySelector('#manual-trip');
    const target = document.querySelector('#manual-days');
    const initial = JSON.parse(document.querySelector('#manual-initial').textContent);
    const money = new Intl.NumberFormat('vi-VN');
    const colors = ['#2ea879', '#668be3', '#d99346', '#c278cc'];
    const days = (initial.daily_itinerary || []).map(day => (day.timeline || []).map(stop => ({
        ...stop, name: stop.name || stop.activity_name || stop.activity || stop.title || '',
        lat: stop.lat ?? stop.latitude ?? stop.viDo, lng: stop.lng ?? stop.longitude ?? stop.kinhDo,
    })));
    if (!days.length) days.push([]);
    const place = document.querySelector('#manual-place');
    if (place) days[0].push({...place.dataset, place_id: place.dataset.id});
    const map = typeof L === 'undefined' ? null : L.map('manual-map').setView([16.1, 107.8], 5);
    const routes = map ? L.layerGroup().addTo(map) : null;
    if (map) window.vivuTiles(map);
    let dragged;
    const cost = stops => stops.reduce((sum, stop) => sum + (Number(stop.cost) || 0), 0);
    function totals() {
        target.querySelectorAll('[data-day-total]').forEach(el => el.textContent = 'Chi phí ngày: ' + money.format(cost(days[+el.dataset.dayTotal])) + ' ₫');
        document.querySelector('#manual-total').textContent = 'Tổng ước tính: ' + money.format(days.reduce((sum, day) => sum + cost(day), 0)) + ' ₫';
    }
    function redrawMap() {
        if (!map) return;
        routes.clearLayers();
        const bounds = [];
        days.forEach((stops, index) => {
            const line = [];
            stops.forEach((stop, i) => {
                if (stop.lat == null || stop.lng == null || stop.lat === '' || stop.lng === '') return;
                const point = [Number(stop.lat), Number(stop.lng)];
                if (!point.every(Number.isFinite) || Math.abs(point[0]) > 90 || Math.abs(point[1]) > 180) return;
                const marker = L.marker(point, {icon: L.divIcon({className:'vivu-map-number', html:String(i + 1), iconSize:[26,26]})}).addTo(routes);
                const hint = document.createElement('span');
                hint.textContent = 'Ngày ' + (index + 1) + ' · ' + stop.name;
                marker.bindTooltip(hint);
                line.push(point);
                bounds.push(point);
            });
            if (line.length > 1) L.polyline(line, {color:colors[index % colors.length]}).addTo(routes);
        });
        if (bounds.length) map.fitBounds(bounds, {padding:[24,24], maxZoom:13});
    }
    function move(from, row, to, index) {
        const [stop] = days[from].splice(row, 1);
        if (stop) days[to].splice(index, 0, stop);
        render();
    }
    function button(label, click) {
        const control = document.createElement('button');
        control.type = 'button';
        control.textContent = label;
        control.addEventListener('click', click);
        return control;
    }
    function input(stop, key, title, type) {
        const label = document.createElement('label');
        label.textContent = title;
        const field = document.createElement('input');
        field.type = type;
        field.value = stop[key] ?? '';
        if (type === 'number') field.step = 'any';
        if (key === 'cost') { field.min = '0'; field.step = '1'; }
        field.addEventListener('input', () => { stop[key] = field.value; totals(); });
        if (key === 'lat' || key === 'lng' || key === 'name') field.addEventListener('change', redrawMap);
        label.append(field);
        return label;
    }
    function render() {
        target.replaceChildren();
        days.forEach((stops, day) => {
            const section = document.createElement('section');
            section.className = 'vivu-panel vivu-stack';
            const title = document.createElement('h2');
            title.textContent = 'Ngày ' + (day + 1);
            section.append(title);
            section.addEventListener('dragover', event => event.preventDefault());
            section.addEventListener('drop', event => {
                event.preventDefault();
                if (!dragged) return;
                const row = event.target.closest('[data-stop-index]');
                let index = row ? Number(row.dataset.stopIndex) : stops.length;
                if (dragged.day === day && index > dragged.row) index--;
                move(dragged.day, dragged.row, day, index);
                dragged = null;
            });
            stops.forEach((stop, row) => {
                const item = document.createElement('div');
                item.className = 'vivu-panel vivu-stack';
                item.dataset.stopIndex = row;
                const handle = button('Kéo điểm dừng', () => {});
                handle.draggable = true;
                handle.addEventListener('dragstart', event => {
                    dragged = {day, row};
                    event.dataTransfer.setData('text/plain', stop.name);
                });
                handle.addEventListener('dragend', () => { dragged = null; });
                item.append(handle, input(stop, 'name', 'Điểm dừng', 'text'), input(stop, 'cost', 'Chi phí (₫)', 'number'));
                const options = document.createElement('details');
                const summary = document.createElement('summary');
                summary.textContent = 'Tọa độ và thời gian';
                options.append(summary, input(stop, 'lat', 'Vĩ độ', 'number'), input(stop, 'lng', 'Kinh độ', 'number'), input(stop,'time_start','Giờ bắt đầu','time'));
                item.append(options);
                if (row > 0) item.append(button('Lên', () => move(day,row,day,row-1)));
                if (row < stops.length - 1) item.append(button('Xuống', () => move(day,row,day,row+1)));
                if (day > 0) item.append(button('Chuyển ngày trước', () => move(day,row,day-1,days[day-1].length)));
                if (day < days.length - 1) item.append(button('Chuyển ngày sau', () => move(day,row,day+1,days[day+1].length)));
                item.append(button('Bỏ điểm dừng', () => { stops.splice(row,1); render(); }));
                section.append(item);
            });
            const total = document.createElement('p');
            total.dataset.dayTotal = day;
            section.append(total, button('Thêm điểm dừng', () => { stops.push({name:'', cost:0}); render(); }));
            if (days.length > 1 && !stops.length) section.append(button('Bỏ ngày trống', () => { days.splice(day,1); render(); }));
            target.append(section);
        });
        totals();
        redrawMap();
    }
    document.querySelector('#add-day').addEventListener('click', () => { if (days.length < 60) { days.push([]); render(); } });
    form.addEventListener('submit', async event => {
        event.preventDefault();
        const feedback = document.querySelector('#manual-feedback');
        const payload = Object.fromEntries(new FormData(form));
        delete payload.csrfmiddlewaretoken;
        payload.days = days;
        try {
            const response = await fetch(location.pathname, {method:'POST',
                headers:{'Content-Type':'application/json','X-CSRFToken':form.elements.csrfmiddlewaretoken.value},
                body:JSON.stringify(payload)});
            const result = await response.json();
            if (!response.ok) throw new Error(result.error);
            location.href = '/accounts/itineraries/' + result.id + '/';
        } catch (error) { feedback.textContent = error.message || 'Không lưu được chuyến đi.'; }
    });
    render();
})();
