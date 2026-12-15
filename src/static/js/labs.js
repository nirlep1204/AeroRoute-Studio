import { exportCsvApi } from './api.js';

/** Format single-path or specific vehicle route into a concise readable sequence. */
export function formatRouteTrace(solution, selectedVehicleId = null) {
  if (!solution) return 'No route selected.';
  if (solution.vehicle_routes && solution.vehicle_routes.length > 0) {
    const routes = selectedVehicleId
      ? solution.vehicle_routes.filter(vr => vr.vehicle_id === selectedVehicleId)
      : solution.vehicle_routes;
    return routes
      .map(vr => {
        const capTxt = vr.capacity_limit != null ? `/${vr.capacity_limit}` : '';
        const spdTxt = vr.avg_speed != null ? ` · ${vr.avg_speed} spd` : '';
        return `Vehicle ${vr.vehicle_id} (Load ${vr.total_load.toFixed(1)}${capTxt}${spdTxt} · ${vr.total_distance.toFixed(1)}): ${vr.path_names.join(' -> ')}`;
      })
      .join('  |  ');
  }
  if (!solution.path_names || solution.path_names.length === 0) return 'No route selected.';
  const chain = solution.path_names.join(' -> ');
  return solution.explanation ? `${chain} (${solution.explanation})` : chain;
}

/** Format human-understandable feasibility & optimality status for the comparison table. */
export function formatSolutionStatus(solution, rankIndex) {
  if (!solution.is_feasible) {
    const reason = solution.violations?.[0] || 'Constraint violated';
    return { text: `Exceeds Limit (${reason})`, ok: false };
  }
  if (rankIndex === 0 || (solution.optimality_gap_pct != null && solution.optimality_gap_pct === 0)) {
    return { text: 'Best Choice (+0%)', ok: true };
  }
  if (solution.optimality_gap_pct != null) {
    return { text: `Feasible (+${solution.optimality_gap_pct.toFixed(1)}% higher)`, ok: true };
  }
  return { text: 'Feasible', ok: true };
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
