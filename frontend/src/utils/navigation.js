function normalizeModifier(modifier) {
  if (!modifier) return "";
  return String(modifier)
    .replace(/_/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

export function getStepLocation(step) {
  const location = step?.maneuver?.location;
  if (Array.isArray(location) && location.length >= 2) {
    const lon = Number(location[0]);
    const lat = Number(location[1]);
    if (Number.isFinite(lat) && Number.isFinite(lon)) {
      return { lat, lon };
    }
  }
  return null;
}

export function formatStepInstruction(step) {
  if (!step) return "";
  const maneuver = step.maneuver || {};
  const type = String(maneuver.type || "").toLowerCase();
  const modifier = normalizeModifier(maneuver.modifier);
  const name = step.name ? ` onto ${step.name}` : "";

  switch (type) {
    case "depart":
      return `Head ${modifier || "out"}${name}`;
    case "arrive":
      return "You have arrived at your destination";
    case "turn":
      return modifier ? `Turn ${modifier}${name}` : `Turn${name}`;
    case "merge":
      return `Merge${name}`;
    case "roundabout":
    case "rotary":
      return name ? `Enter the roundabout${name}` : "Enter the roundabout";
    case "fork":
      return modifier ? `Keep ${modifier}${name}` : `Keep straight${name}`;
    case "end of road":
      return modifier ? `At the end of the road, turn ${modifier}` : "At the end of the road, turn";
    case "on ramp":
      return name ? `Take the ramp${name}` : "Take the ramp";
    case "off ramp":
      return name ? `Take the exit${name}` : "Take the exit";
    case "new name":
    case "continue":
      return name ? `Continue${name}` : "Continue";
    default:
      return name ? `Continue${name}` : "Continue";
  }
}

export function haversineDistanceMeters(a, b) {
  if (!a || !b) return Number.POSITIVE_INFINITY;
  const lat1 = (Number(a.lat) * Math.PI) / 180;
  const lat2 = (Number(b.lat) * Math.PI) / 180;
  const dLat = lat2 - lat1;
  const dLon = ((Number(b.lon) - Number(a.lon)) * Math.PI) / 180;
  const sinLat = Math.sin(dLat / 2);
  const sinLon = Math.sin(dLon / 2);
  const h = sinLat * sinLat + Math.cos(lat1) * Math.cos(lat2) * sinLon * sinLon;
  return 2 * 6371000 * Math.asin(Math.min(1, Math.sqrt(h)));
}

export function distanceToRouteMeters(point, routeCoords) {
  if (!point || !Array.isArray(routeCoords) || routeCoords.length === 0) {
    return Number.POSITIVE_INFINITY;
  }
  let min = Number.POSITIVE_INFINITY;
  for (const coord of routeCoords) {
    if (!Array.isArray(coord) || coord.length < 2) continue;
    const candidate = haversineDistanceMeters(point, { lat: coord[1], lon: coord[0] });
    if (candidate < min) min = candidate;
  }
  return min;
}

export function computeBearing(from, to) {
  if (!from || !to) return null;
  const lat1 = (Number(from.lat) * Math.PI) / 180;
  const lat2 = (Number(to.lat) * Math.PI) / 180;
  const dLon = ((Number(to.lon) - Number(from.lon)) * Math.PI) / 180;
  const y = Math.sin(dLon) * Math.cos(lat2);
  const x =
    Math.cos(lat1) * Math.sin(lat2) -
    Math.sin(lat1) * Math.cos(lat2) * Math.cos(dLon);
  const bearing = (Math.atan2(y, x) * 180) / Math.PI;
  return (bearing + 360) % 360;
}

export async function fetchRouteFromMapTiler({
  start,
  end,
  apiKey,
  profile = "driving",
  baseUrl = "https://api.maptiler.com",
  alternatives = 3,
}) {
  if (!apiKey) {
    throw new Error("MapTiler API key is missing.");
  }
  if (!start || !end) {
    throw new Error("Missing start or destination coordinates.");
  }
  const cleanBase = String(baseUrl || "").replace(/\/+$/, "");
  const altParam = alternatives ? `&alternatives=${Math.min(Math.max(Number(alternatives) || 0, 1), 3)}` : "";
  const url = `${cleanBase}/route/v1/${profile}/${start.lon},${start.lat};${end.lon},${end.lat}?overview=full&steps=true&geometries=geojson${altParam}&key=${apiKey}`;
  const response = await fetch(url);
  if (!response.ok) {
    throw new Error("MapTiler routing request failed.");
  }
  const payload = await response.json();
  const routes = payload?.routes || [];
  if (!routes.length) {
    throw new Error("No route returned by MapTiler.");
  }
  const normalized = routes.map((route) => {
    const geometry = route?.geometry;
    if (!geometry) return null;
    const steps = (route.legs?.[0]?.steps || []).map((step) => ({
      distance: step.distance || 0,
      duration: step.duration || 0,
      name: step.name || "",
      maneuver: {
        type: step.maneuver?.type || "",
        modifier: step.maneuver?.modifier || "",
        location: step.maneuver?.location || [],
      },
    }));
    return {
      distance_km: Math.round(((route.distance || 0) / 1000) * 100) / 100,
      duration_min: Math.round(((route.duration || 0) / 60) * 100) / 100,
      geometry,
      steps,
    };
  }).filter(Boolean);
  if (!normalized.length) {
    throw new Error("Route geometry missing.");
  }
  const primary = normalized[0];
  primary.alternatives = normalized.slice(1, 1 + (alternatives ? Math.min(Math.max(Number(alternatives) || 0, 1), 3) : 0));
  return { ...primary, provider: "maptiler" };
}

export async function fetchRouteFromOsrm({
  start,
  end,
  profile = "driving",
  baseUrl = "https://router.project-osrm.org",
  alternatives = 3,
}) {
  if (!start || !end) {
    throw new Error("Missing start or destination coordinates.");
  }
  const cleanBase = String(baseUrl || "").replace(/\/+$/, "");
  const altParam = alternatives ? `&alternatives=${Math.min(Math.max(Number(alternatives) || 0, 1), 3)}` : "";
  const url = `${cleanBase}/route/v1/${profile}/${start.lon},${start.lat};${end.lon},${end.lat}?overview=full&steps=true&geometries=geojson${altParam}`;
  const response = await fetch(url);
  if (!response.ok) {
    throw new Error("OSRM routing request failed.");
  }
  const payload = await response.json();
  const routes = payload?.routes || [];
  if (!routes.length) {
    throw new Error("No route returned by OSRM.");
  }
  const normalized = routes.map((route) => {
    const geometry = route?.geometry;
    if (!geometry) return null;
    const steps = (route.legs?.[0]?.steps || []).map((step) => ({
      distance: step.distance || 0,
      duration: step.duration || 0,
      name: step.name || "",
      maneuver: {
        type: step.maneuver?.type || "",
        modifier: step.maneuver?.modifier || "",
        location: step.maneuver?.location || [],
      },
    }));
    return {
      distance_km: Math.round(((route.distance || 0) / 1000) * 100) / 100,
      duration_min: Math.round(((route.duration || 0) / 60) * 100) / 100,
      geometry,
      steps,
    };
  }).filter(Boolean);
  if (!normalized.length) {
    throw new Error("Route geometry missing.");
  }
  const primary = normalized[0];
  primary.alternatives = normalized.slice(1, 1 + (alternatives ? Math.min(Math.max(Number(alternatives) || 0, 1), 3) : 0));
  return { ...primary, provider: "osrm" };
}
