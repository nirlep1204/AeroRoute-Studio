import { compareRoutesApi, fetchInitialData } from './api.js';
import { downloadScheduleCsv, formatRouteTrace } from './labs.js';

const el = id => document.getElementById(id);

const appState = {
  scenarios: [],
  config: null,
  scenario: null,
  comparison: null,
  selectedAlgo: null,
  blockedEdges: [],
  projectedNodes: new Map(),
};

function getNodeCoords(node) {
  if (appState.scenario?.coord_system === 'geo' && node.lat != null && node.lon != null) {
    return { x: node.lon, y: -node.lat };
  }
  return { x: node.x, y: node.y };
}

function buildConstraints() {
  const mode = el('modeSelect').value;
  return {
    mode,
    priority: el('prioritySelect').value,
    origin_id: el('originSelect').value,
    destination_id: mode === 'point_to_point' ? el('destSelect').value : null,
    enforce_time_windows: el('chkTW').checked,
    enforce_capacity: el('chkCap').checked,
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

function drawGraph() {
  const canvas = el('mapCanvas');
  const scenario = appState.scenario;
  if (!canvas || !scenario) return;

  const rect = canvas.getBoundingClientRect();
  canvas.width = Math.max(320, Math.floor(rect.width || 680));
  canvas.height = 320;
  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, canvas.width, canvas.height);

  const pts = scenario.nodes.map(n => ({ node: n, ...getNodeCoords(n) }));
  const xs = pts.map(p => p.x);
  const ys = pts.map(p => p.y);
  const minX = Math.min(...xs);
  const maxX = Math.max(...xs);
  const minY = Math.min(...ys);
  const maxY = Math.max(...ys);
  const pad = 34;
  const spanX = Math.max(1e-6, maxX - minX);
  const spanY = Math.max(1e-6, maxY - minY);
  const scale = Math.min((canvas.width - 2 * pad) / spanX, (canvas.height - 2 * pad) / spanY);

  appState.projectedNodes.clear();
  pts.forEach(p => {
    const cx = pad + (p.x - minX) * scale;
    const cy = canvas.height - pad - (p.y - minY) * scale;
    appState.projectedNodes.set(p.node.id, { x: cx, y: cy, node: p.node });
  });

  const blockedSet = new Set(
    appState.blockedEdges.flatMap(([u, v]) => [`${u}|${v}`, `${v}|${u}`])
  );

  // Base road / graph edges
  (scenario.edges || []).forEach(edge => {
    const a = appState.projectedNodes.get(edge.source);
    const b = appState.projectedNodes.get(edge.target);
    if (!a || !b) return;
    const isBlocked = blockedSet.has(`${edge.source}|${edge.target}`);
    ctx.beginPath();
    ctx.setLineDash(isBlocked ? [5, 5] : []);
    ctx.strokeStyle = isBlocked ? '#ef4444' : '#94a3b8';
    ctx.lineWidth = isBlocked ? 2 : 1.2;
    ctx.moveTo(a.x, a.y);
    ctx.lineTo(b.x, b.y);
    ctx.stroke();
  });
  ctx.setLineDash([]);

  // Active selected route
  const activeSol = (appState.comparison?.solutions || []).find(
    s => s.algorithm === appState.selectedAlgo
  );
  if (activeSol && activeSol.path_ids.length > 1) {
    ctx.beginPath();
    ctx.strokeStyle = '#2563eb';
    ctx.lineWidth = 3.2;
    activeSol.path_ids.forEach((id, idx) => {
      const p = appState.projectedNodes.get(id);
      if (!p) return;
      if (idx === 0) ctx.moveTo(p.x, p.y);
      else ctx.lineTo(p.x, p.y);
    });
    ctx.stroke();
  }

  // Nodes
  const originId = el('originSelect').value;
  const destId = el('destSelect').value;
  appState.projectedNodes.forEach(({ x, y, node }) => {
    ctx.beginPath();
    ctx.arc(x, y, node.id === originId || node.id === destId ? 6.5 : 4.5, 0, Math.PI * 2);
    ctx.fillStyle = node.id === originId ? '#059669' : node.id === destId ? '#d97706' : '#334155';
    ctx.fill();
    ctx.fillStyle = getComputedStyle(document.documentElement).getPropertyValue('--text') || '#0f172a';
    ctx.font = '11px system-ui, sans-serif';
    ctx.fillText(node.id, x + 7, y + 3);
  });
}

function renderComparison(res) {
  appState.comparison = res;
  if (!appState.selectedAlgo || !res.solutions.some(s => s.algorithm === appState.selectedAlgo)) {
    appState.selectedAlgo = res.recommended_algorithm || res.solutions[0]?.algorithm || null;
  }

  const tbody = el('compareTableBody');
  tbody.innerHTML = '';
  const unit = res.distance_unit || 'km';

  res.solutions.forEach(sol => {
    const tr = document.createElement('tr');
    if (sol.algorithm === appState.selectedAlgo) tr.classList.add('active');
    const gapText = sol.optimality_gap_pct != null ? `${sol.optimality_gap_pct}% gap` : 'Optimal check';
    const statusHtml = sol.is_feasible
      ? `<span class="badge-ok">${gapText}</span>`
      : `<span class="badge-bad">Infeasible</span>`;
    tr.innerHTML = `
      <td>${sol.display_name}</td>
      <td>${sol.theoretical_bound || 'Heuristic'}</td>
      <td>${sol.total_distance.toFixed(2)} ${unit}</td>
      <td>${sol.total_time.toFixed(2)} h</td>
      <td>$${sol.total_cost.toFixed(2)}</td>
      <td>${sol.cumulative_risk.toFixed(1)}</td>
      <td>${statusHtml}</td>
    `;
    tr.addEventListener('click', () => {
      appState.selectedAlgo = sol.algorithm;
      renderComparison(appState.comparison);
    });
    tbody.appendChild(tr);
  });

  const active = res.solutions.find(s => s.algorithm === appState.selectedAlgo) || res.solutions[0];
  if (active) {
    el('kpiAlgo').textContent = active.display_name;
    el('kpiDist').textContent = `${active.total_distance.toFixed(2)} ${unit}`;
    el('kpiTime').textContent = `${active.total_time.toFixed(2)} h`;
    el('kpiCostRisk').textContent = `$${active.total_cost.toFixed(0)} / ${active.cumulative_risk.toFixed(1)}`;
    el('routeTrace').textContent = formatRouteTrace(active);
  }
  drawGraph();
}

async function runComparison() {
  if (!appState.scenario) return;
  el('statusNote').textContent = 'Running solvers...';
  try {
    const res = await compareRoutesApi({
      scenario_id: appState.scenario.id,
      constraints: buildConstraints(),
      include_pareto: false,
    });
    renderComparison(res);
    el('statusNote').textContent = `Evaluated ${res.solutions.length} algorithms.`;
  } catch (err) {
    el('statusNote').textContent = `Error: ${err.message}`;
  }
}

function toggleNearestEdge(clickX, clickY) {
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
  runComparison();
}

async function init() {
  const { scenarios, config } = await fetchInitialData();
  appState.scenarios = scenarios;
  appState.config = config;

  const prioSel = el('prioritySelect');
  const presets = Object.keys(config?.solver?.priority_presets || { balanced: [] });
  presets.forEach(p => prioSel.appendChild(new Option(p, p)));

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
      runComparison();
    }
  });
  el('modeSelect').addEventListener('change', () => {
    el('destGroup').style.display = el('modeSelect').value === 'point_to_point' ? 'block' : 'none';
    runComparison();
  });
  ['originSelect', 'destSelect', 'prioritySelect', 'chkTW', 'chkCap'].forEach(id => {
    el(id).addEventListener('change', runComparison);
  });
  el('btnRun').addEventListener('click', runComparison);
  el('btnResetBlocked').addEventListener('click', () => {
    appState.blockedEdges = [];
    el('blockedCount').textContent = '0';
    runComparison();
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
  el('mapCanvas').addEventListener('click', evt => {
    const rect = evt.currentTarget.getBoundingClientRect();
    toggleNearestEdge(evt.clientX - rect.left, evt.clientY - rect.top);
  });
  window.addEventListener('resize', drawGraph);

  await runComparison();
}

init();
