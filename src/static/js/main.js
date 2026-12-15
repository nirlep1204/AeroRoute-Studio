import { compareRoutesApi, fetchInitialData, saveScenarioApi } from './api.js';
import { downloadScheduleCsv, formatRouteTrace } from './labs.js';

const el = id => document.getElementById(id);
const FLEET_COLORS = ['#2563eb', '#059669', '#d97706', '#9333ea', '#db2777', '#0891b2'];

const appState = {
  scenarios: [],
  config: null,
  scenario: null,
  comparison: null,
  selectedAlgo: null,
  blockedEdges: [],
  projectedNodes: new Map(),
  viewMode: 'planner', // 'planner' | 'builder'
  connectFirstNodeId: null,
};

function getNodeCoords(node) {
  if (appState.scenario?.coord_system === 'geo' && node.lat != null && node.lon != null) {
    return { x: node.lon, y: -node.lat };
  }
  return { x: node.x, y: node.y };
}

function getNormalizedSliderWeights() {
  const wc = Number(el('wCostSlider').value) || 0;
  const wt = Number(el('wTimeSlider').value) || 0;
  const wr = Number(el('wRiskSlider').value) || 0;
  const sum = wc + wt + wr;
  if (sum <= 0) return { wc: 0.34, wt: 0.33, wr: 0.33 };
  return { wc: wc / sum, wt: wt / sum, wr: wr / sum };
}

function syncSliderLabels() {
  const wc = Number(el('wCostSlider').value) || 0;
  const wt = Number(el('wTimeSlider').value) || 0;
  const wr = Number(el('wRiskSlider').value) || 0;
  const sum = Math.max(1, wc + wt + wr);
  el('lblWCost').textContent = `${Math.round((wc / sum) * 100)}%`;
  el('lblWTime').textContent = `${Math.round((wt / sum) * 100)}%`;
  el('lblWRisk').textContent = `${Math.round((wr / sum) * 100)}%`;
}

function applyPresetToSliders(presetName) {
  const presets = appState.config?.solver?.priority_presets || {};
  const vals = presets[presetName];
  if (!vals) return;
  el('wCostSlider').value = String(Math.round(vals[0] * 100));
  el('wTimeSlider').value = String(Math.round(vals[1] * 100));
  el('wRiskSlider').value = String(Math.round(vals[2] * 100));
  syncSliderLabels();
}

function buildConstraints() {
  const mode = el('modeSelect').value;
  const priority = el('prioritySelect').value;
  const weights = getNormalizedSliderWeights();
  const numVeh = Math.max(1, parseInt(el('numVehicles').value, 10) || 1);
  const cap = Math.max(1, parseFloat(el('vehCapacity').value) || 60);
  return {
    mode,
    priority,
    origin_id: el('originSelect').value,
    destination_id: mode === 'point_to_point' ? el('destSelect').value : null,
    num_vehicles: mode === 'tour' ? numVeh : 1,
    vehicle_capacity: cap,
    balance_loads: el('chkBalance').checked,
    enforce_time_windows: el('chkTW').checked,
    enforce_capacity: el('chkCap').checked,
    weight_cost: weights.wc,
    weight_time: weights.wt,
    weight_risk: weights.wr,
    blocked_edges: appState.blockedEdges,
  };
}

function populateScenarioControls(scenario) {
  appState.scenario = scenario;
  appState.blockedEdges = [];
  (scenario.edges || []).forEach(edge => {
    if (edge.blocked) appState.blockedEdges.push([edge.source, edge.target]);
  });

  el('scenarioSubtitle').textContent = `${scenario.name} (${scenario.nodes.length} nodes)`;
  el('modeSelect').value = scenario.default_mode || 'tour';
  el('vehCapacity').value = String(scenario.vehicle_capacity || 60);
  el('numVehicles').value = '1';

  const originSel = el('originSelect');
  const destSel = el('destSelect');
  originSel.innerHTML = '';
  destSel.innerHTML = '';
  scenario.nodes.forEach(n => {
    originSel.appendChild(new Option(`${n.name} (${n.id})`, n.id));
    destSel.appendChild(new Option(`${n.name} (${n.id})`, n.id));
  });
  originSel.value = scenario.origin_id || scenario.nodes[0]?.id || '';
  destSel.value = scenario.destination_id || scenario.nodes[scenario.nodes.length - 1]?.id || '';
  el('destGroup').style.display = el('modeSelect').value === 'point_to_point' ? 'block' : 'none';
  el('blockedCount').textContent = String(appState.blockedEdges.length);
}

function computeCanvasTransform(canvas, scenario) {
  const pts = scenario.nodes.map(n => ({ node: n, ...getNodeCoords(n) }));
  if (pts.length === 0) {
    return { minX: 0, minY: 0, maxX: 100, maxY: 100, scale: 2.5, pad: 34 };
  }
  const xs = pts.map(p => p.x);
  const ys = pts.map(p => p.y);
  let minX = Math.min(...xs);
  let maxX = Math.max(...xs);
  let minY = Math.min(...ys);
  let maxY = Math.max(...ys);
  if (maxX - minX < 1e-3) { minX -= 5; maxX += 5; }
  if (maxY - minY < 1e-3) { minY -= 5; maxY += 5; }
  const pad = 34;
  const scale = Math.min((canvas.width - 2 * pad) / (maxX - minX), (canvas.height - 2 * pad) / (maxY - minY));
  return { minX, minY, maxX, maxY, scale, pad };
}

function drawPathLine(ctx, pathIds, color, width) {
  if (!pathIds || pathIds.length < 2) return;
  ctx.beginPath();
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  pathIds.forEach((id, idx) => {
    const p = appState.projectedNodes.get(id);
    if (!p) return;
    if (idx === 0) ctx.moveTo(p.x, p.y);
    else ctx.lineTo(p.x, p.y);
  });
  ctx.stroke();
}

function drawGraph() {
  const canvas = el('mapCanvas');
  const scenario = appState.scenario;
  if (!canvas || !scenario) return;

  const rect = canvas.getBoundingClientRect();
  canvas.width = Math.max(320, Math.floor(rect.width || 680));
  canvas.height = 320;
  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, canvas.width, canvas.height);

  const tr = computeCanvasTransform(canvas, scenario);
  appState.lastTransform = tr;
  appState.projectedNodes.clear();
  scenario.nodes.forEach(node => {
    const { x, y } = getNodeCoords(node);
    const cx = tr.pad + (x - tr.minX) * tr.scale;
    const cy = canvas.height - tr.pad - (y - tr.minY) * tr.scale;
    appState.projectedNodes.set(node.id, { x: cx, y: cy, node });
  });

  const blockedSet = new Set(
    appState.blockedEdges.flatMap(([u, v]) => [`${u}|${v}`, `${v}|${u}`])
  );

  (scenario.edges || []).forEach(edge => {
    const a = appState.projectedNodes.get(edge.source);
    const b = appState.projectedNodes.get(edge.target);
    if (!a || !b) return;
    const isBlocked = blockedSet.has(`${edge.source}|${edge.target}`);
    ctx.beginPath();
    ctx.setLineDash(isBlocked ? [5, 5] : []);
    ctx.strokeStyle = isBlocked ? '#ef4444' : '#94a3b8';
    ctx.lineWidth = isBlocked ? 2 : 1.4;
    ctx.moveTo(a.x, a.y);
    ctx.lineTo(b.x, b.y);
    ctx.stroke();
  });
  ctx.setLineDash([]);

  if (appState.viewMode === 'planner') {
    const activeSol = (appState.comparison?.solutions || []).find(
      s => s.algorithm === appState.selectedAlgo
    );
    if (activeSol) {
      if (activeSol.vehicle_routes && activeSol.vehicle_routes.length > 0) {
        activeSol.vehicle_routes.forEach((vr, idx) => {
          drawPathLine(ctx, vr.path_ids, FLEET_COLORS[idx % FLEET_COLORS.length], 3.0);
        });
      } else {
        drawPathLine(ctx, activeSol.path_ids, FLEET_COLORS[0], 3.2);
      }
    }
  }

  const originId = appState.viewMode === 'builder' ? scenario.origin_id : el('originSelect').value;
  const destId = appState.viewMode === 'builder' ? scenario.destination_id : el('destSelect').value;
  const textColor = getComputedStyle(document.documentElement).getPropertyValue('--text') || '#0f172a';
  appState.projectedNodes.forEach(({ x, y, node }) => {
    const isSelStart = node.id === appState.connectFirstNodeId;
    ctx.beginPath();
    ctx.arc(x, y, isSelStart || node.id === originId || node.id === destId ? 6.5 : 4.5, 0, Math.PI * 2);
    ctx.fillStyle = isSelStart
      ? '#9333ea'
      : node.id === originId
        ? '#059669'
        : node.id === destId
          ? '#d97706'
          : '#334155';
    ctx.fill();
    ctx.fillStyle = textColor;
    ctx.font = '11px system-ui, sans-serif';
    ctx.fillText(node.demand > 0 ? `${node.name} (${node.demand})` : node.name, x + 7, y + 3);
  });
}

function sortSolutionsForPriority(solutions) {
  return [...solutions].sort((a, b) => {
    if (a.is_feasible !== b.is_feasible) return a.is_feasible ? -1 : 1;
    return a.objective_score - b.objective_score;
  });
}

function renderComparison(res, { resetSelection = false } = {}) {
  appState.comparison = res;
  const ranked = sortSolutionsForPriority(res.solutions || []);
  const bestAlgo = res.recommended_algorithm || ranked[0]?.algorithm || null;

  if (resetSelection || !appState.selectedAlgo || !ranked.some(s => s.algorithm === appState.selectedAlgo)) {
    appState.selectedAlgo = bestAlgo;
  }

  const tbody = el('compareTableBody');
  tbody.innerHTML = '';
  const unit = res.distance_unit || 'km';

  ranked.forEach((sol, idx) => {
    const tr = document.createElement('tr');
    if (sol.algorithm === appState.selectedAlgo) tr.classList.add('active');
    const gapText = sol.optimality_gap_pct != null ? `${sol.optimality_gap_pct}% gap` : 'Optimal check';
    const bestTag = idx === 0 && sol.is_feasible ? ' (Best)' : '';
    const statusHtml = sol.is_feasible
      ? `<span class="badge-ok">${gapText}</span>`
      : `<span class="badge-bad">Infeasible</span>`;
    tr.innerHTML = `
      <td>${idx + 1}</td>
      <td>${sol.display_name}${bestTag}</td>
      <td>${sol.theoretical_bound || 'Heuristic'}</td>
      <td>${sol.total_distance.toFixed(2)} ${unit}</td>
      <td>${sol.total_time.toFixed(2)} h</td>
      <td>$${sol.total_cost.toFixed(2)}</td>
      <td>${sol.cumulative_risk.toFixed(1)}</td>
      <td>${statusHtml}</td>
    `;
    tr.addEventListener('click', () => {
      appState.selectedAlgo = sol.algorithm;
      renderComparison(appState.comparison, { resetSelection: false });
    });
    tbody.appendChild(tr);
  });

  const active = ranked.find(s => s.algorithm === appState.selectedAlgo) || ranked[0];
  if (active) {
    el('kpiAlgo').textContent = active.display_name;
    el('kpiDist').textContent = `${active.total_distance.toFixed(2)} ${unit}`;
    el('kpiTime').textContent = `${active.total_time.toFixed(2)} h`;
    el('kpiCostRisk').textContent = `$${active.total_cost.toFixed(0)} / ${active.cumulative_risk.toFixed(1)}`;
    el('routeTrace').textContent = formatRouteTrace(active);
  }
  drawGraph();
}

async function runComparison(resetSelection = true) {
  if (!appState.scenario || appState.scenario.nodes.length < 2) return;
  el('statusNote').textContent = 'Running solvers...';
  try {
    const isCustomUnsaved = !appState.scenarios.some(s => s.id === appState.scenario.id);
    const res = await compareRoutesApi({
      scenario_id: isCustomUnsaved ? null : appState.scenario.id,
      scenario: isCustomUnsaved ? appState.scenario : null,
      constraints: buildConstraints(),
      include_pareto: false,
    });
    renderComparison(res, { resetSelection });
    el('statusNote').textContent = `Sorted ${res.solutions.length} algorithms for ${res.priority} priority.`;
  } catch (err) {
    el('statusNote').textContent = `Error: ${err.message}`;
  }
}

function findNearestNode(clickX, clickY, maxDist = 16) {
  let best = null;
  let minD = maxDist;
  appState.projectedNodes.forEach(({ x, y, node }) => {
    const d = Math.hypot(clickX - x, clickY - y);
    if (d < minD) {
      minD = d;
      best = node;
    }
  });
  return best;
}

function handlePlannerCanvasClick(clickX, clickY) {
  const edges = appState.scenario?.edges || [];
  let bestEdge = null;
  let bestDist = 14;
  edges.forEach(edge => {
    const a = appState.projectedNodes.get(edge.source);
    const b = appState.projectedNodes.get(edge.target);
    if (!a || !b) return;
    const dx = b.x - a.x;
    const dy = b.y - a.y;
    const lenSq = dx * dx + dy * dy || 1;
    const t = Math.max(0, Math.min(1, ((clickX - a.x) * dx + (clickY - a.y) * dy) / lenSq));
    const dist = Math.hypot(clickX - (a.x + t * dx), clickY - (a.y + t * dy));
    if (dist < bestDist) {
      bestDist = dist;
      bestEdge = edge;
    }
  });
  if (!bestEdge) return;

  const idx = appState.blockedEdges.findIndex(
    ([u, v]) => (u === bestEdge.source && v === bestEdge.target) || (u === bestEdge.target && v === bestEdge.source)
  );
  if (idx >= 0) appState.blockedEdges.splice(idx, 1);
  else appState.blockedEdges.push([bestEdge.source, bestEdge.target]);
  el('blockedCount').textContent = String(appState.blockedEdges.length);
  runComparison(true);
}

function handleBuilderCanvasClick(clickX, clickY) {
  const sc = appState.scenario;
  if (!sc) return;
  const tool = el('bTool').value;
  const hitNode = findNearestNode(clickX, clickY);

  if (tool === 'add_node') {
    const tr = appState.lastTransform;
    const canvas = el('mapCanvas');
    const worldX = tr.minX + (clickX - tr.pad) / tr.scale;
    const worldY = tr.minY + (canvas.height - tr.pad - clickY) / tr.scale;
    const nextNum = sc.nodes.length + 1;
    const newId = `p_${nextNum}_${Date.now().toString().slice(-3)}`;
    const name = el('bNodeName').value.trim() || `Stop ${nextNum}`;
    sc.nodes.push({
      id: newId,
      name,
      x: Math.round(worldX * 10) / 10,
      y: Math.round(worldY * 10) / 10,
      demand: parseFloat(el('bNodeDemand').value) || 0,
      risk: parseFloat(el('bNodeRisk').value) || 0,
      tw_start: 0,
      tw_end: 24,
      service_time: 0.25,
    });
    if (sc.nodes.length === 1) sc.origin_id = newId;
    if (sc.nodes.length === 2) sc.destination_id = newId;
    el('bNodeName').value = '';
    el('statusNote').textContent = `Added ${name}. Total points: ${sc.nodes.length}.`;
  } else if (tool === 'connect_road' && hitNode) {
    if (!appState.connectFirstNodeId) {
      appState.connectFirstNodeId = hitNode.id;
      el('statusNote').textContent = `Select second point to connect from ${hitNode.name}...`;
    } else if (appState.connectFirstNodeId !== hitNode.id) {
      sc.edges.push({
        source: appState.connectFirstNodeId,
        target: hitNode.id,
        speed_limit: parseFloat(el('bRoadSpeed').value) || 40,
        one_way: el('bOneWay').checked,
        risk_score: 0,
      });
      el('statusNote').textContent = `Connected road to ${hitNode.name}.`;
      appState.connectFirstNodeId = null;
    } else {
      appState.connectFirstNodeId = null;
    }
  } else if (tool === 'set_origin' && hitNode) {
    sc.origin_id = hitNode.id;
    el('statusNote').textContent = `Depot / Origin set to ${hitNode.name}.`;
  } else if (tool === 'set_dest' && hitNode) {
    sc.destination_id = hitNode.id;
    el('statusNote').textContent = `Destination set to ${hitNode.name}.`;
  }
  drawGraph();
}

function setViewMode(mode) {
  appState.viewMode = mode;
  appState.connectFirstNodeId = null;
  const isPlanner = mode === 'planner';
  el('plannerControls').classList.toggle('hidden', !isPlanner);
  el('builderControls').classList.toggle('hidden', isPlanner);
  el('btnViewPlanner').classList.toggle('tab-active', isPlanner);
  el('btnViewBuilder').classList.toggle('tab-active', !isPlanner);
  el('canvasHint').textContent = isPlanner
    ? 'Click any road segment on the map to block or unblock it and trigger live rerouting.'
    : 'Builder Mode: click the map to add points, connect roads, and mark Origin/Destination, then click Save Map & Run.';
  drawGraph();
}

function startBlankCustomScenario() {
  const mapName = el('bMapName').value.trim() || 'Custom Delivery Map';
  appState.scenario = {
    id: `custom_${Date.now().toString().slice(-5)}`,
    name: mapName,
    description: 'User-built delivery network',
    coord_system: 'schematic',
    default_mode: 'tour',
    allow_implicit_edges: false,
    origin_id: 'depot',
    destination_id: 'stop_1',
    vehicle_speed: 40,
    cost_per_distance: 10,
    vehicle_capacity: 60,
    nodes: [
      { id: 'depot', name: 'Depot', x: 10, y: 10, demand: 0, risk: 0, tw_start: 0, tw_end: 24, service_time: 0.25 },
      { id: 'stop_1', name: 'Stop 1', x: 50, y: 35, demand: 15, risk: 2, tw_start: 0, tw_end: 24, service_time: 0.25 },
    ],
    edges: [{ source: 'depot', target: 'stop_1', speed_limit: 40, one_way: false }],
  };
  el('statusNote').textContent = 'Blank custom map created (Depot + Stop 1). Click map to add more stops and roads.';
  drawGraph();
}

async function saveAndRunCustomMap() {
  const sc = appState.scenario;
  if (!sc || sc.nodes.length < 2) {
    el('statusNote').textContent = 'Add at least 2 points before running.';
    return;
  }
  sc.name = el('bMapName').value.trim() || sc.name || 'Custom Map';
  sc.id = sc.name.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '') || `custom_${Date.now()}`;
  sc.allow_implicit_edges = sc.edges.length === 0;
  try {
    const saved = await saveScenarioApi(sc);
    const existingIdx = appState.scenarios.findIndex(s => s.id === saved.id);
    if (existingIdx >= 0) appState.scenarios[existingIdx] = saved;
    else {
      appState.scenarios.push(saved);
      el('scenarioSelect').appendChild(new Option(saved.name, saved.id));
    }
    el('scenarioSelect').value = saved.id;
    populateScenarioControls(saved);
    setViewMode('planner');
    await runComparison(true);
  } catch (err) {
    el('statusNote').textContent = `Save error: ${err.message}`;
  }
}

async function init() {
  const { scenarios, config } = await fetchInitialData();
  appState.scenarios = scenarios;
  appState.config = config;

  const prioSel = el('prioritySelect');
  const presets = Object.keys(config?.solver?.priority_presets || { balanced: [0.34, 0.33, 0.33] });
  presets.forEach(p => prioSel.appendChild(new Option(p, p)));
  prioSel.appendChild(new Option('custom', 'custom'));
  applyPresetToSliders(prioSel.value);

  const scSel = el('scenarioSelect');
  scenarios.forEach(s => scSel.appendChild(new Option(s.name, s.id)));
  const defId = config?.app?.default_scenario;
  const initialScenario = scenarios.find(s => s.id === defId) || scenarios[0];
  if (initialScenario) {
    scSel.value = initialScenario.id;
    populateScenarioControls(initialScenario);
  }

  scSel.addEventListener('change', () => {
    const sc = appState.scenarios.find(s => s.id === scSel.value);
    if (sc) {
      populateScenarioControls(sc);
      runComparison(true);
    }
  });
  el('modeSelect').addEventListener('change', () => {
    el('destGroup').style.display = el('modeSelect').value === 'point_to_point' ? 'block' : 'none';
    runComparison(true);
  });
  prioSel.addEventListener('change', () => {
    if (prioSel.value !== 'custom') applyPresetToSliders(prioSel.value);
    runComparison(true);
  });
  ['wCostSlider', 'wTimeSlider', 'wRiskSlider'].forEach(id => {
    el(id).addEventListener('input', () => {
      prioSel.value = 'custom';
      syncSliderLabels();
    });
    el(id).addEventListener('change', () => runComparison(true));
  });
  el('numVehicles').addEventListener('change', () => {
    if (parseInt(el('numVehicles').value, 10) > 1 && el('modeSelect').value !== 'tour') {
      el('modeSelect').value = 'tour';
      el('destGroup').style.display = 'none';
    }
    runComparison(true);
  });
  ['originSelect', 'destSelect', 'vehCapacity', 'chkBalance', 'chkTW', 'chkCap'].forEach(id => {
    el(id).addEventListener('change', () => runComparison(true));
  });
  el('btnRun').addEventListener('click', () => runComparison(true));
  el('btnResetBlocked').addEventListener('click', () => {
    appState.blockedEdges = [];
    el('blockedCount').textContent = '0';
    runComparison(true);
  });
  el('btnTheme').addEventListener('click', () => {
    document.documentElement.classList.toggle('dark');
    drawGraph();
  });
  el('btnExportCsv').addEventListener('click', () => {
    if (appState.scenario && appState.selectedAlgo) {
      downloadScheduleCsv(appState.scenario.id, appState.selectedAlgo, buildConstraints());
    }
  });
  el('btnViewPlanner').addEventListener('click', () => setViewMode('planner'));
  el('btnViewBuilder').addEventListener('click', () => setViewMode('builder'));
  el('btnBlankMap').addEventListener('click', startBlankCustomScenario);
  el('btnSaveAndRun').addEventListener('click', saveAndRunCustomMap);
  el('mapCanvas').addEventListener('click', evt => {
    const rect = evt.currentTarget.getBoundingClientRect();
    const x = evt.clientX - rect.left;
    const y = evt.clientY - rect.top;
    if (appState.viewMode === 'builder') handleBuilderCanvasClick(x, y);
    else handlePlannerCanvasClick(x, y);
  });
  window.addEventListener('resize', drawGraph);

  await runComparison(true);
}

init();
