import { exportCsvApi } from './api.js';

/** Format a route stop list into a concise arrow chain. */
export function formatRouteTrace(solution) {
  if (!solution || !solution.path_names || solution.path_names.length === 0) {
    return 'No route selected.';
  }
  const chain = solution.path_names.join(' -> ');
  return solution.explanation ? `${chain} (${solution.explanation})` : chain;
}

/** Download CSV schedule for the active scenario and algorithm. */
export async function downloadScheduleCsv(scenarioId, algorithm, constraints) {
  const blob = await exportCsvApi({ scenario_id: scenarioId, algorithm, constraints });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `${scenarioId}_${algorithm}_schedule.csv`;
  a.click();
  URL.revokeObjectURL(url);
}
