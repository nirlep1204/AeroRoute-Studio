const JSON_HEADERS = { 'Content-Type': 'application/json' };

async function postJson(url, body) {
  const resp = await fetch(url, {
    method: 'POST',
    headers: JSON_HEADERS,
    body: JSON.stringify(body)
  });
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({}));
    throw new Error(err.detail || resp.statusText);
  }
  return resp.json();
}

export async function fetchInitialData() {
  const [scResp, cfgResp] = await Promise.all([
    fetch('/api/v1/scenarios'),
    fetch('/api/v1/config')
  ]);
  return {
    scenarios: scResp.ok ? await scResp.json() : [],
    config: cfgResp.ok ? await cfgResp.json() : null
  };
}

export const saveScenarioApi = scenario => postJson('/api/v1/scenarios', scenario);
export const compareRoutesApi = payload => postJson('/api/v1/compare', payload);
export const planRouteApi = payload => postJson('/api/v1/plan', payload);
export const fetchAlternativesApi = payload => postJson('/api/v1/alternatives', payload);
export const runDynamicSimApi = payload => postJson('/api/v1/simulate/dynamic', payload);
export const runCongestionSimApi = payload => postJson('/api/v1/simulate/congestion', payload);
export const runReliabilityApi = payload => postJson('/api/v1/analyze/reliability', payload);
export const runCoverageApi = payload => postJson('/api/v1/analyze/coverage', payload);
export const runScalingBenchmarkApi = payload => postJson('/api/v1/benchmarks/scaling', payload);
export const importOsmApi = payload => postJson('/api/v1/maps/import-osm', payload);

export async function exportCsvApi(payload) {
  const resp = await fetch('/api/v1/export/csv', {
    method: 'POST',
    headers: JSON_HEADERS,
    body: JSON.stringify(payload)
  });
  if (!resp.ok) throw new Error(resp.statusText);
  return resp.blob();
}

export async function streamAnytimeSolveApi(payload, onEvent) {
  const resp = await fetch('/api/v1/solve/stream', {
    method: 'POST',
    headers: JSON_HEADERS,
    body: JSON.stringify(payload)
  });
  if (!resp.ok || !resp.body) throw new Error('Streaming unavailable');
  const reader = resp.body.getReader();
  const dec = new TextDecoder();
  let buf = '';
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    const chunks = buf.split('\n\n');
    buf = chunks.pop() || '';
    for (const chunk of chunks) {
      const line = chunk.trim();
      if (line.startsWith('data: ')) {
        try {
          onEvent(JSON.parse(line.slice(6)));
        } catch (_) { /* skip partial chunk */ }
      }
    }
  }
}

export function encodeShareState(stateObj) {
  const payload = {
    scenarioId: stateObj.scenario?.id,
    mode: stateObj.mode,
    priority: stateObj.priority,
    blockedEdges: stateObj.blockedEdges,
    origin: document.getElementById('originSelect')?.value,
    dest: document.getElementById('destSelect')?.value
  };
  const encoded = btoa(unescape(encodeURIComponent(JSON.stringify(payload))));
  const url = new URL(window.location.href);
  url.hash = `share=${encoded}`;
  return url.toString();
}

export function decodeShareStateFromHash() {
  const h = window.location.hash || '';
  if (!h.startsWith('#share=')) return null;
  try {
    const raw = decodeURIComponent(escape(atob(h.slice(7))));
    return JSON.parse(raw);
  } catch (_) {
    return null;
  }
}
