import { useEffect, useMemo, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { Compass, MapPinned } from "lucide-react";
import { createMap, fitToBounds, flyToCenter, upsertRouteLayer } from "../utils/map";

const MAPTILER_KEY = process.env.NEXT_PUBLIC_MAPTILER_API_KEY || "";

export default function LocationMap({
  branches = [],
  focus = null,
  route = null,
  userLocation = null,
  navState = null,
  onSelectStore,
}) {
  const mapContainerRef = useRef(null);
  const mapRef = useRef(null);
  const storeMarkersRef = useRef([]);
  const userMarkerRef = useRef(null);
  const [mapReady, setMapReady] = useState(false);
  const [activeStore, setActiveStore] = useState(null);
  const routeActive = Boolean(route?.geometry?.coordinates?.length);

  const center = useMemo(() => {
    if (focus && Number.isFinite(Number(focus.lat)) && Number.isFinite(Number(focus.lon))) {
      return { lat: Number(focus.lat), lon: Number(focus.lon) };
    }
    if (userLocation && Number.isFinite(Number(userLocation.lat)) && Number.isFinite(Number(userLocation.lon))) {
      return { lat: Number(userLocation.lat), lon: Number(userLocation.lon) };
    }
    if (branches.length) {
      const first = branches.find((b) => Number.isFinite(Number(b.lat)) && Number.isFinite(Number(b.lon)));
      if (first) return { lat: Number(first.lat), lon: Number(first.lon) };
    }
    return { lat: 33.6844, lon: 73.0479 };
  }, [branches, focus, userLocation]);

  useEffect(() => {
    if (!MAPTILER_KEY || mapRef.current || !mapContainerRef.current) return;
    const map = createMap({
      container: mapContainerRef.current,
      center,
      key: MAPTILER_KEY,
      zoom: 11,
    });
    mapRef.current = map;
    map.on("load", () => setMapReady(true));
    return () => {
      map.remove();
      mapRef.current = null;
    };
  }, [center.lat, center.lon]);

  useEffect(() => {
    if (!mapReady || !mapRef.current) return;
    flyToCenter(mapRef.current, center, 11);
  }, [mapReady, center.lat, center.lon]);

  useEffect(() => {
    if (!mapReady || !mapRef.current) return;
    upsertRouteLayer(mapRef.current, route);
  }, [mapReady, route]);

  useEffect(() => {
    if (!mapReady || !mapRef.current) return;
    fitToBounds(mapRef.current, { route, focus, userLocation, padding: 60, duration: 700 });
  }, [mapReady, route, focus, userLocation]);

  useEffect(() => {
    if (!mapReady || !mapRef.current) return;
    storeMarkersRef.current.forEach((marker) => marker.remove());
    storeMarkersRef.current = [];

    const markerTargets = routeActive
      ? (focus && Number.isFinite(Number(focus.lat)) && Number.isFinite(Number(focus.lon)) ? [focus] : [])
      : branches;

    markerTargets.forEach((store) => {
      if (!Number.isFinite(Number(store.lat)) || !Number.isFinite(Number(store.lon))) return;
      const markerEl = document.createElement("div");
      markerEl.className = [
        "h-3",
        "w-3",
        "rounded-full",
        "border-2",
        "border-white",
        store.isFocus || routeActive ? "bg-emerald-400" : "bg-cyan-400",
        "shadow-[0_0_12px_rgba(34,211,238,0.6)]",
      ].join(" ");
      markerEl.addEventListener("mouseenter", () => setActiveStore(store));
      markerEl.addEventListener("mouseleave", () => setActiveStore(null));
      markerEl.addEventListener("click", () => {
        setActiveStore(store);
        if (onSelectStore) onSelectStore(store);
      });
      const marker = new maplibregl.Marker({ element: markerEl })
        .setLngLat([Number(store.lon), Number(store.lat)])
        .addTo(mapRef.current);
      storeMarkersRef.current.push(marker);
    });
  }, [mapReady, branches, onSelectStore, focus, routeActive]);

  useEffect(() => {
    if (!mapReady || !mapRef.current) return;
    if (userLocation && Number.isFinite(Number(userLocation.lat)) && Number.isFinite(Number(userLocation.lon))) {
      if (!userMarkerRef.current) {
        const el = document.createElement("div");
        el.className = "h-3.5 w-3.5 rounded-full bg-amber-400 border-2 border-white shadow-[0_0_12px_rgba(251,191,36,0.6)]";
        userMarkerRef.current = new maplibregl.Marker({ element: el })
          .setLngLat([Number(userLocation.lon), Number(userLocation.lat)])
          .addTo(mapRef.current);
      } else {
        userMarkerRef.current.setLngLat([Number(userLocation.lon), Number(userLocation.lat)]);
      }
    } else if (userMarkerRef.current) {
      userMarkerRef.current.remove();
      userMarkerRef.current = null;
    }
  }, [mapReady, userLocation]);

  useEffect(() => {
    if (!mapReady || !mapRef.current || !navState?.active) return;
    if (!userLocation || !Number.isFinite(Number(userLocation.lat)) || !Number.isFinite(Number(userLocation.lon))) return;
    const map = mapRef.current;
    const target = [Number(userLocation.lon), Number(userLocation.lat)];
    const zoom = Math.max(map.getZoom(), 15);
    const bearing = Number.isFinite(Number(navState?.heading))
      ? Number(navState.heading)
      : map.getBearing();
    map.easeTo({ center: target, zoom, bearing, duration: 800 });
  }, [mapReady, navState?.active, navState?.heading, userLocation]);

  if (!MAPTILER_KEY) {
    return (
      <section className="glass-card rounded-2xl border border-white/10 p-4">
        <div className="mb-2 flex items-center gap-2 text-sm text-cyan-200">
          <MapPinned className="h-[18px] w-[18px]" />
          Map unavailable
        </div>
        <p className="text-sm text-slate-300">
          Add <span className="text-slate-100">NEXT_PUBLIC_MAPTILER_API_KEY</span> to enable navigation.
        </p>
      </section>
    );
  }

  return (
    <section className="glass-card relative overflow-hidden rounded-2xl border border-white/10 p-4">
      <div className="mb-3 flex items-center justify-between gap-2">
        <h3 className="flex items-center gap-2 text-lg font-bold text-white">
          <MapPinned className="h-[18px] w-[18px] text-cyan-300" />
          Store Map
        </h3>
        <span className="inline-flex items-center gap-1 rounded-full border border-cyan-300/30 bg-cyan-400/10 px-2.5 py-1 text-xs text-cyan-200">
          <Compass className="h-3.5 w-3.5 animate-spin" />
          Live
        </span>
      </div>

      <div className="relative h-[320px] overflow-hidden rounded-xl border border-white/12">
        <div ref={mapContainerRef} className="h-full w-full" />
        <div className="pointer-events-none absolute inset-0 bg-gradient-to-b from-transparent via-[#091122]/10 to-[#091122]/25" />

        {!routeActive && activeStore && (
          <div className="glass-card absolute bottom-3 left-3 right-3 z-20 rounded-xl border border-white/15 p-3">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="line-clamp-1 text-sm font-bold text-white">{activeStore.branch_name || activeStore.name || "Store"}</p>
                <p className="line-clamp-1 text-xs text-slate-400">{activeStore.city || "Pakistan"}</p>
              </div>
              {activeStore.product_price ? (
                <div className="text-right">
                  <p className="text-sm font-extrabold text-emerald-300">
                    Rs. {Number(activeStore.product_price || 0).toLocaleString()}
                  </p>
                  <p className="text-xs text-slate-400">{Number(activeStore.distance_km || 0).toFixed(1)} km</p>
                </div>
              ) : null}
            </div>
          </div>
        )}
      </div>

    </section>
  );
}
