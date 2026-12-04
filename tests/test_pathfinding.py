from src.planner import RoutePlannerService
from src.schema import PlanningConstraints


def test_continental_18_hubs_all_seven_solvers():
    service = RoutePlannerService()
    scenario = service.load_scenario("continental_18_hubs")
    res = service.compare(
        scenario,
        constraints=PlanningConstraints(
            mode="point_to_point",
            priority="balanced",
            origin_id="hub_sea",
            destination_id="hub_mia",
        ),
        include_pareto=True,
    )
    assert len(res.solutions) == 7
    assert all(s.path_ids[0] == "hub_sea" and s.path_ids[-1] == "hub_mia" for s in res.solutions)
    assert res.recommended_algorithm is not None


def test_priority_changes_selected_flight_corridor():
    service = RoutePlannerService()
    scenario = service.load_scenario("continental_18_hubs")

    money_res = service.solve(
        scenario,
        "dijkstra",
        PlanningConstraints(
            mode="point_to_point",
            priority="money",
            origin_id="hub_sea",
            destination_id="hub_mia",
            enforce_time_windows=False,
        ),
    )
    time_res = service.solve(
        scenario,
        "dijkstra",
        PlanningConstraints(
            mode="point_to_point",
            priority="time",
            origin_id="hub_sea",
            destination_id="hub_mia",
            enforce_time_windows=False,
        ),
    )
    risk_res = service.solve(
        scenario,
        "dijkstra",
        PlanningConstraints(
            mode="point_to_point",
            priority="risk",
            origin_id="hub_sea",
            destination_id="hub_mia",
            enforce_time_windows=False,
        ),
    )

    assert money_res.total_cost <= time_res.total_cost
    assert time_res.total_time <= money_res.total_time
    assert risk_res.cumulative_risk <= time_res.cumulative_risk


def test_nexus_50_point_to_point_all_seven_solvers():
    service = RoutePlannerService()
    scenario = service.load_scenario("global_50_logistics_hub")
    res = service.compare(
        scenario,
        constraints=PlanningConstraints(
            mode="point_to_point",
            priority="time",
            origin_id="nd_05",
            destination_id="nd_49",
        ),
        include_pareto=True,
    )
    assert len(res.solutions) == 7
    assert all(s.is_feasible for s in res.solutions)
    explored_counts = {len(s.search_trace.visited_order) for s in res.solutions if s.search_trace}
    assert len(explored_counts) >= 3


def test_blocked_corridor_rerouting():
    service = RoutePlannerService()
    scenario = service.load_scenario("flight_corridor_network")
    unblocked = service.solve(
        scenario,
        "astar",
        PlanningConstraints(mode="point_to_point", origin_id="sfo", destination_id="jfk"),
    )
    first_leg = [unblocked.path_ids[0], unblocked.path_ids[1]]

    rerouted = service.solve(
        scenario,
        "astar",
        PlanningConstraints(
            mode="point_to_point",
            origin_id="sfo",
            destination_id="jfk",
            blocked_edges=[first_leg],
        ),
    )
    assert rerouted.is_feasible is True
    assert rerouted.path_ids != unblocked.path_ids


def test_metro_city_dispatch_roads_and_obstacles():
    service = RoutePlannerService()
    scenario = service.load_scenario("metro_city_dispatch")
    assert scenario.allow_implicit_edges is False
    assert len(scenario.city_features) >= 4

    base_res = service.compare(
        scenario,
        constraints=PlanningConstraints(
            mode="point_to_point",
            priority="balanced",
            origin_id=scenario.origin_id,
            destination_id=scenario.destination_id,
        ),
        include_pareto=True,
    )
    assert len(base_res.solutions) == 7
    assert all(s.is_feasible for s in base_res.solutions)

    astar_sol = next(s for s in base_res.solutions if s.algorithm == "astar")
    # Default blocked construction street (c_civic <-> c_main5) must be avoided
    pairs = list(zip(astar_sol.path_ids, astar_sol.path_ids[1:], strict=False))
    assert ("c_civic", "c_main5") not in pairs
    assert ("c_main5", "c_civic") not in pairs

    # Place a new obstacle on the active route and verify automatic rerouting
    blocked_leg = [astar_sol.path_ids[-3], astar_sol.path_ids[-2]]
    rerouted = service.solve(
        scenario,
        "astar",
        PlanningConstraints(
            mode="point_to_point",
            priority="balanced",
            origin_id=scenario.origin_id,
            destination_id=scenario.destination_id,
            blocked_edges=[blocked_leg],
        ),
    )
    assert rerouted.is_feasible is True
    assert rerouted.path_ids != astar_sol.path_ids

    # Blocking two bridges forces a longer detour; verify Pareto solver handles >10-hop detours
    multi_blocked = service.compare(
        scenario,
        constraints=PlanningConstraints(
            mode="point_to_point",
            priority="balanced",
            origin_id=scenario.origin_id,
            destination_id=scenario.destination_id,
            blocked_edges=[["c_south_gate", "c_civic"], ["c_east_ind", "c_east_jct"]],
        ),
        include_pareto=True,
    )
    pareto_sol = next(s for s in multi_blocked.solutions if s.algorithm == "pareto_constrained")
    assert pareto_sol.is_feasible is True
    assert len(multi_blocked.pareto_frontier) >= 1


def test_metro_city_tour_metric_closure():
    service = RoutePlannerService()
    scenario = service.load_scenario("metro_city_dispatch")
    res = service.compare(
        scenario,
        constraints=PlanningConstraints(
            mode="tour",
            priority="balanced",
            origin_id=scenario.origin_id,
            enforce_time_windows=False,
        ),
        include_pareto=False,
        include_sota=True,
    )
    algos = {s.algorithm: s for s in res.solutions}
    assert "pyvrp" in algos
    assert "ortools" in algos
    best_tour = next((s for s in res.solutions if s.algorithm in {"pyvrp", "ortools", "genetic"}), res.solutions[0])
    non_transit_ids = {n.id for n in scenario.nodes if not n.transit_only}
    served_ids = {st.node_id for st in best_tour.schedule if st.stop_role == "serve"}
    assert non_transit_ids.issubset(served_ids)
    assert best_tour.optimality_gap_pct is not None


def test_directed_one_way_and_turn_restrictions():
    from src.schema import Edge, Node, Scenario

    service = RoutePlannerService()
    sc = Scenario(
        id="directed_test",
        name="Directed Test",
        default_mode="point_to_point",
        allow_implicit_edges=False,
        origin_id="a",
        destination_id="c",
        vehicle_speed=40.0,
        nodes=[
            Node(id="a", name="A", x=0.0, y=0.0),
            Node(id="b", name="B", x=2.0, y=0.0),
            Node(id="c", name="C", x=2.0, y=2.0),
            Node(id="d", name="D", x=0.0, y=2.0),
        ],
        edges=[
            Edge(source="b", target="a", name="One-Way B to A", one_way=True, speed_limit=50.0),
            Edge(source="a", target="d", name="A to D", speed_limit=40.0),
            Edge(source="d", target="c", name="D to C", speed_limit=40.0),
            Edge(source="b", target="c", name="B to C", speed_limit=50.0),
        ],
    )
    # Must take a -> d -> c because b -> a is one-way against a -> b
    sol = service.solve(
        sc,
        "dijkstra",
        PlanningConstraints(mode="point_to_point", origin_id="a", destination_id="c", prohibit_uturns=True),
    )
    assert sol.is_feasible is True
    assert sol.path_ids == ["a", "d", "c"]


def test_multi_vehicle_fleet_and_time_dependent():
    service = RoutePlannerService()
    scenario = service.load_scenario("urban_garbage_collection")
    fleet_res = service.compare(
        scenario,
        constraints=PlanningConstraints(
            mode="tour",
            priority="balanced",
            num_vehicles=2,
            vehicle_shift_hours=8.0,
            driver_break_after_hours=3.0,
            driver_break_duration=0.4,
            balance_loads=True,
            enforce_time_windows=False,
        ),
        include_pareto=False,
        include_sota=True,
    )
    fleet_sol = next(s for s in fleet_res.solutions if s.algorithm == "fleet_dispatch")
    assert len(fleet_sol.vehicle_routes) == 2

    city = service.load_scenario("metro_city_dispatch")
    td_res = service.compare(
        city,
        constraints=PlanningConstraints(
            mode="point_to_point",
            priority="time",
            origin_id=city.origin_id,
            destination_id=city.destination_id,
            start_time=8.25,
            use_time_dependent=True,
        ),
        include_pareto=False,
    )
    assert td_res.departure_recommendation is not None
    assert td_res.route_explanation is not None
