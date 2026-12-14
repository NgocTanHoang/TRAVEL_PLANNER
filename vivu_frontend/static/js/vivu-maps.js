window.vivuTiles = (map, options = {}) => {
    const ESRI_URL = 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}';
    const ESRI_ATTR = 'Tiles &copy; Esri &mdash; Source: Esri, HERE, Garmin, USGS, Intermap, INCREMENT P, NRCan, Esri Japan, METI, Esri China (Hong Kong), Esri Korea, Esri (Thailand), NGCC, (c) OpenStreetMap contributors, and the GIS User Community';
    const key = document.querySelector('meta[name="vivu-geoapify-key"]')?.content?.trim() || '';
    const container = map.getContainer();
    const setProvider = (provider) => {
        if (container) container.dataset.mapProvider = provider;
    };

    if (key) {
        const geoUrl = (theme) => theme === 'dark'
            ? `https://maps.geoapify.com/v1/tile/dark-matter-dark-grey/{z}/{x}/{y}.png?apiKey=${encodeURIComponent(key)}`
            : `https://maps.geoapify.com/v1/tile/osm-bright/{z}/{x}/{y}.png?apiKey=${encodeURIComponent(key)}`;
        let fellBack = false;
        const currentTheme = document.documentElement.getAttribute('data-theme') || 'dark';
        const layer = L.tileLayer(geoUrl(currentTheme), {
            ...options,
            className: 'vivu-basemap',
            maxNativeZoom: 20,
            attribution: 'Powered by <a href="https://www.geoapify.com/">Geoapify</a> | &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
        }).addTo(map);
        setProvider('geoapify');
        layer.once('tileerror', () => {
            fellBack = true;
            setProvider('esri');
            layer.setUrl(ESRI_URL);
            layer.redraw();
            map.invalidateSize();
        });
        const onTheme = ({ detail }) => {
            if (!fellBack && detail?.theme) layer.setUrl(geoUrl(detail.theme));
        };
        const observer = new MutationObserver(() => {
            if (fellBack) return;
            const nextTheme = document.documentElement.getAttribute('data-theme') || 'dark';
            layer.setUrl(geoUrl(nextTheme));
        });
        observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
        window.addEventListener('vivu:themechange', onTheme);
        map.once('unload', () => {
            window.removeEventListener('vivu:themechange', onTheme);
            observer.disconnect();
        });
        return layer;
    }

    const layer = L.tileLayer(ESRI_URL, {
        ...options,
        className: 'vivu-basemap',
        maxNativeZoom: 19,
        attribution: ESRI_ATTR,
    }).addTo(map);
    setProvider('esri');
    return layer;
};
