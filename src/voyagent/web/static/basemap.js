// The map background, shared by every Leaflet map on the site: OpenFreeMap
// (free, commercial use allowed) drawn by MapLibre. The library is large, so it
// is only fetched when a page really shows a map. A browser without WebGL gets
// plain OpenStreetMap tiles.
(() => {
  const GL = "https://cdnjs.cloudflare.com/ajax/libs/maplibre-gl/4.7.1/";
  const PLUGIN = "https://cdn.jsdelivr.net/npm/@maplibre/maplibre-gl-leaflet@0.1.3/leaflet-maplibre-gl.js";
  const STYLE = "https://tiles.openfreemap.org/styles/liberty";
  const OSM = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
  let ready = null;

  const script = (src) => new Promise((resolve, reject) => {
    document.head.append(Object.assign(document.createElement("script"), { src, onload: resolve, onerror: reject }));
  });
  const hasWebGL = () => {
    try {
      const canvas = document.createElement("canvas");
      return Boolean(canvas.getContext("webgl2") || canvas.getContext("webgl"));
    } catch { return false; }
  };
  const load = () => {
    if (!ready) {
      document.head.append(Object.assign(document.createElement("link"), { rel: "stylesheet", href: `${GL}maplibre-gl.min.css` }));
      ready = script(`${GL}maplibre-gl.min.js`).then(() => script(PLUGIN));
    }
    return ready;
  };
  const plainTiles = (map) => L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 18, attribution: OSM }).addTo(map);

  window.addBaseMap = async (map) => {
    if (!hasWebGL()) return plainTiles(map);
    try {
      await load();
      return L.maplibreGL({
        style: STYLE,
        attribution: `<a href="https://openfreemap.org">OpenFreeMap</a> &copy; <a href="https://openmaptiles.org">OpenMapTiles</a> ${OSM}`,
      }).addTo(map);
    } catch {
      return plainTiles(map);
    }
  };
})();
