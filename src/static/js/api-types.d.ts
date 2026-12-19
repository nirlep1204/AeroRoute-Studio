// Auto-generated from FastAPI OpenAPI schema via scripts/generate_api_client.py

export interface AlternativeRoute {
  rank: number;
  label: string;
  path_ids: Array<string>;
  path_names: Array<string>;
  total_distance: number;
  total_time: number;
  total_cost: number;
  cumulative_risk: number;
  is_feasible: boolean;
}

export interface CompareRequest {
  scenario_id?: string | null;
  scenario?: Scenario | null;
  constraints?: PlanningConstraints;
  algorithms?: Array<string> | null;
  include_pareto?: boolean;
  include_sota?: boolean;
  include_tier3?: boolean;
}

export interface ComparisonResponse {
  scenario_id: string;
  scenario_name: string;
  mode: string;
  priority?: string;
  recommended_algorithm?: string | null;
  distance_unit: string;
  solutions: Array<RouteSolution>;
  pareto_frontier?: Array<ParetoPoint>;
  best_by_cost?: string | null;
  best_by_time?: string | null;
  best_by_risk?: string | null;
  summary_stats?: Record<string, unknown>;
  departure_recommendation?: string | null;
  best_departure_hour?: number | null;
  departure_savings_min?: number | null;
  route_explanation?: string | null;
}

export interface CongestionComparisonResponse {
  scenario_id: string;
  num_vehicles: number;
  selfish_avg_time_min: number;
  optimal_avg_time_min: number;
  system_savings_pct: number;
  selfish_max_vc: number;
  optimal_max_vc: number;
  bottleneck_edge?: string | null;
  edge_stats: Array<CongestionEdgeStat>;
}

export interface CongestionEdgeStat {
  source_id: string;
  target_id: string;
  edge_name: string;
  road_type: string;
  capacity: number;
  selfish_flow: number;
  selfish_vc_ratio: number;
  selfish_time_min: number;
  optimal_flow: number;
  optimal_vc_ratio: number;
  optimal_time_min: number;
}

export interface CongestionRequest {
  scenario_id?: string | null;
  scenario?: Scenario | null;
  constraints?: PlanningConstraints;
  num_vehicles?: number;
  close_bridge_or_edges?: Array<Array<string>>;
}

export interface CoverageNodeStatus {
  node_id: string;
  node_name: string;
  x: number;
  y: number;
  min_response_min: number;
  nearest_station_id: string;
  band: "fast" | "within_sla" | "exceeds_sla";
}

export interface CoverageRequest {
  scenario_id?: string | null;
  scenario?: Scenario | null;
  constraints?: PlanningConstraints;
  sla_minutes?: number;
  max_new_stations?: number;
  station_ids?: Array<string>;
}

export interface CoverageResponse {
  scenario_id: string;
  sla_minutes: number;
  existing_stations: Array<string>;
  baseline_coverage_pct: number;
  improved_coverage_pct: number;
  underserved_node_ids: Array<string>;
  recommended_stations: Array<FacilityPlacement>;
  node_statuses: Array<CoverageNodeStatus>;
}

export interface DynamicIncident {
  edge_source: string;
  edge_target: string;
  trigger_hour: number;
  kind?: "block" | "slowdown";
  traffic_multiplier?: number;
  label?: string;
}

export interface DynamicSimulationRequest {
  scenario_id?: string | null;
  scenario?: Scenario | null;
  constraints?: PlanningConstraints;
  algorithm?: string;
  incidents?: Array<DynamicIncident>;
}

export interface DynamicSimulationResponse {
  scenario_id: string;
  initial_path_ids: Array<string>;
  final_executed_path_ids: Array<string>;
  static_expected_time_h: number;
  dynamic_actual_time_h: number;
  dynamic_total_distance: number;
  dynamic_total_cost: number;
  replans_count: number;
  reached_destination: boolean;
  frames: Array<DynamicTimelineFrame>;
}

export interface DynamicTimelineFrame {
  step: number;
  sim_hour: number;
  current_node_id: string;
  current_node_name: string;
  next_node_id?: string | null;
  x: number;
  y: number;
  remaining_path_ids: Array<string>;
  active_incidents?: Array<string>;
  replan_triggered?: boolean;
  event_note?: string;
  cumulative_distance?: number;
  cumulative_cost?: number;
  cumulative_time_h?: number;
}

export interface Edge {
  source: string;
  target: string;
  name?: string;
  road_type?: "highway" | "arterial" | "local" | "bridge" | "tunnel" | "corridor";
  speed_limit?: number | null;
  distance?: number | null;
  traffic_factor?: number;
  cost_multiplier?: number;
  risk_score?: number;
  blocked?: boolean;
  obstacle_type?: string | null;
  one_way?: boolean;
  road_capacity?: number;
  travel_time_std?: number;
  waypoints?: Array<Array<number>>;
}

export interface FacilityPlacement {
  node_id: string;
  node_name: string;
  x: number;
  y: number;
  newly_covered_count: number;
  cumulative_coverage_pct: number;
}

export interface HTTPValidationError {
  detail?: Array<ValidationError>;
}

export interface MSTEdge {
  source_id: string;
  source_name: string;
  target_id: string;
  target_name: string;
  distance: number;
}

export interface Node {
  id: string;
  name: string;
  x: number;
  y: number;
  risk?: number;
  demand?: number;
  tw_start?: number;
  tw_end?: number;
  service_time?: number;
  node_type?: "hub" | "priority" | "critical" | "standard";
  transit_only?: boolean;
  lat?: number | null;
  lon?: number | null;
}

export interface OsmImportRequest {
  preset?: string | null;
  place_query?: string | null;
  lat?: number | null;
  lon?: number | null;
  dist_meters?: number;
  save?: boolean;
}

export interface ParetoPoint {
  label: string;
  algorithm: string;
  weight_cost: number;
  weight_time: number;
  weight_risk: number;
  total_distance: number;
  total_time: number;
  total_cost: number;
  cumulative_risk: number;
  is_feasible: boolean;
  path_ids: Array<string>;
  path_names: Array<string>;
}

export interface PlanRequest {
  scenario_id?: string | null;
  scenario?: Scenario | null;
  algorithm?: string;
  path_ids?: Array<string> | null;
  constraints?: PlanningConstraints;
}

export interface PlanningConstraints {
  mode?: "tour" | "point_to_point";
  priority?: "balanced" | "money" | "time" | "risk" | "efficiency" | "custom";
  origin_id?: string | null;
  destination_id?: string | null;
  vehicle_speed?: number | null;
  cost_per_distance?: number | null;
  vehicle_capacity?: number | null;
  start_time?: number | null;
  max_budget?: number | null;
  max_risk?: number | null;
  max_stops?: number | null;
  enforce_time_windows?: boolean;
  enforce_capacity?: boolean;
  weight_cost?: number;
  weight_time?: number;
  weight_risk?: number;
  blocked_edges?: Array<Array<string>>;
  use_time_dependent?: boolean | null;
  prohibit_uturns?: boolean;
  left_turn_penalty?: number;
  num_vehicles?: number;
  vehicle_capacities?: Array<number>;
  vehicle_speeds?: Array<number>;
  vehicle_mileages?: Array<number>;
  fuel_price_per_liter?: number | null;
  depot_ids?: Array<string>;
  vehicle_shift_hours?: number | null;
  driver_break_after_hours?: number | null;
  driver_break_duration?: number;
  pickup_delivery_pairs?: Array<Array<string>>;
  balance_loads?: boolean;
  max_road_speed?: number | null;
  uniform_road_speed?: boolean;
  warm_start?: boolean;
  seed?: number | null;
  strict_compatibility?: boolean;
  fallback_on_incompatible?: boolean;
}

export interface ReliabilityCandidate {
  label: string;
  path_ids: Array<string>;
  path_names: Array<string>;
  mean_time_min: number;
  std_time_min: number;
  p95_time_min: number;
  cvar_95_min: number;
  prob_within_sla: number;
  total_cost: number;
  cumulative_risk: number;
}

export interface ReliabilityRequest {
  scenario_id?: string | null;
  scenario?: Scenario | null;
  constraints?: PlanningConstraints;
  sla_minutes?: number;
  num_samples?: number;
  seed?: number;
}

export interface ReliabilityResponse {
  scenario_id: string;
  sla_minutes: number;
  num_samples: number;
  best_expected_label: string;
  best_reliable_label: string;
  candidates: Array<ReliabilityCandidate>;
}

export interface RouteSolution {
  algorithm: string;
  display_name: string;
  mode: "tour" | "point_to_point";
  path_ids: Array<string>;
  path_names: Array<string>;
  total_distance: number;
  total_time: number;
  total_cost: number;
  cumulative_risk: number;
  total_load: number;
  objective_score: number;
  runtime_ms: number;
  is_feasible: boolean;
  violations?: Array<string>;
  schedule?: Array<ScheduleStop>;
  mst_edges?: Array<MSTEdge>;
  mst_total_cost?: number | null;
  search_trace?: SearchTrace | null;
  optimality_gap_pct?: number | null;
  theoretical_bound?: string | null;
  vehicle_routes?: Array<VehicleRoute>;
  explanation?: string | null;
  optimality_status?: "optimal" | "pareto_optimal" | "approximate" | "feasible" | "heuristic" | "infeasible";
  capability_warnings?: Array<string>;
}

export interface ScalingBenchmarkPoint {
  node_count: number;
  edge_count: number;
  dijkstra_ms: number;
  astar_ms: number;
  alt_ms: number;
  ch_query_ms: number;
  ch_prep_ms: number;
  dijkstra_visited: number;
  astar_visited: number;
  alt_visited: number;
  ch_visited: number;
}

export interface ScalingBenchmarkRequest {
  node_counts?: Array<number>;
  seed?: number;
}

export interface ScalingBenchmarkResponse {
  points: Array<ScalingBenchmarkPoint>;
}

export interface Scenario {
  schema_version?: string;
  id: string;
  name: string;
  domain?: string;
  description?: string;
  coord_system?: "schematic" | "geo";
  default_mode?: "tour" | "point_to_point";
  allow_implicit_edges?: boolean;
  use_time_dependent?: boolean;
  origin_id: string;
  destination_id: string;
  vehicle_speed?: number;
  cost_per_distance?: number;
  vehicle_capacity?: number;
  start_time?: number;
  distance_unit?: string;
  nodes: Array<Node>;
  edges?: Array<Edge>;
  city_features?: Array<Record<string, unknown>>;
}

export interface ScheduleStop {
  step: number;
  node_id: string;
  node_name: string;
  x: number;
  y: number;
  arrival_time: number;
  wait_time: number;
  service_time: number;
  departure_time: number;
  tw_start: number;
  tw_end: number;
  window_violated: boolean;
  cumulative_distance: number;
  cumulative_cost: number;
  cumulative_risk: number;
  cumulative_load: number;
  leg_distance: number;
  leg_time: number;
  leg_cost: number;
  stop_role?: "serve" | "transit";
  vehicle_id?: number;
}

export interface SearchTrace {
  visited_order?: Array<string>;
  frontier_history?: Array<Array<string>>;
}

export interface ValidationError {
  loc: Array<string | number>;
  msg: string;
  type: string;
  input?: unknown;
  ctx?: Record<string, unknown>;
}

export interface VehicleRoute {
  vehicle_id: number;
  depot_id: string;
  path_ids: Array<string>;
  path_names: Array<string>;
  total_distance: number;
  total_time: number;
  total_cost: number;
  total_load: number;
  capacity_limit?: number | null;
  avg_speed?: number | null;
  mileage_km_per_l?: number | null;
  breaks_taken?: number;
  schedule?: Array<ScheduleStop>;
}
