import maplibregl from "maplibre-gl";

export function createMap({ container, center, key, zoom = 11 }) {
  const map = new maplibregl.Map({
    container,
    style: `https://api.maptiler.com/maps/hybrid/style.json?key=${key}`,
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
  const routeLayers = [];
  if (route?.geometry?.coordinates) {
    routeLayers.push({
      id: "route-line-main",
      geometry: route.geometry,
      paint: {
        "line-color": "#22d3ee",
        "line-width": 5,
        "line-opacity": 0.9,
      },
    });
  }

  const altColors = ["#38bdf8", "#94a3b8", "#64748b"];
  const alternatives = Array.isArray(route?.alternatives) ? route.alternatives : [];
  alternatives.slice(0, 3).forEach((alt, index) => {
    if (!alt?.geometry?.coordinates) return;
    routeLayers.push({
      id: `route-line-alt-${index + 1}`,
      geometry: alt.geometry,
      paint: {
        "line-color": altColors[index] || "#94a3b8",
        "line-width": 3,
        "line-opacity": 0.55,
        "line-dasharray": [1.5, 1.2],
      },
    });
  });

  const knownLayerIds = ["route-line-main", "route-line-alt-1", "route-line-alt-2", "route-line-alt-3"];
  const desiredIds = new Set(routeLayers.map((item) => item.id));
  knownLayerIds.forEach((id) => {
    const sourceId = `${id}-source`;
    if (!desiredIds.has(id)) {
      if (map.getLayer(id)) map.removeLayer(id);
      if (map.getSource(sourceId)) map.removeSource(sourceId);
    }
  });

  routeLayers.forEach((layer) => {
    const feature = {
      type: "Feature",
      properties: {},
      geometry: layer.geometry,
    };
    const sourceId = `${layer.id}-source`;
    const source = map.getSource(sourceId);
    if (source) {
      source.setData(feature);
    } else {
      map.addSource(sourceId, { type: "geojson", data: feature });
      map.addLayer({
        id: layer.id,
        type: "line",
        source: sourceId,
        paint: layer.paint,
      });
    }
  });
}

export function fitToBounds(map, { route, focus, userLocation, padding = 60, duration = 700 }) {
  if (!map) return;
  let hasBounds = false;
  const bounds = new maplibregl.LngLatBounds();
  const routeGeometries = [];
  if (route?.geometry?.coordinates?.length) {
    routeGeometries.push(route.geometry);
  }
  if (Array.isArray(route?.alternatives)) {
    route.alternatives.forEach((alt) => {
      if (alt?.geometry?.coordinates?.length) {
        routeGeometries.push(alt.geometry);
      }
    });
  }
  routeGeometries.forEach((geom) => {
    geom.coordinates.forEach((coord) => {
      if (Array.isArray(coord) && coord.length >= 2) {
        bounds.extend(coord);
        hasBounds = true;
      }
    });
  });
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
