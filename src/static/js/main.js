import {
  compareRoutesApi,
  decodeShareStateFromHash,
  encodeShareState,
  exportCsvApi,
  fetchInitialData,
  planRouteApi
} from './api.js';
import {
  createBlankCityDraft,
  edgePairKey,
  findScenarioEdge,
  finishBuilderRiver,
  initBuilderFromScenario,
  pushBuilderUndo,
  redoBuilder,
  renderBuilderInspector,
  saveBuilderMapAndLaunch,
  setBuilderTool,
  snapWorld,
  undoBuilder,
  updateBuilderUI
} from './builder.js';
import { setupLabs } from './labs.js';
import { resizeRealMap, syncRealMap } from './realMap.js';
import {
  findEdgeAtScreen,
  findFeatureAtScreen,
  findNodeAtScreen,
  fitView,
  mapCanvas,
  renderLoop,
  screenToWorld
} from './renderer.js';
import {
  PRIORITY_WEIGHTS,
  applyDispatchSnapshot,
  getActiveMapModel,
  getPal,
  pushDispatchHistory,
  state
} from './state.js';

const paretoCanvas = document.getElementById('paretoCanvas');
const paretoCtx = paretoCanvas.getContext('2d');
const tooltip = document.getElementById('canvasTooltip');

function applyTheme(themeName) {
  const mode = themeName === 'light' ? 'light' : 'dark';
  state.theme = mode;
  localStorage.setItem('aeroroute_theme', mode);
  const root = document.documentElement;
  root.classList.remove('cb');
  root.classList.toggle('dark', mode === 'dark');

  const icon = document.getElementById('themeIcon');
  const label = document.getElementById('themeLabel');
  if (mode === 'dark') {
    icon.textContent = 'light_mode';
    icon.style.color = 'var(--amber)';
    label.textContent = 'Day';
  } else {
    icon.textContent = 'dark_mode';
    icon.style.color = 'var(--accent-text)';
    label.textContent = 'Night';
  }
  drawParetoChart();
  if (state.mapViewMode === 'realmap') syncRealMap();
}

function syncMapViewUI() {
  const isReal = state.mapViewMode === 'realmap';
  document.getElementById('realMapWrapper').classList.toggle('hidden', !isReal);
  document.getElementById('mapCanvas').classList.toggle('hidden', isReal);
  const btn = document.getElementById('btnMapViewToggle');
  if (btn) {
    btn.style.background = isReal ? 'var(--accent-soft)' : 'var(--bg-elevated)';
    btn.style.borderColor = isReal ? 'var(--accent)' : 'var(--border-subtle)';
    btn.style.color = isReal ? 'var(--accent-text)' : 'var(--text-muted)';
    document.getElementById('mapViewLabel').textContent = isReal ? 'Schematic' : 'Real Map';
  }
  if (isReal) {
    syncRealMap();
    setTimeout(resizeRealMap, 30);
  }
}

function refreshScenarioDropdown() {
  const sel = document.getElementById('scenarioSelect');
  const current = sel.value;
  sel.innerHTML = '';
  state.scenarios.forEach(sc => sel.appendChild(new Option(sc.name, sc.id)));
  if (current && state.scenarios.some(s => s.id === current)) sel.value = current;
}

function populateNodeSelects() {
  const originSel = document.getElementById('originSelect');
  const destSel = document.getElementById('destSelect');
  originSel.innerHTML = '';
  destSel.innerHTML = '';
  state.scenario.nodes.forEach(n => {
    originSel.appendChild(new Option(n.name, n.id));
    destSel.appendChild(new Option(n.name, n.id));
  });
  originSel.value = state.scenario.origin_id;
  destSel.value = state.scenario.destination_id;
}

function updateModeButtons() {
  const bT = document.getElementById('btnModeTour');
  const bP = document.getElementById('btnModeP2P');
  bT.disabled = false;
  bT.title = state.scenario && state.scenario.allow_implicit_edges === false
    ? 'Optimize a multi-stop tour over road network via metric closure'
    : 'Optimize a multi-stop tour visiting all nodes';

  const styleBtn = (el, active) => {
    el.style.background = active ? 'var(--bg-elevated)' : 'transparent';
    el.style.color = active ? 'var(--accent-text)' : 'var(--text-muted)';
    el.style.fontWeight = active ? '600' : '500';
  };
  styleBtn(bT, state.mode === 'tour');
  styleBtn(bP, state.mode !== 'tour');
}

function switchWorkspace(target) {
  state.workspace = target;
  const isBuilder = target === 'builder';
  const isDispatch = target === 'dispatch';
  const isLabs = target === 'labs';

  if (isBuilder && state.mapViewMode === 'realmap') {
    state.mapViewMode = 'schematic';
    syncMapViewUI();
  }

  const styleTab = (id, active, color = 'var(--accent-text)') => {
    const el = document.getElementById(id);
    if (!el) return;
    el.style.background = active ? 'var(--bg-elevated)' : 'transparent';
    el.style.color = active ? color : 'var(--text-muted)';
    el.style.fontWeight = active ? '600' : '500';
  };
  styleTab('btnWorkspaceDispatch', isDispatch);
  styleTab('btnWorkspaceBuilder', isBuilder, 'var(--emerald)');
  styleTab('btnWorkspaceLabs', isLabs, 'var(--violet)');

  document.getElementById('headerCenterDispatch').classList.toggle('hidden', isBuilder);
  document.getElementById('headerActionsDispatch').classList.toggle('hidden', isBuilder);
  document.getElementById('dispatchSidebar').classList.toggle('hidden', !isDispatch || state.sidebarCollapsed);
  document.getElementById('labsSidebar')?.classList.toggle('hidden', !isLabs || state.sidebarCollapsed);

  document.getElementById('headerCenterBuilder').classList.toggle('hidden', !isBuilder);
  document.getElementById('headerActionsBuilder').classList.toggle('hidden', !isBuilder);
  document.getElementById('builderSidebar').classList.toggle('hidden', !isBuilder || state.sidebarCollapsed);

  document.getElementById('dispatchMapTools').classList.toggle('hidden', isBuilder);
  document.getElementById('obstacleModeBar').classList.toggle('hidden', isBuilder || state.tool !== 'block');
  document.getElementById('floatingKpiBar').classList.toggle('hidden', isBuilder);
  document.getElementById('playBtnWrap').classList.toggle('hidden', isBuilder);
  document.getElementById('dockResizeHandle').classList.toggle('hidden', !isDispatch);
  document.getElementById('bottomDock').classList.toggle('hidden', !isDispatch);

  if (isBuilder) {
    if (!state.builder.draft) initBuilderFromScenario(state.scenario);
    updateBuilderUI();
  } else {
    setActiveTool(state.tool);
  }
  setTimeout(() => fitView(), 20);
}

function loadScenario(scenarioId) {
  const found = state.scenarios.find(s => s.id === scenarioId);
  if (!found) return;
  state.scenario = JSON.parse(JSON.stringify(found));
  state.mode = state.scenario.default_mode || 'tour';
  state.blockPendingNodeId = null;
  state.hoveredSolution = null;
  state.hoveredEdgeKey = null;
  state.diffBaseline = null;
  state.obstacleDiff = null;
  state.pendingDiffSnapshot = null;
  state.dynamicSim = null;
  state.congestionSim = null;
  state.coverageAnalysis = null;
  state.alternatives = [];
  state.history.past = [];
  state.history.future = [];

  state.blockedEdges = [];
  (state.scenario.edges || []).forEach(e => {
    if (e.blocked) state.blockedEdges.push([e.source, e.target]);
  });

  const tdChk = document.getElementById('chkTimeDependent');
  if (tdChk) tdChk.checked = !!state.scenario.use_time_dependent;

  const isCity = state.scenario.allow_implicit_edges === false && (state.scenario.city_features || []).length > 0;
  document.getElementById('chkHeatmap').checked = !isCity;
  syncLayerPills();

  document.getElementById('scenarioDescription').textContent =
    state.scenario.description || 'Multi-objective route & obstacle optimization scenario.';

  updateModeButtons();
  document.getElementById('inpSpeed').value = state.scenario.vehicle_speed;
  document.getElementById('inpCapacity').value = state.scenario.vehicle_capacity;
  document.getElementById('inpStartTime').value = state.scenario.start_time;
  document.getElementById('hudNodeCount').textContent = `${state.scenario.nodes.length} nodes`;
  populateNodeSelects();
  renderNodeEditor();
  renderBlockedList();

  if (state.scenario.coord_system === 'geo' && state.mapViewMode !== 'realmap') {
    state.mapViewMode = 'realmap';
    syncMapViewUI();
  }
  setTimeout(() => fitView(), 20);
  runComparison();
}

function setEdgeObstacle(a, b, isBlocked, obstacleType = null) {
  const key = edgePairKey(a, b);
  const edge = findScenarioEdge(a, b, state.scenario);
  if (edge) {
    edge.blocked = isBlocked;
    edge.obstacle_type = isBlocked ? (obstacleType || state.obstacleType) : null;
  }
  state.blockedEdges = state.blockedEdges.filter(pair => edgePairKey(pair[0], pair[1]) !== key);
  if (isBlocked) state.blockedEdges.push([a, b]);
}

function toggleEdgeObstacle(a, b) {
  pushDispatchHistory();
  const key = edgePairKey(a, b);
  const edge = findScenarioEdge(a, b, state.scenario);
  const currentlyBlocked = (edge && edge.blocked) || state.blockedEdges.some(p => edgePairKey(p[0], p[1]) === key);
  if (state.activeSolution) state.pendingDiffSnapshot = JSON.parse(JSON.stringify(state.activeSolution));
  setEdgeObstacle(a, b, !currentlyBlocked, state.obstacleType);
  renderBlockedList();
  runComparison();
}

function clearAllObstacles() {
  pushDispatchHistory();
  state.blockedEdges = [];
  state.diffBaseline = null;
  state.obstacleDiff = null;
  state.pendingDiffSnapshot = null;
  (state.scenario?.edges || []).forEach(e => {
    e.blocked = false;
    e.obstacle_type = null;
  });
  renderBlockedList();
  runComparison();
}

function buildConstraints() {
  const budgetVal = parseFloat(document.getElementById('inpBudget').value);
  const riskVal = parseFloat(document.getElementById('inpMaxRisk').value);
  const stopsVal = parseInt(document.getElementById('inpMaxStops').value, 10);
  const shiftVal = parseFloat(document.getElementById('inpShiftHours').value);
  const breakVal = parseFloat(document.getElementById('inpBreakAfter').value);
  const numVeh = Math.max(1, parseInt(document.getElementById('inpNumVehicles').value, 10) || 1);
  const leftPen = Math.max(0, parseFloat(document.getElementById('inpLeftTurnPenalty').value) || 0);
  return {
    mode: state.mode,
    priority: state.priority,
    origin_id: document.getElementById('originSelect').value,
    destination_id: document.getElementById('destSelect').value,
    vehicle_speed: parseFloat(document.getElementById('inpSpeed').value) || 4.0,
    vehicle_capacity: parseFloat(document.getElementById('inpCapacity').value) || 60.0,
    start_time: parseFloat(document.getElementById('inpStartTime').value) || 6.0,
    max_budget: Number.isFinite(budgetVal) ? budgetVal : null,
    max_risk: Number.isFinite(riskVal) ? riskVal : null,
    max_stops: Number.isFinite(stopsVal) ? stopsVal : null,
    enforce_time_windows: document.getElementById('chkTimeWindows').checked,
    enforce_capacity: document.getElementById('chkCapacity').checked,
    weight_cost: parseFloat(document.getElementById('wCost').value),
    weight_time: parseFloat(document.getElementById('wTime').value),
    weight_risk: parseFloat(document.getElementById('wRisk').value),
    blocked_edges: state.blockedEdges,
    use_time_dependent: document.getElementById('chkTimeDependent').checked,
    prohibit_uturns: document.getElementById('chkProhibitUTurns').checked,
    left_turn_penalty: leftPen,
    num_vehicles: numVeh,
    vehicle_shift_hours: Number.isFinite(shiftVal) ? shiftVal : null,
    driver_break_after_hours: Number.isFinite(breakVal) ? breakVal : null,
    balance_loads: document.getElementById('chkBalanceLoads').checked,
    warm_start: true
  };
}

async function runComparison() {
  if (!state.scenario) return;
  const solveBtn = document.getElementById('btnRunSolve');
  const solveLbl = document.getElementById('btnRunSolveLabel');
  const statusEl = document.getElementById('kpiStatus');
  solveLbl.textContent = 'Solving...';
  solveBtn.disabled = true;
  statusEl.style.background = 'var(--accent-soft)';
  statusEl.style.color = 'var(--accent-text)';
  statusEl.textContent = 'RUN';

  try {
    state.comparison = await compareRoutesApi({
      scenario: state.scenario,
      constraints: buildConstraints(),
      include_pareto: true,
      include_sota: true,
      include_tier3: state.includeTier3
    });
    state.mstSolution = state.comparison.solutions.find(s => s.mst_edges && s.mst_edges.length) || null;

    const prevAlgo = state.manualAlgoLock && state.activeSolution ? state.activeSolution.algorithm : null;
    const matched = prevAlgo ? state.comparison.solutions.find(s => s.algorithm === prevAlgo) : null;
    const rec = state.comparison.solutions.find(s => s.algorithm === state.comparison.recommended_algorithm);
    const feasible = state.comparison.solutions.filter(s => s.is_feasible);
    state.activeSolution = matched || rec || feasible[0] || state.comparison.solutions[0] || null;
    state.hoveredSolution = null;

    if (state.pendingDiffSnapshot && state.activeSolution) {
      state.diffBaseline = state.pendingDiffSnapshot;
      state.obstacleDiff = {
        prevSolution: state.diffBaseline,
        deltaTimeMin: (state.activeSolution.total_time - state.diffBaseline.total_time) * 60,
        deltaCost: state.activeSolution.total_cost - state.diffBaseline.total_cost,
        deltaDist: state.activeSolution.total_distance - state.diffBaseline.total_distance
      };
      state.pendingDiffSnapshot = null;
    }

    renderComparisonTable();
    updateKPIs();
    renderGantt();
    drawParetoChart();
    if (state.mapViewMode === 'realmap') syncRealMap();
  } catch (_) {
    statusEl.style.background = 'var(--danger-soft)';
    statusEl.style.color = 'var(--danger)';
    statusEl.textContent = 'ERR';
  } finally {
    solveLbl.textContent = 'Solve';
    solveBtn.disabled = false;
  }
}

function updateInsightBanner() {
  const banner = document.getElementById('insightBanner');
  const explainEl = document.getElementById('insightExplain');
  const depEl = document.getElementById('insightDeparture');
  const diffEl = document.getElementById('insightDiff');
  const clearBtn = document.getElementById('btnClearDiff');
  if (!banner) return;

  const sol = state.activeSolution;
  const cmp = state.comparison;
  const explainText = (sol && sol.explanation) || (cmp && cmp.route_explanation) || '';
  const depText = (cmp && cmp.departure_recommendation) || '';
  const diff = state.obstacleDiff;

  if (!explainText && !depText && !diff) {
    banner.classList.add('hidden');
    return;
  }

  banner.classList.remove('hidden');
  explainEl.textContent = explainText || 'Active route telemetry ready.';

  if (depText) {
    depEl.textContent = depText;
    depEl.classList.remove('hidden');
  } else {
    depEl.classList.add('hidden');
  }

  if (diff) {
    const fmt = (v, unit, dec = 1) => `${v >= 0 ? '+' : ''}${v.toFixed(dec)}${unit}`;
    diffEl.textContent = `Reroute Delta: ${fmt(diff.deltaTimeMin, 'm')} · ${fmt(diff.deltaCost, '$', 0)} · ${fmt(diff.deltaDist, ' km')}`;
    diffEl.classList.remove('hidden');
    clearBtn.classList.remove('hidden');
  } else {
    diffEl.classList.add('hidden');
    clearBtn.classList.add('hidden');
  }
}

function updateKPIs() {
  const sol = state.activeSolution;
  if (!sol) return;
  document.getElementById('kpiAlgo').textContent = sol.display_name;
  const rtEl = document.getElementById('hudRuntime');
  rtEl.textContent = `· ${sol.runtime_ms.toFixed(1)} ms`;
  rtEl.classList.remove('hidden');

  document.getElementById('kpiDistance').textContent = `${sol.total_distance.toFixed(2)} ${state.scenario.distance_unit}`;
  document.getElementById('kpiTime').textContent = `${sol.total_time.toFixed(2)} h`;
  document.getElementById('kpiCost').textContent = `$${sol.total_cost.toFixed(1)}`;
  document.getElementById('kpiRisk').textContent = `${sol.cumulative_risk.toFixed(1)}`;

  const statusEl = document.getElementById('kpiStatus');
  const violPanel = document.getElementById('violationsPanel');
  const violList = document.getElementById('violationsList');

  if (sol.is_feasible) {
    statusEl.style.background = 'var(--emerald-soft)';
    statusEl.style.color = 'var(--emerald)';
    statusEl.textContent = 'PASS';
    violPanel.classList.add('hidden');
  } else {
    statusEl.style.background = 'var(--danger-soft)';
    statusEl.style.color = 'var(--danger)';
    statusEl.textContent = `${sol.violations.length} VIOL`;
    violPanel.classList.remove('hidden');
    violList.innerHTML = sol.violations.map(v => `<li>${v}</li>`).join('');
  }

  const routeEl = document.getElementById('activeRouteSequence');
  const names = sol.path_names || [];
  if (!names.length) {
    routeEl.textContent = '';
  } else {
    const parts = names.map((name, idx) => {
      const color = idx === 0 ? 'var(--emerald)' : (idx === names.length - 1 ? 'var(--violet)' : 'var(--text-muted)');
      return `<span style="color:${color}; font-weight:${idx === 0 || idx === names.length - 1 ? '600' : '400'};">${name}</span>`;
    });
    routeEl.innerHTML = `<span class="text-dim mr-1">ROUTE:</span>` + parts.join('<span class="text-dim mx-0.5">→</span>');
  }
  updateInsightBanner();
}

function renderComparisonTable() {
  const tbody = document.getElementById('compareTableBody');
  tbody.innerHTML = '';
  if (!state.comparison) return;

  state.comparison.solutions.forEach(sol => {
    const isActive = state.activeSolution && state.activeSolution.algorithm === sol.algorithm;
    const isRec = state.comparison.recommended_algorithm === sol.algorithm;
    const isMinCost = state.comparison.best_by_cost === sol.algorithm;
    const isMinTime = state.comparison.best_by_time === sol.algorithm;
    const isMinRisk = state.comparison.best_by_risk === sol.algorithm;
    const exploredCount = sol.search_trace ? sol.search_trace.visited_order.length : 0;

    const badges = [];
    if (isRec) badges.push(`<span class="px-2 py-0.5 rounded text-[10px] font-semibold" style="background:var(--accent-soft); color:var(--accent-text);">BEST</span>`);
    if (isMinCost) badges.push(`<span class="px-2 py-0.5 rounded text-[10px] font-semibold" style="background:var(--amber-soft); color:var(--amber);">MIN $</span>`);
    if (isMinTime) badges.push(`<span class="px-2 py-0.5 rounded text-[10px] font-semibold" style="background:var(--emerald-soft); color:var(--emerald);">FASTEST</span>`);
    if (isMinRisk) badges.push(`<span class="px-2 py-0.5 rounded text-[10px] font-semibold" style="background:rgba(168,85,247,0.16); color:var(--violet);">SAFEST</span>`);

    const metaTags = [];
    if (sol.mst_total_cost !== null) metaTags.push(`<span class="ml-1.5 text-[10px]" style="color:var(--emerald);">MST ${sol.mst_total_cost.toFixed(1)}</span>`);
    if (exploredCount > 0) metaTags.push(`<span class="ml-1.5 text-[10px] text-dim">${exploredCount} exp</span>`);
    if (sol.theoretical_bound) metaTags.push(`<span class="ml-1.5 text-[9px] px-1 rounded surface-elevated text-dim">${sol.theoretical_bound}</span>`);
    if (sol.vehicle_routes && sol.vehicle_routes.length > 1) metaTags.push(`<span class="ml-1.5 text-[9px] px-1 rounded" style="background:var(--accent-soft); color:var(--accent-text);">${sol.vehicle_routes.length}V</span>`);

    const gapText = sol.optimality_gap_pct !== null && sol.optimality_gap_pct !== undefined
      ? (sol.optimality_gap_pct <= 0.05 ? '0.0%' : `+${sol.optimality_gap_pct.toFixed(1)}%`)
      : '—';
    const gapColor = sol.optimality_gap_pct !== null && sol.optimality_gap_pct !== undefined
      ? (sol.optimality_gap_pct <= 0.05 ? 'var(--emerald)' : (sol.optimality_gap_pct <= 3.0 ? 'var(--text-main)' : 'var(--amber)'))
      : 'var(--text-dim)';

    const tr = document.createElement('tr');
    tr.className = 'cursor-pointer transition-colors';
    tr.style.borderColor = 'var(--border-soft)';
    tr.style.background = isActive ? 'var(--accent-soft)' : 'transparent';
    tr.style.borderLeft = isActive ? '3px solid var(--accent)' : '3px solid transparent';
    tr.innerHTML = `
      <td class="py-2 px-4 font-sans text-xs ${isActive ? 'font-semibold text-main' : 'font-medium text-muted'}">${sol.display_name}${metaTags.join('')}</td>
      <td class="py-2 px-3 text-right text-main">${sol.total_distance.toFixed(3)} ${state.scenario.distance_unit}</td>
      <td class="py-2 px-3 text-right" style="color:${isMinTime ? 'var(--emerald)' : 'var(--text-main)'}; font-weight:${isMinTime ? '600' : '400'};">${sol.total_time.toFixed(2)} h</td>
      <td class="py-2 px-3 text-right" style="color:${isMinCost ? 'var(--amber)' : 'var(--text-main)'}; font-weight:${isMinCost ? '600' : '400'};">$${sol.total_cost.toFixed(1)}</td>
      <td class="py-2 px-3 text-right" style="color:${isMinRisk ? 'var(--violet)' : (sol.is_feasible ? 'var(--text-main)' : 'var(--danger)')}; font-weight:${isMinRisk ? '600' : '400'};">${sol.cumulative_risk.toFixed(1)}</td>
      <td class="py-2 px-3 text-right text-dim">${sol.runtime_ms.toFixed(2)} ms</td>
      <td class="py-2 px-3 text-right font-semibold" style="color:${gapColor};">${gapText}</td>
      <td class="py-2 px-3 text-center"><span class="inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-semibold" style="background:${sol.is_feasible ? 'var(--emerald-soft)' : 'var(--danger-soft)'}; color:${sol.is_feasible ? 'var(--emerald)' : 'var(--danger)'};">${sol.is_feasible ? 'PASS' : `FAIL(${sol.violations.length})`}</span></td>
      <td class="py-2 px-4 text-right space-x-1 whitespace-nowrap">${badges.length ? badges.join('') : '<span class="px-2 py-0.5 rounded surface-elevated text-dim text-[10px]">BASE</span>'}</td>
    `;
    tr.addEventListener('mouseenter', () => { state.hoveredSolution = sol; });
    tr.addEventListener('mouseleave', () => { state.hoveredSolution = null; });
    tr.addEventListener('click', () => {
      state.manualAlgoLock = true;
      state.activeSolution = sol;
      state.animProgress = 0;
      renderComparisonTable();
      updateKPIs();
      renderGantt();
      drawParetoChart();
      if (state.mapViewMode === 'realmap') syncRealMap();
    });
    tbody.appendChild(tr);
  });
}

function renderGantt() {
  const container = document.getElementById('ganttContainer');
  const sol = state.activeSolution;
  if (!sol || !sol.schedule.length) {
    container.innerHTML = '<div class="text-xs text-dim">No schedule available.</div>';
    return;
  }
  const minT = Math.min(...sol.schedule.map(s => Math.min(s.tw_start, s.arrival_time)));
  const maxT = Math.max(...sol.schedule.map(s => Math.max(s.tw_end, s.departure_time)), minT + 1);
  const span = Math.max(1, maxT - minT);

  container.innerHTML = sol.schedule.map((stop, idx) => {
    const prevStop = idx > 0 ? sol.schedule[idx - 1] : null;
    const edge = prevStop ? findScenarioEdge(prevStop.node_id, stop.node_id, state.scenario) : null;
    const streetBadge = edge && edge.name
      ? `<span class="px-1.5 py-0.2 rounded surface-elevated border border-soft font-mono text-[9px] truncate max-w-[115px]" style="color:var(--accent-text);" title="${edge.name}">${edge.name}</span>`
      : '';
    const roleBadge = stop.stop_role === 'transit'
      ? `<span class="px-1 rounded font-mono text-[8px]" style="background:var(--amber-soft); color:var(--amber);">PASS</span>`
      : '';
    const vehBadge = (sol.vehicle_routes && sol.vehicle_routes.length > 1)
      ? `<span class="px-1 rounded font-mono text-[8px] font-semibold" style="background:var(--accent-soft); color:var(--accent-text);">V${stop.vehicle_id || 1}</span>`
      : '';

    const twLeft = ((stop.tw_start - minT) / span) * 100;
    const twWidth = Math.max(2, ((stop.tw_end - stop.tw_start) / span) * 100);
    const arrLeft = ((stop.arrival_time - minT) / span) * 100;
    const waitWidth = (stop.wait_time / span) * 100;
    const svcWidth = Math.max(1.4, (stop.service_time / span) * 100);
    const barBg = stop.window_violated ? 'var(--danger)' : 'var(--accent)';

    return `
      <div class="grid grid-cols-12 items-center gap-2 text-[11px] tabular-nums">
        <div class="col-span-4 truncate font-medium text-main flex items-center gap-1.5">
          <span class="font-mono text-[10px] text-dim w-5 shrink-0">${String(stop.step).padStart(2, '0')}</span>
          ${vehBadge}<span class="truncate">${stop.node_name}</span>${roleBadge}${streetBadge}
        </div>
        <div class="col-span-5 relative h-4 rounded overflow-hidden border border-theme" style="background: var(--bg-input);">
          <div class="absolute top-0.5 bottom-0.5 rounded-xs" style="left:${twLeft}%; width:${twWidth}%; background: var(--emerald-soft); border: 1px solid var(--emerald);"></div>
          ${stop.wait_time > 0 ? `<div class="absolute top-1 bottom-1 rounded-xs" style="left:${arrLeft}%; width:${waitWidth}%; background: var(--amber);"></div>` : ''}
          <div class="absolute top-0.5 bottom-0.5 rounded-xs" style="left:${arrLeft + waitWidth}%; width:${svcWidth}%; background: ${barBg};"></div>
        </div>
        <div class="col-span-3 text-right font-mono text-[10px]" style="color:${stop.window_violated ? 'var(--danger)' : 'var(--text-muted)'}; font-weight:${stop.window_violated ? '600' : '400'};">
          ${stop.arrival_time.toFixed(2)}h–${stop.departure_time.toFixed(2)}h [${stop.tw_start}–${stop.tw_end}]
        </div>
      </div>
    `;
  }).join('');
}

function drawParetoChart() {
  const rect = paretoCanvas.parentElement.getBoundingClientRect();
  if (rect.width < 50) return;
  const dpr = window.devicePixelRatio || 1;
  paretoCanvas.width = rect.width * dpr;
  paretoCanvas.height = rect.height * dpr;
  paretoCtx.setTransform(dpr, 0, 0, dpr, 0, 0);

  const w = rect.width, h = rect.height;
  const pal = getPal();
  paretoCtx.clearRect(0, 0, w, h);
  if (!state.comparison) return;

  const pts = [
    ...state.comparison.pareto_frontier.map(p => ({ ...p, kind: 'pareto' })),
    ...state.comparison.solutions.map(s => ({
      label: s.display_name, algorithm: s.algorithm, total_cost: s.total_cost,
      total_time: s.total_time, cumulative_risk: s.cumulative_risk,
      path_ids: s.path_ids, path_names: s.path_names, kind: 'algo', solution: s
    }))
  ];
  if (!pts.length) return;

  const pad = { l: 52, r: 24, t: 18, b: 30 };
  const costs = pts.map(p => p.total_cost);
  const risks = pts.map(p => p.cumulative_risk);
  const minC = Math.min(...costs) * 0.94, maxC = Math.max(...costs) * 1.06 + 1;
  const minR = Math.min(...risks) * 0.9, maxR = Math.max(...risks) * 1.08 + 1;
  const toX = c => pad.l + ((c - minC) / Math.max(1e-6, maxC - minC)) * (w - pad.l - pad.r);
  const toY = r => h - pad.b - ((r - minR) / Math.max(1e-6, maxR - minR)) * (h - pad.t - pad.b);

  paretoCtx.strokeStyle = pal.paretoGrid;
  paretoCtx.lineWidth = 1;
  for (let i = 0; i <= 4; i++) {
    const y = pad.t + ((h - pad.t - pad.b) * i) / 4;
    paretoCtx.beginPath(); paretoCtx.moveTo(pad.l, y); paretoCtx.lineTo(w - pad.r, y); paretoCtx.stroke();
  }

  paretoCtx.fillStyle = pal.paretoText;
  paretoCtx.font = '10px "JetBrains Mono", monospace';
  paretoCtx.fillText('Cost ($)', w / 2 - 20, h - 8);
  paretoCtx.fillText('Risk', 10, pad.t + 8);

  const paretoOnly = pts.filter(p => p.kind === 'pareto').sort((a, b) => a.total_cost - b.total_cost);
  if (paretoOnly.length > 1) {
    paretoCtx.save();
    paretoCtx.strokeStyle = pal.paretoLine;
    paretoCtx.lineWidth = 1.8;
    paretoCtx.beginPath();
    paretoOnly.forEach((p, idx) => {
      const px = toX(p.total_cost), py = toY(p.cumulative_risk);
      if (idx === 0) paretoCtx.moveTo(px, py); else paretoCtx.lineTo(px, py);
    });
    paretoCtx.stroke();
    paretoCtx.restore();
  }

  state.paretoScreenPoints = [];
  pts.forEach(p => {
    const px = toX(p.total_cost), py = toY(p.cumulative_risk);
    paretoCtx.beginPath();
    paretoCtx.arc(px, py, p.kind === 'pareto' ? 4.5 : 3.5, 0, Math.PI * 2);
    paretoCtx.fillStyle = p.kind === 'pareto' ? pal.paretoDot : pal.algoDot;
    paretoCtx.fill();
    paretoCtx.fillStyle = pal.paretoLabel;
    paretoCtx.font = '10px "Inter", sans-serif';
    paretoCtx.fillText(p.label.slice(0, 14), px + 7, py + 3);
    state.paretoScreenPoints.push({ px, py, point: p });
  });

  const listEl = document.getElementById('paretoList');
  if (!paretoOnly.length) {
    listEl.innerHTML = '<div class="text-xs text-dim p-2">No alternate Pareto trade-offs available for current constraints.</div>';
    return;
  }
  const activePathKey = state.activeSolution ? state.activeSolution.path_ids.join('|') : '';
  listEl.innerHTML = paretoOnly.map(p => {
    const isSelected = p.path_ids.join('|') === activePathKey;
    return `
      <div class="pareto-item rounded-lg px-3 py-2 cursor-pointer transition-colors text-xs" style="background:${isSelected ? 'var(--accent-soft)' : 'var(--bg-panel-alt)'}; border:1px solid ${isSelected ? 'var(--accent)' : 'var(--border-subtle)'};">
        <div class="flex justify-between items-center font-medium text-main">
          <span>${p.label}</span>
          <span class="font-mono text-[10px] tabular-nums" style="color:var(--accent-text);">$${p.total_cost.toFixed(0)} · R:${p.cumulative_risk.toFixed(0)}</span>
        </div>
        <div class="text-[10px] text-dim font-mono truncate mt-0.5">${p.path_names.join(' → ')}</div>
      </div>
    `;
  }).join('');
  document.querySelectorAll('.pareto-item').forEach((el, idx) => {
    el.addEventListener('click', () => selectParetoRoute(paretoOnly[idx]));
  });
}

async function selectParetoRoute(point) {
  try {
    state.activeSolution = await planRouteApi({
      scenario: state.scenario,
      algorithm: point.algorithm,
      path_ids: point.algorithm === 'pareto_constrained' ? point.path_ids : null,
      constraints: {
        ...buildConstraints(),
        weight_cost: point.weight_cost ?? 0.34,
        weight_time: point.weight_time ?? 0.33,
        weight_risk: point.weight_risk ?? 0.33
      }
    });
    state.manualAlgoLock = true;
    state.animProgress = 0;
    renderComparisonTable();
    updateKPIs();
    renderGantt();
    drawParetoChart();
    if (state.mapViewMode === 'realmap') syncRealMap();
  } catch (_) { /* ignore */ }
}

function renderNodeEditor() {
  const tbody = document.getElementById('nodeEditorBody');
  tbody.innerHTML = '';
  state.scenario.nodes.forEach((n, idx) => {
    const tr = document.createElement('tr');
    tr.style.borderColor = 'var(--border-soft)';
    tr.innerHTML = `
      <td class="py-1.5 px-4 font-medium text-main">${n.name}</td>
      <td class="py-1.5 px-3"><input type="number" step="0.5" value="${n.x.toFixed(1)}" class="node-edit theme-input w-16 px-1.5 py-0.5 font-mono text-[11px]" data-idx="${idx}" data-field="x"></td>
      <td class="py-1.5 px-3"><input type="number" step="0.5" value="${n.y.toFixed(1)}" class="node-edit theme-input w-16 px-1.5 py-0.5 font-mono text-[11px]" data-idx="${idx}" data-field="y"></td>
      <td class="py-1.5 px-3"><input type="number" step="1" min="0" value="${n.risk}" class="node-edit theme-input w-16 px-1.5 py-0.5 font-mono text-[11px]" style="color:var(--danger);" data-idx="${idx}" data-field="risk"></td>
      <td class="py-1.5 px-3"><input type="number" step="1" min="0" value="${n.demand}" class="node-edit theme-input w-16 px-1.5 py-0.5 font-mono text-[11px]" data-idx="${idx}" data-field="demand"></td>
      <td class="py-1.5 px-3"><input type="number" step="0.5" min="0" value="${n.tw_start}" class="node-edit theme-input w-16 px-1.5 py-0.5 font-mono text-[11px]" style="color:var(--emerald);" data-idx="${idx}" data-field="tw_start"></td>
      <td class="py-1.5 px-4"><input type="number" step="0.5" min="0" value="${n.tw_end}" class="node-edit theme-input w-16 px-1.5 py-0.5 font-mono text-[11px]" style="color:var(--emerald);" data-idx="${idx}" data-field="tw_end"></td>
    `;
    tbody.appendChild(tr);
  });

  document.querySelectorAll('.node-edit').forEach(inp => {
    inp.addEventListener('change', e => {
      pushDispatchHistory();
      const idx = parseInt(e.target.dataset.idx, 10);
      const field = e.target.dataset.field;
      let val = parseFloat(e.target.value);
      if (!Number.isFinite(val)) val = 0;
      if (['risk', 'demand', 'tw_start', 'tw_end'].includes(field)) {
        val = Math.max(0, val);
        e.target.value = val;
      }
      state.scenario.nodes[idx][field] = val;
      runComparison();
    });
  });
}

function renderBlockedList() {
  const box = document.getElementById('blockedList');
  const countBadge = document.getElementById('obstacleCountBadge');
  countBadge.textContent = String(state.blockedEdges.length);

  if (!state.blockedEdges.length) {
    box.innerHTML = '<span class="text-dim">No active obstacles. Toggle Obstacle Mode to click and block any road.</span>';
    return;
  }
  box.innerHTML = state.blockedEdges.map((pair, idx) => {
    const edge = findScenarioEdge(pair[0], pair[1], state.scenario);
    const a = state.scenario.nodes.find(n => n.id === pair[0])?.name || pair[0];
    const b = state.scenario.nodes.find(n => n.id === pair[1])?.name || pair[1];
    const roadLabel = edge && edge.name ? edge.name : `${a} ↔ ${b}`;
    const obsLabel = (edge && edge.obstacle_type) ? ` · ${edge.obstacle_type}` : '';
    return `
      <span class="inline-flex items-center gap-1 px-2 py-0.5 rounded font-mono text-[10px]" style="background:var(--danger-soft); border:1px solid var(--danger); color:var(--danger);">
        <span class="truncate max-w-[205px]" title="${a} ↔ ${b}">${roadLabel}${obsLabel}</span>
        <button type="button" class="unblock-btn font-bold ml-0.5 hover:opacity-75" data-idx="${idx}">×</button>
      </span>
    `;
  }).join('');

  box.querySelectorAll('.unblock-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      pushDispatchHistory();
      const idx = parseInt(btn.dataset.idx, 10);
      const pair = state.blockedEdges[idx];
      if (pair) setEdgeObstacle(pair[0], pair[1], false, null);
      else state.blockedEdges.splice(idx, 1);
      renderBlockedList();
      runComparison();
    });
  });
}

function updatePresetChips(priorityKey) {
  document.querySelectorAll('.preset-w').forEach(btn => {
    const active = btn.dataset.priority === priorityKey;
    btn.style.background = active ? 'var(--accent-soft)' : 'var(--bg-panel-alt)';
    btn.style.border = active ? '1px solid var(--accent)' : '1px solid var(--border-subtle)';
    btn.style.color = active ? 'var(--accent-text)' : 'var(--text-muted)';
    btn.style.fontWeight = active ? '600' : '500';
  });
}

function applyPriority(priorityKey) {
  state.priority = priorityKey;
  state.manualAlgoLock = false;
  document.getElementById('prioritySelect').value = priorityKey;
  updatePresetChips(priorityKey);
  if (PRIORITY_WEIGHTS[priorityKey]) {
    const [wc, wt, wr] = PRIORITY_WEIGHTS[priorityKey];
    document.getElementById('wCost').value = wc;
    document.getElementById('wTime').value = wt;
    document.getElementById('wRisk').value = wr;
    document.getElementById('lblWCost').textContent = wc.toFixed(2);
    document.getElementById('lblWTime').textContent = wt.toFixed(2);
    document.getElementById('lblWRisk').textContent = wr.toFixed(2);
  }
  runComparison();
}

function setActiveTool(toolName) {
  state.tool = toolName;
  state.blockPendingNodeId = null;
  document.querySelectorAll('.tool-btn').forEach(b => {
    const isThis = b.dataset.tool === toolName;
    if (isThis && toolName === 'block') {
      b.style.background = 'var(--amber-soft)'; b.style.border = '1px solid var(--amber)';
      b.style.color = 'var(--amber)'; b.style.fontWeight = '600';
    } else if (isThis) {
      b.style.background = 'var(--bg-elevated)'; b.style.border = '1px solid transparent';
      b.style.color = 'var(--accent-text)'; b.style.fontWeight = '600';
    } else {
      b.style.background = 'transparent'; b.style.border = '1px solid transparent';
      b.style.color = 'var(--text-muted)'; b.style.fontWeight = '500';
    }
  });
  const obsBar = document.getElementById('obstacleModeBar');
  const sbObsBtn = document.getElementById('btnSidebarObstacleToggle');
  const sbObsState = document.getElementById('sidebarObstacleState');
  if (toolName === 'block') {
    if (state.workspace !== 'builder') obsBar.classList.remove('hidden');
    sbObsBtn.style.background = 'var(--amber-soft)'; sbObsBtn.style.borderColor = 'var(--amber)'; sbObsBtn.style.color = 'var(--amber)';
    sbObsState.textContent = 'ON';
    document.getElementById('hudToolBadge').textContent = 'TOOL: OBSTACLE';
    document.getElementById('hudToolHint').textContent = `Click any road segment to place/clear "${state.obstacleType}"`;
  } else {
    obsBar.classList.add('hidden');
    sbObsBtn.style.background = 'var(--bg-panel-alt)'; sbObsBtn.style.borderColor = 'var(--border-subtle)'; sbObsBtn.style.color = 'var(--text-muted)';
    sbObsState.textContent = 'OFF';
    document.getElementById('hudToolBadge').textContent = 'TOOL: PAN';
    document.getElementById('hudToolHint').textContent = 'Drag nodes to move · Scroll to zoom · Drag background to pan';
  }
}

function syncLayerPills() {
  const stylePill = (id, checked, activeBg, activeBorder, activeText) => {
    const el = document.getElementById(id);
    el.style.background = checked ? activeBg : 'transparent';
    el.style.border = checked ? `1px solid ${activeBorder}` : '1px solid transparent';
    el.style.color = checked ? activeText : 'var(--text-dim)';
    el.style.fontWeight = checked ? '600' : '500';
  };
  stylePill('pillTraffic', document.getElementById('chkTraffic').checked, 'var(--amber-soft)', 'var(--amber)', 'var(--amber)');
  stylePill('pillHeatmap', document.getElementById('chkHeatmap').checked, 'var(--danger-soft)', 'var(--danger)', 'var(--danger)');
  stylePill('pillMST', document.getElementById('chkMST').checked, 'var(--emerald-soft)', 'var(--emerald)', 'var(--emerald)');
  stylePill('pillLabels', document.getElementById('chkLabels').checked, 'var(--accent-soft)', 'var(--accent)', 'var(--accent-text)');
}

function performUndo() {
  if (state.workspace === 'builder') {
    undoBuilder();
    return;
  }
  if (!state.history.past.length || !state.scenario) return;
  state.history.future.push(JSON.stringify({ scenario: state.scenario, blockedEdges: state.blockedEdges, mode: state.mode, priority: state.priority }));
  applyDispatchSnapshot(state.history.past.pop());
  renderNodeEditor();
  renderBlockedList();
  runComparison();
}

function performRedo() {
  if (state.workspace === 'builder') {
    redoBuilder();
    return;
  }
  if (!state.history.future.length || !state.scenario) return;
  state.history.past.push(JSON.stringify({ scenario: state.scenario, blockedEdges: state.blockedEdges, mode: state.mode, priority: state.priority }));
  applyDispatchSnapshot(state.history.future.pop());
  renderNodeEditor();
  renderBlockedList();
  runComparison();
}

function setupCanvasEvents() {
  mapCanvas.addEventListener('wheel', e => {
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.12 : 0.89;
    state.cam.scale = Math.max(12, Math.min(200, state.cam.scale * factor));
  }, { passive: false });

  mapCanvas.addEventListener('dblclick', () => {
    if (state.workspace === 'builder' && state.builder.tool === 'river') finishBuilderRiver();
  });

  mapCanvas.addEventListener('mousedown', e => {
    const rect = mapCanvas.getBoundingClientRect();
    const sx = e.clientX - rect.left, sy = e.clientY - rect.top;
    const model = getActiveMapModel();
    if (!model) return;

    if (state.workspace === 'builder') {
      const btool = state.builder.tool;
      const hitNode = findNodeAtScreen(sx, sy, model);
      const hitEdge = !hitNode ? findEdgeAtScreen(sx, sy, model) : null;
      const wPos = snapWorld(screenToWorld(sx, sy));

      if (btool === 'select') {
        if (hitNode) {
          pushBuilderUndo();
          state.draggingNodeId = hitNode.id;
          state.builder.selected = { kind: 'node', id: hitNode.id };
          renderBuilderInspector();
        } else if (hitEdge) {
          state.builder.selected = { kind: 'edge', index: model.edges.indexOf(hitEdge) };
          renderBuilderInspector();
        } else {
          const fIdx = findFeatureAtScreen(sx, sy, model);
          if (fIdx >= 0) { state.builder.selected = { kind: 'feature', index: fIdx }; renderBuilderInspector(); }
          else { state.panning = true; state.panStart = { x: e.clientX, y: e.clientY }; }
        }
        return;
      }
      if (btool === 'node' && !hitNode) {
        pushBuilderUndo();
        const nIdx = model.nodes.length + 1;
        const prefix = document.getElementById('bldNodeNamePrefix').value.trim() || 'Junction';
        const nType = document.getElementById('bldNodeType').value;
        const newNode = {
          id: `c_n${Date.now().toString().slice(-5)}`, name: `${prefix} ${nIdx}`,
          x: parseFloat(wPos.x.toFixed(2)), y: parseFloat(wPos.y.toFixed(2)),
          risk: nType === 'critical' ? 7.5 : (nType === 'priority' ? 4.5 : 2.0),
          demand: 5.0, tw_start: 6.0, tw_end: 21.0, service_time: 0.15, node_type: nType,
          transit_only: document.getElementById('bldNodeTransitOnly')?.checked || false
        };
        model.nodes.push(newNode);
        if (hitEdge) {
          const eIdx = model.edges.indexOf(hitEdge);
          if (eIdx >= 0) model.edges.splice(eIdx, 1);
          model.edges.push(
            { ...hitEdge, target: newNode.id, waypoints: [], name: hitEdge.name ? `${hitEdge.name} W` : 'Road A' },
            { ...hitEdge, source: newNode.id, waypoints: [], name: hitEdge.name ? `${hitEdge.name} E` : 'Road B' }
          );
        }
        state.builder.selected = { kind: 'node', id: newNode.id };
        updateBuilderUI();
        return;
      }
      if (btool === 'road') {
        if (hitNode) {
          if (!state.builder.roadStartNodeId) { state.builder.roadStartNodeId = hitNode.id; state.builder.roadWaypoints = []; }
          else if (state.builder.roadStartNodeId !== hitNode.id) {
            pushBuilderUndo();
            model.edges.push({
              source: state.builder.roadStartNodeId, target: hitNode.id,
              name: document.getElementById('bldRoadName').value.trim() || 'City Road',
              road_type: document.getElementById('bldRoadType').value,
              speed_limit: parseFloat(document.getElementById('bldRoadSpeed').value) || 45.0,
              traffic_factor: parseFloat(document.getElementById('bldRoadTraffic').value) || 1.0,
              cost_multiplier: parseFloat(document.getElementById('bldRoadToll').value) || 1.0,
              risk_score: 2.0, blocked: false,
              one_way: document.getElementById('bldRoadOneWay')?.checked || false,
              waypoints: [...state.builder.roadWaypoints]
            });
            state.builder.roadStartNodeId = null; state.builder.roadWaypoints = [];
            updateBuilderUI();
          } else { state.builder.roadStartNodeId = null; state.builder.roadWaypoints = []; }
        } else if (state.builder.roadStartNodeId) {
          state.builder.roadWaypoints.push([parseFloat(wPos.x.toFixed(2)), parseFloat(wPos.y.toFixed(2))]);
        }
        return;
      }
      if (btool === 'river') { state.builder.riverPoints.push([wPos.x, wPos.y]); return; }
      if (['pond', 'park', 'district'].includes(btool)) { state.builder.dragBoxStart = wPos; state.builder.dragBoxEnd = wPos; return; }
      if (btool === 'erase') {
        if (hitNode && model.nodes.length > 2) {
          pushBuilderUndo();
          model.nodes = model.nodes.filter(n => n.id !== hitNode.id);
          model.edges = model.edges.filter(ed => ed.source !== hitNode.id && ed.target !== hitNode.id);
          if (model.origin_id === hitNode.id) model.origin_id = model.nodes[0].id;
          if (model.destination_id === hitNode.id) model.destination_id = model.nodes[model.nodes.length - 1].id;
          updateBuilderUI();
        } else if (hitEdge) {
          pushBuilderUndo();
          const idx = model.edges.indexOf(hitEdge);
          if (idx >= 0) model.edges.splice(idx, 1);
          updateBuilderUI();
        } else {
          const fIdx = findFeatureAtScreen(sx, sy, model);
          if (fIdx >= 0) { pushBuilderUndo(); model.city_features.splice(fIdx, 1); updateBuilderUI(); }
        }
      }
      return;
    }

    const hitNode = findNodeAtScreen(sx, sy, model);
    if (state.tool === 'block') {
      if (!hitNode) {
        const hitEdge = findEdgeAtScreen(sx, sy, model);
        if (hitEdge) { toggleEdgeObstacle(hitEdge.source, hitEdge.target); return; }
      } else {
        if (!state.blockPendingNodeId) {
          state.blockPendingNodeId = hitNode.id;
          document.getElementById('hudToolHint').textContent = `Selected "${hitNode.name}" — click 2nd node to toggle obstacle`;
        } else if (state.blockPendingNodeId !== hitNode.id) {
          toggleEdgeObstacle(state.blockPendingNodeId, hitNode.id);
          state.blockPendingNodeId = null;
        } else { state.blockPendingNodeId = null; }
        return;
      }
    }
    if (hitNode && state.tool === 'select') {
      pushDispatchHistory();
      state.draggingNodeId = hitNode.id;
    } else {
      state.panning = true;
      state.panStart = { x: e.clientX, y: e.clientY };
    }
  });

  window.addEventListener('mousemove', e => {
    const rect = mapCanvas.getBoundingClientRect();
    const sx = e.clientX - rect.left, sy = e.clientY - rect.top;
    const model = getActiveMapModel();
    if (sx >= 0 && sy >= 0 && sx <= rect.width && sy <= rect.height) {
      state.cursorScreen = { x: sx, y: sy };
      const wp = screenToWorld(sx, sy);
      state.cursorWorld = wp;
      document.getElementById('hudCoords').textContent = `X ${wp.x.toFixed(2)} · Y ${wp.y.toFixed(2)}`;
    } else { state.cursorScreen = null; state.cursorWorld = null; }

    if (state.workspace === 'builder' && state.builder.dragBoxStart && state.cursorWorld) {
      state.builder.dragBoxEnd = snapWorld(state.cursorWorld);
      return;
    }
    if (state.draggingNodeId && model) {
      const raw = screenToWorld(sx, sy);
      const wPos = state.workspace === 'builder' ? snapWorld(raw) : raw;
      const node = model.nodes.find(n => n.id === state.draggingNodeId);
      if (node) { node.x = parseFloat(wPos.x.toFixed(2)); node.y = parseFloat(wPos.y.toFixed(2)); }
      return;
    }
    if (state.panning) {
      state.cam.offsetX -= (e.clientX - state.panStart.x) / state.cam.scale;
      state.cam.offsetY += (e.clientY - state.panStart.y) / state.cam.scale;
      state.panStart = { x: e.clientX, y: e.clientY };
      return;
    }
    if (sx >= 0 && sy >= 0 && sx <= rect.width && sy <= rect.height && model) {
      const hitNode = findNodeAtScreen(sx, sy, model);
      const hitEdge = !hitNode ? findEdgeAtScreen(sx, sy, model) : null;
      state.hoveredNodeId = hitNode ? hitNode.id : null;
      state.hoveredEdgeKey = hitEdge ? edgePairKey(hitEdge.source, hitEdge.target) : null;
      if (hitNode) {
        mapCanvas.style.cursor = (state.tool === 'select' && state.builder.tool === 'select') ? 'grab' : 'pointer';
        tooltip.classList.remove('hidden');
        tooltip.style.left = `${Math.min(rect.width - 205, sx + 14)}px`;
        tooltip.style.top = `${Math.max(10, sy - 10)}px`;
        tooltip.innerHTML = `<div class="font-semibold text-main">${hitNode.name}</div><div class="font-mono text-[10px] text-dim mt-0.5">(${hitNode.x.toFixed(2)}, ${hitNode.y.toFixed(2)}) · ${hitNode.node_type.toUpperCase()}</div><div class="font-mono text-[10px] mt-1" style="color:var(--danger);">Risk ${hitNode.risk} · Demand ${hitNode.demand}</div><div class="font-mono text-[10px]" style="color:var(--emerald);">Window ${hitNode.tw_start}h–${hitNode.tw_end}h</div>`;
      } else if (hitEdge) {
        const isBlocked = hitEdge.blocked || state.blockedEdges.some(p => edgePairKey(p[0], p[1]) === state.hoveredEdgeKey);
        mapCanvas.style.cursor = (state.workspace !== 'builder' && state.tool === 'block') ? 'pointer' : 'crosshair';
        tooltip.classList.remove('hidden');
        tooltip.style.left = `${Math.min(rect.width - 235, sx + 14)}px`;
        tooltip.style.top = `${Math.max(10, sy - 10)}px`;
        const spd = hitEdge.speed_limit ? `${hitEdge.speed_limit} ${model.distance_unit}/h` : `${model.vehicle_speed} ${model.distance_unit}/h`;
        tooltip.innerHTML = `<div class="font-semibold text-main">${hitEdge.name || 'City Corridor'}</div><div class="font-mono text-[10px] uppercase mt-0.5" style="color:var(--accent-text);">${hitEdge.road_type} · ${spd}</div><div class="font-mono text-[10px] text-muted mt-1">Traffic ${(hitEdge.traffic_factor ?? 1).toFixed(2)}× · Toll ${(hitEdge.cost_multiplier ?? 1).toFixed(2)}×</div>${isBlocked ? `<div class="font-mono text-[10px] font-semibold mt-0.5" style="color:var(--danger);">BLOCKED</div>` : ''}`;
      } else { mapCanvas.style.cursor = 'crosshair'; tooltip.classList.add('hidden'); }
    }
  });

  window.addEventListener('mouseup', () => {
    if (state.workspace === 'builder' && state.builder.dragBoxStart && state.builder.dragBoxEnd) {
      const s = state.builder.dragBoxStart, e = state.builder.dragBoxEnd;
      const w = Math.abs(e.x - s.x), h = Math.abs(e.y - s.y);
      if (w >= 0.4 && h >= 0.4 && state.builder.draft) {
        pushBuilderUndo();
        const btool = state.builder.tool;
        const name = document.getElementById('bldTerrainName').value.trim() || btool.toUpperCase();
        state.builder.draft.city_features = state.builder.draft.city_features || [];
        if (btool === 'pond') {
          state.builder.draft.city_features.push({
            type: 'pond', name,
            x: parseFloat(((s.x + e.x) / 2).toFixed(2)), y: parseFloat(((s.y + e.y) / 2).toFixed(2)),
            rx: parseFloat((w / 2).toFixed(2)), ry: parseFloat((h / 2).toFixed(2))
          });
        } else {
          state.builder.draft.city_features.push({
            type: btool, name,
            x: parseFloat(Math.min(s.x, e.x).toFixed(2)), y: parseFloat(Math.min(s.y, e.y).toFixed(2)),
            w: parseFloat(w.toFixed(2)), h: parseFloat(h.toFixed(2))
          });
        }
        updateBuilderUI();
      }
      state.builder.dragBoxStart = null; state.builder.dragBoxEnd = null;
    }
    if (state.draggingNodeId) {
      state.draggingNodeId = null;
      if (state.workspace === 'builder') updateBuilderUI();
      else { renderNodeEditor(); runComparison(); }
    }
    state.panning = false;
  });
}

function setupDockResizer() {
  const handle = document.getElementById('dockResizeHandle');
  const dock = document.getElementById('bottomDock');
  let resizing = false, startY = 0, startH = 255;
  handle.addEventListener('mousedown', e => {
    if (state.dockCollapsed) return;
    resizing = true; startY = e.clientY; startH = dock.getBoundingClientRect().height;
    document.body.style.cursor = 'ns-resize';
  });
  window.addEventListener('mousemove', e => {
    if (!resizing) return;
    const newH = Math.max(150, Math.min(window.innerHeight * 0.58, startH + (startY - e.clientY)));
    dock.style.height = `${newH}px`;
    if (!document.getElementById('tabPareto').classList.contains('hidden')) drawParetoChart();
  });
  window.addEventListener('mouseup', () => {
    if (resizing) { resizing = false; document.body.style.cursor = ''; }
  });
}

async function init() {
  applyTheme(state.theme);
  const { scenarios, config } = await fetchInitialData();
  state.scenarios = scenarios;
  if (config?.app?.version) document.getElementById('appVersionSub').textContent = `v${config.app.version} · City & Logistics`;

  refreshScenarioDropdown();
  const shared = decodeShareStateFromHash();
  const initial =
    (shared?.scenarioId && state.scenarios.find(s => s.id === shared.scenarioId)) ||
    state.scenarios.find(s => s.id === 'metro_city_dispatch') ||
    state.scenarios.find(s => s.id === config?.app?.default_scenario) ||
    state.scenarios[0];

  if (initial) {
    document.getElementById('scenarioSelect').value = initial.id;
    loadScenario(initial.id);
    if (shared) {
      if (shared.mode) state.mode = shared.mode;
      if (shared.priority) applyPriority(shared.priority);
      if (Array.isArray(shared.blockedEdges)) {
        state.blockedEdges = shared.blockedEdges;
        renderBlockedList();
        runComparison();
      }
    }
  }

  setupCanvasEvents();
  setupDockResizer();
  syncLayerPills();
  setBuilderTool('select');

  setupLabs(
    buildConstraints,
    sc => {
      if (!state.scenarios.some(s => s.id === sc.id)) state.scenarios.unshift(sc);
      refreshScenarioDropdown();
      document.getElementById('scenarioSelect').value = sc.id;
      state.mapViewMode = 'realmap';
      syncMapViewUI();
      loadScenario(sc.id);
    },
    sol => {
      state.activeSolution = sol;
      renderComparisonTable();
      updateKPIs();
      renderGantt();
    }
  );

  requestAnimationFrame(renderLoop);
}

// Event Listeners
document.querySelectorAll('.sb-tab-btn').forEach(btn => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('.sb-tab-btn').forEach(b => { b.style.background = 'transparent'; b.style.color = 'var(--text-muted)'; b.style.fontWeight = '500'; });
    btn.style.background = 'var(--accent-soft)'; btn.style.color = 'var(--accent-text)'; btn.style.fontWeight = '600';
    document.querySelectorAll('.sb-tab-pane').forEach(p => p.classList.add('hidden'));
    document.getElementById(btn.dataset.sbtab).classList.remove('hidden');
  });
});

document.getElementById('btnWorkspaceDispatch').addEventListener('click', () => switchWorkspace('dispatch'));
document.getElementById('btnWorkspaceBuilder').addEventListener('click', () => switchWorkspace('builder'));
document.getElementById('btnWorkspaceLabs')?.addEventListener('click', () => switchWorkspace('labs'));
document.getElementById('btnThemeToggle').addEventListener('click', () => {
  applyTheme(state.theme === 'dark' ? 'light' : 'dark');
});
document.getElementById('btnMapViewToggle')?.addEventListener('click', () => {
  state.mapViewMode = state.mapViewMode === 'schematic' ? 'realmap' : 'schematic';
  syncMapViewUI();
});
document.getElementById('btnUndoAction')?.addEventListener('click', performUndo);
document.getElementById('btnRedoAction')?.addEventListener('click', performRedo);
document.getElementById('btnShareUrl')?.addEventListener('click', async () => {
  const url = encodeShareState(state);
  try { await navigator.clipboard.writeText(url); } catch (_) { /* ignore */ }
  window.history.replaceState(null, '', url);
  const lbl = document.getElementById('shareUrlLabel');
  if (lbl) { lbl.textContent = 'Copied!'; setTimeout(() => { lbl.textContent = 'Share'; }, 1400); }
});
document.getElementById('btnShortcutsModal')?.addEventListener('click', () => {
  document.getElementById('shortcutsModal')?.classList.toggle('hidden');
});
document.getElementById('btnCloseShortcuts')?.addEventListener('click', () => {
  document.getElementById('shortcutsModal')?.classList.add('hidden');
});

document.getElementById('btnToggleSidebar').addEventListener('click', () => {
  state.sidebarCollapsed = !state.sidebarCollapsed;
  document.getElementById('sidebarToggleIcon').textContent = state.sidebarCollapsed ? 'left_panel_open' : 'left_panel_close';
  document.getElementById('dispatchSidebar').classList.toggle('hidden', state.workspace !== 'dispatch' || state.sidebarCollapsed);
  document.getElementById('builderSidebar').classList.toggle('hidden', state.workspace !== 'builder' || state.sidebarCollapsed);
  document.getElementById('labsSidebar')?.classList.toggle('hidden', state.workspace !== 'labs' || state.sidebarCollapsed);
});

document.getElementById('btnToggleDock').addEventListener('click', () => {
  state.dockCollapsed = !state.dockCollapsed;
  document.getElementById('dockBody').classList.toggle('hidden', state.dockCollapsed);
  document.getElementById('bottomDock').style.height = state.dockCollapsed ? '40px' : '255px';
  document.getElementById('dockToggleIcon').textContent = state.dockCollapsed ? 'keyboard_arrow_up' : 'keyboard_arrow_down';
});

document.getElementById('btnExportMenu').addEventListener('click', e => {
  e.stopPropagation();
  document.getElementById('layersPopover')?.classList.add('hidden');
  document.getElementById('exportDropdown').classList.toggle('hidden');
});
document.getElementById('btnLayersMenu')?.addEventListener('click', e => {
  e.stopPropagation();
  document.getElementById('exportDropdown').classList.add('hidden');
  document.getElementById('layersPopover')?.classList.toggle('hidden');
});
document.getElementById('layersPopover')?.addEventListener('click', e => e.stopPropagation());
window.addEventListener('click', () => {
  document.getElementById('exportDropdown').classList.add('hidden');
  document.getElementById('layersPopover')?.classList.add('hidden');
});

['Traffic', 'Heatmap', 'MST', 'Labels'].forEach(name => {
  document.getElementById(`pill${name}`).addEventListener('click', () => {
    const chk = document.getElementById(`chk${name}`);
    chk.checked = !chk.checked;
    syncLayerPills();
  });
});

document.getElementById('btnSidebarObstacleToggle').addEventListener('click', () => setActiveTool(state.tool === 'block' ? 'select' : 'block'));
document.querySelectorAll('.obs-type-btn').forEach(btn => {
  btn.addEventListener('click', () => {
    state.obstacleType = btn.dataset.obs;
    document.querySelectorAll('.obs-type-btn').forEach(b => {
      const active = b.dataset.obs === state.obstacleType;
      b.style.background = active ? 'var(--danger-soft)' : 'var(--bg-panel-alt)';
      b.style.border = active ? '1px solid var(--danger)' : '1px solid var(--border-subtle)';
      b.style.color = active ? 'var(--danger)' : 'var(--text-muted)';
      b.style.fontWeight = active ? '600' : '400';
    });
  });
});

document.getElementById('btnPresetBridge').addEventListener('click', () => {
  if (!state.scenario) return;
  pushDispatchHistory();
  if (state.scenario.id === 'metro_city_dispatch') {
    setEdgeObstacle('c_south_gate', 'c_civic', true, 'Structural Closure');
    setEdgeObstacle('c_east_ind', 'c_east_jct', true, 'Bridge Maintenance');
  } else if (state.activeSolution && state.activeSolution.path_ids.length >= 3) {
    setEdgeObstacle(state.activeSolution.path_ids[1], state.activeSolution.path_ids[2], true, 'Road Closure');
  }
  renderBlockedList();
  runComparison();
});

document.getElementById('btnPresetAccident').addEventListener('click', () => {
  if (!state.scenario) return;
  pushDispatchHistory();
  if (state.scenario.id === 'metro_city_dispatch') {
    setEdgeObstacle('c_civic', 'c_park_s', true, 'Accident');
    setEdgeObstacle('c_power', 'c_east_ind', true, 'Flooding');
  } else if (state.activeSolution && state.activeSolution.path_ids.length >= 2) {
    setEdgeObstacle(state.activeSolution.path_ids[0], state.activeSolution.path_ids[1], true, 'Accident');
  }
  renderBlockedList();
  runComparison();
});

// Builder Events
document.querySelectorAll('.bld-tool-btn').forEach(btn => btn.addEventListener('click', () => setBuilderTool(btn.dataset.btool)));
document.getElementById('bldRiverWidth').addEventListener('input', e => { document.getElementById('lblRiverWidth').textContent = `${parseFloat(e.target.value).toFixed(1)} km`; });
document.getElementById('btnFinishRiver').addEventListener('click', finishBuilderRiver);
document.getElementById('btnBuilderNewBlank').addEventListener('click', () => {
  state.builder.draft = createBlankCityDraft(); state.builder.undoStack = []; state.builder.redoStack = [];
  state.builder.selected = null; updateBuilderUI(); fitView();
});
document.getElementById('btnBuilderCloneCurrent').addEventListener('click', () => { initBuilderFromScenario(state.scenario); fitView(); });
document.getElementById('btnBuilderUndo').addEventListener('click', undoBuilder);
document.getElementById('btnBuilderClearMap').addEventListener('click', () => {
  pushBuilderUndo();
  state.builder.draft.edges = []; state.builder.draft.city_features = []; state.builder.draft.nodes = state.builder.draft.nodes.slice(0, 2);
  state.builder.selected = null; updateBuilderUI();
});
document.getElementById('bldCityName').addEventListener('change', e => {
  if (!state.builder.draft) return;
  state.builder.draft.name = e.target.value.trim() || 'Custom City';
  state.builder.draft.id = state.builder.draft.name.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '') || 'custom_city';
  document.getElementById('builderHeaderCityName').textContent = state.builder.draft.name;
});
document.getElementById('bldOriginSelect').addEventListener('change', e => { if (state.builder.draft) { state.builder.draft.origin_id = e.target.value; updateBuilderUI(); } });
document.getElementById('bldDestSelect').addEventListener('change', e => { if (state.builder.draft) { state.builder.draft.destination_id = e.target.value; updateBuilderUI(); } });
document.getElementById('btnBuilderSaveLaunch').addEventListener('click', () => {
  saveBuilderMapAndLaunch(saved => {
    refreshScenarioDropdown();
    document.getElementById('scenarioSelect').value = saved.id;
    switchWorkspace('dispatch');
    loadScenario(saved.id);
  });
});
document.getElementById('btnBuilderExportJSON').addEventListener('click', () => {
  if (!state.builder.draft) return;
  const blob = new Blob([JSON.stringify(state.builder.draft, null, 2)], { type: 'application/json' });
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = `${state.builder.draft.id}.json`; a.click();
});

// Dispatch Controls
document.getElementById('prioritySelect').addEventListener('change', e => applyPriority(e.target.value));
document.getElementById('scenarioSelect').addEventListener('change', e => { state.manualAlgoLock = false; loadScenario(e.target.value); });
document.getElementById('btnModeTour').addEventListener('click', () => { state.mode = 'tour'; state.manualAlgoLock = false; updateModeButtons(); runComparison(); });
document.getElementById('btnModeP2P').addEventListener('click', () => { state.mode = 'point_to_point'; state.manualAlgoLock = false; updateModeButtons(); runComparison(); });
document.getElementById('btnRunSolve').addEventListener('click', runComparison);
document.getElementById('btnApplySolveSidebar').addEventListener('click', runComparison);
document.getElementById('chkTier3Solvers')?.addEventListener('change', e => { state.includeTier3 = e.target.checked; runComparison(); });
document.getElementById('btnResetScenario').addEventListener('click', () => {
  state.manualAlgoLock = false; state.priority = 'balanced';
  document.getElementById('prioritySelect').value = 'balanced';
  updatePresetChips('balanced');
  const [wc, wt, wr] = PRIORITY_WEIGHTS.balanced;
  document.getElementById('wCost').value = wc; document.getElementById('wTime').value = wt; document.getElementById('wRisk').value = wr;
  document.getElementById('lblWCost').textContent = wc.toFixed(2);
  document.getElementById('lblWTime').textContent = wt.toFixed(2);
  document.getElementById('lblWRisk').textContent = wr.toFixed(2);
  document.getElementById('inpBudget').value = '';
  document.getElementById('inpMaxRisk').value = '';
  document.getElementById('inpMaxStops').value = '';
  document.getElementById('chkTimeWindows').checked = true;
  document.getElementById('chkCapacity').checked = true;
  document.getElementById('chkProhibitUTurns').checked = false;
  document.getElementById('chkBalanceLoads').checked = false;
  document.getElementById('inpNumVehicles').value = 1;
  document.getElementById('inpLeftTurnPenalty').value = 0;
  document.getElementById('inpShiftHours').value = '';
  document.getElementById('inpBreakAfter').value = '';
  loadScenario(state.scenario.id);
});
document.getElementById('btnClearDiff').addEventListener('click', () => { state.diffBaseline = null; state.obstacleDiff = null; updateInsightBanner(); });
document.getElementById('btnFitView').addEventListener('click', fitView);
document.getElementById('btnZoomIn').addEventListener('click', () => { state.cam.scale = Math.min(200, state.cam.scale * 1.2); });
document.getElementById('btnZoomOut').addEventListener('click', () => { state.cam.scale = Math.max(12, state.cam.scale / 1.2); });
document.getElementById('btnClearBlocked').addEventListener('click', clearAllObstacles);

document.getElementById('btnAnimate').addEventListener('click', () => {
  state.animating = !state.animating;
  document.getElementById('animateIcon').textContent = state.animating ? 'pause' : 'play_arrow';
  document.getElementById('animateText').textContent = state.animating ? 'Pause' : 'Play';
});

['wCost', 'wTime', 'wRisk'].forEach(id => {
  const el = document.getElementById(id);
  el.addEventListener('input', () => {
    state.priority = 'custom'; state.manualAlgoLock = false;
    document.getElementById('prioritySelect').value = 'custom';
    updatePresetChips('custom');
    document.getElementById('lbl' + id.charAt(0).toUpperCase() + id.slice(1)).textContent = parseFloat(el.value).toFixed(2);
  });
  el.addEventListener('change', runComparison);
});

document.querySelectorAll('.preset-w').forEach(btn => btn.addEventListener('click', () => applyPriority(btn.dataset.priority)));
['originSelect', 'destSelect', 'inpSpeed', 'inpStartTime', 'inpCapacity', 'inpBudget', 'inpMaxRisk', 'inpMaxStops', 'chkTimeWindows', 'chkCapacity', 'chkTimeDependent', 'chkProhibitUTurns', 'chkBalanceLoads', 'inpNumVehicles', 'inpShiftHours', 'inpBreakAfter', 'inpLeftTurnPenalty'].forEach(id => {
  document.getElementById(id)?.addEventListener('change', runComparison);
});

document.querySelectorAll('.tool-btn').forEach(btn => btn.addEventListener('click', () => setActiveTool(btn.dataset.tool)));
document.querySelectorAll('.tab-btn').forEach(btn => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('.tab-btn').forEach(b => { b.style.background = 'transparent'; b.style.color = 'var(--text-muted)'; b.style.fontWeight = '500'; });
    btn.style.background = 'var(--bg-elevated)'; btn.style.color = 'var(--accent-text)'; btn.style.fontWeight = '600';
    document.querySelectorAll('.tab-pane').forEach(p => p.classList.add('hidden'));
    document.getElementById(btn.dataset.tab).classList.remove('hidden');
    if (state.dockCollapsed) document.getElementById('btnToggleDock').click();
    if (btn.dataset.tab === 'tabPareto') setTimeout(() => drawParetoChart(), 15);
  });
});

paretoCanvas.addEventListener('click', e => {
  const rect = paretoCanvas.getBoundingClientRect();
  const x = e.clientX - rect.left, y = e.clientY - rect.top;
  for (const item of state.paretoScreenPoints) {
    if (Math.hypot(item.px - x, item.py - y) <= 10) {
      if (item.point.solution) {
        state.manualAlgoLock = true; state.activeSolution = item.point.solution; state.animProgress = 0;
        renderComparisonTable(); updateKPIs(); renderGantt(); drawParetoChart();
      } else { selectParetoRoute(item.point); }
      break;
    }
  }
});

document.getElementById('btnExportJSON').addEventListener('click', () => {
  if (!state.comparison) return;
  const blob = new Blob([JSON.stringify(state.comparison, null, 2)], { type: 'application/json' });
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = `${state.scenario.id}_analysis.json`; a.click();
});

document.getElementById('btnExportCSV').addEventListener('click', async () => {
  if (!state.activeSolution) return;
  try {
    const blob = await exportCsvApi({
      scenario: state.scenario, algorithm: state.activeSolution.algorithm,
      path_ids: state.activeSolution.algorithm === 'pareto_constrained' ? state.activeSolution.path_ids : null,
      constraints: buildConstraints()
    });
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = `${state.scenario.id}_${state.activeSolution.algorithm}_schedule.csv`; a.click();
  } catch (_) { /* ignore */ }
});

// Keyboard Shortcuts (ignore when typing inside inputs)
window.addEventListener('keydown', e => {
  const tag = document.activeElement?.tagName;
  if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') return;
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z') {
    e.preventDefault();
    if (e.shiftKey) performRedo(); else performUndo();
    return;
  }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'y') { e.preventDefault(); performRedo(); return; }
  if (e.key === ' ') { e.preventDefault(); document.getElementById('btnAnimate')?.click(); }
  else if (e.key.toLowerCase() === 'o' && state.workspace !== 'builder') setActiveTool(state.tool === 'block' ? 'select' : 'block');
  else if (e.key.toLowerCase() === 'f') fitView();
  else if (e.key.toLowerCase() === 'm' && state.workspace !== 'builder') {
    state.mode = state.mode === 'tour' ? 'point_to_point' : 'tour';
    updateModeButtons(); runComparison();
  } else if (e.key === '?') {
    document.getElementById('shortcutsModal')?.classList.toggle('hidden');
  } else if (e.key === 'Escape') {
    document.getElementById('shortcutsModal')?.classList.add('hidden');
  }
});

window.addEventListener('resize', () => {
  if (!document.getElementById('tabPareto').classList.contains('hidden')) drawParetoChart();
});

init();
