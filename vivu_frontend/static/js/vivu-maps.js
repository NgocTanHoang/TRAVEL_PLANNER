window.vivuTiles = (map, options = {}) => {
    const sources = {
        dark: 'https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png',
        light: 'https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png',
    };
    const layer = L.tileLayer(sources[document.documentElement.dataset.theme] || sources.dark, {
        ...options,
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> &copy; <a href="https://carto.com/attributions">CARTO</a>',
    }).addTo(map);
    const change = ({ detail }) => layer.setUrl(sources[detail.theme] || sources.dark);
    window.addEventListener('vivu:themechange', change);
    map.once('unload', () => window.removeEventListener('vivu:themechange', change));
    return layer;
};
