import maplibregl from "maplibre-gl";

export function createMap({ container, center, key, zoom = 11 }) {
  const map = new maplibregl.Map({
    container,
    style: `https://api.maptiler.com/maps/streets-v2/style.json?key=${key}`,
    center: [center.lon, center.lat],
    zoom,
  });
  map.addControl(new maplibregl.NavigationControl({ showCompass: true }), "top-right");
  return map;
}

export function flyToCenter(map, center, zoom = 11) {
  if (!map || !center) return;
  map.flyTo({ center: [center.lon, center.lat], zoom, duration: 500 });
}

export function upsertRouteLayer(map, route) {
  if (!map) return;
  const feature =
    route?.geometry?.coordinates
      ? {
          type: "Feature",
          properties: {},
          geometry: route.geometry,
        }
      : null;

  const source = map.getSource("route-line");
  if (feature) {
    if (source) {
      source.setData(feature);
    } else {
      map.addSource("route-line", { type: "geojson", data: feature });
      map.addLayer({
        id: "route-line",
        type: "line",
        source: "route-line",
        paint: {
          "line-color": "#22d3ee",
          "line-width": 5,
          "line-opacity": 0.85,
        },
      });
    }
  } else if (source) {
    if (map.getLayer("route-line")) map.removeLayer("route-line");
    map.removeSource("route-line");
  }
}

export function fitToBounds(map, { route, focus, userLocation, padding = 60, duration = 700 }) {
  if (!map) return;
  let hasBounds = false;
  const bounds = new maplibregl.LngLatBounds();
  if (route?.geometry?.coordinates?.length) {
    route.geometry.coordinates.forEach((coord) => {
      if (Array.isArray(coord) && coord.length >= 2) {
        bounds.extend(coord);
        hasBounds = true;
      }
    });
  }
  if (userLocation && Number.isFinite(Number(userLocation.lat)) && Number.isFinite(Number(userLocation.lon))) {
    bounds.extend([Number(userLocation.lon), Number(userLocation.lat)]);
    hasBounds = true;
  }
  if (focus && Number.isFinite(Number(focus.lat)) && Number.isFinite(Number(focus.lon))) {
    bounds.extend([Number(focus.lon), Number(focus.lat)]);
    hasBounds = true;
  }
  if (hasBounds) {
    map.fitBounds(bounds, { padding, duration });
  }
}
