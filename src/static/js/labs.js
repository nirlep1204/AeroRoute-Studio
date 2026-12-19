import { exportCsvApi } from './api.js';

/** Format single-path or specific vehicle route into a concise readable sequence. */
export function formatRouteTrace(solution, selectedVehicleId = null) {
  if (!solution) return 'No route selected.';
  if (solution.vehicle_routes && solution.vehicle_routes.length > 0) {
    if (selectedVehicleId != null) {
      const chosen = solution.vehicle_routes.find(vr => vr.vehicle_id === selectedVehicleId);
      if (!chosen) {
        return `Vehicle ${selectedVehicleId}: No route assigned — no more vehicles are required.`;
      }
      const capTxt = chosen.capacity_limit != null ? `/${chosen.capacity_limit}` : '';
      const spdTxt = chosen.avg_speed != null ? ` · ${chosen.avg_speed} km/h` : '';
      const milTxt = chosen.mileage_km_per_l != null ? ` · ${chosen.mileage_km_per_l} km/L` : '';
      return `Vehicle ${chosen.vehicle_id} (Load ${chosen.total_load.toFixed(1)}${capTxt}${spdTxt}${milTxt} · ${chosen.total_distance.toFixed(1)} km · ${chosen.total_time.toFixed(2)} hr): ${chosen.path_names.join(' -> ')}`;
    }
    return solution.vehicle_routes
      .map(vr => {
        const capTxt = vr.capacity_limit != null ? `/${vr.capacity_limit}` : '';
        const spdTxt = vr.avg_speed != null ? ` · ${vr.avg_speed} km/h` : '';
        const milTxt = vr.mileage_km_per_l != null ? ` · ${vr.mileage_km_per_l} km/L` : '';
        return `Vehicle ${vr.vehicle_id} (Load ${vr.total_load.toFixed(1)}${capTxt}${spdTxt}${milTxt} · ${vr.total_distance.toFixed(1)} km · ${vr.total_time.toFixed(2)} hr): ${vr.path_names.join(' -> ')}`;
      })
      .join('  |  ');
  }
  if (selectedVehicleId != null && selectedVehicleId > 1) {
    return `Vehicle ${selectedVehicleId}: No route assigned — no more vehicles are required.`;
  }
  if (!solution.path_names || solution.path_names.length === 0) return 'No route selected.';
  const chain = solution.path_names.join(' -> ');
  return solution.explanation ? `${chain} (${solution.explanation})` : chain;
}

/** Summarize fleet vehicle distribution concisely for the comparison table. */
export function formatVehicleDistribution(solution, totalConfigured = 1) {
  const routes = solution?.vehicle_routes || [];
  if (routes.length === 0) {
    return totalConfigured > 1 ? `1/${totalConfigured} active` : '1 veh';
  }
  const slots = Math.max(totalConfigured, ...routes.map(r => r.vehicle_id));
  const split = routes
    .map(vr => `V${vr.vehicle_id}: ${vr.total_load > 0 ? `${vr.total_load.toFixed(0)}ld` : `${Math.max(0, vr.path_ids.length - 2)}st`}`)
    .join(', ');
  const idleNote = routes.length < slots ? ` (${slots - routes.length} idle)` : '';
  return `${routes.length}/${slots} [${split}]${idleNote}`;
}

/** Format human-understandable preferability percentage and feasibility status for the comparison table. */
export function formatSolutionStatus(solution, rankIndex, allSolutions = []) {
  const pool = allSolutions.filter(s => s.is_feasible);
  const rankPool = pool.length ? pool : allSolutions;
  const bestObj = rankPool.length
    ? Math.min(...rankPool.map(s => Number(s.objective_score) || 0))
    : (Number(solution.objective_score) || 0);

  let pct;
  if (bestObj > 1e-9 && solution.objective_score > 1e-9) {
    pct = Math.round(Math.max(1, Math.min(100, (bestObj / solution.objective_score) * 100)));
  } else {
    pct = Math.max(10, 100 - rankIndex * 7);
  }

  if (!solution.is_feasible) {
    const penPct = Math.max(5, Math.min(49, Math.round(pct * 0.55)));
    const reason = solution.violations?.[0] || 'Constraint violated';
    return { text: `${penPct}% Preferable (${reason})`, ok: false };
  }
  return { text: `${pct}% Preferable`, ok: true };
}

/** Map backend optimality_status to an honest user-facing guarantee label. */
export function formatGuaranteeLabel(solution) {
  const statusMap = {
    optimal: 'Exact Optimal',
    pareto_optimal: 'Pareto Optimal',
    approximate: 'Approximate',
    feasible: 'Feasible',
    heuristic: 'Heuristic',
    infeasible: 'Infeasible',
  };
  const status = solution?.optimality_status;
  if (status && statusMap[status]) {
    return statusMap[status];
  }
  return solution?.theoretical_bound || 'Heuristic';
}

/** Download CSV schedule for the active scenario and algorithm. */
export async function downloadScheduleCsv(scenarioPayload, algorithm, constraints) {
  const payload = typeof scenarioPayload === 'string'
    ? { scenario_id: scenarioPayload, algorithm, constraints }
    : { scenario: scenarioPayload, algorithm, constraints };
  const blob = await exportCsvApi(payload);
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  const scName = typeof scenarioPayload === 'string' ? scenarioPayload : scenarioPayload.id;
  a.download = `${scName}_${algorithm}_schedule.csv`;
  a.click();
  URL.revokeObjectURL(url);
}
