import { saveScenarioApi } from './api.js';
import { getActiveMapModel, state } from './state.js';

export function edgePairKey(a, b) {
  return [a, b].sort().join('|');
}

export function findScenarioEdge(a, b, model = null) {
  const sc = model || getActiveMapModel();
  if (!sc || !sc.edges) return null;
  const directed = sc.edges.find(e => e.source === a && e.target === b);
  if (directed) return directed;
  return sc.edges.find(e => !e.one_way && e.source === b && e.target === a) || null;
}

export function getEdgePolylineWorld(edge, nodeMap) {
  const u = nodeMap[edge.source];
  const v = nodeMap[edge.target];
  if (!u || !v) return [];
  const pts = [[u.x, u.y]];
  if (edge.waypoints && edge.waypoints.length) {
    edge.waypoints.forEach(wp => pts.push([wp[0], wp[1]]));
  }
  pts.push([v.x, v.y]);
  return pts;
}

export function getOrientedLegPoints(uId, vId, nodeMap) {
  const u = nodeMap[uId];
  const v = nodeMap[vId];
  if (!u || !v) return [];
  const edge = findScenarioEdge(uId, vId, state.scenario);
  const pts = [[u.x, u.y]];
  if (edge && edge.waypoints && edge.waypoints.length) {
    const wps = edge.source === uId ? edge.waypoints : [...edge.waypoints].reverse();
    wps.forEach(wp => pts.push([wp[0], wp[1]]));
  }
  pts.push([v.x, v.y]);
  return pts;
}

export function createBlankCityDraft() {
  const uid = Date.now().toString().slice(-4);
  return {
    schema_version: '2.0',
    id: `custom_city_${uid}`,
    name: `Custom City ${uid}`,
    domain: 'urban_dispatch',
    coord_system: 'schematic',
    description: 'User-authored custom city road, bridge & terrain network.',
    default_mode: 'point_to_point',
    allow_implicit_edges: false,
    origin_id: 'n_1',
    destination_id: 'n_2',
    vehicle_speed: 45.0,
    cost_per_distance: 14.0,
    vehicle_capacity: 150.0,
    start_time: 7.5,
    distance_unit: 'km',
    city_features: [],
    nodes: [
      { id: 'n_1', name: 'Central Depot', x: 3.0, y: 4.0, risk: 1.0, demand: 0.0, tw_start: 5.0, tw_end: 23.0, service_time: 0.1, node_type: 'hub' },
      { id: 'n_2', name: 'City Hospital', x: 17.0, y: 12.0, risk: 1.5, demand: 6.0, tw_start: 6.0, tw_end: 22.0, service_time: 0.2, node_type: 'critical' }
    ],
    edges: []
  };
}

export function initBuilderFromScenario(sc) {
  if (!sc) {
    state.builder.draft = createBlankCityDraft();
  } else {
    state.builder.draft = JSON.parse(JSON.stringify(sc));
    if (state.builder.draft.id === 'metro_city_dispatch') {
      state.builder.draft.id = `custom_city_${Date.now().toString().slice(-4)}`;
      state.builder.draft.name = `${sc.name.split('—')[0].trim()} (Custom)`;
    }
    state.builder.draft.allow_implicit_edges = false;
    state.builder.draft.default_mode = 'point_to_point';
  }
  state.builder.undoStack = [];
  state.builder.redoStack = [];
  state.builder.selected = null;
  state.builder.roadStartNodeId = null;
  state.builder.roadWaypoints = [];
  state.builder.riverPoints = [];
  updateBuilderUI();
}

export function pushBuilderUndo() {
  if (!state.builder.draft) return;
  state.builder.undoStack.push(JSON.stringify(state.builder.draft));
  if (state.builder.undoStack.length > 30) state.builder.undoStack.shift();
  state.builder.redoStack = [];
}

export function undoBuilder() {
  if (!state.builder.undoStack.length) return false;
  state.builder.redoStack.push(JSON.stringify(state.builder.draft));
  state.builder.draft = JSON.parse(state.builder.undoStack.pop());
  state.builder.selected = null;
  updateBuilderUI();
  return true;
}

export function redoBuilder() {
  if (!state.builder.redoStack.length) return false;
  state.builder.undoStack.push(JSON.stringify(state.builder.draft));
  state.builder.draft = JSON.parse(state.builder.redoStack.pop());
  state.builder.selected = null;
  updateBuilderUI();
  return true;
}

export function validateBuilderGraph(d) {
  const box = document.getElementById('bldValidationBox');
  if (!box) return;
  const warnings = [];
  if (!d || d.nodes.length < 2) {
    warnings.push('Place at least 2 nodes.');
  } else {
    const adj = {};
    const deg = {};
    d.nodes.forEach(n => { adj[n.id] = []; deg[n.id] = 0; });
    (d.edges || []).forEach(e => {
      if (adj[e.source]) { adj[e.source].push(e.target); deg[e.source] = (deg[e.source] || 0) + 1; }
      if (!e.one_way && adj[e.target]) adj[e.target].push(e.source);
      if (deg[e.target] !== undefined) deg[e.target] = (deg[e.target] || 0) + 1;
    });
    const orphans = d.nodes.filter(n => (deg[n.id] || 0) === 0);
    if (orphans.length) {
      warnings.push(`${orphans.length} orphan node(s): ${orphans.slice(0, 2).map(n => n.name).join(', ')}`);
    }
    const origin = d.origin_id || d.nodes[0].id;
    const dest = d.destination_id || d.nodes[d.nodes.length - 1].id;
    const seen = new Set([origin]);
    const q = [origin];
    while (q.length) {
      const cur = q.shift();
      for (const nxt of (adj[cur] || [])) {
        if (!seen.has(nxt)) { seen.add(nxt); q.push(nxt); }
      }
    }
    if (origin !== dest && !seen.has(dest)) {
      warnings.push('Destination unreachable from Origin (check roads/one-ways).');
    }
  }
  if (!warnings.length) {
    box.classList.add('hidden');
  } else {
    box.classList.remove('hidden');
    box.style.background = 'var(--amber-soft)';
    box.style.border = '1px solid var(--amber)';
    box.style.color = 'var(--amber)';
    box.textContent = `⚠ ${warnings.join(' · ')}`;
  }
}

export function updateBuilderUI() {
  const d = state.builder.draft;
  if (!d) return;
  document.getElementById('bldCityName').value = d.name;
  document.getElementById('builderHeaderCityName').textContent = d.name;

  const oSel = document.getElementById('bldOriginSelect');
  const dSel = document.getElementById('bldDestSelect');
  oSel.innerHTML = '';
  dSel.innerHTML = '';
  d.nodes.forEach(n => {
    oSel.appendChild(new Option(n.name, n.id));
    dSel.appendChild(new Option(n.name, n.id));
  });
  oSel.value = d.origin_id;
  dSel.value = d.destination_id;

  document.getElementById('bldStatsSummary').textContent =
    `${d.nodes.length} nodes · ${(d.edges || []).length} roads · ${(d.city_features || []).length} terrain`;
  validateBuilderGraph(d);
  renderBuilderInspector();
}

export function setBuilderTool(toolName) {
  state.builder.tool = toolName;
  state.builder.roadStartNodeId = null;
  state.builder.roadWaypoints = [];
  state.builder.riverPoints = [];
  state.builder.dragBoxStart = null;
  state.builder.dragBoxEnd = null;

  document.querySelectorAll('.bld-tool-btn').forEach(btn => {
    const active = btn.dataset.btool === toolName;
    btn.style.background = active ? 'var(--accent-soft)' : 'var(--bg-panel-alt)';
    btn.style.border = active ? '1px solid var(--accent)' : '1px solid var(--border-subtle)';
    btn.style.color = active ? 'var(--accent-text)' : 'var(--text-muted)';
    btn.style.fontWeight = active ? '600' : '500';
  });

  document.getElementById('bldOptNode').classList.toggle('hidden', toolName !== 'node');
  document.getElementById('bldOptRoad').classList.toggle('hidden', toolName !== 'road');
  const isTerrain = ['river', 'pond', 'park', 'district'].includes(toolName);
  document.getElementById('bldOptTerrain').classList.toggle('hidden', !isTerrain);
  document.getElementById('bldRiverWidthRow').classList.toggle('hidden', toolName !== 'river');

  if (isTerrain) {
    const defaults = { river: 'Metro River', pond: 'Park Pond', park: 'Central Park', district: 'DOWNTOWN' };
    document.getElementById('bldTerrainName').value = defaults[toolName] || 'Zone';
    document.getElementById('bldTerrainHint').textContent =
      toolName === 'river'
        ? 'Click points along the river path, then click "Finish River Path" (or double-click).'
        : 'Click and drag on the canvas to draw this area.';
  }

  const hints = {
    select: 'Click any node, road, or terrain to edit · Drag nodes to move',
    node: 'Click anywhere on map to place a city intersection / hub',
    road: 'Click Start Node → optional bend points → End Node to connect',
    river: 'Click points to trace river · Double-click or click Finish River',
    pond: 'Click & drag on map to place a pond or lake',
    park: 'Click & drag on map to place a green park zone',
    district: 'Click & drag on map to outline a labeled city district',
    erase: 'Click any node, road, or terrain feature to delete it'
  };
  document.getElementById('hudToolBadge').textContent = `BUILDER: ${toolName.toUpperCase()}`;
  document.getElementById('hudToolHint').textContent = hints[toolName] || '';
}

export function renderBuilderInspector() {
  const box = document.getElementById('bldInspectorBody');
  const sel = state.builder.selected;
  const d = state.builder.draft;
  if (!sel || !d) {
    box.innerHTML = '<div class="text-xs text-dim">Click any node, road, or terrain feature in Select mode to inspect or edit it.</div>';
    return;
  }

  if (sel.kind === 'node') {
    const node = d.nodes.find(n => n.id === sel.id);
    if (!node) return;
    box.innerHTML = `
      <div class="space-y-2">
        <input id="insNodeName" type="text" value="${node.name}" class="theme-input w-full px-2 py-1 text-xs font-medium" />
        <div class="grid grid-cols-2 gap-1.5">
          <select id="insNodeType" class="theme-input px-2 py-1 text-xs">
            <option value="standard" ${node.node_type === 'standard' ? 'selected' : ''}>Standard</option>
            <option value="hub" ${node.node_type === 'hub' ? 'selected' : ''}>Hub</option>
            <option value="priority" ${node.node_type === 'priority' ? 'selected' : ''}>Priority</option>
            <option value="critical" ${node.node_type === 'critical' ? 'selected' : ''}>Critical</option>
          </select>
          <input id="insNodeRisk" type="number" step="0.5" min="0" value="${node.risk}" title="Risk" class="theme-input px-2 py-1 font-mono text-xs" />
        </div>
        <div class="grid grid-cols-2 gap-1.5 font-mono text-[10px] text-dim">
          <span>X: ${node.x.toFixed(1)}</span>
          <span>Y: ${node.y.toFixed(1)}</span>
        </div>
        <label class="inline-flex items-center gap-1.5 text-[11px] text-muted cursor-pointer">
          <input id="insNodeTransitOnly" type="checkbox" ${node.transit_only ? 'checked' : ''} class="rounded" />
          <span>Transit-only junction</span>
        </label>
      </div>
    `;
    document.getElementById('insNodeName').addEventListener('change', e => {
      pushBuilderUndo(); node.name = e.target.value || node.id; updateBuilderUI();
    });
    document.getElementById('insNodeType').addEventListener('change', e => {
      pushBuilderUndo(); node.node_type = e.target.value; updateBuilderUI();
    });
    document.getElementById('insNodeRisk').addEventListener('change', e => {
      pushBuilderUndo(); node.risk = Math.max(0, parseFloat(e.target.value) || 0);
    });
    document.getElementById('insNodeTransitOnly').addEventListener('change', e => {
      pushBuilderUndo(); node.transit_only = e.target.checked; updateBuilderUI();
    });
  } else if (sel.kind === 'edge') {
    const edge = d.edges[sel.index];
    if (!edge) return;
    box.innerHTML = `
      <div class="space-y-2">
        <input id="insEdgeName" type="text" value="${edge.name || ''}" placeholder="Road name" class="theme-input w-full px-2 py-1 text-xs font-medium" />
        <div class="grid grid-cols-2 gap-1.5">
          <select id="insEdgeType" class="theme-input px-2 py-1 text-xs">
            <option value="local" ${edge.road_type === 'local' ? 'selected' : ''}>Local Street</option>
            <option value="arterial" ${edge.road_type === 'arterial' ? 'selected' : ''}>Arterial</option>
            <option value="highway" ${edge.road_type === 'highway' ? 'selected' : ''}>Highway</option>
            <option value="bridge" ${edge.road_type === 'bridge' ? 'selected' : ''}>Bridge</option>
            <option value="tunnel" ${edge.road_type === 'tunnel' ? 'selected' : ''}>Tunnel</option>
          </select>
          <input id="insEdgeSpeed" type="number" step="5" min="5" value="${edge.speed_limit || 45}" title="Speed limit" class="theme-input px-2 py-1 font-mono text-xs" />
        </div>
        <div class="grid grid-cols-2 gap-1.5">
          <div>
            <label class="font-mono text-[9px] text-dim">Traffic ×</label>
            <input id="insEdgeTraffic" type="number" step="0.1" min="0.5" value="${edge.traffic_factor ?? 1}" class="theme-input w-full px-2 py-1 font-mono text-xs" />
          </div>
          <div>
            <label class="font-mono text-[9px] text-dim">Toll ×</label>
            <input id="insEdgeToll" type="number" step="0.1" min="0.3" value="${edge.cost_multiplier ?? 1}" class="theme-input w-full px-2 py-1 font-mono text-xs" />
          </div>
        </div>
        <label class="inline-flex items-center gap-1.5 text-[11px] text-muted cursor-pointer">
          <input id="insEdgeOneWay" type="checkbox" ${edge.one_way ? 'checked' : ''} class="rounded" />
          <span>One-way (${edge.source} → ${edge.target})</span>
        </label>
      </div>
    `;
    document.getElementById('insEdgeName').addEventListener('change', e => { pushBuilderUndo(); edge.name = e.target.value; });
    document.getElementById('insEdgeType').addEventListener('change', e => { pushBuilderUndo(); edge.road_type = e.target.value; });
    document.getElementById('insEdgeSpeed').addEventListener('change', e => { pushBuilderUndo(); edge.speed_limit = Math.max(5, parseFloat(e.target.value) || 40); });
    document.getElementById('insEdgeTraffic').addEventListener('change', e => { pushBuilderUndo(); edge.traffic_factor = Math.max(0.5, parseFloat(e.target.value) || 1); });
    document.getElementById('insEdgeToll').addEventListener('change', e => { pushBuilderUndo(); edge.cost_multiplier = Math.max(0.3, parseFloat(e.target.value) || 1); });
    document.getElementById('insEdgeOneWay').addEventListener('change', e => { pushBuilderUndo(); edge.one_way = e.target.checked; updateBuilderUI(); });
  } else if (sel.kind === 'feature') {
    const feat = d.city_features[sel.index];
    if (!feat) return;
    box.innerHTML = `
      <div class="space-y-2">
        <div class="font-mono text-[10px] uppercase text-dim">${feat.type}</div>
        <input id="insFeatName" type="text" value="${feat.name || ''}" class="theme-input w-full px-2 py-1 text-xs font-medium" />
      </div>
    `;
    document.getElementById('insFeatName').addEventListener('change', e => { pushBuilderUndo(); feat.name = e.target.value; });
  }
}

export function snapWorld(wPos) {
  if (!document.getElementById('chkSnapGrid').checked) return wPos;
  return {
    x: Math.round(wPos.x * 2) / 2,
    y: Math.round(wPos.y * 2) / 2
  };
}

export function finishBuilderRiver() {
  const pts = state.builder.riverPoints;
  if (pts.length >= 2 && state.builder.draft) {
    pushBuilderUndo();
    state.builder.draft.city_features = state.builder.draft.city_features || [];
    state.builder.draft.city_features.push({
      type: 'river',
      name: document.getElementById('bldTerrainName').value.trim() || 'City River',
      width: parseFloat(document.getElementById('bldRiverWidth').value) || 1.1,
      points: pts.map(p => [parseFloat(p[0].toFixed(2)), parseFloat(p[1].toFixed(2))])
    });
    state.builder.riverPoints = [];
    updateBuilderUI();
  } else {
    state.builder.riverPoints = [];
  }
}

export async function saveBuilderMapAndLaunch(onSavedCallback) {
  const d = state.builder.draft;
  if (!d || d.nodes.length < 2) {
    alert('Please place at least 2 nodes before launching Dispatch.');
    return;
  }
  d.name = document.getElementById('bldCityName').value.trim() || d.name;
  d.origin_id = document.getElementById('bldOriginSelect').value || d.nodes[0].id;
  d.destination_id = document.getElementById('bldDestSelect').value || d.nodes[d.nodes.length - 1].id;

  try {
    const saved = await saveScenarioApi(d);
    const existingIdx = state.scenarios.findIndex(s => s.id === saved.id);
    if (existingIdx >= 0) state.scenarios[existingIdx] = saved;
    else state.scenarios.unshift(saved);
    if (onSavedCallback) onSavedCallback(saved);
  } catch (err) {
    alert(`Could not save city map: ${err.message}`);
  }
}
