export const THEME_PALETTES = {
  dark: {
    bg: '#0c0e13',
    gridMinor: 'rgba(255, 255, 255, 0.025)',
    gridMajor: 'rgba(255, 255, 255, 0.055)',
    districtFill: 'rgba(77, 142, 255, 0.04)',
    districtStroke: 'rgba(140, 144, 159, 0.16)',
    districtText: 'rgba(148, 163, 184, 0.42)',
    parkFill: 'rgba(78, 222, 163, 0.075)',
    parkStroke: 'rgba(78, 222, 163, 0.28)',
    parkText: 'rgba(78, 222, 163, 0.60)',
    riverOuter: 'rgba(37, 99, 235, 0.20)',
    riverInner: 'rgba(56, 189, 248, 0.18)',
    riverText: 'rgba(125, 211, 252, 0.50)',
    pondFill: 'rgba(56, 189, 248, 0.22)',
    pondStroke: 'rgba(56, 189, 248, 0.45)',
    roadLocal: 'rgba(100, 116, 139, 0.42)',
    roadArterial: 'rgba(148, 163, 184, 0.48)',
    roadHighway: 'rgba(245, 158, 11, 0.42)',
    roadBridge: 'rgba(56, 189, 248, 0.55)',
    roadTunnel: 'rgba(129, 140, 248, 0.50)',
    roadTraffic: 'rgba(245, 158, 11, 0.65)',
    routeColor: '#4d8eff',
    routeCore: '#adc6ff',
    routeGlow: 'rgba(77, 142, 255, 0.60)',
    nodeStroke: '#0c0e13',
    labelMain: '#e2e2e9',
    labelSub: '#c2c6d6',
    paretoGrid: 'rgba(255, 255, 255, 0.07)',
    paretoText: '#8c909f',
    paretoLabel: '#c2c6d6',
    paretoLine: '#4d8eff',
    paretoDot: '#adc6ff',
    algoDot: '#ffb4ab'
  },
  light: {
    bg: '#eef2f7',
    gridMinor: 'rgba(15, 23, 42, 0.035)',
    gridMajor: 'rgba(15, 23, 42, 0.07)',
    districtFill: 'rgba(37, 99, 235, 0.045)',
    districtStroke: 'rgba(100, 116, 139, 0.25)',
    districtText: 'rgba(71, 85, 105, 0.55)',
    parkFill: 'rgba(34, 197, 94, 0.16)',
    parkStroke: 'rgba(22, 163, 74, 0.38)',
    parkText: 'rgba(21, 128, 61, 0.78)',
    riverOuter: 'rgba(59, 130, 246, 0.28)',
    riverInner: 'rgba(56, 189, 248, 0.42)',
    riverText: 'rgba(3, 105, 161, 0.72)',
    pondFill: 'rgba(56, 189, 248, 0.35)',
    pondStroke: 'rgba(2, 132, 199, 0.55)',
    roadLocal: 'rgba(100, 116, 139, 0.45)',
    roadArterial: 'rgba(71, 85, 105, 0.58)',
    roadHighway: 'rgba(217, 119, 6, 0.62)',
    roadBridge: 'rgba(2, 132, 199, 0.65)',
    roadTunnel: 'rgba(79, 70, 229, 0.55)',
    roadTraffic: 'rgba(234, 88, 12, 0.72)',
    routeColor: '#2563eb',
    routeCore: '#93c5fd',
    routeGlow: 'rgba(37, 99, 235, 0.35)',
    nodeStroke: '#ffffff',
    labelMain: '#0f172a',
    labelSub: '#334155',
    paretoGrid: 'rgba(15, 23, 42, 0.09)',
    paretoText: '#475569',
    paretoLabel: '#1e293b',
    paretoLine: '#2563eb',
    paretoDot: '#1d4ed8',
    algoDot: '#dc2626'
  }
};

export const PRIORITY_WEIGHTS = {
  balanced: [0.34, 0.33, 0.33],
  money: [1.0, 0.0, 0.0],
  time: [0.0, 1.0, 0.0],
  risk: [0.0, 0.0, 1.0],
  efficiency: [0.55, 0.35, 0.10]
};

export const VEHICLE_COLORS = ['#3b82f6', '#10b981', '#f59e0b', '#a855f7', '#ec4899', '#06b6d4'];

export const state = {
  theme: localStorage.getItem('aeroroute_theme') === 'light' ? 'light' : 'dark',
  workspace: 'dispatch', // 'dispatch' | 'builder'
  mapViewMode: 'schematic', // 'schematic' | 'realmap'
  sidebarCollapsed: false,
  dockCollapsed: false,
  scenarios: [],
  scenario: null,
  comparison: null,
  activeSolution: null,
  hoveredSolution: null,
  manualAlgoLock: false,
  mstSolution: null,
  mode: 'point_to_point',
  priority: 'balanced',
  tool: 'select',
  obstacleType: 'Roadblock',
  blockedEdges: [],
  blockPendingNodeId: null,
  hoveredNodeId: null,
  hoveredEdgeKey: null,
  draggingNodeId: null,
  panning: false,
  panStart: { x: 0, y: 0 },
  cursorScreen: null,
  cursorWorld: null,
  cam: { offsetX: 0, offsetY: 0, scale: 45 },
  animating: false,
  animProgress: 0,
  animSpeed: 0.42,
  lastFrameTs: 0,
  paretoScreenPoints: [],
  diffBaseline: null,
  obstacleDiff: null,
  pendingDiffSnapshot: null,

  // Tier 2–4 Overlays & Lab Results
  dynamicSim: null,
  dynamicFrameIdx: 0,
  congestionSim: null,
  coverageAnalysis: null,
  alternatives: [],
  includeTier3: false,

  // Unified Undo / Redo Stack for Dispatch + Builder
  history: {
    past: [],
    future: []
  },

  // City Map Builder state
  builder: {
    draft: null,
    undoStack: [],
    redoStack: [],
    tool: 'select',
    selected: null,
    roadStartNodeId: null,
    roadWaypoints: [],
    riverPoints: [],
    dragBoxStart: null,
    dragBoxEnd: null
  }
};

export function getPal() {
  return THEME_PALETTES[state.theme] || THEME_PALETTES.dark;
}

export function getActiveMapModel() {
  return state.workspace === 'builder' ? state.builder.draft : state.scenario;
}

export function pushDispatchHistory() {
  if (!state.scenario) return;
  state.history.past.push(
    JSON.stringify({
      scenario: state.scenario,
      blockedEdges: state.blockedEdges,
      mode: state.mode,
      priority: state.priority
    })
  );
  if (state.history.past.length > 35) state.history.past.shift();
  state.history.future = [];
}

export function applyDispatchSnapshot(snapJson) {
  const snap = JSON.parse(snapJson);
  state.scenario = snap.scenario;
  state.blockedEdges = snap.blockedEdges || [];
  state.mode = snap.mode || state.mode;
  state.priority = snap.priority || state.priority;
}
