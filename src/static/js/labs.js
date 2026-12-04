import {
  fetchAlternativesApi,
  importOsmApi,
  runCongestionSimApi,
  runCoverageApi,
  runDynamicSimApi,
  runReliabilityApi,
  runScalingBenchmarkApi,
  streamAnytimeSolveApi
} from './api.js';
import { state } from './state.js';

export function setupLabs(buildConstraintsFn, onScenarioImported, onPreviewSolution) {
  // Sub-tab switching inside #tabLabs
  document.querySelectorAll('.lab-sub-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('.lab-sub-btn').forEach(b => {
        b.style.background = 'var(--bg-panel-alt)';
        b.style.color = 'var(--text-muted)';
        b.style.borderColor = 'var(--border-subtle)';
      });
      btn.style.background = 'var(--accent-soft)';
      btn.style.color = 'var(--accent-text)';
      btn.style.borderColor = 'var(--accent)';
      document.querySelectorAll('.lab-pane').forEach(p => p.classList.add('hidden'));
      document.getElementById(btn.dataset.lab)?.classList.remove('hidden');
    });
  });

  // Populate dynamic incident edge dropdown when requested
  const populateDynEdges = () => {
    const sel = document.getElementById('labDynEdge');
    if (!sel || !state.scenario) return;
    sel.innerHTML = '';
    const activeIds = state.activeSolution?.path_ids || [];
    for (let i = 0; i < activeIds.length - 1; i++) {
      sel.appendChild(new Option(`Active Leg ${i + 1}: ${activeIds[i]} → ${activeIds[i + 1]}`, `${activeIds[i]}|${activeIds[i + 1]}`));
    }
    (state.scenario.edges || []).slice(0, 15).forEach(e => {
      sel.appendChild(new Option(`${e.name || 'Road'} (${e.source} → ${e.target})`, `${e.source}|${e.target}`));
    });
  };

  document.getElementById('labBtnRefreshEdges')?.addEventListener('click', populateDynEdges);

  // 1. Dynamic Incident Simulation + Timeline Scrubber
  const renderDynamicFrame = idx => {
    const sim = state.dynamicSim;
    if (!sim || !sim.frames.length) return;
    state.dynamicFrameIdx = Math.max(0, Math.min(sim.frames.length - 1, idx));
    const fr = sim.frames[state.dynamicFrameIdx];
    const slider = document.getElementById('labDynSlider');
    slider.value = state.dynamicFrameIdx;
    document.getElementById('labDynFrameInfo').innerHTML = `
      <span class="font-semibold text-main">T=${fr.sim_hour.toFixed(2)}h · @ ${fr.current_node_name}</span>
      ${fr.replan_triggered ? '<span class="px-1.5 py-0.5 rounded font-semibold" style="background:var(--amber-soft); color:var(--amber);">REPLAN TRIGGERED</span>' : ''}
      <span class="text-muted truncate">${fr.event_note}</span>
    `;
  };

  document.getElementById('labDynSlider')?.addEventListener('input', e => {
    renderDynamicFrame(parseInt(e.target.value, 10) || 0);
  });

  document.getElementById('labBtnRunDyn')?.addEventListener('click', async () => {
    if (!state.scenario) return;
    const edgeVal = document.getElementById('labDynEdge').value;
    const trig = parseFloat(document.getElementById('labDynTrigger').value) || 8.5;
    const kind = document.getElementById('labDynKind').value;
    const [u, v] = edgeVal ? edgeVal.split('|') : (state.activeSolution?.path_ids?.slice(1, 3) || []);
    const incidents = u && v
      ? [{ edge_source: u, edge_target: v, trigger_hour: trig, kind, traffic_multiplier: 2.8, label: kind === 'block' ? 'Mid-Route Closure' : 'Traffic Surge' }]
      : [];
    const out = document.getElementById('labDynSummary');
    out.textContent = 'Simulating event timeline...';
    try {
      const sim = await runDynamicSimApi({
        scenario: state.scenario,
        constraints: { ...buildConstraintsFn(), mode: 'point_to_point' },
        algorithm: 'astar',
        incidents
      });
      state.dynamicSim = sim;
      const slider = document.getElementById('labDynSlider');
      slider.max = Math.max(0, sim.frames.length - 1);
      slider.classList.remove('hidden');
      renderDynamicFrame(sim.frames.length - 1);
      out.innerHTML = `Static: ${(sim.static_expected_time_h * 60).toFixed(1)}m · Dynamic: <b style="color:var(--accent-text);">${(sim.dynamic_actual_time_h * 60).toFixed(1)}m</b> · Replans: <b style="color:var(--amber);">${sim.replans_count}</b> · Reached: ${sim.reached_destination ? 'YES' : 'NO'}`;
    } catch (err) {
      out.textContent = `Error: ${err.message}`;
    }
  });

  // 2. Congestion BPR (Selfish UE vs System Optimal)
  document.getElementById('labBtnRunBpr')?.addEventListener('click', async () => {
    if (!state.scenario) return;
    const nVeh = parseInt(document.getElementById('labBprVehicles').value, 10) || 35;
    const closeBridge = document.getElementById('labBprCloseBridge').checked;
    const closeList = closeBridge && state.scenario.id === 'metro_city_dispatch'
      ? [['c_south_gate', 'c_civic']]
      : [];
    const box = document.getElementById('labBprOut');
    box.textContent = 'Running BPR equilibrium assignment...';
    try {
      const res = await runCongestionSimApi({
        scenario: state.scenario,
        constraints: { ...buildConstraintsFn(), mode: 'point_to_point' },
        num_vehicles: nVeh,
        close_bridge_or_edges: closeList
      });
      state.congestionSim = res;
      const topEdges = res.edge_stats.slice(0, 4).map(es =>
        `<tr><td class="py-0.5 pr-2">${es.edge_name}</td><td class="text-right pr-2">${es.selfish_flow} (V/C ${es.selfish_vc_ratio})</td><td class="text-right">${es.optimal_flow} (V/C ${es.optimal_vc_ratio})</td></tr>`
      ).join('');
      box.innerHTML = `
        <div class="mb-1">Vehicles: <b>${res.num_vehicles}</b> · Selfish Avg: <b style="color:var(--danger);">${res.selfish_avg_time_min}m</b> (Max V/C ${res.selfish_max_vc}) · System-Optimal: <b style="color:var(--emerald);">${res.optimal_avg_time_min}m</b> (${res.system_savings_pct >= 0 ? `-${res.system_savings_pct}%` : `+${Math.abs(res.system_savings_pct)}%`})</div>
        <table class="w-full text-[10px] font-mono"><thead><tr class="text-dim"><th class="text-left">Corridor</th><th class="text-right pr-2">Selfish</th><th class="text-right">Sys-Opt</th></tr></thead><tbody>${topEdges}</tbody></table>
      `;
    } catch (err) {
      box.textContent = `Error: ${err.message}`;
    }
  });

  // 3. Uncertainty & CVaR Reliability
  document.getElementById('labBtnRunRel')?.addEventListener('click', async () => {
    if (!state.scenario) return;
    const sla = parseFloat(document.getElementById('labRelSla').value) || 12;
    const box = document.getElementById('labRelOut');
    box.textContent = 'Running 400 Monte Carlo scenarios...';
    try {
      const res = await runReliabilityApi({
        scenario: state.scenario,
        constraints: { ...buildConstraintsFn(), mode: 'point_to_point' },
        sla_minutes: sla,
        num_samples: 400
      });
      const rows = res.candidates.map(c =>
        `<tr class="${c.label === res.best_reliable_label ? 'font-semibold' : ''}">
          <td class="py-0.5 pr-2">${c.label}</td>
          <td class="text-right pr-2">${c.mean_time_min}m</td>
          <td class="text-right pr-2">${c.p95_time_min}m</td>
          <td class="text-right pr-2" style="color:var(--amber);">${c.cvar_95_min}m</td>
          <td class="text-right" style="color:${c.prob_within_sla >= 0.8 ? 'var(--emerald)' : 'var(--danger)'};">${(c.prob_within_sla * 100).toFixed(1)}%</td>
        </tr>`
      ).join('');
      box.innerHTML = `
        <div class="mb-1">Best Mean: <b>${res.best_expected_label}</b> · Most Reliable (P≤${res.sla_minutes}m): <b style="color:var(--emerald);">${res.best_reliable_label}</b></div>
        <table class="w-full text-[10px] font-mono"><thead><tr class="text-dim"><th class="text-left">Route</th><th class="text-right pr-2">Mean</th><th class="text-right pr-2">P95</th><th class="text-right pr-2">CVaR95</th><th class="text-right">P(SLA)</th></tr></thead><tbody>${rows}</tbody></table>
      `;
    } catch (err) {
      box.textContent = `Error: ${err.message}`;
    }
  });

  // 4. Hospital Coverage & Facility Location
  document.getElementById('labBtnRunCov')?.addEventListener('click', async () => {
    if (!state.scenario) return;
    const sla = parseFloat(document.getElementById('labCovSla').value) || 8;
    const maxNew = parseInt(document.getElementById('labCovK').value, 10) || 2;
    const box = document.getElementById('labCovOut');
    box.textContent = 'Computing response isochrones & station siting...';
    try {
      const res = await runCoverageApi({
        scenario: state.scenario,
        constraints: buildConstraintsFn(),
        sla_minutes: sla,
        max_new_stations: maxNew
      });
      state.coverageAnalysis = res;
      const recs = res.recommended_stations.map((s, i) =>
        `#${i + 1} <b>${s.node_name}</b> (+${s.newly_covered_count} nodes → ${s.cumulative_coverage_pct}%)`
      ).join(' · ') || 'Full coverage achieved';
      box.innerHTML = `
        <div>Baseline SLA ≤ ${res.sla_minutes}m: <b style="color:var(--amber);">${res.baseline_coverage_pct}%</b> → With Recommended: <b style="color:var(--emerald);">${res.improved_coverage_pct}%</b></div>
        <div class="mt-1 text-[10px] font-mono">${recs}</div>
      `;
    } catch (err) {
      box.textContent = `Error: ${err.message}`;
    }
  });

  document.getElementById('labBtnClearOverlays')?.addEventListener('click', () => {
    state.coverageAnalysis = null;
    state.congestionSim = null;
    state.dynamicSim = null;
    state.alternatives = [];
  });

  // 5. Tier 3 Scaling Benchmark, Yen K-Paths & SSE Anytime Stream
  document.getElementById('labBtnRunKPaths')?.addEventListener('click', async () => {
    if (!state.scenario) return;
    const box = document.getElementById('labScaleOut');
    box.textContent = 'Computing Route A / B / C alternatives...';
    try {
      const alts = await fetchAlternativesApi({
        scenario: state.scenario,
        constraints: { ...buildConstraintsFn(), mode: 'point_to_point' }
      });
      state.alternatives = alts;
      box.innerHTML = alts.map(a =>
        `<div class="flex justify-between font-mono text-[10px] py-0.5 border-b border-soft">
          <span>${a.label}: ${a.path_names.slice(0, 3).join('→')}…</span>
          <span>${a.total_distance.toFixed(1)}km · ${(a.total_time * 60).toFixed(1)}m · $${a.total_cost.toFixed(0)}</span>
        </div>`
      ).join('') || 'No alternate paths found.';
    } catch (err) {
      box.textContent = `Error: ${err.message}`;
    }
  });

  document.getElementById('labBtnRunScaling')?.addEventListener('click', async () => {
    const box = document.getElementById('labScaleOut');
    box.textContent = 'Running CH / ALT / A* / Dijkstra graph scaling curve...';
    try {
      const res = await runScalingBenchmarkApi({ node_counts: [16, 36, 64, 100], seed: 42 });
      const rows = res.points.map(p =>
        `<tr><td class="py-0.5 pr-2">${p.node_count}N/${p.edge_count}E</td><td class="text-right pr-2">${p.dijkstra_ms}ms (${p.dijkstra_visited})</td><td class="text-right pr-2">${p.astar_ms}ms (${p.astar_visited})</td><td class="text-right pr-2">${p.alt_ms}ms (${p.alt_visited})</td><td class="text-right" style="color:var(--emerald);">${p.ch_query_ms}ms (${p.ch_visited})</td></tr>`
      ).join('');
      box.innerHTML = `<table class="w-full text-[10px] font-mono"><thead><tr class="text-dim"><th class="text-left">Size</th><th class="text-right pr-2">Dijkstra</th><th class="text-right pr-2">A*</th><th class="text-right pr-2">ALT</th><th class="text-right">CH Query</th></tr></thead><tbody>${rows}</tbody></table>`;
    } catch (err) {
      box.textContent = `Error: ${err.message}`;
    }
  });

  document.getElementById('labBtnRunStream')?.addEventListener('click', async () => {
    if (!state.scenario) return;
    const box = document.getElementById('labScaleOut');
    box.textContent = 'Streaming anytime Simulated Annealing updates (SSE)...';
    let updates = 0;
    try {
      await streamAnytimeSolveApi(
        { scenario: state.scenario, constraints: { ...buildConstraintsFn(), mode: 'tour' } },
        ev => {
          if (ev.type === 'progress') {
            updates += 1;
            box.textContent = `SSE Stream step ${ev.step}: improving objective = ${ev.objective_score} (updates=${updates})`;
          } else if (ev.type === 'complete' && ev.solution) {
            box.textContent = `SSE Complete (${updates} improving snapshots): ${ev.solution.display_name} -> Cost $${ev.solution.total_cost}, Time ${ev.solution.total_time}h`;
            if (onPreviewSolution) onPreviewSolution(ev.solution);
          }
        }
      );
    } catch (err) {
      box.textContent = `Stream Error: ${err.message}`;
    }
  });

  // 6. Tier 4 Free OpenStreetMap / MapLibre Real-Map Import
  localStorage.removeItem('aeroroute_gmaps_key');
  document.getElementById('labBtnImportOsm')?.addEventListener('click', async () => {
    const preset = document.getElementById('labOsmPreset').value;
    const placeQuery = document.getElementById('labOsmQuery').value.trim() || null;
    const box = document.getElementById('labOsmOut');
    box.textContent = 'Importing OpenStreetMap network...';
    try {
      const sc = await importOsmApi({ preset, place_query: placeQuery, save: true });
      box.textContent = `Loaded "${sc.name}" (${sc.nodes.length} nodes, ${sc.edges.length} streets). Switching to Real Map...`;
      if (onScenarioImported) onScenarioImported(sc);
    } catch (err) {
      box.textContent = `Import error: ${err.message}`;
    }
  });
}
