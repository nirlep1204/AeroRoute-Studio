from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class Node(BaseModel):
    id: str
    name: str
    x: float
    y: float
    risk: float = 0.0
    demand: float = 0.0
    tw_start: float = 0.0
    tw_end: float = 24.0
    service_time: float = 0.25
    node_type: Literal["hub", "priority", "critical", "standard"] = "standard"
    transit_only: bool = False
    lat: Optional[float] = None
    lon: Optional[float] = None


class Edge(BaseModel):
    source: str
    target: str
    name: str = ""
    road_type: Literal["highway", "arterial", "local", "bridge", "tunnel", "corridor"] = "corridor"
    speed_limit: Optional[float] = None
    distance: Optional[float] = None
    traffic_factor: float = 1.0
    cost_multiplier: float = 1.0
    risk_score: float = 0.0
    blocked: bool = False
    obstacle_type: Optional[str] = None
    one_way: bool = False
    road_capacity: float = 25.0
    travel_time_std: float = 0.0
    waypoints: List[List[float]] = Field(default_factory=list)


class Scenario(BaseModel):
    schema_version: str = "2.0"
    id: str
    name: str
    domain: str = "logistics"
    description: str = ""
    coord_system: Literal["schematic", "geo"] = "schematic"
    default_mode: Literal["tour", "point_to_point"] = "tour"
    allow_implicit_edges: bool = True
    use_time_dependent: bool = False
    origin_id: str
    destination_id: str
    vehicle_speed: float = 4.0
    cost_per_distance: float = 10.0
    vehicle_capacity: float = 60.0
    start_time: float = 6.0
    distance_unit: str = "km"
    nodes: List[Node]
    edges: List[Edge] = Field(default_factory=list)
    city_features: List[Dict[str, Any]] = Field(default_factory=list)


class PlanningConstraints(BaseModel):
    mode: Literal["tour", "point_to_point"] = "tour"
    priority: Literal["balanced", "money", "time", "risk", "efficiency", "custom"] = "balanced"
    origin_id: Optional[str] = None
    destination_id: Optional[str] = None
    vehicle_speed: Optional[float] = None
    cost_per_distance: Optional[float] = None
    vehicle_capacity: Optional[float] = None
    start_time: Optional[float] = None
    max_budget: Optional[float] = None
    max_risk: Optional[float] = None
    max_stops: Optional[int] = None
    enforce_time_windows: bool = True
    enforce_capacity: bool = True
    weight_cost: float = 0.34
    weight_time: float = 0.33
    weight_risk: float = 0.33
    blocked_edges: List[List[str]] = Field(default_factory=list)
    use_time_dependent: Optional[bool] = None
    prohibit_uturns: bool = False
    left_turn_penalty: float = 0.0
    num_vehicles: int = 1
    vehicle_capacities: List[float] = Field(default_factory=list)
    vehicle_speeds: List[float] = Field(default_factory=list)
    vehicle_mileages: List[float] = Field(default_factory=list)
    fuel_price_per_liter: Optional[float] = None
    depot_ids: List[str] = Field(default_factory=list)
    vehicle_shift_hours: Optional[float] = None
    driver_break_after_hours: Optional[float] = None
    driver_break_duration: float = 0.5
    pickup_delivery_pairs: List[List[str]] = Field(default_factory=list)
    balance_loads: bool = False
    max_road_speed: Optional[float] = None
    uniform_road_speed: bool = False
    warm_start: bool = True
    seed: Optional[int] = None
    strict_compatibility: bool = False
    fallback_on_incompatible: bool = True


class PlanRequest(BaseModel):
    scenario_id: Optional[str] = None
    scenario: Optional[Scenario] = None
    algorithm: str = "simulated_annealing"
    path_ids: Optional[List[str]] = None
    constraints: PlanningConstraints = Field(default_factory=PlanningConstraints)


class CompareRequest(BaseModel):
    scenario_id: Optional[str] = None
    scenario: Optional[Scenario] = None
    constraints: PlanningConstraints = Field(default_factory=PlanningConstraints)
    algorithms: Optional[List[str]] = None
    include_pareto: bool = True
    include_sota: bool = False
    include_tier3: bool = False


class ScheduleStop(BaseModel):
    step: int
    node_id: str
    node_name: str
    x: float
    y: float
    arrival_time: float
    wait_time: float
    service_time: float
    departure_time: float
    tw_start: float
    tw_end: float
    window_violated: bool
    cumulative_distance: float
    cumulative_cost: float
    cumulative_risk: float
    cumulative_load: float
    leg_distance: float
    leg_time: float
    leg_cost: float
    stop_role: Literal["serve", "transit"] = "serve"
    vehicle_id: int = 1


class VehicleRoute(BaseModel):
    vehicle_id: int
    depot_id: str
    path_ids: List[str]
    path_names: List[str]
    total_distance: float
    total_time: float
    total_cost: float
    total_load: float
    capacity_limit: Optional[float] = None
    avg_speed: Optional[float] = None
    mileage_km_per_l: Optional[float] = None
    breaks_taken: int = 0
    schedule: List[ScheduleStop] = Field(default_factory=list)


class MSTEdge(BaseModel):
    source_id: str
    source_name: str
    target_id: str
    target_name: str
    distance: float


class SearchTrace(BaseModel):
    visited_order: List[str] = Field(default_factory=list)
    frontier_history: List[List[str]] = Field(default_factory=list)


class RouteSolution(BaseModel):
    algorithm: str
    display_name: str
    mode: Literal["tour", "point_to_point"]
    path_ids: List[str]
    path_names: List[str]
    total_distance: float
    total_time: float
    total_cost: float
    cumulative_risk: float
    total_load: float
    objective_score: float
    runtime_ms: float
    is_feasible: bool
    violations: List[str] = Field(default_factory=list)
    schedule: List[ScheduleStop] = Field(default_factory=list)
    mst_edges: List[MSTEdge] = Field(default_factory=list)
    mst_total_cost: Optional[float] = None
    search_trace: Optional[SearchTrace] = None
    optimality_gap_pct: Optional[float] = None
    theoretical_bound: Optional[str] = None
    vehicle_routes: List[VehicleRoute] = Field(default_factory=list)
    explanation: Optional[str] = None
    optimality_status: Literal["optimal", "pareto_optimal", "approximate", "feasible", "heuristic", "infeasible"] = "feasible"
    capability_warnings: List[str] = Field(default_factory=list)


class ParetoPoint(BaseModel):
    label: str
    algorithm: str
    weight_cost: float
    weight_time: float
    weight_risk: float
    total_distance: float
    total_time: float
    total_cost: float
    cumulative_risk: float
    is_feasible: bool
    path_ids: List[str]
    path_names: List[str]


class ComparisonResponse(BaseModel):
    scenario_id: str
    scenario_name: str
    mode: str
    priority: str = "balanced"
    recommended_algorithm: Optional[str] = None
    distance_unit: str
    solutions: List[RouteSolution]
    pareto_frontier: List[ParetoPoint] = Field(default_factory=list)
    best_by_cost: Optional[str] = None
    best_by_time: Optional[str] = None
    best_by_risk: Optional[str] = None
    summary_stats: Dict[str, float] = Field(default_factory=dict)
    departure_recommendation: Optional[str] = None
    best_departure_hour: Optional[float] = None
    departure_savings_min: Optional[float] = None
    route_explanation: Optional[str] = None


# ==================== TIER 2–4 SCHEMAS ====================


class DynamicIncident(BaseModel):
    edge_source: str
    edge_target: str
    trigger_hour: float
    kind: Literal["block", "slowdown"] = "block"
    traffic_multiplier: float = 2.5
    label: str = "Incident"


class DynamicSimulationRequest(BaseModel):
    scenario_id: Optional[str] = None
    scenario: Optional[Scenario] = None
    constraints: PlanningConstraints = Field(default_factory=PlanningConstraints)
    algorithm: str = "astar"
    incidents: List[DynamicIncident] = Field(default_factory=list)


class DynamicTimelineFrame(BaseModel):
    step: int
    sim_hour: float
    current_node_id: str
    current_node_name: str
    next_node_id: Optional[str] = None
    x: float
    y: float
    remaining_path_ids: List[str]
    active_incidents: List[str] = Field(default_factory=list)
    replan_triggered: bool = False
    event_note: str = ""
    cumulative_distance: float = 0.0
    cumulative_cost: float = 0.0
    cumulative_time_h: float = 0.0


class DynamicSimulationResponse(BaseModel):
    scenario_id: str
    initial_path_ids: List[str]
    final_executed_path_ids: List[str]
    static_expected_time_h: float
    dynamic_actual_time_h: float
    dynamic_total_distance: float
    dynamic_total_cost: float
    replans_count: int
    reached_destination: bool
    frames: List[DynamicTimelineFrame]


class CongestionRequest(BaseModel):
    scenario_id: Optional[str] = None
    scenario: Optional[Scenario] = None
    constraints: PlanningConstraints = Field(default_factory=PlanningConstraints)
    num_vehicles: int = 30
    close_bridge_or_edges: List[List[str]] = Field(default_factory=list)


class CongestionEdgeStat(BaseModel):
    source_id: str
    target_id: str
    edge_name: str
    road_type: str
    capacity: float
    selfish_flow: int
    selfish_vc_ratio: float
    selfish_time_min: float
    optimal_flow: int
    optimal_vc_ratio: float
    optimal_time_min: float


class CongestionComparisonResponse(BaseModel):
    scenario_id: str
    num_vehicles: int
    selfish_avg_time_min: float
    optimal_avg_time_min: float
    system_savings_pct: float
    selfish_max_vc: float
    optimal_max_vc: float
    bottleneck_edge: Optional[str] = None
    edge_stats: List[CongestionEdgeStat]


class ReliabilityRequest(BaseModel):
    scenario_id: Optional[str] = None
    scenario: Optional[Scenario] = None
    constraints: PlanningConstraints = Field(default_factory=PlanningConstraints)
    sla_minutes: float = 12.0
    num_samples: int = 400
    seed: int = 42


class ReliabilityCandidate(BaseModel):
    label: str
    path_ids: List[str]
    path_names: List[str]
    mean_time_min: float
    std_time_min: float
    p95_time_min: float
    cvar_95_min: float
    prob_within_sla: float
    total_cost: float
    cumulative_risk: float


class ReliabilityResponse(BaseModel):
    scenario_id: str
    sla_minutes: float
    num_samples: int
    best_expected_label: str
    best_reliable_label: str
    candidates: List[ReliabilityCandidate]


class CoverageRequest(BaseModel):
    scenario_id: Optional[str] = None
    scenario: Optional[Scenario] = None
    constraints: PlanningConstraints = Field(default_factory=PlanningConstraints)
    sla_minutes: float = 8.0
    max_new_stations: int = 2
    station_ids: List[str] = Field(default_factory=list)


class FacilityPlacement(BaseModel):
    node_id: str
    node_name: str
    x: float
    y: float
    newly_covered_count: int
    cumulative_coverage_pct: float


class CoverageNodeStatus(BaseModel):
    node_id: str
    node_name: str
    x: float
    y: float
    min_response_min: float
    nearest_station_id: str
    band: Literal["fast", "within_sla", "exceeds_sla"]


class CoverageResponse(BaseModel):
    scenario_id: str
    sla_minutes: float
    existing_stations: List[str]
    baseline_coverage_pct: float
    improved_coverage_pct: float
    underserved_node_ids: List[str]
    recommended_stations: List[FacilityPlacement]
    node_statuses: List[CoverageNodeStatus]


class AlternativeRoute(BaseModel):
    rank: int
    label: str
    path_ids: List[str]
    path_names: List[str]
    total_distance: float
    total_time: float
    total_cost: float
    cumulative_risk: float
    is_feasible: bool


class ScalingBenchmarkRequest(BaseModel):
    node_counts: List[int] = Field(default_factory=lambda: [16, 36, 64, 100])
    seed: int = 42


class ScalingBenchmarkPoint(BaseModel):
    node_count: int
    edge_count: int
    dijkstra_ms: float
    astar_ms: float
    alt_ms: float
    ch_query_ms: float
    ch_prep_ms: float
    dijkstra_visited: int
    astar_visited: int
    alt_visited: int
    ch_visited: int


class ScalingBenchmarkResponse(BaseModel):
    points: List[ScalingBenchmarkPoint]


class OsmImportRequest(BaseModel):
    preset: Optional[str] = None
    place_query: Optional[str] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    dist_meters: int = 900
    save: bool = True
