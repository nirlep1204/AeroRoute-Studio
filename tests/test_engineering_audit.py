"""
Comprehensive audit test suite for AeroRoute Studio:
- Edge cases (1-node, disconnected, zero-distance, duplicate coords, custom short edges)
- Algorithmic parity & correctness (A*, ALT, Bidirectional Dijkstra, Bellman-Ford negative cycles, ALNS)
- Independent constraint validation (budget, P&D precedence, capacity, unserved stops)
- Capability registry, strict compatibility enforcement, and API contracts
- Security & storage hardening (path traversal rejection, OSM helpers)
- Reproducible multi-run benchmarking smoke test
"""

import pytest
from fastapi.testclient import TestClient

from src.api import app
from src.benchmarking import run_reproducible_benchmark
from src.capabilities import check_algorithm_compatibility, list_algorithm_capabilities
from src.config import SolverSettings
from src.graph import GraphContext
from src.osm_import import _parse_osm_speed, _project_latlon_to_xy
from src.planner import RoutePlannerService
from src.schema import (
    DynamicIncident,
    Edge,
    Node,
    PlanningConstraints,
    RouteSolution,
    Scenario,
    VehicleRoute,
)
from src.simulation import run_dynamic_simulation
from src.validation import validate_solution


def _mk_node(nid: str, x: float, y: float, demand: float = 0.0, tw_start: float = 0.0, tw_end: float = 24.0) -> Node:
    return Node(id=nid, name=nid, x=x, y=y, demand=demand, tw_start=tw_start, tw_end=tw_end)


def test_p2p_edge_cases_single_node_disconnected_zero_distance_duplicate_coords():
    planner = RoutePlannerService()

    # 1. Single-node / identical start & destination
    single_sc = Scenario(
        id="single_node",
        name="Single",
        origin_id="A",
        destination_id="A",
        default_mode="point_to_point",
        allow_implicit_edges=False,
        nodes=[_mk_node("A", 0.0, 0.0)],
        edges=[],
    )
    sol_single = planner.solve(single_sc, "dijkstra", PlanningConstraints(mode="point_to_point"))
    assert sol_single.path_ids == ["A"]
    assert sol_single.total_distance == 0.0
    assert sol_single.is_feasible is True

    # 2. Disconnected graph -> infeasible
    disc_sc = Scenario(
        id="disc",
        name="Disconnected",
        origin_id="A",
        destination_id="B",
        default_mode="point_to_point",
        allow_implicit_edges=False,
        nodes=[_mk_node("A", 0.0, 0.0), _mk_node("B", 10.0, 0.0)],
        edges=[],
    )
    sol_disc = planner.solve(disc_sc, "astar", PlanningConstraints(mode="point_to_point"))
    assert sol_disc.is_feasible is False
    assert sol_disc.optimality_status == "infeasible"

    # 3. Zero-distance edge & duplicate coordinates
    dup_sc = Scenario(
        id="dup",
        name="Duplicate Coords",
        origin_id="A",
        destination_id="C",
        default_mode="point_to_point",
        allow_implicit_edges=False,
        nodes=[_mk_node("A", 5.0, 5.0), _mk_node("B", 5.0, 5.0), _mk_node("C", 15.0, 5.0)],
        edges=[
            Edge(source="A", target="B", distance=0.0, one_way=True),
            Edge(source="B", target="C", distance=10.0, one_way=True),
        ],
    )
    sol_dup = planner.solve(dup_sc, "dijkstra", PlanningConstraints(mode="point_to_point"))
    assert sol_dup.is_feasible is True
    assert sol_dup.path_ids == ["A", "B", "C"]
    assert pytest.approx(sol_dup.total_distance, abs=1e-6) == 10.0


def test_astar_admissible_with_custom_short_edge():
    """Explicit shorter-than-Euclidean edge must disable inflated Euclidean heuristic so A* == Dijkstra."""
    sc = Scenario(
        id="wormhole",
        name="Short Explicit Edge",
        origin_id="A",
        destination_id="D",
        default_mode="point_to_point",
        allow_implicit_edges=False,
        nodes=[
            _mk_node("A", 0.0, 0.0),
            _mk_node("B", 0.0, 50.0),
            _mk_node("C", 5.0, 0.0),
            _mk_node("D", 10.0, 0.0),
        ],
        edges=[
            # Shortcut A->B->D has explicit total distance 2.0 (way below Euclidean dist A..B=50)
            Edge(source="A", target="B", distance=1.0, one_way=True),
            Edge(source="B", target="D", distance=1.0, one_way=True),
            # Longer geometric path A->C->D = 10.0
            Edge(source="A", target="C", distance=5.0, one_way=True),
            Edge(source="C", target="D", distance=5.0, one_way=True),
        ],
    )
    planner = RoutePlannerService()
    c = PlanningConstraints(mode="point_to_point", priority="efficiency")
    dijk = planner.solve(sc, "dijkstra", c)
    astar = planner.solve(sc, "astar", c)
    assert dijk.path_ids == ["A", "B", "D"]
    assert astar.path_ids == dijk.path_ids
    assert pytest.approx(astar.total_distance, abs=1e-6) == pytest.approx(dijk.total_distance, abs=1e-6)


def test_time_dependent_alt_and_bidirectional_parity_vs_dijkstra():
    """ALT under rush-hour time-dependent traffic and Bidirectional search on static graph match Dijkstra."""
    planner = RoutePlannerService()
    sc = planner.load_scenario("global_50_logistics_hub")

    # Time-dependent ALT vs Dijkstra parity
    c_td = PlanningConstraints(mode="point_to_point", priority="time", use_time_dependent=True, start_time=8.5)
    dijk_td = planner.solve(sc, "dijkstra", c_td)
    alt_td = planner.solve(sc, "alt", c_td)
    assert dijk_td.is_feasible and alt_td.is_feasible
    assert pytest.approx(alt_td.objective_score, rel=1e-6) == dijk_td.objective_score

    # Static Bidirectional vs Dijkstra parity
    c_st = PlanningConstraints(mode="point_to_point", priority="efficiency", use_time_dependent=False)
    dijk_st = planner.solve(sc, "dijkstra", c_st)
    bi_st = planner.solve(sc, "bidirectional_search", c_st)
    assert dijk_st.is_feasible and bi_st.is_feasible
    assert pytest.approx(bi_st.objective_score, rel=1e-6) == dijk_st.objective_score


def test_bellman_ford_negative_cycle_detection():
    """Reachable negative-cost cycle via negative risk_score must mark Bellman-Ford infeasible."""
    sc = Scenario(
        id="neg_cycle",
        name="Negative Cycle",
        origin_id="A",
        destination_id="C",
        default_mode="point_to_point",
        allow_implicit_edges=False,
        nodes=[_mk_node("A", 0, 0), _mk_node("B", 1, 0), _mk_node("C", 2, 0)],
        edges=[
            Edge(source="A", target="B", distance=1.0, cost_multiplier=0.0, risk_score=-10.0, one_way=True),
            Edge(source="B", target="A", distance=1.0, cost_multiplier=0.0, risk_score=-10.0, one_way=True),
            Edge(source="B", target="C", distance=1.0, cost_multiplier=1.0, risk_score=0.0, one_way=True),
        ],
    )
    planner = RoutePlannerService()
    sol = planner.solve(sc, "bellman_ford", PlanningConstraints(mode="point_to_point", priority="risk"))
    assert sol.is_feasible is False
    assert sol.optimality_status == "infeasible"
    assert any("negative-weight cycle" in v.lower() for v in sol.violations)


def test_dynamic_replanning_total_blockade_halts_safely():
    """When incidents block every path forward, dynamic simulation must NOT ride over a blocked edge."""
    sc = Scenario(
        id="sim_block",
        name="Sim Block",
        origin_id="A",
        destination_id="C",
        default_mode="point_to_point",
        allow_implicit_edges=False,
        nodes=[_mk_node("A", 0, 0), _mk_node("B", 5, 0), _mk_node("C", 10, 0)],
        edges=[
            Edge(source="A", target="B", distance=5.0, one_way=True),
            Edge(source="B", target="C", distance=5.0, one_way=True),
        ],
    )
    constraints = PlanningConstraints(mode="point_to_point")
    settings = SolverSettings()
    ctx = GraphContext(sc, constraints, settings)
    incidents = [DynamicIncident(edge_source="B", edge_target="C", trigger_hour=0.0, kind="block", label="Bridge collapse")]
    res = run_dynamic_simulation(sc, ctx, incidents, settings, algorithm="astar")
    assert res.reached_destination is False
    assert res.final_executed_path_ids[-1] != "C"


def test_independent_validator_catches_pd_budget_and_unserved_stops():
    """Independent validator rejects infeasible solutions even if solver flagged is_feasible=True."""
    sc = Scenario(
        id="val_test",
        name="Validator Test",
        origin_id="D",
        destination_id="D",
        default_mode="tour",
        allow_implicit_edges=True,
        nodes=[
            _mk_node("D", 0, 0, demand=0),
            _mk_node("P1", 2, 0, demand=10),
            _mk_node("C1", 4, 0, demand=-10),
        ],
        edges=[],
    )
    constraints = PlanningConstraints(
        mode="tour",
        num_vehicles=2,
        vehicle_capacities=[50.0, 50.0],
        pickup_delivery_pairs=[["P1", "C1"]],
        max_budget=1.0,  # unrealistically tight
    )
    ctx = GraphContext(sc, constraints, SolverSettings())

    # Fabricate a bad solution that visits C1 before P1 on separate vehicles and exceeds budget
    bad_sol = RouteSolution(
        algorithm="clarke_wright",
        display_name="Clarke-Wright",
        mode="tour",
        path_ids=["D", "C1", "D"],
        path_names=["D", "C1", "D"],
        total_distance=100.0,
        total_time=2.0,
        total_cost=999.0,
        cumulative_risk=0.0,
        total_load=10.0,
        objective_score=100.0,
        runtime_ms=1.0,
        is_feasible=True,
        violations=[],
        vehicle_routes=[
            VehicleRoute(vehicle_id=1, depot_id="D", path_ids=["D", "C1", "D"], path_names=["D", "C1", "D"], total_distance=50.0, total_time=1.0, total_cost=500.0, total_load=10.0),
            VehicleRoute(vehicle_id=2, depot_id="D", path_ids=["D", "D"], path_names=["D", "D"], total_distance=50.0, total_time=1.0, total_cost=499.0, total_load=0.0),
        ],
    )
    report = validate_solution(ctx, bad_sol)
    assert report.is_feasible is False
    assert any("budget" in v.lower() for v in report.violations)
    assert any("pickup" in v.lower() or "delivery" in v.lower() or "unserved" in v.lower() for v in report.violations)


def test_capability_registry_and_security_hardening():
    planner = RoutePlannerService()

    # Path traversal in load_scenario rejected cleanly
    with pytest.raises(FileNotFoundError):
        planner.load_scenario("../../secrets")
    with pytest.raises(FileNotFoundError):
        planner.load_scenario("foo/bar")

    # Strict compatibility rejects CH on time-dependent graph
    sc = planner.load_scenario("global_50_logistics_hub")
    ctx_td = GraphContext(sc, PlanningConstraints(mode="point_to_point", use_time_dependent=True), planner.config.solver)
    compat = check_algorithm_compatibility("ch", ctx_td)
    assert compat.compatible is False

    # API strict compatibility -> HTTP 400 and /api/v1/algorithms works
    client = TestClient(app)
    algos_resp = client.get("/api/v1/algorithms")
    assert algos_resp.status_code == 200
    caps = {c["algorithm"]: c for c in algos_resp.json()}
    assert "alns" in caps

    strict_resp = client.post(
        "/api/v1/plan",
        json={
            "scenario_id": "global_50_logistics_hub",
            "algorithm": "ch",
            "constraints": {
                "mode": "point_to_point",
                "use_time_dependent": True,
                "strict_compatibility": True,
            },
        },
    )
    assert strict_resp.status_code == 400

    # Algorithm catalog exposes expected heuristic/optimal distinctions and matches registry
    assert caps == {c["algorithm"]: c for c in list_algorithm_capabilities()}
    assert caps["dijkstra"]["guarantee"] == "exact"
    assert caps["alns"]["guarantee"] == "metaheuristic"


def test_alns_differential_and_reproducible_benchmark():
    """Verify ALNS on a small closed/open instance vs Brute Force and run benchmark smoke test."""
    sc = Scenario(
        id="small_vrp",
        name="Small Differential VRP",
        origin_id="D",
        destination_id="D",
        default_mode="tour",
        allow_implicit_edges=True,
        nodes=[
            _mk_node("D", 0, 0, demand=0),
            _mk_node("S1", 3, 0, demand=5),
            _mk_node("S2", 6, 0, demand=5),
            _mk_node("S3", 6, 4, demand=5),
            _mk_node("S4", 3, 4, demand=5),
        ],
        edges=[],
    )
    planner = RoutePlannerService()
    c_1v = PlanningConstraints(mode="tour", num_vehicles=1, priority="efficiency", seed=42)
    exact = planner.solve(sc, "brute_force", c_1v)
    alns_sol = planner.solve(sc, "alns", c_1v)
    assert exact.is_feasible and alns_sol.is_feasible
    assert exact.optimality_status == "optimal"
    assert alns_sol.optimality_status == "heuristic"
    assert alns_sol.objective_score <= exact.objective_score * 1.15 + 1e-6

    # Reproducible benchmark determinism on same seed across runs
    summaries = run_reproducible_benchmark(planner, sc, ["alns", "brute_force"], c_1v, runs=2, base_seed=42)
    assert len(summaries) == 2
    alns_sum, bf_sum = summaries
    assert bf_sum.stdev_objective == pytest.approx(0.0, abs=1e-9)
    assert alns_sum.feasible_runs == 2
    assert alns_sum.best_gap_pct is not None

    # Open tour with different fixed destination
    c_open = PlanningConstraints(mode="tour", origin_id="D", destination_id="S3", num_vehicles=2, vehicle_capacities=[15, 15], seed=42)
    open_sol = planner.solve(sc, "alns", c_open)
    assert open_sol.is_feasible is True
    assert open_sol.path_ids[-1] == "S3"


def test_osm_helper_validation():
    with pytest.raises(ValueError, match="empty"):
        _project_latlon_to_xy([])
    assert _parse_osm_speed("30 mph", "local") == pytest.approx(48.28, abs=0.05)
    assert _parse_osm_speed(["50", "40"], "arterial") == 50.0
    assert _parse_osm_speed("invalid", "highway") == 55.0


def test_heterogeneous_fleet_preserves_active_vehicle_slot_ids():
    """When Vehicle 1 is skipped for capacity reasons, active Vehicle 2 keeps vehicle_id=2 and cap[1]."""
    sc = Scenario(
        id="het_slots",
        name="Heterogeneous Slot IDs",
        origin_id="D",
        destination_id="D",
        default_mode="tour",
        allow_implicit_edges=True,
        nodes=[
            _mk_node("D", 0, 0, demand=0),
            _mk_node("S1", 3, 0, demand=30),
        ],
        edges=[],
    )
    planner = RoutePlannerService()
    c = PlanningConstraints(
        mode="tour",
        num_vehicles=2,
        vehicle_capacities=[5.0, 50.0],
        vehicle_speeds=[10.0, 40.0],
    )
    sol = planner.solve(sc, "fleet_dispatch", c)
    assert sol.is_feasible is True
    assert len(sol.vehicle_routes) == 1
    assert sol.vehicle_routes[0].vehicle_id == 2
    assert sol.vehicle_routes[0].capacity_limit == 50.0
    assert sol.vehicle_routes[0].avg_speed == 40.0


def test_vehicle_mileage_and_fuel_price_cost_calculation():
    """Mileage (km/L) + fuel_price_per_liter accurately scales monetary cost in P2P and fleet routes."""
    sc = Scenario(
        id="mileage_test",
        name="Mileage Test",
        origin_id="A",
        destination_id="B",
        default_mode="point_to_point",
        allow_implicit_edges=False,
        cost_per_distance=10.0,
        nodes=[_mk_node("A", 0, 0, demand=0), _mk_node("B", 10, 0, demand=5)],
        edges=[Edge(source="A", target="B", distance=10.0, cost_multiplier=1.0)],
    )
    planner = RoutePlannerService()
    sol_base = planner.solve(sc, "dijkstra", PlanningConstraints(mode="point_to_point"))
    sol_mil = planner.solve(
        sc,
        "dijkstra",
        PlanningConstraints(mode="point_to_point", fuel_price_per_liter=100.0, vehicle_mileages=[20.0]),
    )
    # 10 km at 10/km = 100.0 vs 10 km / 20 km/L * 100/L = 50.0
    assert pytest.approx(sol_base.total_cost, abs=1e-6) == 100.0
    assert pytest.approx(sol_mil.total_cost, abs=1e-6) == 50.0

    # Multi-vehicle heterogeneous mileage
    sol_fleet = planner.solve(
        sc,
        "alns",
        PlanningConstraints(
            mode="tour",
            num_vehicles=2,
            vehicle_capacities=[20.0, 20.0],
            vehicle_mileages=[10.0, 25.0],
            fuel_price_per_liter=100.0,
        ),
    )
    assert sol_fleet.is_feasible is True
    assert sol_fleet.vehicle_routes[0].mileage_km_per_l in (10.0, 25.0)
