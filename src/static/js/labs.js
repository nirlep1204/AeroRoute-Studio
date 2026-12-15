import { exportCsvApi } from './api.js';

/** Format single-path or multi-vehicle routes into a clear readable summary. */
export function formatRouteTrace(solution) {
  if (!solution) return 'No route selected.';
  if (solution.vehicle_routes && solution.vehicle_routes.length > 0) {
    const legs = solution.vehicle_routes.map(
      vr => `Vehicle ${vr.vehicle_id} (Load ${vr.total_load.toFixed(1)}, Dist ${vr.total_distance.toFixed(1)}): ${vr.path_names.join(' -> ')}`
    );
    return legs.join('  |  ');
  }
  if (!solution.path_names || solution.path_names.length === 0) return 'No route selected.';
  const chain = solution.path_names.join(' -> ');
  return solution.explanation ? `${chain} (${solution.explanation})` : chain;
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
