import { compareRoutesApi, fetchInitialData, saveScenarioApi } from './api.js';
import { downloadScheduleCsv, formatRouteTrace, formatSolutionStatus } from './labs.js';

const el = id => document.getElementById(id);

const appState = {
  scenarios: [],
  config: null,
  scenario: null,
  plannerBackup: null, // restores Route Planner map when leaving Custom Map Builder
  comparison: null,
  selectedAlgo: null,
  selectedVehicleId: null, // null = All vehicles, number = highlighted vehicle_id
  showLabels: true,
  blockedEdges: [],
  capacityGroups: [], // [{ capacity, speed, count }]
  projectedNodes: new Map(),
  viewMode: 'planner', // 'planner' | 'builder'
  scenarioDirty: false,
  connectFirstNodeId: null,
  viewport: { panX: 0, panY: 0, zoom: 1.0 },
  drag: { mode: null, nodeId: null, startX: 0, startY: 0, origPanX: 0, origPanY: 0, moved: false },
  lastTransform: null,
};

function getDefaultCapacity() {
  return appState.scenario?.vehicle_capacity || appState.config?.defaults?.max_capacity || 60;
}

function getDefaultSpeed() {
  return appState.scenario?.vehicle_speed || appState.config?.defaults?.speed_units_per_hour || 40;
}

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
  if (sum <= 0) {
    const def = appState.config?.defaults;
    return { wc: def?.weight_cost ?? 0.34, wt: def?.weight_time ?? 0.33, wr: def?.weight_risk ?? 0.33 };
  }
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
  const vals = appState.config?.solver?.priority_presets?.[presetName];
  if (!vals) return;
  el('wCostSlider').value = String(Math.round(vals[0] * 100));
  el('wTimeSlider').value = String(Math.round(vals[1] * 100));
  el('wRiskSlider').value = String(Math.round(vals[2] * 100));
  syncSliderLabels();
}

/* ---------- Heterogeneous Fleet Groups (Capacity + Avg Speed + Count) ---------- */
function resetCapacityGroups(totalVehicles, defaultCap, defaultSpd) {
  appState.capacityGroups = [{ capacity: defaultCap, speed: defaultSpd, count: totalVehicles }];
  renderCapacityGroups();
}

function reconcileCapacityGroups(totalVehicles) {
  const capDef = appState.capacityGroups[0]?.capacity || getDefaultCapacity();
  const spdDef = appState.capacityGroups[0]?.speed || getDefaultSpeed();
  if (appState.capacityGroups.length === 0) {
    appState.capacityGroups = [{ capacity: capDef, speed: spdDef, count: totalVehicles }];
  }
  let used = 0;
  const clean = [];
  for (const grp of appState.capacityGroups) {
    if (used >= totalVehicles) break;
    const cnt = Math.max(1, Math.min(totalVehicles - used, Math.floor(grp.count) || 1));
    clean.push({
      capacity: Math.max(1, Number(grp.capacity) || capDef),
      speed: Math.max(0.5, Number(grp.speed) || spdDef),
      count: cnt,
    });
    used += cnt;
  }
  if (used < totalVehicles) {
    clean.push({ capacity: capDef, speed: spdDef, count: totalVehicles - used });
  }
  appState.capacityGroups = clean;
}

function renderCapacityGroups() {
  const totalVeh = Math.max(1, parseInt(el('numVehicles').value, 10) || 1);
  const container = el('capacityGroups');
  container.innerHTML = '';

  let assigned = 0;
  appState.capacityGroups.forEach((grp, idx) => {
    assigned += grp.count;
    const row = document.createElement('div');
    row.className = 'fleet-row';

    const capWrap = document.createElement('div');
    const capLbl = document.createElement('label');
    capLbl.textContent = idx === 0 ? 'G1 Cap' : `G${idx + 1} Cap`;
    const capIn = document.createElement('input');
    capIn.type = 'number';
    capIn.min = '1';
    capIn.step = '5';
    capIn.value = String(grp.capacity);
    capIn.addEventListener('change', () => {
      grp.capacity = Math.max(1, parseFloat(capIn.value) || getDefaultCapacity());
      runComparison(true);
    });
    capWrap.append(capLbl, capIn);

    const spdWrap = document.createElement('div');
    const spdLbl = document.createElement('label');
    spdLbl.textContent = 'Avg Spd';
    const spdIn = document.createElement('input');
    spdIn.type = 'number';
    spdIn.min = '0.5';
    spdIn.step = '2';
    spdIn.value = String(grp.speed);
    spdIn.addEventListener('change', () => {
      grp.speed = Math.max(0.5, parseFloat(spdIn.value) || getDefaultSpeed());
      runComparison(true);
    });
    spdWrap.append(spdLbl, spdIn);

    const cntWrap = document.createElement('div');
    const cntLbl = document.createElement('label');
    cntLbl.textContent = 'Vehs';
    const cntIn = document.createElement('input');
    cntIn.type = 'number';
    cntIn.min = '1';
    cntIn.max = String(totalVeh);
    cntIn.value = String(grp.count);
    cntIn.disabled = totalVeh === 1 && idx === 0;
    cntIn.addEventListener('change', () => {
      const requested = Math.max(1, parseInt(cntIn.value, 10) || 1);
      let before = 0;
      for (let k = 0; k < idx; k++) before += appState.capacityGroups[k].count;
      grp.count = Math.min(Math.max(1, totalVeh - before), requested);
      appState.capacityGroups = appState.capacityGroups.slice(0, idx + 1);
      reconcileCapacityGroups(totalVeh);
      renderCapacityGroups();
      runComparison(true);
    });
    cntWrap.append(cntLbl, cntIn);

    const rmBtn = document.createElement('button');
    rmBtn.type = 'button';
    rmBtn.className = 'tiny';
    rmBtn.textContent = '×';
    rmBtn.title = 'Remove group';
    rmBtn.style.visibility = appState.capacityGroups.length > 1 ? 'visible' : 'hidden';
    rmBtn.addEventListener('click', () => {
      appState.capacityGroups.splice(idx, 1);
      reconcileCapacityGroups(totalVeh);
      renderCapacityGroups();
      runComparison(true);
    });

    row.append(capWrap, spdWrap, cntWrap, rmBtn);
    container.appendChild(row);
  });

  const badge = el('capAllocStatus');
  badge.textContent = `${assigned} / ${totalVeh} veh`;
  badge.className = assigned === totalVeh ? 'pill ok' : 'pill warn';
}

function getExpandedVehicleArrays(numVeh) {
  const caps = [];
  const spds = [];
  appState.capacityGroups.forEach(g => {
    for (let i = 0; i < g.count; i++) {
      caps.push(g.capacity);
      spds.push(g.speed);
    }
  });
  return { caps: caps.slice(0, numVeh), spds: spds.slice(0, numVeh) };
}

function buildConstraints() {
  const mode = el('modeSelect').value;
  const priority = el('prioritySelect').value;
  const weights = getNormalizedSliderWeights();
  const numVeh = Math.max(1, parseInt(el('numVehicles').value, 10) || 1);
  const { caps, spds } = getExpandedVehicleArrays(numVeh);

  const minRaw = el('minRoadSpeed').value.trim();
  const maxRaw = el('maxRoadSpeed').value.trim();
  const minRoadSpeed = minRaw !== '' ? Math.max(0.5, parseFloat(minRaw)) : null;
  const maxRoadSpeed = maxRaw !== '' ? Math.max(0.5, parseFloat(maxRaw)) : null;

  return {
    mode,
    priority,
    origin_id: el('originSelect').value,
    destination_id: mode === 'point_to_point' ? el('destSelect').value : null,
    num_vehicles: mode === 'tour' ? numVeh : 1,
    vehicle_capacity: caps[0] || getDefaultCapacity(),
    vehicle_capacities: mode === 'tour' ? caps : [],
    vehicle_speed: mode === 'point_to_point' ? spds[0] : null,
    vehicle_speeds: spds,
    balance_loads: el('chkBalance').checked,
    min_road_speed: minRoadSpeed,
    max_road_speed: maxRoadSpeed,
    uniform_road_speed: el('chkUniformSpeed').checked,
    enforce_time_windows: el('chkTW').checked,
    enforce_capacity: el('chkCap').checked,
    weight_cost: weights.wc,
    weight_time: weights.wt,
    weight_risk: weights.wr,
    blocked_edges: appState.blockedEdges,
  };
}

function refreshScenarioDropdownHeaders() {
  const scenario = appState.scenario;
  if (!scenario) return;
  el('scenarioSubtitle').textContent = `${scenario.name} · ${scenario.nodes.length} nodes · ${(scenario.edges || []).length} roads`;
  el('scenarioDesc').textContent = scenario.description || '';
  const totalDemand = scenario.nodes.reduce((acc, n) => acc + (n.demand || 0), 0);
  el('scenarioMeta').innerHTML = `
    <span class="pill">${scenario.nodes.length} stops</span>
    <span class="pill">${(scenario.edges || []).length} roads</span>
    <span class="pill">${scenario.coord_system} (${scenario.distance_unit || 'km'})</span>
    <span class="pill">Load ${totalDemand.toFixed(0)}</span>
    ${scenario.use_time_dependent ? '<span class="pill ok">Time-Dep</span>' : ''}
  `;
}

function populateScenarioControls(scenario) {
  appState.scenario = scenario;
  appState.blockedEdges = [];
  (scenario.edges || []).forEach(edge => {
    if (edge.blocked) appState.blockedEdges.push([edge.source, edge.target]);
  });

  refreshScenarioDropdownHeaders();
  el('modeSelect').value = scenario.default_mode || 'tour';
  el('numVehicles').value = '1';
  resetCapacityGroups(1, getDefaultCapacity(), getDefaultSpeed());

  el('minRoadSpeed').value = '';
  el('maxRoadSpeed').value = '';
  el('chkUniformSpeed').checked = false;
  el('bRoadSpeed').value = String(getDefaultSpeed());
  el('bAllMaxSpeed').value = String(getDefaultSpeed());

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

  appState.viewport = { panX: 0, panY: 0, zoom: 1.0 };
  el('zoomLabel').textContent = '100%';
}

/* ---------- Canvas Rendering, Pan, Zoom & Vehicle Highlighting ---------- */
function computeCanvasTransform(canvas, scenario) {
  const pts = scenario.nodes.map(n => ({ node: n, ...getNodeCoords(n) }));
  let minX = pts.length ? Math.min(...pts.map(p => p.x)) : 0;
  let maxX = pts.length ? Math.max(...pts.map(p => p.x)) : 100;
  let minY = pts.length ? Math.min(...pts.map(p => p.y)) : 0;
  let maxY = pts.length ? Math.max(...pts.map(p => p.y)) : 100;
  if (maxX - minX < 1e-3) { minX -= 5; maxX += 5; }
  if (maxY - minY < 1e-3) { minY -= 5; maxY += 5; }

  const pad = 40;
  const baseScale = Math.min(
    (canvas.width - 2 * pad) / (maxX - minX),
    (canvas.height - 2 * pad) / (maxY - minY)
  );
  const scale = baseScale * appState.viewport.zoom;
  const midWorldX = (minX + maxX) / 2;
  const midWorldY = (minY + maxY) / 2;
  const centerX = canvas.width / 2 + appState.viewport.panX;
  const centerY = canvas.height / 2 + appState.viewport.panY;

  return {
    scale,
    worldToCanvas: (wx, wy) => ({
      x: centerX + (wx - midWorldX) * scale,
      y: centerY - (wy - midWorldY) * scale,
    }),
    canvasToWorld: (cx, cy) => ({
      x: midWorldX + (cx - centerX) / scale,
      y: midWorldY - (cy - centerY) / scale,
    }),
  };
}

function drawPathLine(ctx, pathIds, color, width, dash = []) {
  if (!pathIds || pathIds.length < 2) return;
  ctx.beginPath();
  ctx.setLineDash(dash);
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  pathIds.forEach((id, idx) => {
    const p = appState.projectedNodes.get(id);
    if (!p) return;
    if (idx === 0) ctx.moveTo(p.x, p.y);
    else ctx.lineTo(p.x, p.y);
  });
  ctx.stroke();
  ctx.setLineDash([]);
}

function drawGraph() {
  const canvas = el('mapCanvas');
  const scenario = appState.scenario;
  if (!canvas || !scenario) return;

  const rect = canvas.getBoundingClientRect();
  canvas.width = Math.max(300, Math.floor(rect.width || 680));
  canvas.height = Math.max(160, Math.floor(rect.height || 320));
  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, canvas.width, canvas.height);

  const tr = computeCanvasTransform(canvas, scenario);
  appState.lastTransform = tr;
  appState.projectedNodes.clear();
  scenario.nodes.forEach(node => {
    const w = getNodeCoords(node);
    const c = tr.worldToCanvas(w.x, w.y);
    appState.projectedNodes.set(node.id, { x: c.x, y: c.y, node });
  });

  const blockedSet = new Set(
    appState.blockedEdges.flatMap(([u, v]) => [`${u}|${v}`, `${v}|${u}`])
  );

  (scenario.edges || []).forEach(edge => {
    const a = appState.projectedNodes.get(edge.source);
    const b = appState.projectedNodes.get(edge.target);
    if (!a || !b) return;
    const isClosed = Boolean(edge.blocked) || blockedSet.has(`${edge.source}|${edge.target}`);
    ctx.beginPath();
    ctx.setLineDash(isClosed ? [6, 5] : []);
    ctx.strokeStyle = isClosed ? '#ef4444' : '#94a3b8';
    ctx.lineWidth = isClosed ? 2.2 : 1.4;
    ctx.moveTo(a.x, a.y);
    ctx.lineTo(b.x, b.y);
    ctx.stroke();

    if (appState.viewMode === 'builder' && (edge.speed_limit || edge.distance)) {
      ctx.setLineDash([]);
      ctx.fillStyle = '#64748b';
      ctx.font = '10px system-ui, sans-serif';
      const parts = [];
      if (isClosed) parts.push('CLOSED');
      if (edge.distance) parts.push(`${edge.distance}${scenario.distance_unit || 'km'}`);
      if (edge.speed_limit) parts.push(`max ${edge.speed_limit}`);
      ctx.fillText(parts.join(' · '), (a.x + b.x) / 2 + 4, (a.y + b.y) / 2 - 4);
    }
  });
  ctx.setLineDash([]);

  // Active solver route(s) with selectable single-vehicle highlighting
  if (appState.viewMode === 'planner') {
    const activeSol = (appState.comparison?.solutions || []).find(
      s => s.algorithm === appState.selectedAlgo
    );
    if (activeSol) {
      if (activeSol.vehicle_routes && activeSol.vehicle_routes.length > 0) {
        if (appState.selectedVehicleId != null) {
          activeSol.vehicle_routes
            .filter(vr => vr.vehicle_id !== appState.selectedVehicleId)
            .forEach(vr => drawPathLine(ctx, vr.path_ids, 'rgba(148, 163, 184, 0.35)', 2.0, [4, 4]));
          const chosen = activeSol.vehicle_routes.find(vr => vr.vehicle_id === appState.selectedVehicleId);
          if (chosen) drawPathLine(ctx, chosen.path_ids, '#2563eb', 3.8);
        } else {
          activeSol.vehicle_routes.forEach(vr => drawPathLine(ctx, vr.path_ids, 'rgba(37, 99, 235, 0.55)', 2.8));
        }
      } else {
        drawPathLine(ctx, activeSol.path_ids, '#2563eb', 3.4);
      }
    }
  }

  const originId = appState.viewMode === 'builder' ? scenario.origin_id : el('originSelect').value;
  const destId = appState.viewMode === 'builder' ? scenario.destination_id : el('destSelect').value;
  const textColor = getComputedStyle(document.documentElement).getPropertyValue('--text') || '#0f172a';
  appState.projectedNodes.forEach(({ x, y, node }) => {
    const isSel = node.id === appState.connectFirstNodeId;
    ctx.beginPath();
    ctx.arc(x, y, isSel || node.id === originId || node.id === destId ? 6.5 : 4.8, 0, Math.PI * 2);
    ctx.fillStyle = isSel
      ? '#9333ea'
      : node.id === originId
        ? '#059669'
        : node.id === destId
          ? '#d97706'
          : '#334155';
    ctx.fill();
    if (appState.showLabels) {
      ctx.fillStyle = textColor;
      ctx.font = '11px system-ui, sans-serif';
      ctx.fillText(node.demand > 0 ? `${node.name} (${node.demand})` : node.name, x + 7, y + 3);
    }
  });
}

/* ---------- Comparison Table, Priority Sorting & Vehicle Route List ---------- */
function sortSolutionsForPriority(solutions) {
  return [...solutions].sort((a, b) => {
    if (a.is_feasible !== b.is_feasible) return a.is_feasible ? -1 : 1;
    return a.objective_score - b.objective_score;
  });
}

function renderVehicleRoutesList(activeSolution) {
  const box = el('vehicleRoutesList');
  box.innerHTML = '';
  const routes = activeSolution?.vehicle_routes || [];
  if (routes.length === 0) {
    box.classList.add('hidden');
    appState.selectedVehicleId = null;
    return;
  }
  box.classList.remove('hidden');
  if (appState.selectedVehicleId != null && !routes.some(r => r.vehicle_id === appState.selectedVehicleId)) {
    appState.selectedVehicleId = null;
  }

  const allBtn = document.createElement('button');
  allBtn.type = 'button';
  allBtn.className = `veh-btn${appState.selectedVehicleId === null ? ' selected' : ''}`;
  allBtn.textContent = `All Vehicles (${routes.length})`;
  allBtn.addEventListener('click', () => {
    appState.selectedVehicleId = null;
    renderVehicleRoutesList(activeSolution);
    el('routeTrace').textContent = formatRouteTrace(activeSolution, null);
    drawGraph();
  });
  box.appendChild(allBtn);

  routes.forEach(vr => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = `veh-btn${appState.selectedVehicleId === vr.vehicle_id ? ' selected' : ''}`;
    const capTxt = vr.capacity_limit != null ? `/${vr.capacity_limit}` : '';
    const spdTxt = vr.avg_speed != null ? ` · ${vr.avg_speed}spd` : '';
    btn.textContent = `Vehicle ${vr.vehicle_id} (${vr.total_load.toFixed(0)}${capTxt} load${spdTxt} · ${vr.total_distance.toFixed(1)})`;
    btn.addEventListener('click', () => {
      appState.selectedVehicleId = vr.vehicle_id;
      renderVehicleRoutesList(activeSolution);
      el('routeTrace').textContent = formatRouteTrace(activeSolution, vr.vehicle_id);
      drawGraph();
    });
    box.appendChild(btn);
  });
}

function renderComparison(res, { resetSelection = false } = {}) {
  appState.comparison = res;
  const ranked = sortSolutionsForPriority(res.solutions || []);
  const bestAlgo = res.recommended_algorithm || ranked[0]?.algorithm || null;

  if (resetSelection || !appState.selectedAlgo || !ranked.some(s => s.algorithm === appState.selectedAlgo)) {
    appState.selectedAlgo = bestAlgo;
    appState.selectedVehicleId = null;
  }

  const tbody = el('compareTableBody');
  tbody.innerHTML = '';
  const unit = res.distance_unit || 'km';

  ranked.forEach((sol, idx) => {
    const tr = document.createElement('tr');
    if (sol.algorithm === appState.selectedAlgo) tr.classList.add('active');
    const st = formatSolutionStatus(sol, idx);
    tr.innerHTML = `
      <td>${idx + 1}</td>
      <td>${sol.display_name}</td>
      <td>${sol.theoretical_bound || 'Heuristic'}</td>
      <td>${sol.total_distance.toFixed(2)} ${unit}</td>
      <td>${sol.total_time.toFixed(2)} h</td>
      <td>$${sol.total_cost.toFixed(2)}</td>
      <td>${sol.cumulative_risk.toFixed(1)}</td>
      <td><span class="${st.ok ? 'badge-ok' : 'badge-bad'}">${st.text}</span></td>
    `;
    tr.addEventListener('click', () => {
      appState.selectedAlgo = sol.algorithm;
      appState.selectedVehicleId = null;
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
    renderVehicleRoutesList(active);
    el('routeTrace').textContent = formatRouteTrace(active, appState.selectedVehicleId);
  }
  drawGraph();
}

async function runComparison(resetSelection = true) {
  if (!appState.scenario || appState.scenario.nodes.length < 2) return;
  el('statusNote').textContent = 'Running solvers...';
  try {
    const isSaved = appState.scenarios.some(s => s.id === appState.scenario.id);
    const useIdOnly = isSaved && appState.viewMode === 'planner' && !appState.scenarioDirty;
    const res = await compareRoutesApi({
      scenario_id: useIdOnly ? appState.scenario.id : null,
      scenario: useIdOnly ? null : appState.scenario,
      constraints: buildConstraints(),
      include_pareto: false,
    });
    renderComparison(res, { resetSelection });
    el('statusNote').textContent = `Ranked ${res.solutions.length} algorithms for ${res.priority} priority.`;
  } catch (err) {
    el('statusNote').textContent = `Error: ${err.message}`;
  }
}

/* ---------- Canvas Hit Testing & Interactive Mouse Handling ---------- */
function findNearestNode(clickX, clickY, maxDist = 14) {
  let best = null;
  let minD = maxDist;
  appState.projectedNodes.forEach(({ x, y, node }) => {
    const d = Math.hypot(clickX - x, clickY - y);
    if (d < minD) { minD = d; best = node; }
  });
  return best;
}

function findNearestEdge(clickX, clickY, maxDist = 12) {
  const edges = appState.scenario?.edges || [];
  let bestEdge = null;
  let bestDist = maxDist;
  edges.forEach(edge => {
    const a = appState.projectedNodes.get(edge.source);
    const b = appState.projectedNodes.get(edge.target);
    if (!a || !b) return;
    const dx = b.x - a.x;
    const dy = b.y - a.y;
    const lenSq = dx * dx + dy * dy || 1;
    const t = Math.max(0, Math.min(1, ((clickX - a.x) * dx + (clickY - a.y) * dy) / lenSq));
    const dist = Math.hypot(clickX - (a.x + t * dx), clickY - (a.y + t * dy));
    if (dist < bestDist) { bestDist = dist; bestEdge = edge; }
  });
  return bestEdge;
}

function toggleEdgeBlockedPlanner(edge) {
  const idx = appState.blockedEdges.findIndex(
    ([u, v]) => (u === edge.source && v === edge.target) || (u === edge.target && v === edge.source)
  );
  if (idx >= 0) {
    appState.blockedEdges.splice(idx, 1);
    if (edge.blocked) {
      edge.blocked = false;
      appState.scenarioDirty = true;
    }
  } else {
    appState.blockedEdges.push([edge.source, edge.target]);
    edge.blocked = true;
  }
  el('blockedCount').textContent = String(appState.blockedEdges.length);
  runComparison(true);
}

function handleBuilderClick(clickX, clickY) {
  const sc = appState.scenario;
  if (!sc) return;
  const tool = el('bTool').value;
  const hitNode = findNearestNode(clickX, clickY);
  const hitEdge = findNearestEdge(clickX, clickY);

  if (tool === 'add_node' && !hitNode) {
    const w = appState.lastTransform.canvasToWorld(clickX, clickY);
    const nextNum = sc.nodes.length + 1;
    const newId = `p_${nextNum}_${Date.now().toString().slice(-3)}`;
    const name = el('bNodeName').value.trim() || `Stop ${nextNum}`;
    const nodeObj = {
      id: newId,
      name,
      x: Math.round(w.x * 10) / 10,
      y: Math.round(w.y * 10) / 10,
      demand: parseFloat(el('bNodeDemand').value) || 0,
      risk: parseFloat(el('bNodeRisk').value) || 0,
      tw_start: 0,
      tw_end: 24,
      service_time: 0.25,
    };
    if (sc.coord_system === 'geo') {
      nodeObj.lon = nodeObj.x;
      nodeObj.lat = -nodeObj.y;
    }
    sc.nodes.push(nodeObj);
    if (sc.nodes.length === 1) sc.origin_id = newId;
    if (sc.nodes.length === 2) sc.destination_id = newId;
    el('bNodeName').value = '';
    el('statusNote').textContent = `Added ${name}. Total points: ${sc.nodes.length}.`;
  } else if (tool === 'connect_road' && hitNode) {
    if (!appState.connectFirstNodeId) {
      appState.connectFirstNodeId = hitNode.id;
      el('statusNote').textContent = `Select second point to connect from ${hitNode.name}...`;
    } else if (appState.connectFirstNodeId !== hitNode.id) {
      const closed = el('bRoadClosed').checked;
      const distRaw = el('bRoadDist').value.trim();
      const customDist = distRaw !== '' ? Math.max(0.1, parseFloat(distRaw)) : null;
      sc.edges.push({
        source: appState.connectFirstNodeId,
        target: hitNode.id,
        distance: customDist,
        speed_limit: parseFloat(el('bRoadSpeed').value) || getDefaultSpeed(),
        one_way: el('bOneWay').checked,
        blocked: closed,
        risk_score: 0,
      });
      if (closed) appState.blockedEdges.push([appState.connectFirstNodeId, hitNode.id]);
      el('blockedCount').textContent = String(appState.blockedEdges.length);
      el('statusNote').textContent = `Connected road (${closed ? 'Closed' : 'Open'}) to ${hitNode.name}.`;
      appState.connectFirstNodeId = null;
    } else {
      appState.connectFirstNodeId = null;
    }
  } else if (tool === 'toggle_road' && hitEdge) {
    hitEdge.blocked = !hitEdge.blocked;
    appState.blockedEdges = sc.edges.filter(e => e.blocked).map(e => [e.source, e.target]);
    el('blockedCount').textContent = String(appState.blockedEdges.length);
    el('statusNote').textContent = `Road ${hitEdge.source} -> ${hitEdge.target} marked ${hitEdge.blocked ? 'CLOSED' : 'OPEN'}.`;
  } else if (tool === 'delete_item') {
    if (hitNode) {
      if (sc.nodes.length <= 2) {
        el('statusNote').textContent = 'Map must keep at least 2 points.';
        return;
      }
      sc.nodes = sc.nodes.filter(n => n.id !== hitNode.id);
      sc.edges = sc.edges.filter(e => e.source !== hitNode.id && e.target !== hitNode.id);
      if (sc.origin_id === hitNode.id) sc.origin_id = sc.nodes[0].id;
      if (sc.destination_id === hitNode.id) sc.destination_id = sc.nodes[sc.nodes.length - 1].id;
      el('statusNote').textContent = `Deleted point ${hitNode.name} and connected roads.`;
    } else if (hitEdge) {
      sc.edges = sc.edges.filter(e => e !== hitEdge);
      appState.blockedEdges = sc.edges.filter(e => e.blocked).map(e => [e.source, e.target]);
      el('blockedCount').textContent = String(appState.blockedEdges.length);
      el('statusNote').textContent = `Deleted road ${hitEdge.source} -> ${hitEdge.target}.`;
    }
  } else if (tool === 'set_origin' && hitNode) {
    sc.origin_id = hitNode.id;
    el('statusNote').textContent = `Depot / Origin set to ${hitNode.name}.`;
  } else if (tool === 'set_dest' && hitNode) {
    sc.destination_id = hitNode.id;
    el('statusNote').textContent = `Destination set to ${hitNode.name}.`;
  }
  refreshScenarioDropdownHeaders();
  drawGraph();
}

function setupCanvasInteractions() {
  const canvas = el('mapCanvas');

  canvas.addEventListener('mousedown', evt => {
    const rect = canvas.getBoundingClientRect();
    const x = evt.clientX - rect.left;
    const y = evt.clientY - rect.top;
    const tool = el('bTool').value;
    const canDragNode = appState.viewMode === 'builder' && (tool === 'move_node' || tool === 'add_node');
    const hitNode = canDragNode ? findNearestNode(x, y) : null;

    appState.drag = {
      mode: hitNode && evt.button === 0 ? 'node' : 'pan',
      nodeId: hitNode ? hitNode.id : null,
      startX: x,
      startY: y,
      origPanX: appState.viewport.panX,
      origPanY: appState.viewport.panY,
      moved: false,
    };
    if (hitNode) canvas.classList.add('dragging-node');
  });

  window.addEventListener('mousemove', evt => {
    if (!appState.drag.mode) return;
    const rect = canvas.getBoundingClientRect();
    const x = evt.clientX - rect.left;
    const y = evt.clientY - rect.top;
    if (Math.hypot(x - appState.drag.startX, y - appState.drag.startY) > 4) {
      appState.drag.moved = true;
    }
    if (!appState.drag.moved) return;

    if (appState.drag.mode === 'pan') {
      appState.viewport.panX = appState.drag.origPanX + (x - appState.drag.startX);
      appState.viewport.panY = appState.drag.origPanY + (y - appState.drag.startY);
      drawGraph();
    } else if (appState.drag.mode === 'node' && appState.drag.nodeId && appState.lastTransform) {
      const node = appState.scenario?.nodes.find(n => n.id === appState.drag.nodeId);
      if (node) {
        const w = appState.lastTransform.canvasToWorld(x, y);
        node.x = Math.round(w.x * 10) / 10;
        node.y = Math.round(w.y * 10) / 10;
        if (appState.scenario.coord_system === 'geo') {
          node.lon = node.x;
          node.lat = -node.y;
        }
        drawGraph();
      }
    }
  });

  window.addEventListener('mouseup', evt => {
    if (!appState.drag.mode) return;
    const wasMoved = appState.drag.moved;
    const dragMode = appState.drag.mode;
    appState.drag.mode = null;
    canvas.classList.remove('dragging-node');

    if (wasMoved && dragMode === 'node') {
      el('statusNote').textContent = 'Point position updated.';
      return;
    }
    if (wasMoved) return;

    const rect = canvas.getBoundingClientRect();
    const x = evt.clientX - rect.left;
    const y = evt.clientY - rect.top;
    if (x < 0 || y < 0 || x > rect.width || y > rect.height) return;

    if (appState.viewMode === 'builder') {
      handleBuilderClick(x, y);
    } else {
      const hitEdge = findNearestEdge(x, y);
      if (hitEdge) toggleEdgeBlockedPlanner(hitEdge);
    }
  });

  canvas.addEventListener('wheel', evt => {
    evt.preventDefault();
    const rect = canvas.getBoundingClientRect();
    const mx = evt.clientX - rect.left - rect.width / 2;
    const my = evt.clientY - rect.top - rect.height / 2;
    const factor = evt.deltaY < 0 ? 1.12 : 0.89;
    const oldZ = appState.viewport.zoom;
    const newZ = Math.max(0.35, Math.min(6.0, oldZ * factor));
    const ratio = newZ / oldZ;
    appState.viewport.panX = mx - (mx - appState.viewport.panX) * ratio;
    appState.viewport.panY = my - (my - appState.viewport.panY) * ratio;
    appState.viewport.zoom = newZ;
    el('zoomLabel').textContent = `${Math.round(newZ * 100)}%`;
    drawGraph();
  }, { passive: false });
}

/* ---------- Collapsible & Mouse-Draggable Side / Bottom Panels ---------- */
function setupPanelResizingAndToggles() {
  const sidebar = el('leftSidebar');
  const bottom = el('bottomPanel');
  const leftResizer = el('leftResizer');
  const bottomResizer = el('bottomResizer');

  let activeResize = null;
  leftResizer.addEventListener('mousedown', evt => {
    evt.preventDefault();
    activeResize = { kind: 'left', startX: evt.clientX, startW: sidebar.getBoundingClientRect().width };
    leftResizer.classList.add('dragging');
  });
  bottomResizer.addEventListener('mousedown', evt => {
    evt.preventDefault();
    activeResize = { kind: 'bottom', startY: evt.clientY, startH: bottom.getBoundingClientRect().height };
    bottomResizer.classList.add('dragging');
  });

  window.addEventListener('mousemove', evt => {
    if (!activeResize) return;
    if (activeResize.kind === 'left') {
      const w = Math.max(240, Math.min(540, activeResize.startW + (evt.clientX - activeResize.startX)));
      sidebar.classList.remove('collapsed');
      sidebar.style.width = `${w}px`;
    } else {
      const h = Math.max(100, Math.min(480, activeResize.startH - (evt.clientY - activeResize.startY)));
      bottom.classList.remove('collapsed');
      bottom.style.height = `${h}px`;
    }
    drawGraph();
  });
  window.addEventListener('mouseup', () => {
    if (!activeResize) return;
    activeResize = null;
    leftResizer.classList.remove('dragging');
    bottomResizer.classList.remove('dragging');
  });

  el('btnToggleSidebar').addEventListener('click', () => {
    const collapsed = sidebar.classList.toggle('collapsed');
    leftResizer.classList.toggle('hidden', collapsed);
    setTimeout(drawGraph, 20);
  });
  el('btnToggleBottom').addEventListener('click', () => {
    const collapsed = bottom.classList.toggle('collapsed');
    bottomResizer.classList.toggle('hidden', collapsed);
    setTimeout(drawGraph, 20);
  });

  if (typeof ResizeObserver !== 'undefined') {
    new ResizeObserver(() => drawGraph()).observe(el('mapCanvas').parentElement);
  }
}

/* ---------- Custom Map Builder Mode Switching & Snapshot Restore ---------- */
function setViewMode(mode, { commitBuilder = false } = {}) {
  if (mode === appState.viewMode) return;
  appState.connectFirstNodeId = null;

  if (mode === 'builder') {
    // Save active Planner state so leaving Builder without saving restores Planner cleanly
    appState.plannerBackup = {
      scenario: structuredClone(appState.scenario),
      blockedEdges: structuredClone(appState.blockedEdges),
      scenarioDirty: appState.scenarioDirty,
      selectedId: el('scenarioSelect').value,
    };
    appState.scenario = structuredClone(appState.scenario);
  } else if (!commitBuilder && appState.plannerBackup) {
    appState.scenario = appState.plannerBackup.scenario;
    appState.blockedEdges = appState.plannerBackup.blockedEdges;
    appState.scenarioDirty = appState.plannerBackup.scenarioDirty;
    el('scenarioSelect').value = appState.plannerBackup.selectedId;
    populateScenarioControls(appState.scenario);
    runComparison(true);
  }

  appState.viewMode = mode;
  const isPlanner = mode === 'planner';
  el('plannerControls').classList.toggle('hidden', !isPlanner);
  el('builderControls').classList.toggle('hidden', isPlanner);
  el('btnViewPlanner').classList.toggle('tab-active', isPlanner);
  el('btnViewBuilder').classList.toggle('tab-active', !isPlanner);
  el('mapCanvas').classList.toggle('builder-crosshair', !isPlanner);
  el('canvasHint').textContent = isPlanner
    ? 'Drag empty map to pan, scroll to zoom, click any road to open/close it.'
    : 'Builder Mode: drag points, add stops, connect roads with distance/speed, or delete items.';
  refreshScenarioDropdownHeaders();
  drawGraph();
}

function startBlankCustomScenario() {
  const mapName = el('bMapName').value.trim() || 'Custom Delivery Network';
  const defSpeed = getDefaultSpeed();
  const defCap = getDefaultCapacity();
  appState.scenario = {
    id: `custom_${Date.now().toString().slice(-5)}`,
    name: mapName,
    description: 'User-built delivery network',
    coord_system: 'schematic',
    default_mode: 'tour',
    allow_implicit_edges: false,
    origin_id: 'depot',
    destination_id: 'stop_1',
    vehicle_speed: defSpeed,
    cost_per_distance: appState.config?.defaults?.cost_per_unit_distance || 10,
    vehicle_capacity: defCap,
    nodes: [
      { id: 'depot', name: 'Depot', x: 10, y: 10, demand: 0, risk: 0, tw_start: 0, tw_end: 24, service_time: 0.25 },
      { id: 'stop_1', name: 'Stop 1', x: 50, y: 35, demand: 15, risk: 2, tw_start: 0, tw_end: 24, service_time: 0.25 },
    ],
    edges: [{ source: 'depot', target: 'stop_1', speed_limit: defSpeed, one_way: false, blocked: false }],
  };
  appState.blockedEdges = [];
  appState.viewport = { panX: 0, panY: 0, zoom: 1.0 };
  el('blockedCount').textContent = '0';
  el('statusNote').textContent = 'Blank map created. Drag existing points or click to add more.';
  refreshScenarioDropdownHeaders();
  drawGraph();
}

async function saveAndRunCustomMap() {
  const sc = appState.scenario;
  if (!sc || sc.nodes.length < 2) {
    el('statusNote').textContent = 'Add at least 2 points before saving.';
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
      el('scenarioSelect').appendChild(new Option(`${saved.name} (${saved.nodes.length} stops · ${saved.default_mode})`, saved.id));
    }
    el('scenarioSelect').value = saved.id;
    appState.scenarioDirty = false;
    populateScenarioControls(saved);
    setViewMode('planner', { commitBuilder: true });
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
  const presets = Object.keys(config?.solver?.priority_presets || {});
  presets.forEach(p => prioSel.appendChild(new Option(p, p)));
  prioSel.appendChild(new Option('custom', 'custom'));
  if (presets.length) applyPresetToSliders(prioSel.value);

  const scSel = el('scenarioSelect');
  scenarios.forEach(s => {
    scSel.appendChild(new Option(`${s.name} (${s.nodes.length} stops · ${s.default_mode})`, s.id));
  });
  const defId = config?.app?.default_scenario;
  const initialScenario = scenarios.find(s => s.id === defId) || scenarios[0];
  if (initialScenario) {
    scSel.value = initialScenario.id;
    appState.scenarioDirty = false;
    populateScenarioControls(initialScenario);
  }

  scSel.addEventListener('change', () => {
    const sc = appState.scenarios.find(s => s.id === scSel.value);
    if (sc) {
      appState.scenarioDirty = false;
      populateScenarioControls(structuredClone(sc));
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
    const n = Math.max(1, parseInt(el('numVehicles').value, 10) || 1);
    el('numVehicles').value = String(n);
    if (n > 1 && el('modeSelect').value !== 'tour') {
      el('modeSelect').value = 'tour';
      el('destGroup').style.display = 'none';
    }
    reconcileCapacityGroups(n);
    renderCapacityGroups();
    runComparison(true);
  });
  ['originSelect', 'destSelect', 'minRoadSpeed', 'maxRoadSpeed', 'chkUniformSpeed', 'chkBalance', 'chkTW', 'chkCap'].forEach(id => {
    el(id).addEventListener('change', () => runComparison(true));
  });

  el('btnRun').addEventListener('click', () => runComparison(true));
  el('btnResetBlocked').addEventListener('click', () => {
    appState.blockedEdges = [];
    (appState.scenario?.edges || []).forEach(e => { e.blocked = false; });
    el('blockedCount').textContent = '0';
    runComparison(true);
  });
  el('btnToggleLabels').addEventListener('click', () => {
    appState.showLabels = !appState.showLabels;
    el('btnToggleLabels').textContent = `Labels: ${appState.showLabels ? 'ON' : 'OFF'}`;
    drawGraph();
  });
  el('btnTheme').addEventListener('click', () => {
    document.documentElement.classList.toggle('dark');
    drawGraph();
  });
  el('btnExportCsv').addEventListener('click', () => {
    if (appState.scenario && appState.selectedAlgo) {
      const target = appState.scenarioDirty ? appState.scenario : appState.scenario.id;
      downloadScheduleCsv(target, appState.selectedAlgo, buildConstraints());
    }
  });

  el('btnZoomIn').addEventListener('click', () => {
    appState.viewport.zoom = Math.min(6.0, appState.viewport.zoom * 1.2);
    el('zoomLabel').textContent = `${Math.round(appState.viewport.zoom * 100)}%`;
    drawGraph();
  });
  el('btnZoomOut').addEventListener('click', () => {
    appState.viewport.zoom = Math.max(0.35, appState.viewport.zoom * 0.82);
    el('zoomLabel').textContent = `${Math.round(appState.viewport.zoom * 100)}%`;
    drawGraph();
  });
  el('btnZoomReset').addEventListener('click', () => {
    appState.viewport = { panX: 0, panY: 0, zoom: 1.0 };
    el('zoomLabel').textContent = '100%';
    drawGraph();
  });

  el('btnViewPlanner').addEventListener('click', () => setViewMode('planner'));
  el('btnViewBuilder').addEventListener('click', () => setViewMode('builder'));
  el('btnBlankMap').addEventListener('click', startBlankCustomScenario);
  el('btnSaveAndRun').addEventListener('click', saveAndRunCustomMap);
  el('btnRunBuilderPreview').addEventListener('click', async () => {
    appState.scenarioDirty = true;
    populateScenarioControls(appState.scenario);
    setViewMode('planner', { commitBuilder: true });
    await runComparison(true);
  });
  el('btnApplyAllMaxSpeed').addEventListener('click', () => {
    const spd = Math.max(1, parseFloat(el('bAllMaxSpeed').value) || getDefaultSpeed());
    (appState.scenario?.edges || []).forEach(e => { e.speed_limit = spd; });
    el('maxRoadSpeed').value = String(spd);
    el('chkUniformSpeed').checked = true;
    el('statusNote').textContent = `Applied max speed limit ${spd} to all roads.`;
    drawGraph();
  });
  el('btnApplyMinFloor').addEventListener('click', () => {
    const floor = Math.max(0.5, parseFloat(el('bAllMaxSpeed').value) || getDefaultSpeed());
    (appState.scenario?.edges || []).forEach(e => {
      e.speed_limit = Math.max(floor, e.speed_limit || floor);
    });
    el('minRoadSpeed').value = String(floor);
    el('statusNote').textContent = `Enforced minimum speed ${floor} across all roads.`;
    drawGraph();
  });

  setupCanvasInteractions();
  setupPanelResizingAndToggles();
  window.addEventListener('resize', drawGraph);

  await runComparison(true);
}

init();
