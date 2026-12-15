import { compareRoutesApi, fetchInitialData, saveScenarioApi } from './api.js';
import { downloadScheduleCsv, formatRouteTrace, formatSolutionStatus } from './labs.js';

const el = id => document.getElementById(id);

const appState = {
  scenarios: [],
  config: null,
  scenario: null,
  plannerBackup: null, // preserves Route Planner scenario & config while user uses Builder
  builderDraft: null,  // persistent blank/in-progress custom map in Builder
  comparison: null,
  selectedAlgo: null,
  selectedVehicleId: null,
  showLabels: true,
  blockedEdges: [],
  capacityGroups: [], // [{ capacity, speed, count }]
  projectedNodes: new Map(),
  viewMode: 'planner', // 'planner' | 'builder'
  scenarioDirty: false,
  selectedItem: null, // { type: 'node', id } | { type: 'edge', index } | null
  connectFirstNodeId: null,
  viewport: { panX: 0, panY: 0, zoom: 1.0, bounds: { minX: 0, maxX: 100, minY: 0, maxY: 60 } },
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

function computeGeometricDistance(nodeA, nodeB) {
  if (!nodeA || !nodeB) return 1.0;
  const a = getNodeCoords(nodeA);
  const b = getNodeCoords(nodeB);
  return Math.max(0.1, Math.round(Math.hypot(a.x - b.x, a.y - b.y) * 100) / 100);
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

  const maxRaw = el('maxRoadSpeed').value.trim();
  const maxRoadSpeed = maxRaw !== '' ? Math.max(1, parseFloat(maxRaw)) : null;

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

function refreshScenarioHeader() {
  const scenario = appState.scenario;
  if (!scenario) return;
  el('scenarioSubtitle').textContent = `${scenario.name} · ${scenario.nodes.length} points · ${(scenario.edges || []).length} roads`;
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

  refreshScenarioHeader();
  el('modeSelect').value = scenario.default_mode || 'tour';
  el('numVehicles').value = '1';
  resetCapacityGroups(1, getDefaultCapacity(), getDefaultSpeed());

  el('maxRoadSpeed').value = '';
  el('chkUniformSpeed').checked = false;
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

  fitViewportToScenario();
}

/* ---------- Canvas Free-Space Viewport, Pan, Zoom & Vehicle Highlighting ---------- */
function fitViewportToScenario() {
  const scenario = appState.scenario;
  const pts = (scenario?.nodes || []).map(n => getNodeCoords(n));
  let minX = pts.length ? Math.min(...pts.map(p => p.x)) : 0;
  let maxX = pts.length ? Math.max(...pts.map(p => p.x)) : 100;
  let minY = pts.length ? Math.min(...pts.map(p => p.y)) : 0;
  let maxY = pts.length ? Math.max(...pts.map(p => p.y)) : 60;
  if (maxX - minX < 1e-3) { minX -= 25; maxX += 25; }
  if (maxY - minY < 1e-3) { minY -= 25; maxY += 25; }
  appState.viewport = { panX: 0, panY: 0, zoom: 1.0, bounds: { minX, maxX, minY, maxY } };
  el('zoomLabel').textContent = '100%';
}

function computeCanvasTransform(canvas) {
  const { minX, maxX, minY, maxY } = appState.viewport.bounds;
  const pad = 42;
  const baseScale = Math.min(
    (canvas.width - 2 * pad) / Math.max(1e-3, maxX - minX),
    (canvas.height - 2 * pad) / Math.max(1e-3, maxY - minY)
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

function drawArrowHead(ctx, a, b, color) {
  const angle = Math.atan2(b.y - a.y, b.x - a.x);
  const mx = (a.x + b.x) / 2;
  const my = (a.y + b.y) / 2;
  ctx.beginPath();
  ctx.moveTo(mx, my);
  ctx.lineTo(mx - 8 * Math.cos(angle - Math.PI / 6), my - 8 * Math.sin(angle - Math.PI / 6));
  ctx.moveTo(mx, my);
  ctx.lineTo(mx - 8 * Math.cos(angle + Math.PI / 6), my - 8 * Math.sin(angle + Math.PI / 6));
  ctx.strokeStyle = color;
  ctx.lineWidth = 1.6;
  ctx.stroke();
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

  const tr = computeCanvasTransform(canvas);
  appState.lastTransform = tr;
  appState.projectedNodes.clear();
  scenario.nodes.forEach(node => {
    const w = getNodeCoords(node);
    const c = tr.worldToCanvas(w.x, w.y);
    appState.projectedNodes.set(node.id, { x: c.x, y: c.y, node });
  });

  // Free-space world coordinate grid in Builder mode so moving points never feels like camera drift
  if (appState.viewMode === 'builder' || scenario.nodes.length === 0) {
    const topLeftW = tr.canvasToWorld(0, 0);
    const botRightW = tr.canvasToWorld(canvas.width, canvas.height);
    const spanW = Math.max(10, Math.abs(botRightW.x - topLeftW.x));
    const stepW = Math.pow(10, Math.floor(Math.log10(spanW / 8))) || 10;
    const xStart = Math.floor(Math.min(topLeftW.x, botRightW.x) / stepW) * stepW;
    const xEnd = Math.ceil(Math.max(topLeftW.x, botRightW.x) / stepW) * stepW;
    const yStart = Math.floor(Math.min(topLeftW.y, botRightW.y) / stepW) * stepW;
    const yEnd = Math.ceil(Math.max(topLeftW.y, botRightW.y) / stepW) * stepW;

    ctx.strokeStyle = 'rgba(148, 163, 184, 0.16)';
    ctx.lineWidth = 1;
    for (let wx = xStart; wx <= xEnd; wx += stepW) {
      const cx = tr.worldToCanvas(wx, 0).x;
      ctx.beginPath(); ctx.moveTo(cx, 0); ctx.lineTo(cx, canvas.height); ctx.stroke();
    }
    for (let wy = yStart; wy <= yEnd; wy += stepW) {
      const cy = tr.worldToCanvas(0, wy).y;
      ctx.beginPath(); ctx.moveTo(0, cy); ctx.lineTo(canvas.width, cy); ctx.stroke();
    }
  }

  if (scenario.nodes.length === 0) {
    ctx.fillStyle = '#64748b';
    ctx.font = '13px system-ui, sans-serif';
    ctx.textAlign = 'center';
    ctx.fillText('Empty Custom Map — click canvas with "Add Point" to place your first point', canvas.width / 2, canvas.height / 2);
    ctx.textAlign = 'left';
    return;
  }

  const blockedSet = new Set(
    appState.blockedEdges.flatMap(([u, v]) => [`${u}|${v}`, `${v}|${u}`])
  );

  (scenario.edges || []).forEach((edge, idx) => {
    const a = appState.projectedNodes.get(edge.source);
    const b = appState.projectedNodes.get(edge.target);
    if (!a || !b) return;
    const isSelected = appState.viewMode === 'builder' && appState.selectedItem?.type === 'edge' && appState.selectedItem.index === idx;
    const isClosed = Boolean(edge.blocked) || blockedSet.has(`${edge.source}|${edge.target}`);
    const stroke = isSelected ? '#9333ea' : isClosed ? '#ef4444' : '#94a3b8';

    ctx.beginPath();
    ctx.setLineDash(isClosed ? [6, 5] : []);
    ctx.strokeStyle = stroke;
    ctx.lineWidth = isSelected ? 3.2 : isClosed ? 2.2 : 1.5;
    ctx.moveTo(a.x, a.y);
    ctx.lineTo(b.x, b.y);
    ctx.stroke();
    ctx.setLineDash([]);

    if (edge.one_way) drawArrowHead(ctx, a, b, stroke);

    if (isSelected || (appState.viewMode === 'builder' && appState.showLabels)) {
      const nodeA = scenario.nodes.find(n => n.id === edge.source);
      const nodeB = scenario.nodes.find(n => n.id === edge.target);
      const distVal = edge.distance ?? computeGeometricDistance(nodeA, nodeB);
      ctx.fillStyle = isSelected ? '#9333ea' : '#64748b';
      ctx.font = '10px system-ui, sans-serif';
      const spdTxt = edge.speed_limit ? ` · max ${edge.speed_limit}` : '';
      ctx.fillText(`${isClosed ? 'CLOSED · ' : ''}${distVal}${spdTxt}`, (a.x + b.x) / 2 + 5, (a.y + b.y) / 2 - 5);
    }
  });

  if (appState.viewMode === 'planner') {
    const activeSol = (appState.comparison?.solutions || []).find(s => s.algorithm === appState.selectedAlgo);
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
    const isConnectStart = node.id === appState.connectFirstNodeId;
    const isSelectedNode = appState.viewMode === 'builder' && appState.selectedItem?.type === 'node' && appState.selectedItem.id === node.id;
    const r = isConnectStart || isSelectedNode || node.id === originId || node.id === destId ? 6.5 : 4.8;

    if (isSelectedNode) {
      ctx.beginPath();
      ctx.arc(x, y, r + 4.5, 0, Math.PI * 2);
      ctx.strokeStyle = '#9333ea';
      ctx.lineWidth = 2;
      ctx.stroke();
    }

    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.fillStyle = isConnectStart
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
      ctx.fillText(node.demand > 0 ? `${node.name} (${node.demand})` : node.name, x + 8, y + 3);
    }
  });
}

/* ---------- Contextual Selection Inspector (Builder Mode) ---------- */
function syncBuilderInspector() {
  const pointBox = el('pointInspector');
  const roadBox = el('roadInspector');
  pointBox.classList.add('hidden');
  roadBox.classList.add('hidden');

  if (appState.viewMode !== 'builder' || !appState.selectedItem || !appState.scenario) return;

  if (appState.selectedItem.type === 'node') {
    const node = appState.scenario.nodes.find(n => n.id === appState.selectedItem.id);
    if (!node) {
      appState.selectedItem = null;
      return;
    }
    pointBox.classList.remove('hidden');
    el('inspNodeId').textContent = node.id;
    el('inspNodeName').value = node.name;
    el('inspNodeDemand').value = String(node.demand ?? 0);
    el('inspNodeRisk').value = String(node.risk ?? 0);
  } else if (appState.selectedItem.type === 'edge') {
    const edge = appState.scenario.edges[appState.selectedItem.index];
    if (!edge) {
      appState.selectedItem = null;
      return;
    }
    const nodeA = appState.scenario.nodes.find(n => n.id === edge.source);
    const nodeB = appState.scenario.nodes.find(n => n.id === edge.target);
    roadBox.classList.remove('hidden');
    el('inspEdgeLabel').textContent = `${nodeA?.name || edge.source} → ${nodeB?.name || edge.target}`;
    el('inspEdgeDist').value = String(edge.distance ?? computeGeometricDistance(nodeA, nodeB));
    el('inspEdgeSpeed').value = String(edge.speed_limit ?? getDefaultSpeed());
    el('inspEdgeDir').value = edge.one_way ? 'one_way' : 'two_way';
    el('inspEdgeStatus').value = edge.blocked ? 'closed' : 'open';
  }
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

function findNearestEdgeIndex(clickX, clickY, maxDist = 12) {
  const edges = appState.scenario?.edges || [];
  let bestIdx = -1;
  let bestDist = maxDist;
  edges.forEach((edge, idx) => {
    const a = appState.projectedNodes.get(edge.source);
    const b = appState.projectedNodes.get(edge.target);
    if (!a || !b) return;
    const dx = b.x - a.x;
    const dy = b.y - a.y;
    const lenSq = dx * dx + dy * dy || 1;
    const t = Math.max(0, Math.min(1, ((clickX - a.x) * dx + (clickY - a.y) * dy) / lenSq));
    const dist = Math.hypot(clickX - (a.x + t * dx), clickY - (a.y + t * dy));
    if (dist < bestDist) { bestDist = dist; bestIdx = idx; }
  });
  return bestIdx;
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

function deleteNodeById(nodeId) {
  const sc = appState.scenario;
  if (!sc) return;
  sc.nodes = sc.nodes.filter(n => n.id !== nodeId);
  sc.edges = sc.edges.filter(e => e.source !== nodeId && e.target !== nodeId);
  if (sc.origin_id === nodeId) sc.origin_id = sc.nodes[0]?.id || '';
  if (sc.destination_id === nodeId) sc.destination_id = sc.nodes[sc.nodes.length - 1]?.id || '';
  appState.blockedEdges = sc.edges.filter(e => e.blocked).map(e => [e.source, e.target]);
  el('blockedCount').textContent = String(appState.blockedEdges.length);
  appState.selectedItem = null;
  syncBuilderInspector();
  refreshScenarioHeader();
  drawGraph();
}

function deleteEdgeByIndex(edgeIdx) {
  const sc = appState.scenario;
  if (!sc || edgeIdx < 0 || edgeIdx >= sc.edges.length) return;
  sc.edges.splice(edgeIdx, 1);
  appState.blockedEdges = sc.edges.filter(e => e.blocked).map(e => [e.source, e.target]);
  el('blockedCount').textContent = String(appState.blockedEdges.length);
  appState.selectedItem = null;
  syncBuilderInspector();
  refreshScenarioHeader();
  drawGraph();
}

function handleBuilderClick(clickX, clickY) {
  const sc = appState.scenario;
  if (!sc) return;
  const tool = el('bTool').value;
  const hitNode = findNearestNode(clickX, clickY);
  const hitEdgeIdx = hitNode ? -1 : findNearestEdgeIndex(clickX, clickY);

  if (tool === 'select') {
    if (hitNode) {
      appState.selectedItem = { type: 'node', id: hitNode.id };
      el('statusNote').textContent = `Selected point "${hitNode.name}". Drag it to move or edit details on the left.`;
    } else if (hitEdgeIdx >= 0) {
      appState.selectedItem = { type: 'edge', index: hitEdgeIdx };
      el('statusNote').textContent = 'Selected road. Edit distance, max speed limit, direction, or Open/Closed status.';
    } else {
      appState.selectedItem = null;
    }
    syncBuilderInspector();
  } else if (tool === 'add_node') {
    const w = appState.lastTransform.canvasToWorld(clickX, clickY);
    const nextNum = sc.nodes.length + 1;
    const newId = `p_${nextNum}_${Date.now().toString().slice(-3)}`;
    const nodeObj = {
      id: newId,
      name: `Point ${nextNum}`,
      x: Math.round(w.x * 10) / 10,
      y: Math.round(w.y * 10) / 10,
      demand: 0,
      risk: 0,
      tw_start: 0,
      tw_end: 24,
      service_time: 0.25,
    };
    sc.nodes.push(nodeObj);
    if (!sc.origin_id || sc.nodes.length === 1) sc.origin_id = newId;
    if (!sc.destination_id || sc.nodes.length === 2) sc.destination_id = newId;
    appState.selectedItem = { type: 'node', id: newId };
    syncBuilderInspector();
    el('statusNote').textContent = `Added ${nodeObj.name}. Edit its details or choose Select / Connect Road.`;
  } else if (tool === 'connect_road' && hitNode) {
    if (!appState.connectFirstNodeId) {
      appState.connectFirstNodeId = hitNode.id;
      el('statusNote').textContent = `Select second point to connect from ${hitNode.name}...`;
    } else if (appState.connectFirstNodeId !== hitNode.id) {
      const nodeA = sc.nodes.find(n => n.id === appState.connectFirstNodeId);
      const calcDist = computeGeometricDistance(nodeA, hitNode);
      const defaultMax = parseFloat(el('bAllMaxSpeed').value) || getDefaultSpeed();
      sc.edges.push({
        source: appState.connectFirstNodeId,
        target: hitNode.id,
        distance: calcDist,
        speed_limit: defaultMax,
        one_way: false,
        blocked: false,
        risk_score: 0,
      });
      appState.connectFirstNodeId = null;
      appState.selectedItem = { type: 'edge', index: sc.edges.length - 1 };
      syncBuilderInspector();
      el('statusNote').textContent = `Connected road (${calcDist} dist). Customize distance, max speed, or direction.`;
    } else {
      appState.connectFirstNodeId = null;
    }
  } else if (tool === 'delete_item') {
    if (hitNode) deleteNodeById(hitNode.id);
    else if (hitEdgeIdx >= 0) deleteEdgeByIndex(hitEdgeIdx);
    return;
  }
  refreshScenarioHeader();
  drawGraph();
}

function setupCanvasInteractions() {
  const canvas = el('mapCanvas');

  canvas.addEventListener('mousedown', evt => {
    const rect = canvas.getBoundingClientRect();
    const x = evt.clientX - rect.left;
    const y = evt.clientY - rect.top;
    const tool = el('bTool').value;

    // Only allow dragging when tool is 'select' AND user clicks an already-selected node
    const hitNode = appState.viewMode === 'builder' && tool === 'select' ? findNearestNode(x, y) : null;
    const isAlreadySelected =
      hitNode && appState.selectedItem?.type === 'node' && appState.selectedItem.id === hitNode.id;

    appState.drag = {
      mode: isAlreadySelected && evt.button === 0 ? 'node' : 'pan',
      nodeId: isAlreadySelected ? hitNode.id : null,
      startX: x,
      startY: y,
      origPanX: appState.viewport.panX,
      origPanY: appState.viewport.panY,
      moved: false,
    };
    if (isAlreadySelected) canvas.classList.add('dragging-node');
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
        (appState.scenario.edges || []).forEach(e => {
          if ((e.source === node.id || e.target === node.id) && !e._manualDist) {
            const nA = appState.scenario.nodes.find(pt => pt.id === e.source);
            const nB = appState.scenario.nodes.find(pt => pt.id === e.target);
            e.distance = computeGeometricDistance(nA, nB);
          }
        });
        syncBuilderInspector();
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
      el('statusNote').textContent = 'Moved point location.';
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
      const idx = findNearestEdgeIndex(x, y);
      if (idx >= 0) toggleEdgeBlockedPlanner(appState.scenario.edges[idx]);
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

/* ---------- Collapsible & Mouse-Draggable Panels ---------- */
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

/* ---------- Empty Custom Map Initialization & Snapshot Restore ---------- */
function createEmptyCustomMap() {
  const mapName = el('bMapName').value.trim() || 'Custom Delivery Network';
  return {
    id: `custom_${Date.now().toString().slice(-5)}`,
    name: mapName,
    description: 'User-built delivery network',
    coord_system: 'schematic',
    default_mode: 'tour',
    allow_implicit_edges: false,
    origin_id: '',
    destination_id: '',
    vehicle_speed: appState.config?.defaults?.speed_units_per_hour || 40,
    cost_per_distance: appState.config?.defaults?.cost_per_unit_distance || 10,
    vehicle_capacity: appState.config?.defaults?.max_capacity || 60,
    nodes: [],
    edges: [],
  };
}

function setViewMode(mode, { commitBuilder = false } = {}) {
  if (mode === appState.viewMode) return;
  appState.connectFirstNodeId = null;

  if (mode === 'builder') {
    appState.plannerBackup = {
      scenario: structuredClone(appState.scenario),
      blockedEdges: structuredClone(appState.blockedEdges),
      scenarioDirty: appState.scenarioDirty,
      selectedId: el('scenarioSelect').value,
    };
    if (!appState.builderDraft) {
      appState.builderDraft = createEmptyCustomMap();
    }
    appState.scenario = appState.builderDraft;
    appState.blockedEdges = appState.scenario.edges.filter(e => e.blocked).map(e => [e.source, e.target]);
    el('blockedCount').textContent = String(appState.blockedEdges.length);
    appState.selectedItem = null;
    el('bTool').value = appState.scenario.nodes.length === 0 ? 'add_node' : 'select';
    fitViewportToScenario();
  } else {
    appState.builderDraft = appState.scenario;
    appState.selectedItem = null;
    if (!commitBuilder && appState.plannerBackup) {
      appState.scenario = appState.plannerBackup.scenario;
      appState.blockedEdges = appState.plannerBackup.blockedEdges;
      appState.scenarioDirty = appState.plannerBackup.scenarioDirty;
      el('scenarioSelect').value = appState.plannerBackup.selectedId;
      populateScenarioControls(appState.scenario);
      runComparison(true);
    }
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
    : 'Builder Mode: Add points, click Select to edit/drag selected points or inspect roads.';
  syncBuilderInspector();
  refreshScenarioHeader();
  drawGraph();
}

async function saveAndRunCustomMap() {
  const sc = appState.scenario;
  if (!sc || sc.nodes.length < 2) {
    el('statusNote').textContent = 'Add at least 2 points before saving and running.';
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
    const sameAll = el('bUniformMaxSpeed').checked;
    const bSpd = el('bAllMaxSpeed').value.trim();
    populateScenarioControls(structuredClone(saved));
    if (bSpd !== '') {
      el('maxRoadSpeed').value = bSpd;
      el('chkUniformSpeed').checked = sameAll;
    }
    setViewMode('planner', { commitBuilder: true });
    await runComparison(true);
  } catch (err) {
    el('statusNote').textContent = `Save error: ${err.message}`;
  }
}

function wireBuilderInspectorEvents() {
  el('inspNodeName').addEventListener('input', () => {
    const node = appState.scenario?.nodes.find(n => n.id === appState.selectedItem?.id);
    if (node) { node.name = el('inspNodeName').value; drawGraph(); }
  });
  el('inspNodeDemand').addEventListener('change', () => {
    const node = appState.scenario?.nodes.find(n => n.id === appState.selectedItem?.id);
    if (node) { node.demand = Math.max(0, parseFloat(el('inspNodeDemand').value) || 0); refreshScenarioHeader(); drawGraph(); }
  });
  el('inspNodeRisk').addEventListener('change', () => {
    const node = appState.scenario?.nodes.find(n => n.id === appState.selectedItem?.id);
    if (node) { node.risk = Math.max(0, parseFloat(el('inspNodeRisk').value) || 0); }
  });
  el('btnSetSelectedOrigin').addEventListener('click', () => {
    if (appState.selectedItem?.type === 'node') {
      appState.scenario.origin_id = appState.selectedItem.id;
      drawGraph();
    }
  });
  el('btnSetSelectedDest').addEventListener('click', () => {
    if (appState.selectedItem?.type === 'node') {
      appState.scenario.destination_id = appState.selectedItem.id;
      drawGraph();
    }
  });
  el('btnDeleteSelectedNode').addEventListener('click', () => {
    if (appState.selectedItem?.type === 'node') deleteNodeById(appState.selectedItem.id);
  });

  const getSelectedEdge = () =>
    appState.selectedItem?.type === 'edge' ? appState.scenario?.edges[appState.selectedItem.index] : null;

  el('inspEdgeDist').addEventListener('change', () => {
    const edge = getSelectedEdge();
    if (edge) {
      edge.distance = Math.max(0.1, parseFloat(el('inspEdgeDist').value) || 0.1);
      edge._manualDist = true;
      drawGraph();
    }
  });
  el('btnRecalcEdgeDist').addEventListener('click', () => {
    const edge = getSelectedEdge();
    if (!edge) return;
    const nodeA = appState.scenario.nodes.find(n => n.id === edge.source);
    const nodeB = appState.scenario.nodes.find(n => n.id === edge.target);
    edge.distance = computeGeometricDistance(nodeA, nodeB);
    edge._manualDist = false;
    el('inspEdgeDist').value = String(edge.distance);
    drawGraph();
  });
  el('inspEdgeSpeed').addEventListener('change', () => {
    const edge = getSelectedEdge();
    if (edge) { edge.speed_limit = Math.max(1, parseFloat(el('inspEdgeSpeed').value) || getDefaultSpeed()); drawGraph(); }
  });
  el('inspEdgeDir').addEventListener('change', () => {
    const edge = getSelectedEdge();
    if (edge) { edge.one_way = el('inspEdgeDir').value === 'one_way'; drawGraph(); }
  });
  el('inspEdgeStatus').addEventListener('change', () => {
    const edge = getSelectedEdge();
    if (!edge) return;
    edge.blocked = el('inspEdgeStatus').value === 'closed';
    appState.blockedEdges = appState.scenario.edges.filter(e => e.blocked).map(e => [e.source, e.target]);
    el('blockedCount').textContent = String(appState.blockedEdges.length);
    drawGraph();
  });
  el('btnDeleteSelectedEdge').addEventListener('click', () => {
    if (appState.selectedItem?.type === 'edge') deleteEdgeByIndex(appState.selectedItem.index);
  });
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
    populateScenarioControls(structuredClone(initialScenario));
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
  ['originSelect', 'destSelect', 'maxRoadSpeed', 'chkUniformSpeed', 'chkBalance', 'chkTW', 'chkCap'].forEach(id => {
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
    fitViewportToScenario();
    drawGraph();
  });

  el('btnViewPlanner').addEventListener('click', () => setViewMode('planner'));
  el('btnViewBuilder').addEventListener('click', () => setViewMode('builder'));
  el('btnBlankMap').addEventListener('click', () => {
    appState.builderDraft = createEmptyCustomMap();
    appState.scenario = appState.builderDraft;
    appState.selectedItem = null;
    appState.connectFirstNodeId = null;
    appState.blockedEdges = [];
    el('bTool').value = 'add_node';
    el('blockedCount').textContent = '0';
    fitViewportToScenario();
    syncBuilderInspector();
    refreshScenarioHeader();
    drawGraph();
  });
  el('btnSaveAndRun').addEventListener('click', saveAndRunCustomMap);
  el('btnRunBuilderPreview').addEventListener('click', async () => {
    if (!appState.scenario || appState.scenario.nodes.length < 2) {
      el('statusNote').textContent = 'Add at least 2 points before running in Route Planner.';
      return;
    }
    appState.scenarioDirty = true;
    const built = structuredClone(appState.scenario);
    built.allow_implicit_edges = built.edges.length === 0;
    const sameAll = el('bUniformMaxSpeed').checked;
    const bSpd = el('bAllMaxSpeed').value.trim();
    populateScenarioControls(built);
    if (bSpd !== '') {
      el('maxRoadSpeed').value = bSpd;
      el('chkUniformSpeed').checked = sameAll;
    }
    setViewMode('planner', { commitBuilder: true });
    await runComparison(true);
  });
  el('btnApplyAllMaxSpeed').addEventListener('click', () => {
    const spd = Math.max(1, parseFloat(el('bAllMaxSpeed').value) || getDefaultSpeed());
    (appState.scenario?.edges || []).forEach(e => { e.speed_limit = spd; });
    el('maxRoadSpeed').value = String(spd);
    el('chkUniformSpeed').checked = el('bUniformMaxSpeed').checked;
    syncBuilderInspector();
    el('statusNote').textContent = `Applied max speed limit ${spd} to all roads.`;
    drawGraph();
  });

  wireBuilderInspectorEvents();
  setupCanvasInteractions();
  setupPanelResizingAndToggles();
  window.addEventListener('resize', drawGraph);

  await runComparison(true);
}

init();
