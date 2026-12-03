from typing import Dict, List, Literal, Optional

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


class Edge(BaseModel):
    source: str
    target: str
    cost_multiplier: float = 1.0
    risk_score: float = 0.0
    blocked: bool = False


class Scenario(BaseModel):
    id: str
    name: str
    domain: str = "logistics"
    description: str = ""
    default_mode: Literal["tour", "point_to_point"] = "tour"
    allow_implicit_edges: bool = True
    origin_id: str
    destination_id: str
    vehicle_speed: float = 4.0
    cost_per_distance: float = 10.0
    vehicle_capacity: float = 60.0
    start_time: float = 6.0
    distance_unit: str = "km"
    nodes: List[Node]
    edges: List[Edge] = Field(default_factory=list)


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


class PlanRequest(BaseModel):
    scenario_id: Optional[str] = None
    scenario: Optional[Scenario] = None
    algorithm: str = "simulated_annealing"
    constraints: PlanningConstraints = Field(default_factory=PlanningConstraints)


class CompareRequest(BaseModel):
    scenario_id: Optional[str] = None
    scenario: Optional[Scenario] = None
    constraints: PlanningConstraints = Field(default_factory=PlanningConstraints)
    algorithms: Optional[List[str]] = None
    include_pareto: bool = True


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
