import { useEffect, useRef } from 'react';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import { LEVELS, LEVEL_COLORS, ROUTE_COLORS, fmtTime, levelColor } from '../lib.js';

const popup = (r, c) =>
  `<b>${r.name} · mile ${c.mile.toFixed(0)}</b><br>ETA ${fmtTime(c.eta)}<br>` +
  `Wind ${c.wind_mph} mph · Rain ${c.rain_in_hr} in/hr · Snow ${c.snow_in_hr} in/hr<br>` +
  `<b style="color:${LEVEL_COLORS[c.level]}">${LEVELS[c.level]}</b>${c.load_rule ? ' (raised by load weight)' : ''}`;

const pin = (text) =>
  L.divIcon({ className: '', html: `<div class="pin">${text}</div>`, iconSize: [26, 26], iconAnchor: [13, 13] });

export default function MapView({ result, selected, onSelect, hour, showHeat }) {
  const el = useRef(null);
  const map = useRef(null);
  const routeLayer = useRef(null);
  const heatLayer = useRef(null);
  const heatSegs = useRef([]); // [{ line, hours: number[], color }]

  // One-time map setup. The heat band lives in its own pane so it always sits under route lines.
  useEffect(() => {
    const m = L.map(el.current, { preferCanvas: true, zoomControl: true }).setView([39.5, -98.35], 4);
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '© OpenStreetMap contributors', maxZoom: 18,
    }).addTo(m);
    m.createPane('heat').style.zIndex = 350;
    heatLayer.current = L.layerGroup().addTo(m);
    routeLayer.current = L.layerGroup().addTo(m);
    map.current = m;
    return () => m.remove();
  }, []);

  // Heat corridor: one coloured band per stretch of road between two checkpoints.
  useEffect(() => {
    heatLayer.current.clearLayers();
    heatSegs.current = [];
    if (!result) return;
    const renderer = L.canvas({ pane: 'heat' });
    result.routes.forEach((r) => {
      const cps = r.checkpoints;
      for (let i = 0; i < cps.length - 1; i++) {
        const path = r.geometry.slice(cps[i].geom_index, cps[i + 1].geom_index + 1);
        if (path.length < 2) continue;
        const hours = cps[i].heat.map((v, k) => (v + cps[i + 1].heat[k]) / 2);
        const line = L.polyline(path, { renderer, weight: 26, lineCap: 'butt', opacity: 0.4, interactive: false });
        line.addTo(heatLayer.current);
        heatSegs.current.push({ line, hours, color: null });
      }
    });
    map.current.fitBounds(L.latLngBounds(result.routes.flatMap((r) => r.geometry)), { padding: [40, 40] });
  }, [result]);

  // Slider: recolour only the bands whose colour actually changed.
  useEffect(() => {
    const group = heatLayer.current;
    if (!showHeat) return void map.current.removeLayer(group);
    if (!map.current.hasLayer(group)) group.addTo(map.current);
    for (const s of heatSegs.current) {
      const color = levelColor(s.hours[hour]);
      if (color !== s.color) {
        s.line.setStyle({ color });
        s.color = color;
      }
    }
  }, [result, hour, showHeat]);

  // Routes + checkpoints. The selected route is drawn last so it sits on top.
  useEffect(() => {
    const g = routeLayer.current;
    g.clearLayers();
    if (!result) return;
    const order = result.routes.map((_, i) => i).sort((a, b) => (a === selected) - (b === selected));
    order.forEach((i) => {
      const r = result.routes[i];
      const sel = i === selected;
      L.polyline(r.geometry, {
        color: ROUTE_COLORS[i % 3], weight: sel ? 6 : 4, opacity: sel ? 0.95 : 0.55, dashArray: sel ? null : '8 6',
      })
        .on('click', () => onSelect(i))
        .bindTooltip(`${r.name}${r.recommended ? ' (recommended)' : ''}: ${r.summary}`, { sticky: true })
        .addTo(g);
      r.checkpoints.forEach((c) =>
        L.circleMarker([c.lat, c.lon], {
          radius: sel ? 6 : 3.5, color: '#fff', weight: 1.5, fillColor: LEVEL_COLORS[c.level], fillOpacity: sel ? 1 : 0.75,
        })
          .bindPopup(popup(r, c))
          .addTo(g)
      );
    });
    L.marker([result.origin.lat, result.origin.lon], { icon: pin('A') }).bindTooltip(result.origin.label).addTo(g);
    L.marker([result.destination.lat, result.destination.lon], { icon: pin('B') }).bindTooltip(result.destination.label).addTo(g);
  }, [result, selected, onSelect]);

  return <div ref={el} className="map" />;
}
