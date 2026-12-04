import { VEHICLE_COLORS, state } from './state.js';

let mapInstance = null;
let mapLoaded = false;
let lastStyleDark = null;

function nodeLonLat(n) {
  if (Number.isFinite(n.lon) && Number.isFinite(n.lat)) return [n.lon, n.lat];
  // Project schematic km coordinates around a fallback reference downtown frame if needed
  return [-73.995 + n.x * 0.0022, 40.735 + n.y * 0.0018];
}

function getRasterStyle(isDark) {
  const tiles = isDark
    ? ['https://a.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}@2x.png']
    : ['https://a.basemaps.cartocdn.com/light_all/{z}/{x}/{y}@2x.png'];
  return {
    version: 8,
    sources: {
      basemap: {
        type: 'raster',
        tiles,
        tileSize: 256,
        attribution: '&copy; OpenStreetMap &copy; CARTO'
      }
    },
    layers: [
      {
        id: 'basemap-layer',
        type: 'raster',
        source: 'basemap',
        minzoom: 0,
        maxzoom: 20
      }
    ]
  };
}

export function syncRealMap() {
  const container = document.getElementById('realMapContainer');
  const fallbackNotice = document.getElementById('realMapFallback');
  if (!container || state.mapViewMode !== 'realmap' || !state.scenario) return;

  const isDark = state.theme !== 'light';

  if (typeof window.maplibregl === 'undefined') {
    if (fallbackNotice) fallbackNotice.classList.remove('hidden');
    return;
  }
  if (fallbackNotice) fallbackNotice.classList.add('hidden');

  const model = state.scenario;
  const nodeMap = Object.fromEntries(model.nodes.map(n => [n.id, n]));
  const coordsList = model.nodes.map(nodeLonLat);
  const center = coordsList.reduce(
    (acc, c) => [acc[0] + c[0] / coordsList.length, acc[1] + c[1] / coordsList.length],
    [0, 0]
  );

  if (!mapInstance) {
    lastStyleDark = isDark;
    mapInstance = new window.maplibregl.Map({
      container: 'realMapContainer',
      style: getRasterStyle(isDark),
      center,
      zoom: 13.4
    });
    mapInstance.addControl(new window.maplibregl.NavigationControl({ showCompass: true }), 'bottom-right');
    mapInstance.on('load', () => {
      mapLoaded = true;
      updateLayers();
      fitGeoBounds(coordsList);
    });
  } else {
    if (lastStyleDark !== isDark) {
      lastStyleDark = isDark;
      mapInstance.setStyle(getRasterStyle(isDark));
      mapInstance.once('styledata', () => {
        mapLoaded = true;
        updateLayers();
      });
    }
    if (mapLoaded) {
      updateLayers();
      fitGeoBounds(coordsList);
    }
  }

  function fitGeoBounds(pts) {
    if (!pts.length) return;
    const bounds = new window.maplibregl.LngLatBounds(pts[0], pts[0]);
    pts.forEach(p => bounds.extend(p));
    mapInstance.fitBounds(bounds, { padding: 65, duration: 400 });
  }

  function updateLayers() {
    if (!mapInstance || !mapLoaded) return;

    const blockedSet = new Set(state.blockedEdges.map(p => [p[0], p[1]].sort().join('|')));
    const roadFeatures = (model.edges || []).map(e => {
      const u = nodeMap[e.source];
      const v = nodeMap[e.target];
      if (!u || !v) return null;
      const isBlocked = e.blocked || blockedSet.has([e.source, e.target].sort().join('|'));
      return {
        type: 'Feature',
        properties: { name: e.name || 'Road', blocked: isBlocked ? 1 : 0 },
        geometry: { type: 'LineString', coordinates: [nodeLonLat(u), nodeLonLat(v)] }
      };
    }).filter(Boolean);

    const routeFeatures = [];
    const colors = VEHICLE_COLORS;
    const sol = state.activeSolution;
    if (sol) {
      if (sol.vehicle_routes && sol.vehicle_routes.length > 1) {
        sol.vehicle_routes.forEach((vr, idx) => {
          const coords = (vr.path_ids || []).map(id => nodeMap[id]).filter(Boolean).map(nodeLonLat);
          if (coords.length > 1) {
            routeFeatures.push({
              type: 'Feature',
              properties: { color: colors[idx % colors.length] },
              geometry: { type: 'LineString', coordinates: coords }
            });
          }
        });
      } else if (sol.path_ids && sol.path_ids.length > 1) {
        const coords = sol.path_ids.map(id => nodeMap[id]).filter(Boolean).map(nodeLonLat);
        routeFeatures.push({
          type: 'Feature',
          properties: { color: '#4d8eff' },
          geometry: { type: 'LineString', coordinates: coords }
        });
      }
    }

    const originId = document.getElementById('originSelect')?.value || model.origin_id;
    const destId = document.getElementById('destSelect')?.value || model.destination_id;
    const nodeFeatures = model.nodes.map(n => ({
      type: 'Feature',
      properties: {
        name: n.name,
        color: n.id === originId ? '#10b981' : (n.id === destId ? '#a855f7' : (n.node_type === 'critical' ? '#ef4444' : '#3b82f6'))
      },
      geometry: { type: 'Point', coordinates: nodeLonLat(n) }
    }));

    const upsertSource = (id, fc) => {
      if (mapInstance.getSource(id)) {
        mapInstance.getSource(id).setData(fc);
      } else {
        mapInstance.addSource(id, { type: 'geojson', data: fc });
      }
    };

    upsertSource('roads', { type: 'FeatureCollection', features: roadFeatures });
    upsertSource('routes', { type: 'FeatureCollection', features: routeFeatures });
    upsertSource('nodes', { type: 'FeatureCollection', features: nodeFeatures });

    if (!mapInstance.getLayer('roads-layer')) {
      mapInstance.addLayer({
        id: 'roads-layer',
        type: 'line',
        source: 'roads',
        paint: {
          'line-color': ['case', ['==', ['get', 'blocked'], 1], '#ef4444', '#64748b'],
          'line-width': 2.5,
          'line-opacity': 0.72
        }
      });
    }
    if (!mapInstance.getLayer('routes-layer')) {
      mapInstance.addLayer({
        id: 'routes-layer',
        type: 'line',
        source: 'routes',
        paint: {
          'line-color': ['get', 'color'],
          'line-width': 5,
          'line-opacity': 0.92
        }
      });
    }
    if (!mapInstance.getLayer('nodes-layer')) {
      mapInstance.addLayer({
        id: 'nodes-layer',
        type: 'circle',
        source: 'nodes',
        paint: {
          'circle-radius': 6,
          'circle-color': ['get', 'color'],
          'circle-stroke-width': 2,
          'circle-stroke-color': '#ffffff'
        }
      });
      mapInstance.addLayer({
        id: 'nodes-labels',
        type: 'symbol',
        source: 'nodes',
        layout: {
          'text-field': ['get', 'name'],
          'text-size': 11,
          'text-offset': [0, 1.3],
          'text-anchor': 'top'
        },
        paint: {
          'text-color': isDark ? '#f1f5f9' : '#0f172a',
          'text-halo-color': isDark ? '#0f172a' : '#ffffff',
          'text-halo-width': 1.2
        }
      });
    }
  }
}

export function resizeRealMap() {
  if (mapInstance) mapInstance.resize();
}
